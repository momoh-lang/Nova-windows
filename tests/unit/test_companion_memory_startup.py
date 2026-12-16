"""اختبارات الرفيق/البوابة (منطق صرف)، الذاكرة الدائمة، التشغيل مع Windows، ومسارات النسخة المجمّعة.
كلها اختبارات منطقية بلا واجهة حقيقية (mock/fake) — راجع TEST_REPORT.md للفرق بينها وبين اختبارات Windows الحقيقية."""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.character.companion import (DONE_SECONDS, ENTER_SECONDS, EMERGE_SECONDS, CompanionLifecycle,
                                     CompanionPhase as P)
from app.config.settings import Settings
from app.core.assistant import AssistantCore
from app.memory import store
from app.memory.store import MemoryRefused, PersistentMemory, handle_memory_command, looks_sensitive
from app.utils import startup

ROOT = Path(__file__).resolve().parents[2]


def run_for(c, seconds, step=0.016):
    t = 0.0
    while t < seconds:
        c.advance(step)
        t += step


class LifecycleTests(unittest.TestCase):
    def make(self, **kw):
        self.events = []
        return CompanionLifecycle(on_hidden=lambda: self.events.append("hidden"),
                                  on_visible=lambda: self.events.append("visible"), **kw)

    def test_verified_success_goes_done_then_portal_then_hidden(self):
        c = self.make()
        self.assertTrue(c.task_completed(verified=True))
        self.assertEqual(c.phase, P.DONE)
        run_for(c, DONE_SECONDS + 0.1)
        self.assertEqual(c.phase, P.ENTERING)
        mid = None
        t = 0.0
        while c.phase == P.ENTERING:
            c.advance(0.016); t += 0.016
            if mid is None and t > ENTER_SECONDS * 0.5:
                mid = c.frame()
        self.assertEqual(c.phase, P.HIDDEN)
        self.assertEqual(self.events, ["hidden"])
        self.assertGreater(mid.portal_open, 0.9)          # البوابة كانت مفتوحة والدب يدخل
        self.assertLess(mid.bear_scale, 1.0)
        self.assertFalse(c.frame().window_visible)

    def test_unverified_or_failed_never_opens_portal(self):
        c = self.make()
        self.assertFalse(c.task_completed(verified=False))
        self.assertEqual(c.phase, P.VISIBLE)
        c.task_failed()
        self.assertEqual(c.phase, P.VISIBLE)
        self.assertEqual(self.events, [])

    def test_new_task_cancels_exit_and_bear_returns(self):
        c = self.make()
        c.task_completed(True)
        run_for(c, DONE_SECONDS + 0.5)
        self.assertEqual(c.phase, P.ENTERING)
        c.task_started()
        self.assertEqual(c.phase, P.VISIBLE)
        self.assertEqual(c.frame().bear_scale, 1.0)
        self.assertEqual(self.events, [])

    def test_failure_during_done_cancels(self):
        c = self.make()
        c.task_completed(True)
        c.task_failed()
        self.assertEqual(c.phase, P.VISIBLE)

    def test_summon_from_hidden_emerges_then_visible(self):
        c = self.make()
        c.hide_now()
        self.assertTrue(c.is_hidden())
        self.assertTrue(c.summon())
        self.assertEqual(self.events, ["hidden", "visible"])     # النافذة تُظهَر قبل أول إطار
        self.assertEqual(c.phase, P.EMERGING)
        self.assertEqual(c.frame().bear_scale, 0.0)
        run_for(c, EMERGE_SECONDS + 0.1)
        self.assertEqual(c.phase, P.VISIBLE)

    def test_summon_during_entering_reverses(self):
        c = self.make()
        c.task_completed(True)
        run_for(c, DONE_SECONDS + 0.4)
        self.assertTrue(c.summon())
        self.assertEqual(c.phase, P.EMERGING)
        self.assertNotIn("visible", self.events)                  # النافذة ظاهرة أصلًا

    def test_summon_when_visible_is_noop(self):
        c = self.make()
        self.assertFalse(c.summon())

    def test_animations_off_is_instant(self):
        c = self.make(animations=False)
        self.assertTrue(c.task_completed(True))
        self.assertEqual(c.phase, P.HIDDEN)
        self.assertTrue(c.summon())
        self.assertEqual(c.phase, P.VISIBLE)
        self.assertEqual(self.events, ["hidden", "visible"])

    def test_portal_disabled_never_hides(self):
        c = self.make(portal_enabled=False)
        self.assertFalse(c.task_completed(True))
        self.assertEqual(c.phase, P.VISIBLE)

    def test_frames_always_in_range(self):
        c = self.make()
        c.task_completed(True)
        while c.phase != P.HIDDEN:
            c.advance(0.016)
            f = c.frame()
            self.assertTrue(0.0 <= f.portal_open <= 1.0 and 0.0 <= f.bear_scale <= 1.0, f)
        c.summon()
        while c.phase != P.VISIBLE:
            c.advance(0.016)
            f = c.frame()
            self.assertTrue(0.0 <= f.portal_open <= 1.0 and 0.0 <= f.bear_scale <= 1.0, f)

    def test_large_dt_is_clamped(self):
        c = self.make()
        c.task_completed(True)
        c.advance(100.0)                        # لا يقفز من DONE إلى HIDDEN دفعة واحدة
        self.assertEqual(c.phase, P.DONE)

    def test_outcome_mapping_only_for_executed_plans(self):
        from app.core.outcome import task_outcome_of as o
        R = lambda **k: SimpleNamespace(**{"executed": False, "success": False, "stopped": False, **k})
        self.assertEqual(o(R()), "")                                   # محادثة/لم أفهم/سؤال
        self.assertEqual(o(R(success=True)), "")                       # نجاح بلا تنفيذ لا يُحتسب
        self.assertEqual(o(R(executed=True, success=True)), "success")
        self.assertEqual(o(R(executed=True, success=False)), "failed")
        self.assertEqual(o(R(executed=True, success=True, stopped=True)), "cancelled")


