"""مدقّق حزمة NOVA: يفحص ملف ZIP (أو مجلدًا) قبل التسليم.

    python tools/verify_package.py NOVA-Windows-Updated.zip

يفحص: سلامة الضغط، مسارات آمنة (لا zip-slip)، مجلد علوي واحد، الملفات المطلوبة، عدم وجود ملفات ممنوعة
(.env/venv/سجلات/إعدادات المستخدم/ZIP متداخل/كاش)، فحص الأسرار، ملفات .bat (CRLF + ASCII)، ترميز UTF-8 للنصوص،
حزم بايثون ناقصة __init__.py، وقائمة التجزئات SHA256SUMS.txt (كل ملف مطابق ولا ملف زائد).
يرجع كود خروج 0 فقط لو لا توجد مشاكل.
"""
from __future__ import annotations

import fnmatch
import hashlib
import re
import sys
import zipfile
from pathlib import PurePosixPath
from typing import Dict, Iterable, List, Tuple

TOP = "NOVA"
MANIFEST = "SHA256SUMS.txt"
MAX_FILE_BYTES = 5_000_000

REQUIRED = [
    "app/__init__.py", "app/main.py", "app/config/settings.py", "app/config/secrets.py",
    "app/core/assistant.py", "app/core/executor.py", "app/security/safety.py", "app/security/stop.py",
    "app/computer/backend.py", "app/audio/wake_word.py", "app/audio/audio_manager.py",
    "run_nova.bat", "setup_windows.bat", "check_setup.bat", "check_setup.py", "requirements.txt",
    ".env.example", ".gitignore", ".gitattributes", "README.md", "CHANGELOG.md", "TEST_REPORT.md",
    "run_tests.py", "download_wake_models.py", "data/game_profiles.example.json",
    "tests/__init__.py", "tests/unit/__init__.py", "tools/build_zip.py", "tools/verify_package.py",
    # v5.0: رفيق/بوابة، ذاكرة، حزم Windows
    "app/character/companion.py", "app/character/bear3d.py", "app/character/sprites.py", "tools/render_sprites.py", "tools/import_sprites.py", "app/character/motion.py",
    "assets/character/reference/bear.png", "requirements-sprites.txt",
    "assets/character/sprites/sprites.json", "assets/character/sprites/idle.png", "assets/character/sprites/listening.png",
    "assets/character/sprites/thinking.png", "assets/character/sprites/executing.png", "assets/character/sprites/speaking.png",
    "assets/character/sprites/error.png", "assets/character/sprites/sleeping.png", "assets/character/sprites/done.png",
    "assets/character/sprites/walk.png", "app/computer/installed.py", "app/memory/store.py", "app/utils/startup.py", "app/core/outcome.py",
    "build_windows.bat", "requirements-build.txt", "packaging/nova.spec", "packaging/NOVA.iss",
    "packaging/nova_launcher.py", "assets/icons/nova.ico", "tools/make_icon.py", "tools/make_portable.py",
    "tools/release_checksums.py", "tools/verify_release.py", "tests/windows_integration/test_windows_real.py",
]

FORBIDDEN_GLOBS = [
    ".env", "*/.env", "*/__pycache__/*", "__pycache__/*", "*.pyc", "*/venv/*", "venv/*", ".git/*", "*/.git/*",
    "*.log", "*.log.*", "data/settings.json", "data/settings.json.tmp", "data/settings.corrupt-*", "data/nova.lock",
    "data/screenshots/*", "data/game_profiles.json", "*.zip", "*.pytest_cache*", "*/models/*", "models/*",
    "dist/*", "build/*", "release/*", ".build-venv/*", "data/memory.json", "data/memory.corrupt-*",
]

PLACEHOLDER_MARKERS = ("test", "dummy", "example", "fake", "should-not-appear", "your_key", "changeme", "xxx")
SECRET_PATTERNS = [
    ("OpenAI-style key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("Assigned secret", re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*['\"]?([A-Za-z0-9_\-/+=]{20,})")),
]
TEXT_SUFFIXES = (".py", ".md", ".txt", ".json", ".bat", ".example", ".gitignore", ".gitattributes", ".cfg", ".ini")


