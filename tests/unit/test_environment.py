"""بيئة التشغيل: مسارات فيها مسافات وأحرف غير لاتينية، نسخة واحدة، check_setup، سكربتات الإعداد، requirements."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import check_setup
from app.utils.geometry import clamp_position, random_target
from app.utils.paths import pick_models_dir
from app.utils.single_instance import SingleInstance

ROOT = Path(__file__).resolve().parents[2]


class PathsWithSpacesAndUnicode(unittest.TestCase):
    def test_project_copy_in_odd_directory_runs_core_and_tests(self):
        """ننسخ المشروع إلى مجلد فيه مسافات وعربي ونشغّل النواة والاختبار الأساسي من هناك."""
        base = Path(tempfile.mkdtemp(prefix="مجلد نوفا "))
        dest = base / "My NOVA ملفاتي"
        shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns("__pycache__", "venv", "logs", "data", ".git"))
        (dest / "data").mkdir()
        (dest / "logs").mkdir()
        env = dict(os.environ, NOVA_TEST_MODE="1", PYTHONIOENCODING="utf-8")
        env.pop("NOVA_HOME", None)                                 # نريد أن يستخدم مجلد المشروع نفسه
        code = (
            "from app.config.settings import Settings\n"
            "from app.utils.paths import DATA_DIR, LOGS_DIR, BASE_DIR\n"
            "s = Settings(commands_enabled=True, character_size=200); s.save()\n"
            "assert Settings.load().character_size == 200\n"
            "from app.utils.logger import setup_logging, get_logger\n"
            "setup_logging(); get_logger('t').info('مرحبا')\n"
            "print(BASE_DIR.name, DATA_DIR.exists(), LOGS_DIR.exists())\n"
        )
        r = subprocess.run([sys.executable, "-c", code], cwd=dest, env=env, capture_output=True, text=True,
                           encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("My NOVA ملفاتي", r.stdout)
        self.assertTrue((dest / "data" / "settings.json").exists())
        self.assertIn("مرحبا", (dest / "logs" / "nova.log").read_text(encoding="utf-8"))
        r2 = subprocess.run([sys.executable, "-m", "unittest", "tests.unit.test_planner"], cwd=dest, env=env,
                            capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r2.returncode, 0, r2.stderr[-500:])

    def test_unwritable_install_dir_falls_back_to_user_dir(self):
        """مجلد المشروع للقراءة فقط (مثل Program Files): نكتب البيانات والسجلات في مجلد المستخدم بدل الانهيار."""
        from unittest import mock
        from app.utils import paths
        fallback_root = Path(tempfile.mkdtemp(prefix="nova local app "))
        calls = []

        def fake_writable(path):
            calls.append(path)
            return str(path).startswith(str(fallback_root))
        env = {"LOCALAPPDATA": str(fallback_root)}
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(paths, "_writable_dir", fake_writable):
            os.environ.pop("NOVA_HOME", None)
            home = paths._pick_home()
        self.assertEqual(home, fallback_root / "NOVA")
        self.assertNotEqual(home, paths.BASE_DIR)

    def test_nova_home_override_wins(self):
        from unittest import mock
        from app.utils import paths
        with mock.patch.dict(os.environ, {"NOVA_HOME": "/tmp/custom nova home"}):
            self.assertEqual(paths._pick_home(), Path("/tmp/custom nova home"))

    def test_models_dir_picks_ascii_location_for_non_ascii_windows_profile(self):
        picked = pick_models_dir(Path(r"C:\Users\أحمد\NOVA"), "win32", {"PUBLIC": r"C:\Users\Public"})
        self.assertTrue(str(picked).isascii())
        self.assertIn("NOVA", str(picked))
        same = pick_models_dir(Path(r"C:\NOVA"), "win32", {})
        self.assertEqual(same, Path(r"C:\NOVA") / "models")
        self.assertEqual(pick_models_dir(Path(r"C:\Users\أحمد\NOVA"), "win32", {"NOVA_MODELS_DIR": r"D:\m"}),
                         Path(r"D:\m"))
        linux = pick_models_dir(Path("/home/أحمد/NOVA"), "linux", {})
        self.assertEqual(linux, Path("/home/أحمد/NOVA/models"))             # غير Windows: لا حاجة للتغيير


class SingleInstanceLock(unittest.TestCase):
    def test_second_process_is_refused_until_first_releases(self):
        lock_path = Path(tempfile.mkdtemp(prefix="nova lock ")) / "nova.lock"
        first = SingleInstance(lock_path)
        self.assertTrue(first.acquire())
        code = ("import sys; from app.utils.single_instance import SingleInstance;"
                f"sys.exit(0 if SingleInstance(r'{lock_path}').acquire() else 3)")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, env=dict(os.environ, NOVA_TEST_MODE="1"))
        self.assertEqual(r.returncode, 3)
        first.release()
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, env=dict(os.environ, NOVA_TEST_MODE="1"))
        self.assertEqual(r.returncode, 0)

    def test_crashed_holder_does_not_leave_stale_lock(self):
        lock_path = Path(tempfile.mkdtemp()) / "nova.lock"
        code = ("import os; from app.utils.single_instance import SingleInstance;"
                f"SingleInstance(r'{lock_path}').acquire(); os._exit(0)")
        subprocess.run([sys.executable, "-c", code], env=dict(os.environ, NOVA_TEST_MODE="1"))
        again = SingleInstance(lock_path)
        self.assertTrue(again.acquire())
        again.release()


class Geometry(unittest.TestCase):
    S = [(0, 0, 1920, 1080)]

    def test_saved_position_visible_is_kept(self):
        self.assertEqual(clamp_position(100, 100, 200, 200, self.S), (100, 100))

    def test_position_on_removed_monitor_moves_back(self):
        x, y = clamp_position(2500, 100, 200, 200, self.S)
        self.assertTrue(0 <= x < 1920 and 0 <= y < 1080)

    def test_no_saved_position_and_no_screens(self):
        self.assertIsNotNone(clamp_position(None, None, 200, 200, self.S))
        self.assertIsNone(clamp_position(1, 1, 200, 200, []))

    def test_random_target_stays_inside(self):
        for _ in range(50):
            x, y = random_target(self.S, 200, 200, __import__("random").randint)
            self.assertTrue(0 <= x <= 1720 and 0 <= y <= 880)
        self.assertIsNone(random_target([(0, 0, 100, 100)], 200, 200, __import__("random").randint))


class CheckSetup(unittest.TestCase):
    def test_runs_without_crashing_and_never_prints_secrets(self):
        os.environ["OPENAI_API_KEY"] = "sk-test-SHOULD-NOT-APPEAR-123456"
        self.addCleanup(os.environ.pop, "OPENAI_API_KEY", None)
        checks = check_setup.run_checks()
        text = "\n".join(f"{c.name} {c.detail} {c.fix}" for c in checks)
        self.assertNotIn("SHOULD-NOT-APPEAR", text)
        self.assertTrue(any(c.name.startswith("Python") for c in checks))

    def test_missing_library_gives_pip_instruction(self):
        checks = check_setup.run_checks()
        missing = [c for c in checks if c.status != "OK" and c.name.startswith("مكتبة")]
        for c in missing:
            self.assertTrue(c.fix.startswith("pip install"), c)


class PackagingFiles(unittest.TestCase):
    def read(self, name):
        return (ROOT / name).read_text(encoding="utf-8")

    def test_requirements_cover_real_imports_and_use_windows_markers(self):
        req = self.read("requirements.txt")
        for pkg in ("PySide6", "SpeechRecognition", "sounddevice", "vosk", "pyautogui", "pillow", "send2trash"):
            self.assertRegex(req, rf"(?m)^{pkg}\b")
        self.assertRegex(req, r'(?m)^pygetwindow.*sys_platform == "win32"')
        self.assertRegex(req, r'(?m)^pywinauto.*sys_platform == "win32"')

    def test_env_example_has_no_real_secret(self):
        text = self.read(".env.example")
        self.assertRegex(text, r"(?m)^OPENAI_API_KEY=\s*$")
        self.assertNotRegex(text, r"sk-[A-Za-z0-9]{10,}")

    def test_gitignore_protects_secrets_and_runtime_files(self):
        gi = self.read(".gitignore")
        for entry in (".env", "venv/", "data/settings.json", "data/nova.lock"):
            self.assertIn(entry, gi)

    def test_batch_files_quote_paths_and_use_utf8_codepage(self):
        for name in ("run_nova.bat", "setup_windows.bat"):
            text = self.read(name)
            self.assertIn("chcp 65001", text, name)
            self.assertIn('cd /d "%~dp0"', text, name)
            self.assertNotRegex(text, r'(?<!")%~dp0[^"\s]', name)         # %~dp0 دائمًا داخل علامات اقتباس
            for line in text.splitlines():
                if "venv\\Scripts" in line and "echo" not in line.lower():
                    self.assertIn('"venv\\Scripts', line, f"{name}: {line}")

    def test_batch_files_have_no_dangerous_commands(self):
        for name in ("run_nova.bat", "setup_windows.bat"):
            text = self.read(name).lower()
            for bad in ("del /s", "rd /s", "format ", "reg add", "reg delete", "powershell -enc", "curl ", "bitsadmin"):
                self.assertNotIn(bad, text, name)

    def test_no_model_files_are_bundled(self):
        # FIX (PR #1 CI investigation): «NOVA-6.1.2-wip.zip» في جذر المشروع هو أرشيف الأدلة
        # المحفوظ عمدًا (قاعدة التدقيق: لا يُحذف)، وليس نموذج Vosk مضمّنًا. نستثنيه بالاسم الصريح
        # مع إبقاء كل فحوصات النماذج كما هي.
        big = [p for p in ROOT.rglob("*") if p.is_file() and p.stat().st_size > 5_000_000
               and p.name != "NOVA-6.1.2-wip.zip"
               and not {"venv", ".venv", ".build-venv", ".git", "dist", "build", "release"} & set(p.parts)]
        self.assertEqual(big, [], big)
        self.assertFalse((ROOT / "models").exists() and any((ROOT / "models").iterdir()))


if __name__ == "__main__":
    unittest.main()