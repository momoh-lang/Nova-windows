"""يتحقق من مخرجات البناء الحقيقية على Windows: dist/NOVA, release/NOVA-Setup.exe, NOVA-Portable.zip, SHA256SUMS.txt.

    python tools/verify_release.py [--require-installer]
يفحص: NOVA.exe ملف PE حقيقي، الموارد المضمّنة، لا .env/أسرار/ملفات مستخدم، سلامة ZIP (CRC) ومسارات آمنة،
ملف portable.flag، وتطابق SHA-256. لا يشغّل شيئًا. يخرج بـ1 عند أي مشكلة.
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import release_checksums  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SECRET_RX = re.compile(rb"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
FORBIDDEN_NAMES = {".env", "settings.json", "memory.json"}
MAX_SCAN = 8_000_000


def is_pe(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if head[:2] != b"MZ" or len(head) < 64:
                return False
            off = int.from_bytes(head[60:64], "little")
            f.seek(off)
            return f.read(4) == b"PE\0\0"
    except OSError:
        return False


def check_dist(dist: Path) -> List[str]:
    p: List[str] = []
    exe = dist / "NOVA.exe"
    if not exe.is_file():
        return [f"{exe} missing"]
    if not is_pe(exe):
        p.append("NOVA.exe is not a valid Windows PE executable")
    if not any(dist.rglob("nova.ico")):
        p.append("assets/icons/nova.ico not bundled")
    if not any(dist.rglob(".env.example")):
        p.append(".env.example not bundled")
    for f in dist.rglob("*"):
        if f.is_file():
            if f.name in FORBIDDEN_NAMES:
                p.append(f"forbidden user file bundled: {f.relative_to(dist)}")
            elif f.suffix in (".py", ".txt", ".json", ".example") and f.stat().st_size < MAX_SCAN:
                if SECRET_RX.search(f.read_bytes()):
                    p.append(f"possible secret in {f.relative_to(dist)}")
    return p


def check_zip(path: Path, portable: bool) -> List[str]:
    p: List[str] = []
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad:
                p.append(f"{path.name}: corrupt member {bad}")
            names = z.namelist()
            for n in names:
                if n.startswith("/") or ".." in Path(n).parts or ":" in n.split("/")[0]:
                    p.append(f"{path.name}: unsafe path {n}")
                if Path(n).name in FORBIDDEN_NAMES:
                    p.append(f"{path.name}: forbidden file {n}")
            if portable:
                for need in ("NOVA-Portable/NOVA.exe", "NOVA-Portable/portable.flag"):
                    if need not in names:
                        p.append(f"{path.name}: missing {need}")
    except zipfile.BadZipFile:
        p.append(f"{path.name}: not a valid ZIP")
    return p


def verify(root: Path, require_installer: bool = False) -> List[str]:
    root = Path(root)
    problems = check_dist(root / "dist" / "NOVA")
    release = root / "release"
    portable = release / "NOVA-Portable.zip"
    if portable.is_file():
        problems += check_zip(portable, portable=True)
    else:
        problems.append("release/NOVA-Portable.zip missing")
    setup = release / "NOVA-Setup.exe"
    if setup.is_file():
        if not is_pe(setup):
            problems.append("NOVA-Setup.exe is not a valid Windows PE executable")
    elif require_installer:
        problems.append("release/NOVA-Setup.exe missing (install Inno Setup 6 and rebuild)")
    if release.is_dir():
        problems += release_checksums.verify(release)
    else:
        problems.append("release/ missing")
    return problems


def main(argv) -> int:
    probs = verify(ROOT, require_installer="--require-installer" in argv[1:])
    for x in probs:
        print("FAIL", x)
    print("release verification OK" if not probs else f"release verification FAILED ({len(probs)})")
    return 0 if not probs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
