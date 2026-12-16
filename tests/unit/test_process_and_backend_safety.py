"""عمليات النظام: فك ترميز آمن، فشل آمن مغلق، أوامر قابلة للمقاطعة بلا انسداد، وحارس وضع الاختبار.

لا يُنفَّذ أي أمر حقيقي هنا: subprocess يُستبدل بنسخ وهمية تُسجّل ما طُلب منها فقط.
"""
import subprocess
import unittest
from unittest import mock

from app.computer import backend as B
from app.computer.backend import BackendError, SystemBackend, decode_output, parse_tasklist_csv
from app.config.settings import Settings
from app.game.assistant import GameAssistant
from app.security.stop import StopController
from app.tools.registry import ToolError


class DecodeAndParse(unittest.TestCase):
    def test_decode_never_raises_on_undecodable_bytes(self):
        for raw in (b"ok \xff\xfe\x81 name.exe", b"\x81\x8d\x8f\x90\x9d", b"", None, "x".encode("utf-16")):
            self.assertIsInstance(decode_output(raw), str)

    def test_decode_handles_unknown_locale_encoding(self):
        with mock.patch("locale.getpreferredencoding", return_value="no-such-codec"):
            self.assertEqual(decode_output(b"abc"), "abc")

    def test_tasklist_csv_parsing(self):
        text = '"chrome.exe","123","Console","1","50,000 K"\n"We,ird.exe","4","Services","0","10 K"\n\n"  "\n'
        self.assertEqual(parse_tasklist_csv(text), ["chrome.exe", "we,ird.exe"])
        self.assertEqual(parse_tasklist_csv(""), [])

    def test_run_capture_does_not_ask_subprocess_to_decode(self):
        """الخلل الأصلي: text=True يرفع UnicodeDecodeError غير الملتقَط. الآن نطلب بايتات ونفكّها بأنفسنا."""
        seen = {}

        def fake_run(args, **kw):
            seen.update(kw)
            return subprocess.CompletedProcess(args, 0, stdout=b"chrome.exe\n\xff\x81bad.exe\n", stderr=b"")
        with mock.patch.object(subprocess, "run", fake_run):
            rc, raw = SystemBackend._run_capture(["anything"])
        for forbidden in ("text", "universal_newlines", "encoding", "errors"):
            self.assertNotIn(forbidden, seen)
        self.assertEqual(rc, 0)
        self.assertIsInstance(raw, bytes)


class ListProcesses(unittest.TestCase):
    def backend(self, win=True):
        return SystemBackend(), mock.patch.object(B, "IS_WINDOWS", win)

    def test_windows_listing_with_odd_bytes(self):
        be, win = self.backend()
        out = '"chrome.exe","1"\r\n"K\u00fcche.exe","2"\r\n'.encode("cp850") + b'"\xff\x81.exe","3"\r\n'
        with win, mock.patch.object(SystemBackend, "_run_capture", return_value=(0, out)):
            names = be.list_processes()
        self.assertIn("chrome.exe", names)
        self.assertEqual(len(names), 3)

    def test_failures_return_none_never_raise(self):
        be, win = self.backend()
        for effect in (OSError("denied"), subprocess.TimeoutExpired("tasklist", 10), ValueError("bad"),
                       subprocess.SubprocessError("x")):
            with win, mock.patch.object(SystemBackend, "_run_capture", side_effect=effect):
                self.assertIsNone(be.list_processes(), effect)
        with win, mock.patch.object(SystemBackend, "_run_capture", return_value=(1, b"")):
            self.assertIsNone(be.list_processes())

    def test_game_assistant_refuses_when_listing_fails_through_the_real_backend_path(self):
        """سلسلة كاملة: خطأ في الفحص ← None ← Game Assistant يرفض (فشل آمن مغلق)."""
        be = SystemBackend()
        g = GameAssistant(Settings(game_assistant_enabled=True), be, StopController())
        with mock.patch.object(B, "IS_WINDOWS", True), \
                mock.patch.object(SystemBackend, "_run_capture", side_effect=OSError("denied")):
            with self.assertRaises(ToolError) as cm:
                g.run_action("any", "thing")
        self.assertIn("رفضت", str(cm.exception))

    def test_game_assistant_detects_anticheat_in_odd_listing(self):
        be = SystemBackend()
        g = GameAssistant(Settings(game_assistant_enabled=True), be, StopController())
        out = b'"game.exe","1"\r\n"EasyAntiCheat.exe","2"\r\n\xff\x81\r\n'
        with mock.patch.object(B, "IS_WINDOWS", True), mock.patch.object(SystemBackend, "_run_capture", return_value=(0, out)):
            self.assertTrue(g.protected_software_running())


class Terminate(unittest.TestCase):
    def call(self, rc):
        raw = SystemBackend.terminate.__wrapped__          # تجاوز حارس الاختبار؛ _run_capture وهمية فلا يُغلق شيء
        with mock.patch.object(B, "IS_WINDOWS", True), \
                mock.patch.object(SystemBackend, "_run_capture", return_value=(rc, b"\x81\xff localized")) as m:
            result = raw(SystemBackend(), "notepad")
        return result, m.call_args[0][0]

    def test_success_and_not_running(self):
        ok, args = self.call(0)
        self.assertTrue(ok)
        self.assertEqual(args, ["taskkill", "/IM", "notepad.exe"])      # بدون /F: إغلاق طبيعي
        self.assertFalse(self.call(128)[0])


