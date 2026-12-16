"""SHA-256 لمخرجات الإصدار (release/): يكتب release/SHA256SUMS.txt أو يتحقق منه.

    python tools/release_checksums.py            # يكتب
    python tools/release_checksums.py --verify   # يتحقق (يخرج بـ1 عند أي اختلاف أو ملف ناقص)
الصيغة متوافقة مع sha256sum:  <hash>  <name>   (وفي Windows:  certutil -hashfile NOVA-Setup.exe SHA256)
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "SHA256SUMS.txt"
ARTIFACT_SUFFIXES = (".exe", ".zip")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def artifacts(release_dir: Path) -> List[Path]:
    return sorted(p for p in Path(release_dir).iterdir() if p.is_file() and p.suffix.lower() in ARTIFACT_SUFFIXES)


def write(release_dir: Path) -> Path:
    release_dir = Path(release_dir)
    items = artifacts(release_dir)
    if not items:
        raise SystemExit(f"no artifacts (*.exe, *.zip) in {release_dir}")
    out = release_dir / MANIFEST
    out.write_text("".join(f"{sha256(p)}  {p.name}\n" for p in items), encoding="utf-8", newline="\n")
    return out


def parse(release_dir: Path) -> Dict[str, str]:
    mf = Path(release_dir) / MANIFEST
    result: Dict[str, str] = {}
    for line in mf.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, _, name = line.partition("  ")
            result[name.strip()] = digest.strip().lower()
    return result


def verify(release_dir: Path) -> List[str]:
    """يرجع قائمة المشاكل (فارغة = سليم)."""
    release_dir = Path(release_dir)
    if not (release_dir / MANIFEST).is_file():
        return [f"{MANIFEST} missing"]
    problems = []
    listed = parse(release_dir)
    for name, digest in listed.items():
        p = release_dir / name
        if not p.is_file():
            problems.append(f"{name}: listed but missing")
        elif sha256(p) != digest:
            problems.append(f"{name}: SHA-256 mismatch")
    for p in artifacts(release_dir):
        if p.name not in listed:
            problems.append(f"{p.name}: not listed in {MANIFEST}")
    return problems


def main(argv) -> int:
    release = ROOT / "release"
    if "--verify" in argv[1:]:
        probs = verify(release)
        for p in probs:
            print("FAIL", p)
        print("checksums OK" if not probs else "checksums FAILED")
        return 0 if not probs else 1
    print("wrote", write(release))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
