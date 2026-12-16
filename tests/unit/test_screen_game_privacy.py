"""إدراك الشاشة (opt-in، مؤشر، لا التقاط مخفي)، Game Assistant (آمن مغلق)، وخصوصية السجل."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.config.settings import Settings
from app.core.activity_log import ActivityLog
from app.game.assistant import GameAssistant
from app.screen.perception import (ScreenDisabled, ScreenPerception, ScreenProviderMissing, UIElement)
from app.security.stop import StopController
from app.tools.registry import ToolError
from tests.helpers.fakes import FakeBackend, make_core


class Provider:
    def __init__(self, els=None, missing=False):
        self.calls = 0
        self.els = els if els is not None else [UIElement("Save", "Button", 10, 10, 50, 30)]
        self.missing = missing

    def elements(self):
        self.calls += 1
        if self.missing:
            raise ScreenProviderMissing("pywinauto missing")
        return self.els


class ScreenAwareness(unittest.TestCase):
    def test_off_by_default_and_refuses(self):
        prov = Provider()
        sp = ScreenPerception(Settings(), provider=prov)
        with self.assertRaises(ScreenDisabled):
            sp.snapshot()
        self.assertEqual(prov.calls, 0)
        self.assertEqual(sp.capture_count, 0)

    def test_no_background_capture(self):
        prov = Provider()
        ScreenPerception(Settings(screen_awareness_enabled=True), provider=prov)
        time.sleep(0.2)
        self.assertEqual(prov.calls, 0)                # التفعيل وحده لا يلتقط شيئًا

    def test_every_capture_notifies_the_ui_first(self):
        seen = []
        prov = Provider()
        sp = ScreenPerception(Settings(screen_awareness_enabled=True), provider=prov, on_capture=seen.append)
        sp.snapshot()
        sp.describe()
        self.assertEqual(sp.capture_count, 2)
        self.assertEqual(seen, ["ui-automation", "ui-automation"])

    def test_ocr_is_a_separate_opt_in(self):
        class Ocr:
            calls = 0

            def elements(self):
                Ocr.calls += 1
                return [UIElement("hello", "Text", 0, 0, 5, 5)]
        seen = []
        st = Settings(screen_awareness_enabled=True)                  # OCR مطفأ
        sp = ScreenPerception(st, provider=Provider(missing=True), on_capture=seen.append)
        with self.assertRaises(ScreenProviderMissing):
            sp.snapshot()
        self.assertEqual(Ocr.calls, 0)
        st2 = Settings(screen_awareness_enabled=True, screen_ocr_enabled=True)
        sp2 = ScreenPerception(st2, provider=Provider(missing=True), fallback=Ocr(), on_capture=seen.append)
        self.assertTrue(sp2.snapshot())
        self.assertIn("ocr", seen)                                    # حتى OCR يُعلن عن نفسه

    def test_screenshot_tool_announces_capture(self):
        core, be, st = make_core({"screenshots": True})
        seen = []
        core.ctx.screen.on_capture = seen.append
        core.handle_text("take a screenshot")
        self.assertEqual(seen, ["screenshot"])
        self.assertEqual(be.names(), ["screenshot"])

    def test_click_element_uses_found_button_and_respects_feature_flag(self):
        core, be, st = make_core({"screenshots": True, "mouse": True}, screen_awareness_enabled=True)
        core.ctx.screen = ScreenPerception(st, provider=Provider())
        r = core.handle_text("click on save")
        self.assertEqual(be.calls, [("mouse_click", (30, 20, "left", 1))])
        st.screen_awareness_enabled = False
        be.calls.clear()
        core.handle_text("click on save")
        self.assertEqual(be.calls, [])


class GameAssistantTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nova game "))
        self.pf = self.tmp / "g.json"
        self.pf.write_text(json.dumps({"profiles": {
            "demo": {"window_title": "Demo Game", "local_only": True,
                     "actions": {"jump": [{"key": "space", "hold": 0.02}], "evil": [{"key": "alt"}],
                                 "hold": [{"key": "d", "hold": 3}]}},
            "online": {"window_title": "Online", "actions": {"a": [{"key": "a"}]}}}}), encoding="utf-8")
        self.keys = []
        outer = self

        class BE:
            title = "Demo Game - v1"

            def active_window_title(self): return self.title
            def key_down(self, k): outer.keys.append(("down", k))
            def key_up(self, k): outer.keys.append(("up", k))
            def list_processes(self): return ["chrome.exe", "python"]
        self.BE = BE
        self.stop = StopController()

    def game(self, enabled=True, lister=None, be=None):
        return GameAssistant(Settings(game_assistant_enabled=enabled), be or self.BE(), self.stop,
                             profiles_path=self.pf, process_lister=lister)

    def test_disabled_by_default(self):
        with self.assertRaises(ToolError):
            self.game(enabled=False).run_action("demo", "jump")
        self.assertEqual(self.keys, [])

    def test_runs_in_focused_local_profile(self):
        self.game().run_action("demo", "jump")
        self.assertEqual(self.keys, [("down", "space"), ("up", "space")])

    def test_rejections(self):
        g = self.game()
        for prof, act in (("demo", "evil"), ("online", "a"), ("nope", "x"), ("demo", "missing")):
            with self.assertRaises(ToolError, msg=f"{prof}/{act}"):
                g.run_action(prof, act)
        self.assertEqual(self.keys, [])

    def test_requires_focused_window(self):
        be = self.BE()
        be.title = "Notepad"
        with self.assertRaises(ToolError):
            self.game(be=be).run_action("demo", "jump")

    def test_known_anticheat_processes_refuse(self):
        for ac in ("EasyAntiCheat.exe", "BEService.exe", "vgc.exe", "FACEITClient.exe", "EasyAntiCheat_EOS.exe"):
            g = self.game(lister=lambda a=ac: ["game.exe", a])
            with self.assertRaises(ToolError):
                g.run_action("demo", "jump")
        self.assertEqual(self.keys, [])

    def test_fail_closed_when_process_listing_unavailable(self):
        for lister in (lambda: None, lambda: [], lambda: (_ for _ in ()).throw(OSError("denied"))):
            with self.assertRaises(ToolError) as cm:
                self.game(lister=lister).run_action("demo", "jump")
            self.assertIn("تقريبي", str(cm.exception))               # الرسالة تذكر أن الفحص تقريبي
        self.assertEqual(self.keys, [])

    def test_refusal_messages_do_not_promise_perfect_detection(self):
        with self.assertRaises(ToolError) as cm:
            self.game(lister=lambda: ["EasyAntiCheat.exe"]).run_action("demo", "jump")
        self.assertIn("بأفضل جهد", str(cm.exception))

    def test_stop_interrupts_and_always_releases_key(self):
        g = self.game()
        threading.Timer(0.2, lambda: self.stop.trigger("button")).start()
        t0 = time.time()
        with self.assertRaises(Exception):
            g.run_action("demo", "hold")
        self.assertLess(time.time() - t0, 1.5)
        self.assertEqual(self.keys[-1], ("up", "d"))


class PrivacyOfLogs(unittest.TestCase):
    def test_typed_text_never_logged(self):
        core, be, _ = make_core({"keyboard": True})
        core.handle_text("type my secret password 123456")
        dump = "\n".join(e.message for e in core.activity.entries())
        self.assertNotIn("secret", dump)
        self.assertNotIn("123456", dump)

    def test_search_urls_and_paths_not_logged_by_default(self):
        core, be, _ = make_core({"files": True})
        core.handle_text("search for my private medical question")
        core.handle_text(r"open C:\Users\me\Private\diary.txt")
        dump = "\n".join(e.message for e in core.activity.entries())
        for needle in ("medical", "diary", "Private"):
            self.assertNotIn(needle, dump)

    def test_details_can_be_enabled_explicitly(self):
        core, be, _ = make_core(log_command_details=True)
        core.handle_text("search for cats")
        dump = "\n".join(e.message for e in core.activity.entries())
        self.assertIn("cats", dump)

    def test_even_with_details_typed_text_stays_private(self):
        core, be, _ = make_core({"keyboard": True}, log_command_details=True)
        core.handle_text("type topsecret")
        self.assertNotIn("topsecret", "\n".join(e.message for e in core.activity.entries()))


if __name__ == "__main__":
    unittest.main()
