"""بناء الحزمة والتحقق منها: يبني ZIP حقيقيًا من المشروع ثم يخرّبه عمدًا ليتأكد أن المدقّق يلتقط كل مشكلة."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import verify_package as V
from tools.build_zip import build, collect

ROOT = Path(__file__).resolve().parents[2]


def rewrite(src: Path, dst: Path, edit):
    """ينسخ ZIP مع تعديل (edit تستقبل dict اسم ← بايتات وتعدّله)."""
    with zipfile.ZipFile(src) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    edit(entries)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    return dst


class PackageBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="nova pkg "))
        cls.zip = build(ROOT, cls.tmp / "NOVA-Windows-Updated.zip")

    def problems(self, edit):
        return V.verify_zip(str(rewrite(self.zip, self.tmp / f"m{abs(hash(edit.__code__))}.zip", edit)))

    def test_real_build_verifies_clean(self):
        self.assertEqual(V.verify_zip(str(self.zip)), [])

    def test_structure_single_top_folder_and_required_files(self):
        with zipfile.ZipFile(self.zip) as z:
            names = z.namelist()
            self.assertEqual(z.testzip(), None)
        self.assertEqual({n.split("/")[0] for n in names}, {"NOVA"})
        for req in V.REQUIRED:
            self.assertIn(f"NOVA/{req}", names, req)

    def test_bat_files_are_crlf_inside_the_archive(self):
        with zipfile.ZipFile(self.zip) as z:
            for n in ("run_nova.bat", "setup_windows.bat", "check_setup.bat"):
                data = z.read(f"NOVA/{n}")
                self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), n)

    def test_contains_no_secrets_user_data_or_junk(self):
        with zipfile.ZipFile(self.zip) as z:
            names = z.namelist()
        base = [n.rsplit("/", 1)[-1] for n in names]
        self.assertNotIn(".env", base)                                   # الأمثلة فقط: .env.example
        for bad in ("__pycache__", ".pyc", "/venv/", "/.git/", ".log", "data/settings.json", "nova.lock", ".zip", "/models/"):
            self.assertEqual([n for n in names if bad in n], [], bad)
        self.assertIn("NOVA/.env.example", names)

    def test_build_is_reproducible(self):
        os.environ["SOURCE_DATE_EPOCH"] = "1767225600"
        try:
            a = build(ROOT, self.tmp / "a.zip").read_bytes()
            b = build(ROOT, self.tmp / "b.zip").read_bytes()
        finally:
            os.environ.pop("SOURCE_DATE_EPOCH")
        self.assertEqual(hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest())

    def test_manifest_matches_every_file(self):
        with zipfile.ZipFile(self.zip) as z:
            listed = dict(line.split("  ", 1)[::-1] for line in z.read("NOVA/SHA256SUMS.txt").decode().splitlines())
            for name, digest in listed.items():
                self.assertEqual(hashlib.sha256(z.read(f"NOVA/{name}")).hexdigest(), digest, name)
            self.assertEqual(set(listed), {n[5:] for n in z.namelist() if n != "NOVA/SHA256SUMS.txt"})

    # ---------------------------------------------------------- التخريب المتعمّد
    def test_detects_forbidden_env_file(self):
        self.assertTrue(any(".env" in p for p in self.problems(lambda e: e.update({"NOVA/.env": b"X=1"}))))

    def test_detects_lf_batch_file(self):
        def edit(e): e["NOVA/run_nova.bat"] = e["NOVA/run_nova.bat"].replace(b"\r\n", b"\n")
        self.assertTrue(any("CRLF" in p for p in self.problems(edit)))

    def test_detects_zip_slip_and_absolute_and_backslash_paths(self):
        # على Windows يحوّل zipfile كل "\\" إلى "/" عند الكتابة والقراءة، فلا يمكن تمثيل هذا المسار هناك أصلًا
        evils = ["NOVA/../evil.py", "/etc/passwd", "C:/x.py"] + (["NOVA\\x.py"] if os.sep == "/" else [])
        for evil in evils:
            ps = self.problems(lambda e, evil=evil: e.update({evil: b"x"}))
            self.assertTrue(any("unsafe path" in p for p in ps), evil)

    def test_detects_second_top_level_folder(self):
        self.assertTrue(any("top-level" in p for p in self.problems(lambda e: e.update({"OTHER/x.txt": b"x"}))))

    def test_detects_tampered_file_via_manifest(self):
        def edit(e): e["NOVA/README.md"] = e["NOVA/README.md"] + b"\ntampered"
        self.assertTrue(any("hash mismatch" in p for p in self.problems(edit)))

    def test_detects_unlisted_extra_file(self):
        self.assertTrue(any("not listed" in p for p in self.problems(lambda e: e.update({"NOVA/extra.txt": b"x"}))))

    def test_detects_missing_required_file_and_manifest(self):
        def edit(e): del e["NOVA/app/main.py"]
        self.assertTrue(any("app/main.py" in p for p in self.problems(edit)))
        def edit2(e): del e["NOVA/SHA256SUMS.txt"]
        self.assertTrue(any("SHA256SUMS" in p for p in self.problems(edit2)))

    def test_detects_planted_secrets(self):
        fake_key = "s" + "k-" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7Op8Qr9St0Uv1Wx2Yz3"
        def edit(e): e["NOVA/app/leak.py"] = f'KEY = "{fake_key}"\n'.encode()
        self.assertTrue(any("OpenAI" in p for p in self.problems(edit)))
        # الأمثلة تُجمَّع وقت التشغيل حتى لا يظهر نمطها حرفيًا في هذا الملف (فيلتقطه المدقّق عن حق)
        def edit2(e): e["NOVA/app/leak2.py"] = ("pass" + 'word = "hunter2hunter2hunter2hunter2"\n').encode()
        self.assertTrue(any("secret" in p.lower() for p in self.problems(edit2)))
        def edit3(e): e["NOVA/app/leak3.py"] = ("-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n").encode()
        self.assertTrue(any("Private key" in p for p in self.problems(edit3)))

    def test_placeholders_are_not_flagged_as_secrets(self):
        self.assertEqual(V.scan_secrets("x.py", 'k = "sk-test-DUMMYKEY1234567890abcdef"'), [])
        self.assertEqual(V.scan_secrets("x.env", "OPENAI_API_KEY=\n"), [])

    def test_detects_non_utf8_text_and_big_files(self):
        self.assertTrue(any("UTF-8" in p for p in self.problems(lambda e: e.update({"NOVA/app/bad.py": b"\xff\xfe\x00bad"}))))
        self.assertTrue(any("too large" in p for p in self.problems(lambda e: e.update({"NOVA/assets/big.bin": b"0" * 6_000_000}))))

    def test_detects_corrupt_archive(self):
        bad = self.tmp / "corrupt.zip"
        bad.write_bytes(self.zip.read_bytes()[:-200])
        self.assertTrue(V.verify_zip(str(bad)))

    def test_detects_missing_init_in_package_dir(self):
        def edit(e): e["NOVA/app/newpkg/mod.py"] = b"x = 1\n"
        self.assertTrue(any("__init__" in p for p in self.problems(edit)))

    def test_collect_excludes_user_runtime_files(self):
        probe = ROOT / "data" / "settings.json"
        existed = probe.exists()
        try:
            probe.write_text("{}", encoding="utf-8")
            self.assertNotIn("data/settings.json", collect(ROOT))
        finally:
            if not existed:
                probe.unlink()

    def test_extracted_copy_in_odd_directory_runs_core_tests(self):
        """يفك الأرشيف الحقيقي في مسار فيه مسافات وعربي ويشغّل اختبارات النواة منه."""
        dest = Path(tempfile.mkdtemp(prefix="فك الأرشيف ")) / "My NOVA"
        with zipfile.ZipFile(self.zip) as z:
            z.extractall(dest)
        root = dest / "NOVA"
        env = dict(os.environ, NOVA_TEST_MODE="1", PYTHONIOENCODING="utf-8")
        env.pop("NOVA_HOME", None)
        comp = subprocess.run([sys.executable, "-m", "compileall", "-q", "app", "tests", "tools"], cwd=root, env=env,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(comp.returncode, 0, comp.stdout + comp.stderr)
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.unit.test_planner",
                            "tests.unit.test_permissions_and_confirmation"], cwd=root, env=env,
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        v = subprocess.run([sys.executable, "tools/verify_package.py", str(self.zip)], cwd=root, env=env,
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(v.returncode, 0, v.stdout)


if __name__ == "__main__":
    unittest.main()
