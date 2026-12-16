"""تحميل نماذج كلمة التنبيه (Offline) من Vosk إلى models\\vosk\\ .

أمثلة:
    python download_wake_models.py --list          (عرض اللغات وأحجام النماذج)
    python download_wake_models.py en ar           (تحميل الإنجليزية والعربية)
    python download_wake_models.py fr es de

النماذج مجانية من https://alphacephei.com/vosk/models (حجم كل نموذج 30–100 ميجابايت).
بعد التحميل تعمل كلمة التنبيه بدون إنترنت.
"""
import argparse
import sys
import urllib.request
import zipfile
from pathlib import Path

from app.config.languages import VOSK_MODELS_DIR, all_languages, get_language

DEFAULT_BASE_URL = "https://alphacephei.com/vosk/models"


def safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    """استخراج آمن (يمنع ملفات تخرج خارج المجلد)."""
    dest = dest.resolve()
    for member in zf.namelist():
        target = (dest / member).resolve()
        if dest != target and dest not in target.parents:
            raise RuntimeError(f"ملف مشبوه داخل الأرشيف: {member}")
    zf.extractall(dest)


def download(url: str, target: Path) -> None:
    def hook(blocks: int, block_size: int, total: int) -> None:
        if total > 0:
            pct = min(100, blocks * block_size * 100 // total)
            print(f"\r      {pct:3d}%  ({min(blocks * block_size, total) // 1_000_000} / {total // 1_000_000} MB)",
                  end="", flush=True)
    urllib.request.urlretrieve(url, target, hook)
    print()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("langs", nargs="*", help="language codes, e.g. en ar fr")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    args = parser.parse_args()

    models = [l for l in all_languages() if l.vosk_model]
    if args.list or not args.langs:
        print("Available Offline wake-word models:")
        for l in models:
            have = "INSTALLED" if (VOSK_MODELS_DIR / l.vosk_model).is_dir() else "not installed"
            print(f"  {l.code:3} {l.name:11} ~{l.vosk_size_mb:3d} MB   {have}")
        print("\nExample: python download_wake_models.py en ar")
        return 0

    if not str(VOSK_MODELS_DIR).isascii():
        print("[WARNING] The models folder path contains non-English characters.")
        print("          Vosk may fail to load models from such a path.")
        print("          Fix: set the environment variable NOVA_MODELS_DIR to an English-only folder, e.g. C:\\NOVA_models")

    VOSK_MODELS_DIR.mkdir(parents=True, exist_ok=True)
    failed = 0
    for code in args.langs:
        lang = get_language(code)
        if lang is None or not lang.vosk_model:
            print(f"[SKIP] {code}: no Offline model is known for this language.")
            failed += 1
            continue
        if (VOSK_MODELS_DIR / lang.vosk_model).is_dir():
            print(f"[OK]   {lang.name}: already installed.")
            continue
        url = f"{args.base_url}/{lang.vosk_model}.zip"
        zip_path = VOSK_MODELS_DIR / f"{lang.vosk_model}.zip.part"
        print(f"[DOWNLOAD] {lang.name} (~{lang.vosk_size_mb} MB)\n      {url}")
        try:
            download(url, zip_path)
            with zipfile.ZipFile(zip_path) as zf:
                safe_extract(zf, VOSK_MODELS_DIR)
            if not (VOSK_MODELS_DIR / lang.vosk_model).is_dir():
                raise RuntimeError("المجلد المتوقع لم يظهر بعد الاستخراج")
            print(f"[OK]   {lang.name}: installed.")
        except Exception as e:
            failed += 1
            print(f"[FAIL] {lang.name}: {type(e).__name__}: {e}")
            print("       Check your internet connection, or download the zip manually from the link above")
            print(f"       and extract it into {VOSK_MODELS_DIR}")
        finally:
            zip_path.unlink(missing_ok=True)
    if failed:
        return 1
    print("\nDone. Enable the wake word from the NOVA tray icon.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