class LifecycleFuzz(unittest.TestCase):
    """تتابعات عشوائية كثيرة من الأحداث: لا اختفاء دائم، ولا استدعاءات متكررة غير سليمة، ولا بوابة بدون نجاح."""

    def run_sequence(self, seed, steps=3000):
        import random
        rng = random.Random(seed)
        log = []
        c = CompanionLifecycle(on_hidden=lambda: log.append("hidden"), on_visible=lambda: log.append("visible"))
        verified_started = 0
        for _ in range(steps):
            ev = rng.choice(["ok", "ok", "fail", "start", "summon", "hide", "tick", "tick", "tick", "tick"])
            before = c.phase
            if ev == "ok":
                verified = rng.random() < 0.7
                started = c.task_completed(verified)
                if started:
                    self.assertTrue(verified)                            # لا بوابة بنجاح غير مُتحقَّق
                    self.assertEqual(before, P.VISIBLE)
                    verified_started += 1
                if not verified:
                    self.assertEqual(c.phase, before)
            elif ev == "fail":
                c.task_failed()
            elif ev == "start":
                c.task_started()
            elif ev == "summon":
                c.summon()
            elif ev == "hide":
                c.hide_now()
            else:
                c.advance(rng.choice([0.016, 0.033, 0.1, 0.5]))
            self.assertIn(c.phase, list(P))
            f = c.frame()
            self.assertEqual(f.window_visible, c.phase != P.HIDDEN)
            self.assertTrue(0.0 <= f.portal_open <= 1.0 and 0.0 <= f.bear_scale <= 1.0)
            if c.phase == P.HIDDEN:
                self.assertEqual(f.bear_scale, 0.0)
        return c, log, verified_started

    def test_hidden_and_visible_callbacks_strictly_alternate(self):
        for seed in range(25):
            c, log, _ = self.run_sequence(seed)
            for a, b in zip(log, log[1:]):
                self.assertNotEqual(a, b, (seed, log[:12]))              # لا «hidden» مرتين متتاليتين ولا «visible» مرتين
            if log:
                self.assertEqual(log[0], "hidden")
            self.assertEqual(c.is_hidden(), bool(log) and log[-1] == "hidden")

    def test_the_bear_can_always_be_summoned_back(self):
        for seed in range(25):
            c, _, _ = self.run_sequence(seed, steps=800)
            c.summon()
            run_for(c, EMERGE_SECONDS + DONE_SECONDS + ENTER_SECONDS)
            self.assertEqual(c.phase, P.VISIBLE, seed)                   # لا اختفاء دائم أبدًا

    def test_repeated_identical_transitions_are_harmless(self):
        c = CompanionLifecycle()
        for _ in range(50):
            c.task_completed(True)                                       # بعد الأولى: لا تُعاد (ليست VISIBLE)
        self.assertEqual(c.phase, P.DONE)
        for _ in range(50):
            c.summon()
        self.assertEqual(c.phase, P.DONE)                                # المستدعى أثناء الاحتفال لا يغيّر شيئًا
        run_for(c, DONE_SECONDS + ENTER_SECONDS + 0.5)
        self.assertTrue(c.is_hidden())
        for _ in range(50):
            c.hide_now()
        self.assertTrue(c.is_hidden())
        self.assertTrue(c.summon())
        self.assertFalse(c.summon() and c.phase != P.EMERGING)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="مجلد ذاكرة "))
        self.file = self.dir / "memory.json"

    def test_disabled_by_default_and_writes_nothing(self):
        self.assertFalse(Settings().persistent_memory_enabled)
        m = PersistentMemory(self.file)
        self.assertFalse(m.enabled)
        with self.assertRaises(MemoryRefused):
            m.add("my favourite colour is purple")
        self.assertFalse(self.file.exists())
        self.assertEqual(m.list(), [])

    def test_add_list_edit_delete_clear_roundtrip_arabic(self):
        m = PersistentMemory(self.file, enabled=True)
        a = m.add("اسم قطتي لونا")
        b = m.add("I prefer dark mode")
        self.assertEqual([i.text for i in PersistentMemory(self.file, enabled=True).list()],
                         ["اسم قطتي لونا", "I prefer dark mode"])      # بقيت بعد «إعادة التشغيل»
        m.edit(a.id, "اسم قطتي ميمي")
        self.assertEqual(m.list()[0].text, "اسم قطتي ميمي")
        self.assertTrue(m.delete(b.id))
        self.assertFalse(m.delete("nope"))
        self.assertEqual(m.clear(), 1)
        self.assertFalse(self.file.exists())

    def test_plaintext_memory_remains_backward_compatible(self):
        self.file.write_text(json.dumps({"version": 1, "items": [
            {"id": "old", "text": "old preference", "created": 1}
        ]}), encoding="utf-8")
        self.assertEqual([i.text for i in PersistentMemory(self.file, enabled=True).list()],
                         ["old preference"])

    def test_dpapi_envelope_is_used_when_platform_protection_succeeds(self):
        with mock.patch.object(store, "sys") as fake_sys, \
                mock.patch.object(store, "_protect", return_value=b"cipher"):
            fake_sys.platform = "win32"
            m = PersistentMemory(self.file, enabled=True)
            m.add("protected preference")
        raw = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(raw["protected"], "dpapi")
        self.assertEqual(raw["version"], store.PROTECTED_VERSION)

    def test_sensitive_refused(self):
        m = PersistentMemory(self.file, enabled=True)
        for bad in ["my password is hunter2", "api key " + "sk" + "-" + "a1b2c3d4e5f6g7h8i9j0k1", "كلمة السر 1234",
                    "card 4111 1111 1111 1111", "الرقم السري للبطاقة", "token " + "gh" + "p_" + "a1b2c3d4e5f6g7h8i9"]:
            self.assertTrue(looks_sensitive(bad), bad)
            with self.assertRaises(MemoryRefused):
                m.add(bad)
        self.assertEqual(m.list(), [])
        self.assertFalse(self.file.exists())

    def test_limits(self):
        m = PersistentMemory(self.file, enabled=True)
        with self.assertRaises(MemoryRefused):
            m.add("   ")
        with self.assertRaises(MemoryRefused):
            m.add("x" * (store.MAX_CHARS + 1))

    def test_corrupt_file_never_breaks_startup(self):
        self.file.write_text("{ not json", encoding="utf-8")
        m = PersistentMemory(self.file, enabled=True)
        self.assertEqual(m.list(), [])
        self.assertEqual(m.load_error, "corrupt")
        self.assertTrue(list(self.dir.glob("memory.corrupt-*.json")))
        m.add("fresh start works")
        self.assertEqual(len(m.list()), 1)

    def test_wrong_shape_and_bad_rows_tolerated(self):
        self.file.write_text(json.dumps({"items": [{"text": "ok"}, 5, {"text": ""}, {"nope": 1}]}), encoding="utf-8")
        self.assertEqual([i.text for i in PersistentMemory(self.file, enabled=True).list()], ["ok"])

    def test_write_failure_does_not_leave_phantom_item(self):
        m = PersistentMemory(self.file, enabled=True)
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(MemoryRefused):
                m.add("will not stick")
        self.assertEqual(m.list(), [])

    def test_unreadable_path_does_not_raise(self):
        m = PersistentMemory(self.dir, enabled=True)         # المسار مجلد لا ملف
        self.assertEqual(m.list(), [])

    def test_disable_hides_items_but_clear_still_works(self):
        m = PersistentMemory(self.file, enabled=True)
        m.add("keep me")
        m.set_enabled(False)
        self.assertEqual(m.list(), [])
        self.assertTrue(self.file.exists())
        m.set_enabled(True)
        self.assertEqual(len(m.list()), 1)
        m.set_enabled(False)
        m.clear()
        self.assertFalse(self.file.exists())

    def test_text_commands(self):
        m = PersistentMemory(self.file, enabled=True)
        self.assertIsNone(handle_memory_command("open notepad", m, False))
        self.assertTrue(handle_memory_command("remember that my cat is Luna", m, False)[1])
        self.assertTrue(handle_memory_command("تذكر أن اسم قطتي لونا", m, True)[1])
        txt, ok = handle_memory_command("what do you remember", m, False)
        self.assertIn("Luna", txt)
        self.assertEqual(handle_memory_command("forget my cat is Luna", m, False)[0], "Removed it from memory.")
        txt, ok = handle_memory_command("remember my password is abc", m, False)
        self.assertFalse(ok)
        self.assertEqual(len(m.list()), 1)
        self.assertTrue(handle_memory_command("forget everything", m, False)[1])
        self.assertEqual(m.list(), [])

    def test_commands_when_disabled_do_not_store(self):
        m = PersistentMemory(self.file, enabled=False)
        txt, ok = handle_memory_command("remember that I like tea", m, False)
        self.assertFalse(ok)
        self.assertIn("off", txt)
        self.assertFalse(self.file.exists())

    def test_core_routes_memory_commands_locally_without_execution(self):
        from tests.helpers.fakes import FakeBackend  # type: ignore
        mem = PersistentMemory(self.file, enabled=True)
        core = AssistantCore(Settings(commands_enabled=True), backend=FakeBackend(), memory=mem)
        r = core.handle_text("remember that my desk is by the window")
        self.assertTrue(r.handled)
        self.assertFalse(r.executed)                          # لا تنفيذ ⇒ لا بوابة
        self.assertEqual(len(mem.list()), 1)

    def test_session_memory_is_not_persisted(self):
        from app.memory.session import SessionMemory
        s = SessionMemory()
        s.remember_turn("hi", "hello")
        self.assertFalse(self.file.exists())
        s.clear()
        self.assertEqual(s.turns, [])

    def test_settings_new_fields_defaults_and_strict_bool(self):
        s = Settings()
        self.assertTrue(s.companion_portal and s.companion_animations)
        self.assertFalse(s.persistent_memory_enabled)
        s2 = Settings(persistent_memory_enabled="false", companion_portal="no")
        self.assertFalse(s2.persistent_memory_enabled)
        self.assertFalse(s2.companion_portal)


