"""يبني أرشيف NOVA للتسليم بشكل قابل للتكرار ثم يتحقق منه بـ verify_package.

    python tools/build_zip.py                       ← NOVA-Windows-Updated.zip بجانب مجلد المشروع
    python tools/build_zip.py -o C:\\out\\NOVA.zip

* يستبعد: venv, __pycache__, .git, السجلات، إعدادات المستخدم (data/settings*.json)، .env، ملفات ZIP، النماذج.
* يضمن CRLF لملفات .bat.
* يضيف SHA256SUMS.txt (تجزئة كل ملف) داخل الأرشيف، ويفشل لو فشل التحقق.
* ترتيب الملفات ثابت ووقت الملفات ثابت (يُغيَّر بـ SOURCE_DATE_EPOCH) فيخرج نفس الأرشيف لنفس المحتوى.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import os
import sys
import time
import zipfile
from pathlib import Path
from typing import Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.verify_package import MANIFEST, TOP, verify_zip   # noqa: E402

EXCLUDE_DIRS = {"__pycache__", ".git", "venv", ".venv", ".build-venv", ".pytest_cache", ".ruff_cache", "node_modules", "models",
                "dist", "build", "release"}
EXCLUDE_GLOBS = ["*.pyc", "*.log", "*.log.*", ".env", "*.zip", "data/settings.json", "data/settings.json.tmp",
                 "data/settings.corrupt-*", "data/memory.json", "data/memory.corrupt-*", "data/nova.lock", "data/game_profiles.json", "data/screenshots/*",
                 "*.tmp"]
DEFAULT_EPOCH = 1_767_225_600           # 2026-01-01 UTC


def collect(root: Path) -> Dict[str, bytes]:
    files: Dict[str, bytes] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
        for fn in sorted(filenames):
            full = Path(dirpath) / fn
            rel = full.relative_to(root).as_posix()
            if any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(fn, g) for g in EXCLUDE_GLOBS) or rel == MANIFEST:
                continue
            data = full.read_bytes()
            if rel.endswith(".bat"):                                   # CRLF دائمًا
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            files[rel] = data
    return files


def build(root: Path, out: Path) -> Path:
    files = collect(root)
    manifest = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in sorted(files.items()))
    files[MANIFEST] = manifest.encode("utf-8")
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", DEFAULT_EPOCH))
    stamp = time.gmtime(max(epoch, 315532800))[:6]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(files):
            info = zipfile.ZipInfo(f"{TOP}/{name}", date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, files[name])
    problems = verify_zip(str(tmp))
    if problems:
        tmp.unlink(missing_ok=True)
        raise SystemExit("package verification failed:\n  " + "\n  ".join(problems))
    os.replace(tmp, out)
    return out


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", default=str(root.parent / "NOVA-Windows-Updated.zip"))
    args = ap.parse_args()
    out = build(root, Path(args.output))
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f"built {out}  ({out.stat().st_size} bytes)\nsha256 {sha}\nverification: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