class LaunchSafety(unittest.TestCase):
    def test_windows_launch_does_not_use_a_shell(self):
        launch = SystemBackend.launch.__wrapped__
        with mock.patch.object(B, "IS_WINDOWS", True), \
                mock.patch.object(subprocess, "Popen") as popen:
            launch(SystemBackend(), "notepad.exe")
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["notepad.exe"])
        self.assertFalse(kwargs.get("shell", False))


class FakePopen:
    def __init__(self, script):
        self.script, self.killed, self.communicates = list(script), False, 0

    def communicate(self, timeout=None):
        self.communicates += 1
        if self.killed:                       # Popen الحقيقي: بعد kill() تعود communicate() فورًا
            return b"", None
        item = self.script.pop(0) if self.script else (b"", None)
        if item == "timeout":
            raise subprocess.TimeoutExpired("cmd", timeout or 0)
        return item

    def kill(self):
        self.killed = True


class RunCommand(unittest.TestCase):
    exec_cmd = staticmethod(SystemBackend.run_command.__wrapped__)   # تجاوز الحارس؛ Popen وهمي فلا يُنفَّذ شيء

    def test_returns_decoded_output_even_with_bad_bytes(self):
        p = FakePopen(["timeout", "timeout", (b"done \xff\x81 ok\r\n", None)])
        with mock.patch.object(subprocess, "Popen", return_value=p):
            out = self.exec_cmd(SystemBackend(), "echo", timeout=5)
        self.assertTrue(out.startswith("done"))
        self.assertGreaterEqual(p.communicates, 3)             # يفرّغ الأنبوب باستمرار (لا انسداد)

    def test_stop_kills_the_process(self):
        p = FakePopen(["timeout"] * 5)
        with mock.patch.object(subprocess, "Popen", return_value=p):
            with self.assertRaises(BackendError):
                self.exec_cmd(SystemBackend(), "sleep", timeout=30, should_stop=lambda: True)
        self.assertTrue(p.killed)

    def test_deadline_kills_the_process(self):
        p = FakePopen(["timeout"] * 5)
        with mock.patch.object(subprocess, "Popen", return_value=p):
            with self.assertRaises(BackendError):
                self.exec_cmd(SystemBackend(), "sleep", timeout=0.0)
        self.assertTrue(p.killed)

    def test_output_is_capped(self):
        p = FakePopen([(b"x" * 10_000, None)])
        with mock.patch.object(subprocess, "Popen", return_value=p):
            self.assertEqual(len(self.exec_cmd(SystemBackend(), "echo", timeout=5)), 500)

    def test_start_failure_is_a_clean_backend_error(self):
        with mock.patch.object(subprocess, "Popen", side_effect=OSError("nope")):
            with self.assertRaises(BackendError):
                self.exec_cmd(SystemBackend(), "x", timeout=5)


class ClipboardPaste(unittest.TestCase):
    def test_utf16_bom_is_sent_to_clip(self):
        """نتحقق مما نرسله فقط. أن clip.exe يفهم BOM هو سلوك موثّق لكنه لم يُجرَّب على Windows هنا."""
        captured = {}

        def fake_run(args, **kw):
            captured["args"], captured["input"] = args, kw.get("input")
            return subprocess.CompletedProcess(args, 0)
        pag = mock.MagicMock()
        be = SystemBackend()
        with mock.patch.object(B, "IS_WINDOWS", True), mock.patch.object(SystemBackend, "_pag", return_value=pag), \
                mock.patch.object(subprocess, "run", fake_run):
            be._paste("مرحبا ü")
        self.assertEqual(captured["args"], ["clip"])
        self.assertTrue(captured["input"].startswith(b"\xff\xfe"))
        self.assertEqual(captured["input"][2:].decode("utf-16le"), "مرحبا ü")
        pag.hotkey.assert_called_once_with("ctrl", "v")


class TestModeGuard(unittest.TestCase):
    def test_every_acting_method_refuses_in_test_mode(self):
        be = SystemBackend()
        calls = [("launch", ("notepad.exe",)), ("terminate", ("notepad",)), ("open_url", ("https://x.y",)),
                 ("open_path", ("/tmp",)), ("trash_path", ("/tmp/x",)), ("type_text", ("a",)),
                 ("press_keys", (["a"],)), ("mouse_move", (1, 1)), ("mouse_click", (1, 1, "left", 1)),
                 ("mouse_scroll", (1,)), ("key_down", ("a",)), ("key_up", ("a",)), ("focus_window", ("x",)),
                 ("screenshot", ("/tmp/x.png",)), ("run_command", ("echo",))]
        for name, args in calls:
            with self.assertRaises(BackendError, msg=name):
                getattr(be, name)(*args)


if __name__ == "__main__":
    unittest.main()
