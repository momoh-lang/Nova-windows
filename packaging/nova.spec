# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec لـNOVA (onedir، بلا نافذة طرفية). يُشغَّل من جذر المشروع:
#     pyinstaller --noconfirm --clean packaging\nova.spec
# النتيجة: dist\NOVA\NOVA.exe (+ _internal بمكتبات بايثون والتبعيات: لا يحتاج المستخدم لتثبيت بايثون).
# لم يُشغَّل هذا الـspec في بيئة التطوير (Linux بلا PyInstaller/Windows)؛ راجع TEST_REPORT.md.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "data" / "game_profiles.example.json"), "data"),
]
binaries = []
hiddenimports = []

# مكتبات تحمّل ملفات/DLL أصلية: نجمعها صراحةً (الأسماء حسب الحزم الفعلية على PyPI)
for pkg in ("vosk", "sounddevice", "_sounddevice_data", "speech_recognition"):
    try:
        datas += collect_data_files(pkg)
        binaries += collect_dynamic_libs(pkg)
    except Exception as exc:           # حزمة اختيارية/غير مثبتة: لا نكسر البناء، والفحص الذاتي سيكشف النقص
        print(f"[nova.spec] skipped {pkg}: {exc}")

if sys.platform == "win32":
    for pkg in ("pywinauto", "comtypes", "win32com"):
        try:
            hiddenimports += collect_submodules(pkg)
        except Exception as exc:
            print(f"[nova.spec] skipped {pkg}: {exc}")
hiddenimports += ["pyscreeze", "pymsgbox", "pytweening", "pygetwindow", "send2trash",
                  "keyring.backends.Windows"]

a = Analysis(
    [str(ROOT / "packaging" / "nova_launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "unittest.mock"] if False else [],   # لا استبعادات الآن: الأمان أهم من تصغير الحجم
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="NOVA",
    debug=False,
    strip=False,
    upx=False,                          # UPX يزيد إنذارات مضادات الفيروسات الكاذبة
    console=False,
    icon=str(ROOT / "assets" / "icons" / "nova.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="NOVA")
