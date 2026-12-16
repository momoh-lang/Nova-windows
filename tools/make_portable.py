"""يبني ZIP للنسخة المحمولة من مجلد PyInstaller (dist/NOVA): بيانات NOVA تبقى بجانب NOVA.exe (ملف portable.flag).

    python tools/make_portable.py [dist/NOVA] [release/NOVA-Portable.zip]
قابل للتكرار (ترتيب ووقت ثابتان). لا يضم .env ولا إعدادات ولا سجلات.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
SKIP_NAMES = {".env", "settings.json", "memory.json"}
SKIP_SUFFIXES = (".log", ".pyc")
README = (
    "NOVA portable\r\n"
    "=============\r\n"
    "1. Extract this folder anywhere (spaces and Arabic characters in the path are fine).\r\n"
    "2. Run NOVA.exe. Settings, memory and logs stay in the 'data' and 'logs' folders next to it.\r\n"
    "3. To use the optional AI key: copy .env.example to .env here and fill it in. Never share .env.\r\n"
    "4. Delete the folder to remove NOVA completely. Nothing is written to the registry.\r\n"
)


def build(dist_dir: Path, out_zip: Path) -> Path:
    dist_dir = Path(dist_dir)
    if not (dist_dir / "NOVA.exe").is_file():
        raise SystemExit(f"NOVA.exe not found in {dist_dir}; run the PyInstaller build first.")
    out_zip = Path(out_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in dist_dir.rglob("*") if p.is_file()
                   and p.name not in SKIP_NAMES and not p.name.endswith(SKIP_SUFFIXES))
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def add(arcname: str, data: bytes) -> None:
            zi = zipfile.ZipInfo(f"NOVA-Portable/{arcname}", FIXED_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
        for p in files:
            add(p.relative_to(dist_dir).as_posix(), p.read_bytes())
        add("portable.flag", b"")
        add("README-PORTABLE.txt", README.encode("ascii"))
    return out_zip


def main(argv) -> int:
    dist = Path(argv[1]) if len(argv) > 1 else ROOT / "dist" / "NOVA"
    out = Path(argv[2]) if len(argv) > 2 else ROOT / "release" / "NOVA-Portable.zip"
    print("wrote", build(dist, out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
