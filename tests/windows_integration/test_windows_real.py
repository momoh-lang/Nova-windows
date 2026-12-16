"""اختبارات Windows الحقيقية. **لا تعمل افتراضيًا** ولم تُشغَّل في بيئة التطوير (لا يوجد Windows هناك).

للتشغيل على جهازك:
    set NOVA_WINDOWS_INTEGRATION=1
    python run_tests.py --windows

القسم الأول (قراءة فقط): آمن، لا يغيّر شيئًا.
القسم الثاني يحتاج أيضًا NOVA_WINDOWS_INTEGRATION_ACTIONS=1 وسيفتح Notepad ثم يغلقه فعلًا. لا تلمس الماوس/الكيبورد أثناءه.
هذه الاختبارات تعطّل حارس NOVA_TEST_MODE عمدًا، لذلك لا تشغّلها إلا وأنت تعرف ما تفعل.
"""
import os
import sys
import time
import unittest

ENABLED = sys.platform == "win32" and os.environ.get("NOVA_WINDOWS_INTEGRATION") == "1"
ACTIONS = ENABLED and os.environ.get("NOVA_WINDOWS_INTEGRATION_ACTIONS") == "1"


@unittest.skipUnless(ENABLED, "Windows integration tests: set NOVA_WINDOWS_INTEGRATION=1 on Windows")
class ReadOnlyChecks(unittest.TestCase):
    def setUp(self):
        os.environ.pop("NOVA_TEST_MODE", None)
        from app.computer.backend import SystemBackend
        self.be = SystemBackend()

    def tearDown(self):
        os.environ["NOVA_TEST_MODE"] = "1"

    def test_screen_size_and_pyautogui(self):
        w, h = self.be.screen_size()
        self.assertGreater(w, 300)
        self.assertGreater(h, 300)

    def test_process_listing_works(self):
        procs = self.be.list_processes()
        self.assertTrue(procs and any("explorer" in p for p in procs))

    def test_active_window_title(self):
        self.assertIsInstance(self.be.active_window_title(), str)

    def test_module_availability(self):
        self.assertTrue(self.be.module_available("pyautogui"))

    def test_escape_watcher_can_read_key_state(self):
        from app.security.escape_watcher import EscapeWatcher
        from app.security.stop import StopController
        w = EscapeWatcher(StopController())
        self.assertTrue(w.available)

    def test_tts_voices_listable(self):
        import subprocess
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Add-Type -AssemblyName System.Speech;"
                            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices().Count"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertGreaterEqual(int(r.stdout.strip() or 0), 1)

    def test_microphone_listing(self):
        import sounddevice as sd
        self.assertTrue([d for d in sd.query_devices() if d["max_input_channels"] > 0], "no microphone found")


@unittest.skipUnless(ACTIONS, "set NOVA_WINDOWS_INTEGRATION_ACTIONS=1 to run tests that really open/close Notepad")
class RealActions(unittest.TestCase):
    def setUp(self):
        os.environ.pop("NOVA_TEST_MODE", None)

    def tearDown(self):
        os.environ["NOVA_TEST_MODE"] = "1"

    def test_open_then_close_notepad_through_the_assistant(self):
        from app.config.settings import Settings
        from app.core.assistant import AssistantCore
        s = Settings(commands_enabled=True)
        s.permissions["close_apps"] = True
        core = AssistantCore(s, confirm=lambda prompt, step: True)
        r = core.handle_text("open notepad")
        self.assertTrue(r.success, r.text)
        time.sleep(2)
        r = core.handle_text("close notepad")
        self.assertTrue(r.success, r.text)


@unittest.skipUnless(ENABLED, "Windows integration tests: set NOVA_WINDOWS_INTEGRATION=1 on Windows")
class PythonAndDependencies(unittest.TestCase):
    """يثبت التوافق الحقيقي مع إصدار بايثون الحالي (مثل 3.14.x): استيراد فعلي لكل مكتبة أساسية."""

    def test_every_required_dependency_imports_on_this_python(self):
        import check_setup
        bad = [c for c in check_setup.import_checks() if c.status != check_setup.OK]
        self.assertEqual(bad, [], f"Python {sys.version.split()[0]}: " + "; ".join(f"{c.name}: {c.detail}" for c in bad))


@unittest.skipUnless(ENABLED, "Windows integration tests: set NOVA_WINDOWS_INTEGRATION=1 on Windows")
class RealStartupRegistry(unittest.TestCase):
    """يكتب/يحذف قيمة اختبار باسم مؤقت تحت HKCU Run (لا يلمس قيمة NOVA الحقيقية)."""

    def test_roundtrip_with_temp_value_name(self):
        from app.utils import startup
        old = startup.VALUE_NAME
        startup.VALUE_NAME = "NOVA_TEST_ENTRY_DELETE_ME"
        try:
            self.assertTrue(startup.enable(r"C:\\Temp\\NOVA Test\\NOVA.exe"))
            self.assertTrue(startup.is_enabled())
            self.assertTrue(startup.disable())
            self.assertFalse(startup.is_enabled())
        finally:
            startup.disable()
            startup.VALUE_NAME = old