class FakeWinreg:
    HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_SZ = 1, 2, 3, 4

    def __init__(self):
        self.store = {}

    class _K:
        def __init__(self, parent): self.p = parent
        def __enter__(self): return self.p
        def __exit__(self, *a): return False

    def OpenKey(self, root, path, res=0, access=0): return self._K(self)
    def CreateKey(self, root, path): return self._K(self)
    def SetValueEx(self, k, name, r, typ, val): self.store[name] = val
    def QueryValueEx(self, k, name):
        if name not in self.store:
            raise FileNotFoundError(name)
        return self.store[name], 1
    def DeleteValue(self, k, name):
        if name not in self.store:
            raise FileNotFoundError(name)
        del self.store[name]


class StartupTests(unittest.TestCase):
    def test_enable_disable_roundtrip_uses_current_user_run_key(self):
        wr = FakeWinreg()
        exe = r"C:\Users\مستخدم\AppData\Local\Programs\NOVA App\NOVA.exe"
        self.assertFalse(startup.is_enabled(wr))
        self.assertTrue(startup.enable(exe, winreg=wr))
        self.assertTrue(startup.is_enabled(wr))
        self.assertEqual(wr.store["NOVA"], f'"{exe}" --background')
        self.assertTrue(startup.disable(wr))
        self.assertFalse(startup.is_enabled(wr))
        self.assertTrue(startup.disable(wr))                 # مكررة: تبقى «غير مفعّل»

    def test_registry_errors_are_reported_not_raised(self):
        wr = FakeWinreg()
        wr.CreateKey = mock.Mock(side_effect=PermissionError("denied"))
        self.assertFalse(startup.enable(r"C:\x\NOVA.exe", winreg=wr))

    def test_source_run_registers_nothing(self):
        self.assertIsNone(startup.command_for())             # ليس frozen
        self.assertFalse(startup.is_supported())
        self.assertFalse(startup.enable(winreg=FakeWinreg()))


