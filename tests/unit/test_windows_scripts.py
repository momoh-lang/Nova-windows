"""سكربتات Windows (.bat): فحص ثابت بعدّ البايتات. لا يُشغَّل cmd.exe هنا (غير متاح)؛ التشغيل الفعلي غير مُتحقَّق منه."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BATS = ("run_nova.bat", "setup_windows.bat", "check_setup.bat", "build_windows.bat")


def lint_batch(data: bytes, name: str = "x.bat"):
    """يرجع قائمة مشاكل معروفة تكسر cmd.exe أو تضلّل المستخدم."""
    problems = []
    crlf = data.count(b"\r\n")
    lone_lf = data.count(b"\n") - crlf
    if lone_lf or data.count(b"\r") != crlf:
        problems.append(f"{name}: line endings must be CRLF only (bare LF: {lone_lf})")
    if any(b > 127 for b in data):
        problems.append(f"{name}: non-ASCII bytes")
    lines = data.decode("ascii", errors="replace").replace("\r\n", "\n").split("\n")
    labels = {m.group(1).lower() for l in lines if (m := re.match(r"^\s*:([A-Za-z0-9_]+)\s*$", l))}
    depth = 0
    for no, raw in enumerate(lines, 1):
        line = raw.strip()
        low = line.lower()
        if low.startswith(("goto ", "call :")):
            target = re.sub(r"^(?:goto|call)\s+:?", "", low).split()[0]
            if target != "eof" and target not in labels:
                problems.append(f"{name}:{no}: jump to undefined label '{target}'")
        if depth > 0 and low.startswith("echo"):
            if re.search(r"(?<!\^)[()]", line[4:]):
                problems.append(f"{name}:{no}: unescaped parenthesis in echo inside a block breaks cmd.exe")
        if line.startswith(")"):
            depth = max(0, depth - 1)
        if line.endswith("("):
            depth += 1
    if depth != 0:
        problems.append(f"{name}: unbalanced block parentheses")
    if re.search(r'(?<!")%~dp0[^"\s]', data.decode("ascii", errors="replace")):
        problems.append(f"{name}: %~dp0 must be inside quotes (paths with spaces)")
    return problems


class LintSelfTest(unittest.TestCase):
    """المدقّق نفسه يجب أن يلتقط الأخطاء الحقيقية، وإلا لا قيمة لنجاحه."""

    def test_catches_lf_nonascii_parens_labels_and_quotes(self):
        self.assertTrue(lint_batch(b"@echo off\necho hi\n"))                                   # LF
        self.assertTrue(lint_batch("@echo off\r\necho \u0645\r\n".encode("utf-8")))            # non-ASCII
        self.assertTrue(lint_batch(b"if 1==1 (\r\n    echo bad (paren)\r\n)\r\n"))            # parens in block
        self.assertTrue(lint_batch(b"goto :missing\r\n"))                                      # label
        self.assertTrue(lint_batch(b'cd /d %~dp0app\r\n'))                                     # quotes
        self.assertTrue(lint_batch(b"if 1==1 (\r\n echo x\r\n"))                               # unbalanced
        self.assertEqual(lint_batch(b'@echo off\r\ncd /d "%~dp0"\r\nif 1==1 (\r\n    echo ok^(x^)\r\n)\r\ngoto :eof\r\n'), [])


class RealScripts(unittest.TestCase):
    def test_scripts_exist_and_pass_lint(self):
        for name in BATS:
            data = (ROOT / name).read_bytes()
            self.assertEqual(lint_batch(data, name), [], name)

    def test_common_hygiene(self):
        for name in BATS:
            text = (ROOT / name).read_bytes().decode("ascii")
            self.assertIn("chcp 65001", text, name)
            self.assertIn('cd /d "%~dp0"', text, name)
            self.assertIn("setlocal", text, name)

    def test_python_range_is_identical_everywhere(self):
        """النطاق المقبول 3.10-3.14: المُجرَّب 3.10-3.12 يُجرَّب أولًا، و3.13/3.14 مقبولان بتحذير وفحص استيراد فعلي."""
        setup = (ROOT / "setup_windows.bat").read_bytes().decode("ascii")
        self.assertEqual(len(re.findall(r"\(3,10\) <= sys\.version_info\[:2\] <= \(3,14\)", setup)), 2)   # النظام + venv
        self.assertIn("for %%V in (3.12 3.11 3.10 3.13 3.14)", setup)            # المُجرَّب أولًا
        self.assertIn("NOT verified", setup)                                      # تحذير صريح
        self.assertIn("check_setup.py --deps", setup)                             # إثبات التوافق باستيراد حقيقي
        cs = (ROOT / "check_setup.py").read_text(encoding="utf-8")
        self.assertRegex(cs, r"\(3, 10\) <= v\[:2\] <= \(3, 12\)")
        self.assertRegex(cs, r"\(3, 13\) <= v\[:2\] <= \(3, 14\)")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("3.10 أو 3.11 أو 3.12", readme)
        self.assertIn("3.14", readme)

    def test_setup_stops_on_failures_instead_of_continuing(self):
        text = (ROOT / "setup_windows.bat").read_bytes().decode("ascii")
        self.assertGreaterEqual(text.count("goto :fail"), 5)
        self.assertIn("pip install --prefer-binary -r", text)

    def test_run_script_bootstraps_setup_and_reports_errors(self):
        text = (ROOT / "run_nova.bat").read_bytes().decode("ascii")
        self.assertIn('call "%~dp0setup_windows.bat" /nopause', text)
        self.assertIn("logs\\nova.log", text)

    def test_no_dangerous_commands(self):
        for name in BATS:
            low = (ROOT / name).read_bytes().decode("ascii").lower()
            for bad in ("del /s", "rd /s", "rmdir /s", "format ", "reg add", "reg delete", "powershell", "curl ", "bitsadmin"):
                self.assertNotIn(bad, low, name)

    def test_gitattributes_keeps_crlf_for_batch_files(self):
        ga = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertRegex(ga, r"(?m)^\*\.bat\s+text\s+eol=crlf\s*$")


if __name__ == "__main__":
    unittest.main()