@unittest.skipUnless(ENABLED, "Windows integration tests: set NOVA_WINDOWS_INTEGRATION=1 on Windows")
class RealQtCompanion(unittest.TestCase):
    """نافذة Qt حقيقية: تُقاد دورة حياة البوابة بمؤقتات حقيقية. يتحقق آليًا من الحالات (لا من جمال الرسم: انظر demo_companion.py)."""

    def test_portal_cycle_on_real_window(self):
        os.environ["NOVA_TEST_MODE"] = "1"                  # لا تنفيذ فعلي لأي أمر
        from PySide6.QtWidgets import QApplication
        from app.character.companion import CompanionPhase as P
        from app.config.settings import Settings
        from app.ui.nova_window import NovaWindow
        app = QApplication.instance() or QApplication([])
        st = Settings()
        st.save = lambda: None
        w = NovaWindow(st)
        try:
            w.show()
            w.companion.task_completed(True)
            w._start_companion_timer()
            deadline = time.time() + 8
            while time.time() < deadline and not w.companion.is_hidden():
                app.processEvents()
                time.sleep(0.01)
            self.assertTrue(w.companion.is_hidden(), "bear never entered the portal")
            self.assertFalse(w.isVisible())
            w.summon_companion()
            deadline = time.time() + 8
            while time.time() < deadline and w.companion.phase != P.VISIBLE:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(w.companion.phase, P.VISIBLE)
            self.assertTrue(w.isVisible())
            w._on_task_outcome("failed")                    # فشل: لا بوابة
            self.assertEqual(w.companion.phase, P.VISIBLE)
        finally:
            w.bridge.shutdown()
            w.close()


@unittest.skipUnless(ENABLED, "Windows integration tests: set NOVA_WINDOWS_INTEGRATION=1 on Windows")
class RealSprites(unittest.TestCase):
    """يحمّل أوراق الصور الحقيقية بـQPixmap الحقيقي ويتحقق من الإطارات وشفافية الزوايا."""

    def test_every_clip_loads_and_corners_are_transparent(self):
        from PySide6.QtGui import QImage, QPixmap
        from PySide6.QtWidgets import QApplication
        from app.character import sprites
        app = QApplication.instance() or QApplication([])
        clips = sprites.load_clips([sprites.ASSETS_DIR / "character" / "sprites"])
        self.assertEqual(len(clips), 9)
        for st, c in clips.items():
            sheet = QPixmap(str(c.path))
            self.assertFalse(sheet.isNull(), st)
            self.assertEqual((sheet.width(), sheet.height()), (c.cols * c.fw, c.rows * c.fh), st)
            for k in range(c.frames):
                img = sheet.copy((k % c.cols) * c.fw, (k // c.cols) * c.fh, c.fw, c.fh).toImage().convertToFormat(QImage.Format_ARGB32)
                for x, y in ((0, 0), (c.fw - 1, 0), (0, c.fh - 1), (c.fw - 1, c.fh - 1)):
                    self.assertEqual(img.pixelColor(x, y).alpha(), 0, (st, k))
                self.assertGreater(img.pixelColor(c.fw // 2, int(c.fh * 0.6)).alpha(), 200, (st, k))

    def test_window_is_really_translucent_and_frameless(self):
        os.environ["NOVA_TEST_MODE"] = "1"
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from app.config.settings import Settings
        from app.ui.nova_window import NovaWindow
        app = QApplication.instance() or QApplication([])
        st = Settings()
        st.save = lambda: None
        w = NovaWindow(st)
        try:
            self.assertTrue(w.testAttribute(Qt.WA_TranslucentBackground))
            self.assertTrue(bool(w.windowFlags() & Qt.FramelessWindowHint))
        finally:
            w.bridge.shutdown()
            w.close()


def _packaged_exe():
    exe = os.environ.get("NOVA_EXE") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                                    "dist", "NOVA", "NOVA.exe")
    return exe if os.path.isfile(exe) else None


@unittest.skipUnless(ENABLED and _packaged_exe(), "needs a built dist\\NOVA\\NOVA.exe (run build_windows.bat) or NOVA_EXE=path")
class PackagedExe(unittest.TestCase):
    def test_selftest_from_a_path_with_spaces_and_arabic(self):
        import shutil
        import subprocess
        import tempfile
        src = os.path.dirname(_packaged_exe())
        base = tempfile.mkdtemp(prefix="نوفا اختبار ")
        dst = os.path.join(base, "مجلد NOVA")
        shutil.copytree(src, dst)
        env = dict(os.environ, NOVA_HOME=os.path.join(base, "بيانات"))
        r = subprocess.run([os.path.join(dst, "NOVA.exe"), "--selftest"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SELFTEST OK", r.stdout)

    def test_version_flag(self):
        import subprocess
        r = subprocess.run([_packaged_exe(), "--version"], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout.strip(), r"^\d+\.\d+\.\d+$")


@unittest.skipUnless(ENABLED and os.environ.get("NOVA_TEST_INSTALLER") == "1" and os.environ.get("NOVA_SETUP_EXE"),
                     "set NOVA_TEST_INSTALLER=1 and NOVA_SETUP_EXE=path\\to\\NOVA-Setup.exe (really installs then uninstalls)")
class InstallerRoundtrip(unittest.TestCase):
    def test_silent_install_and_clean_uninstall_without_admin(self):
        import subprocess
        import tempfile
        target = os.path.join(tempfile.mkdtemp(prefix="تثبيت NOVA "), "NOVA App")
        setup = os.environ["NOVA_SETUP_EXE"]
        r = subprocess.run([setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/DIR={target}"],
                           timeout=600)
        self.assertEqual(r.returncode, 0)
        self.assertTrue(os.path.isfile(os.path.join(target, "NOVA.exe")))
        unins = os.path.join(target, "unins000.exe")
        self.assertTrue(os.path.isfile(unins))
        r = subprocess.run([unins, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=600)
        self.assertEqual(r.returncode, 0)
        time.sleep(3)
        self.assertFalse(os.path.isfile(os.path.join(target, "NOVA.exe")))


if __name__ == "__main__":
    unittest.main()