class FrozenPathTests(unittest.TestCase):
    """يشغّل app.utils.paths في عملية جديدة مع محاكاة sys.frozen. ليس بديلًا عن اختبار EXE حقيقي."""

    def probe(self, exe_dir, local, extra_env=None):
        code = (
            "import sys, json\n"
            "sys.frozen = True\n"
            f"sys._MEIPASS = {str(Path(exe_dir) / '_internal')!r}\n"
            f"sys.executable = {str(Path(exe_dir) / 'NOVA.exe')!r}\n"
            "from app.utils import paths\n"
            "print(json.dumps({'home': str(paths.HOME_DIR), 'assets': str(paths.ASSETS_DIR),"
            " 'portable': paths.is_portable(), 'data': paths.DATA_DIR.is_dir()}))\n")
        env = {k: v for k, v in os.environ.items() if k != "NOVA_HOME"}
        env.update({"LOCALAPPDATA": str(local), "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"})
        env.update(extra_env or {})
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                           env=env, cwd=str(ROOT), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_installed_mode_keeps_user_data_outside_install_dir(self):
        base = Path(tempfile.mkdtemp(prefix="تثبيت NOVA "))
        exe_dir, local = base / "Programs" / "NOVA", base / "Local"
        exe_dir.mkdir(parents=True)
        info = self.probe(exe_dir, local)
        self.assertEqual(Path(info["home"]), local / "NOVA")
        self.assertTrue(info["data"])
        self.assertFalse(info["portable"])
        self.assertEqual(Path(info["assets"]), exe_dir / "_internal" / "assets")

    def test_portable_flag_keeps_data_beside_exe(self):
        base = Path(tempfile.mkdtemp(prefix="نوفا محمول "))
        exe_dir = base / "my folder"
        exe_dir.mkdir()
        (exe_dir / "portable.flag").write_text("", encoding="utf-8")
        info = self.probe(exe_dir, base / "Local")
        self.assertEqual(Path(info["home"]), exe_dir)
        self.assertTrue(info["portable"])
        self.assertTrue((exe_dir / "data").is_dir())

    def test_env_file_is_read_from_data_home(self):
        base = Path(tempfile.mkdtemp(prefix="env home "))
        (base / ".env").write_text("OPENAI_API_KEY=" + "sk" + "-" + "fake0000000000000000\n", encoding="utf-8")
        code = ("from app.config import secrets\nprint(secrets.has_secret('OPENAI_API_KEY'))")
        env = dict(os.environ, NOVA_HOME=str(base), PYTHONPATH=str(ROOT))
        env.pop("OPENAI_API_KEY", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                           cwd=str(ROOT), timeout=60)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "True", r.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
