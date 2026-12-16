"""اختبارات أدوات الإصدار (ZIP محمول، SHA-256، التحقق) والبرمجيات الثابتة للتغليف.
تعمل على مجلد dist وهمي: لا تثبت أن PyInstaller أو Inno Setup يعملان — ذلك يحتاج Windows حقيقيًا (tests/windows_integration)."""
import hashlib
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import make_icon, make_portable, release_checksums, verify_release

ROOT = Path(__file__).resolve().parents[2]


def fake_pe() -> bytes:
    """ترويسة PE صالحة شكليًا (MZ ... PE\\0\\0) تكفي لفحص الشكل فقط — ليست برنامجًا قابلًا للتشغيل."""
    b = bytearray(256)
    b[0:2] = b"MZ"
    struct.pack_into("<I", b, 60, 128)
    b[128:132] = b"PE\0\0"
    return bytes(b)


def make_tree(base: Path, exe: bytes = None):
    dist = base / "dist" / "NOVA"
    (dist / "_internal" / "assets" / "icons").mkdir(parents=True)
    (dist / "NOVA.exe").write_bytes(exe if exe is not None else fake_pe())
    (dist / "_internal" / "assets" / "icons" / "nova.ico").write_bytes(b"ico")
    (dist / "_internal" / ".env.example").write_text("OPENAI_API_KEY=\n", encoding="utf-8")
    return dist


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="نوفا بناء "))
        self.dist = make_tree(self.base)
        (self.dist / "settings.json").write_text("{}", encoding="utf-8")
        (self.dist / "x.log").write_text("log", encoding="utf-8")
        (self.dist / ".env").write_text("A=B", encoding="utf-8")

    def test_portable_zip_contents_and_exclusions(self):
        out = make_portable.build(self.dist, self.base / "release" / "NOVA-Portable.zip")
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIsNone(z.testzip())
        self.assertIn("NOVA-Portable/NOVA.exe", names)
        self.assertIn("NOVA-Portable/portable.flag", names)
        self.assertIn("NOVA-Portable/README-PORTABLE.txt", names)
        for banned in ("settings.json", ".env", "x.log"):
            self.assertFalse(any(n.endswith(banned) for n in names), banned)

    def test_portable_zip_is_reproducible(self):
        a = make_portable.build(self.dist, self.base / "a.zip").read_bytes()
        b = make_portable.build(self.dist, self.base / "b.zip").read_bytes()
        self.assertEqual(hashlib.sha256(a).digest(), hashlib.sha256(b).digest())

    def test_refuses_without_exe(self):
        (self.dist / "NOVA.exe").unlink()
        with self.assertRaises(SystemExit):
            make_portable.build(self.dist, self.base / "x.zip")