def _is_text(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return name.endswith(TEXT_SUFFIXES) or base in (".env.example", ".gitignore", ".gitattributes")


def scan_secrets(name: str, text: str) -> List[str]:
    out = []
    for label, rx in SECRET_PATTERNS:
        for m in rx.finditer(text):
            frag = m.group(0)
            if any(mark in frag.lower() for mark in PLACEHOLDER_MARKERS):
                continue
            out.append(f"{name}: possible {label}")
            break
    return out


def check_files(files: Dict[str, bytes]) -> List[str]:
    """files: مسار نسبي (بدون المجلد العلوي) ← محتوى. يرجع قائمة مشاكل."""
    problems: List[str] = []
    for req in REQUIRED:
        if req not in files:
            problems.append(f"missing required file: {req}")
    for name, data in files.items():
        if any(fnmatch.fnmatch(name, g) for g in FORBIDDEN_GLOBS):
            problems.append(f"forbidden file in package: {name}")
        if len(data) > MAX_FILE_BYTES:
            problems.append(f"file too large ({len(data)} bytes): {name}")
        if name.endswith(".bat"):
            crlf = data.count(b"\r\n")
            lone_lf = data.count(b"\n") - crlf
            if lone_lf or data.count(b"\r") != crlf:
                problems.append(f"{name}: must use CRLF line endings only (found {lone_lf} bare LF)")
            if any(b > 127 for b in data):
                problems.append(f"{name}: must be ASCII only")
        if _is_text(name):
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                problems.append(f"{name}: not valid UTF-8")
                continue
            problems += scan_secrets(name, text)
    # كل مجلد فيه .py يجب أن يحمل __init__.py (تناسق الحزم)
    pydirs = {str(PurePosixPath(n).parent) for n in files if n.endswith(".py") and n.startswith(("app/", "tests/", "tools/"))}
    for d in sorted(pydirs):
        if d != "." and f"{d}/__init__.py" not in files:
            problems.append(f"python package directory without __init__.py: {d}")
    if MANIFEST in files:
        problems += check_manifest(files)
    else:
        problems.append(f"missing {MANIFEST}")
    return problems


def check_manifest(files: Dict[str, bytes]) -> List[str]:
    problems: List[str] = []
    listed: Dict[str, str] = {}
    for line in files[MANIFEST].decode("utf-8").splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not m:
            problems.append(f"{MANIFEST}: malformed line: {line[:60]}")
            continue
        listed[m.group(2)] = m.group(1)
    for name, digest in listed.items():
        if name not in files:
            problems.append(f"{MANIFEST}: lists a file that is not in the package: {name}")
        elif hashlib.sha256(files[name]).hexdigest() != digest:
            problems.append(f"{MANIFEST}: hash mismatch: {name}")
    for name in files:
        if name != MANIFEST and name not in listed:
            problems.append(f"{MANIFEST}: file not listed: {name}")
    return problems


def check_zip_names(names: Iterable[str]) -> Tuple[List[str], List[str]]:
    """يرجع (مشاكل، المسارات النسبية للملفات). يفحص zip-slip والمجلد العلوي الواحد."""
    problems: List[str] = []
    rel: List[str] = []
    for n in names:
        if n.endswith("/"):
            continue
        p = PurePosixPath(n)
        if "\\" in n or n.startswith("/") or re.match(r"^[A-Za-z]:", n) or ".." in p.parts or "./" in n[:2]:
            problems.append(f"unsafe path in zip: {n}")
            continue
        if p.parts[0] != TOP or len(p.parts) < 2:
            problems.append(f"entry outside the single top-level folder '{TOP}/': {n}")
            continue
        rel.append("/".join(p.parts[1:]))
    if len(rel) != len(set(rel)):
        problems.append("duplicate entries in zip")
    return problems, rel


def verify_zip(path: str) -> List[str]:
    problems: List[str] = []
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        return [f"not a valid zip: {e}"]
    with zf:
        bad = zf.testzip()
        if bad:
            problems.append(f"corrupt entry (CRC): {bad}")
        name_problems, rel = check_zip_names(zf.namelist())
        problems += name_problems
        if name_problems:
            return problems
        files = {r: zf.read(f"{TOP}/{r}") for r in rel}
    return problems + check_files(files)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print(__doc__)
        return 2
    problems = verify_zip(argv[0])
    for p in problems:
        print("PROBLEM:", p)
    print("OK: package verified" if not problems else f"{len(problems)} problem(s) found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
