"""منطق الواجهة عبر PySide6 وهمي (عملية منفصلة). ليس اختبار واجهة حقيقيًا — انظر TEST_REPORT.md."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STUB = ROOT / "tests" / "helpers" / "qtstub"


class QtStubbedLogic(unittest.TestCase):
    def test_checks(self):
        env = dict(os.environ, PYTHONPATH=str(STUB) + os.pathsep + str(ROOT), NOVA_TEST_MODE="1")
        r = subprocess.run([sys.executable, str(ROOT / "tests" / "helpers" / "qt_stub_checks.py")], env=env,
                           capture_output=True, text=True, encoding="utf-8", timeout=180)
        lines = [l for l in r.stdout.splitlines() if l.startswith(("PASS ", "FAIL ", "SUMMARY"))]
        self.assertTrue(lines, r.stdout[-800:] + r.stderr[-800:])
        for line in lines:
            if line.startswith("FAIL"):
                with self.subTest(line):
                    self.fail(line)
        self.assertEqual(r.returncode, 0, "\n".join(l for l in lines if l.startswith("FAIL")))


if __name__ == "__main__":
    unittest.main()