class ChecksumTests(unittest.TestCase):
    def setUp(self):
        self.rel = Path(tempfile.mkdtemp(prefix="release dir ")) 
        (self.rel / "NOVA-Setup.exe").write_bytes(fake_pe())
        (self.rel / "NOVA-Portable.zip").write_bytes(b"PK")
        release_checksums.write(self.rel)

    def test_roundtrip_ok_and_format(self):
        self.assertEqual(release_checksums.verify(self.rel), [])
        lines = (self.rel / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        digest, name = lines[0].split("  ")
        self.assertEqual(len(digest), 64)
        self.assertEqual(digest, hashlib.sha256((self.rel / name).read_bytes()).hexdigest())

    def test_detects_tamper_missing_and_unlisted(self):
        (self.rel / "NOVA-Setup.exe").write_bytes(fake_pe() + b"x")
        self.assertTrue(any("mismatch" in p for p in release_checksums.verify(self.rel)))
        (self.rel / "NOVA-Setup.exe").unlink()
        self.assertTrue(any("missing" in p for p in release_checksums.verify(self.rel)))
        (self.rel / "Other.zip").write_bytes(b"PK")
        self.assertTrue(any("not listed" in p for p in release_checksums.verify(self.rel)))

    def test_missing_manifest(self):
        (self.rel / "SHA256SUMS.txt").unlink()
        self.assertTrue(release_checksums.verify(self.rel))


class VerifyReleaseTests(unittest.TestCase):
    def build_good(self, with_setup=True):
        base = Path(tempfile.mkdtemp(prefix="verify rel "))
        dist = make_tree(base)
        make_portable.build(dist, base / "release" / "NOVA-Portable.zip")
        if with_setup:
            (base / "release" / "NOVA-Setup.exe").write_bytes(fake_pe())
        release_checksums.write(base / "release")
        return base, dist

    def test_good_tree_passes(self):
        base, _ = self.build_good()
        self.assertEqual(verify_release.verify(base, require_installer=True), [])

    def test_missing_installer_only_fails_when_required(self):
        base, _ = self.build_good(with_setup=False)
        self.assertEqual(verify_release.verify(base), [])
        self.assertTrue(any("NOVA-Setup.exe" in p for p in verify_release.verify(base, require_installer=True)))

    def test_non_pe_exe_rejected(self):
        base, dist = self.build_good()
        (dist / "NOVA.exe").write_bytes(b"#!/bin/sh\necho not windows\n")
        self.assertTrue(any("PE" in p for p in verify_release.verify(base)))

    def test_secret_and_user_files_in_dist_rejected(self):
        base, dist = self.build_good()
        (dist / "_internal" / "leak.txt").write_text("k=" + "sk" + "-" + "Z9y8X7w6V5u4T3s2R1q0Pabc", encoding="utf-8")
        (dist / "memory.json").write_text("{}", encoding="utf-8")
        probs = verify_release.verify(base)
        self.assertTrue(any("secret" in p for p in probs), probs)
        self.assertTrue(any("forbidden" in p for p in probs), probs)

    def test_tampered_zip_detected_by_checksum(self):
        base, _ = self.build_good()
        z = base / "release" / "NOVA-Portable.zip"
        z.write_bytes(z.read_bytes() + b"\0")
        self.assertTrue(any("mismatch" in p for p in verify_release.verify(base)))

    def test_zip_slip_rejected(self):
        base, _ = self.build_good()
        z = base / "release" / "NOVA-Portable.zip"
        with zipfile.ZipFile(z, "a") as zf:
            zf.writestr("../evil.txt", "x")
        release_checksums.write(base / "release")
        self.assertTrue(any("unsafe" in p for p in verify_release.verify(base)))

    def test_missing_dist(self):
        self.assertTrue(verify_release.verify(Path(tempfile.mkdtemp())))


class IconTests(unittest.TestCase):
    def test_committed_icon_is_valid_and_reproducible(self):
        committed = (ROOT / "assets" / "icons" / "nova.ico").read_bytes()
        self.assertEqual(committed[:4], b"\0\0\1\0")
        count = struct.unpack("<H", committed[4:6])[0]
        self.assertEqual(count, len(make_icon.SIZES))
        for i in range(count):
            _, _, _, _, _, bits, size, off = struct.unpack("<BBBBHHII", committed[6 + 16 * i:22 + 16 * i])
            self.assertEqual(bits, 32)
            self.assertEqual(committed[off:off + 8], b"\x89PNG\r\n\x1a\n")
        # لا نقارن بايتات PNG المضغوطة: zlib يختلف بين إصدارات بايثون (3.14 على Windows يستخدم zlib-ng)؛ نقارن البكسلات
        import zlib

        def pixels(ico: bytes):
            out = []
            for i in range(struct.unpack("<H", ico[4:6])[0]):
                _, _, _, _, _, _, size, off = struct.unpack("<BBBBHHII", ico[6 + 16 * i:22 + 16 * i])
                png, p, idat = ico[off:off + size], 8, b""
                while p < len(png):
                    ln = struct.unpack(">I", png[p:p + 4])[0]
                    if png[p + 4:p + 8] == b"IDAT":
                        idat += png[p + 8:p + 8 + ln]
                    p += 12 + ln
                out.append(zlib.decompress(idat))
            return out
        self.assertEqual(pixels(committed), pixels(make_icon.build_ico()))


class StaticPackagingTests(unittest.TestCase):
    def test_inno_script_meets_requirements(self):
        iss = (ROOT / "packaging" / "NOVA.iss").read_text(encoding="utf-8")
        self.assertIn("PrivilegesRequired=lowest", iss)                 # لا صلاحيات مدير
        self.assertIn("{localappdata}\\Programs\\NOVA", iss)             # موقع منطقي لكل مستخدم
        self.assertIn("{autodesktop}", iss)                              # اختصار سطح المكتب
        self.assertIn("{autoprograms}", iss)                             # قائمة Start
        self.assertIn("uninsdeletevalue", iss)                           # إزالة التشغيل التلقائي عند الإلغاء
        self.assertIn("usPostUninstall", iss)                            # سؤال حذف البيانات عند الإلغاء
        self.assertIn("Flags: unchecked", iss)                           # التشغيل مع Windows اختياري ومطفأ افتراضيًا
        self.assertNotIn("HKLM", iss)
        self.assertNotIn("admin", iss.lower().replace("privilegesrequiredoverridesallowed", ""))

    def test_spec_is_valid_python_and_windowed(self):
        src = (ROOT / "packaging" / "nova.spec").read_text(encoding="utf-8")
        compile(src, "nova.spec", "exec")
        self.assertIn("console=False", src)
        self.assertIn("upx=False", src)
        self.assertIn("nova.ico", src)
        self.assertIn('"assets"', src)
        self.assertTrue((ROOT / "packaging" / "nova_launcher.py").is_file())

    def test_build_script_runs_selftest_and_verification(self):
        bat = (ROOT / "build_windows.bat").read_bytes().decode("ascii")
        for needle in ("--selftest", "tools\\make_portable.py", "tools\\release_checksums.py",
                       "tools\\verify_release.py", "ISCC", "packaging\\nova.spec"):
            self.assertIn(needle, bat)

    def test_requirements_markers_do_not_hide_core_packages(self):
        req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        for pkg in ("PySide6", "SpeechRecognition", "sounddevice", "vosk"):
            self.assertIn(pkg, req)
        self.assertIn("-r requirements.txt", (ROOT / "requirements-build.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
