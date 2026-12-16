"""السكربتات الأصلية في جذر المشروع (Phase 3.5 / 4) تبقى تعمل: نشغّلها كما هي ونتحقق من نجاحها."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class LegacyScripts(unittest.TestCase):
    def run_script(self, name, marker):
        env = dict(os.environ, NOVA_TEST_MODE="1", PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / name)], cwd=ROOT, env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=600)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-1500:])
        self.assertIn(marker, r.stdout)

    def test_audio_flow(self):
        self.run_script("test_audio_flow.py", "[PASS] audio flow OK")

    def test_assistant_core(self):
        self.run_script("test_assistant_core.py", "[PASS] assistant core OK")

    def test_modules(self):
        self.run_script("test_modules.py", "[PASS] modules OK")


if __name__ == "__main__":
    unittest.main()
