"""فحص جاهزية NOVA وطباعة تعليمات واضحة لأي نقص. لا يغيّر شيئًا ولا يطبع أي مفتاح أو سر.

    python check_setup.py
"""
from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from typing import List

OK, WARN, FAIL = "OK", "WARN", "FAIL"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    fix: str = ""


def _has(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


REQUIRED_IMPORTS = [("PySide6.QtCore", "PySide6"), ("PySide6.QtWidgets", "PySide6"), ("sounddevice", "sounddevice"),
                    ("speech_recognition", "SpeechRecognition"), ("vosk", "vosk")]


def import_checks() -> List[Check]:
    """استيراد حقيقي (وليس find_spec) لكل مكتبة أساسية: هذا ما يثبت التوافق مع إصدار بايثون الحالي."""
    out: List[Check] = []
    for mod, pip in REQUIRED_IMPORTS:
        try:
            __import__(mod)
            out.append(Check(f"import {mod}", OK))
        except Exception as e:                      # ImportError/OSError (مكتبة أصلية)/غيرها
            out.append(Check(f"import {mod}", FAIL, f"{type(e).__name__}: {e}"[:300], f"pip install --upgrade {pip}"))
    return out


def run_checks() -> List[Check]:
    out: List[Check] = []
    v = sys.version_info
    if (3, 10) <= v[:2] <= (3, 12):
        out.append(Check("Python", OK, f"{v.major}.{v.minor}.{v.micro} (مُجرَّب)"))
    elif (3, 13) <= v[:2] <= (3, 14):
        out.append(Check("Python", WARN, f"{v.major}.{v.minor}.{v.micro} (مقبول لكن غير مُجرَّب من المطوّر)",
                         "نتيجة فحص الاستيراد أدناه هي الحكم الفعلي على جهازك؛ عند الفشل ثبّت Python 3.12"))
    else:
        out.append(Check("Python", FAIL, f"{v.major}.{v.minor}.{v.micro} غير مدعوم", "استخدم Python 3.10 - 3.14 من python.org"))

    required = [("PySide6", "PySide6", "الواجهة"), ("sounddevice", "sounddevice", "الميكروفون"),
                ("speech_recognition", "SpeechRecognition", "تحويل الكلام لنص"), ("vosk", "vosk", "كلمة التنبيه Offline")]
    optional = [("pyautogui", "pyautogui", "الكيبورد والماوس"), ("PIL", "pillow", "لقطات الشاشة"),
                ("send2trash", "send2trash", "الحذف إلى سلة المحذوفات")]
    if sys.platform == "win32":
        optional += [("pygetwindow", "pygetwindow", "إدارة النوافذ"), ("pywinauto", "pywinauto", "Screen Awareness")]
    for mod, pip, why in required:
        out.append(Check(f"مكتبة {pip}", OK if _has(mod) else FAIL, why, f"pip install {pip}"))
    for mod, pip, why in optional:
        out.append(Check(f"مكتبة {pip}", OK if _has(mod) else WARN, why + " (اختيارية)", f"pip install {pip}"))

    # الميكروفون
    if _has("sounddevice"):
        try:
            import sounddevice as sd
            inputs = [d for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
            out.append(Check("الميكروفون", OK if inputs else FAIL,
                             f"{len(inputs)} جهاز إدخال" if inputs else "لا يوجد ميكروفون",
                             "وصّل ميكروفونًا، ثم Windows Settings ← Privacy ← Microphone ← اسمح للتطبيقات"))
        except Exception as e:
            out.append(Check("الميكروفون", WARN, f"تعذر الفحص: {type(e).__name__}",
                             "تأكد من تعريف الصوت وصلاحية الميكروفون في Windows"))
    else:
        out.append(Check("الميكروفون", WARN, "لم يُفحص (sounddevice غير مثبتة)", "pip install sounddevice"))

    # نماذج كلمة التنبيه
    try:
        from app.config.languages import VOSK_MODELS_DIR, get_language
        from app.config.settings import Settings
        st = Settings.load()
        missing = []
        for code in st.wake_languages:
            lang = get_language(code)
            if lang is not None and lang.vosk_model and not (VOSK_MODELS_DIR / lang.vosk_model).is_dir():
                missing.append(code)
        out.append(Check("نماذج كلمة التنبيه (Offline)", OK if not missing else WARN,
                         "كلها موجودة" if not missing else "ناقصة: " + ", ".join(missing),
                         "python download_wake_models.py " + " ".join(missing or ["en", "ar"]) +
                         "  (اختياري: بدونها يمكن استخدام كلمة التنبيه السحابية أو الضغط على الدب)"))
        if not str(VOSK_MODELS_DIR).isascii():
            out.append(Check("مسار النماذج", WARN, "يحتوي أحرفًا غير لاتينية (قد يفشل Vosk)",
                             "اضبط متغير البيئة NOVA_MODELS_DIR على مجلد بأحرف إنجليزية فقط"))
        key_state = "موجود" if _env_has_key() else "غير موجود (لا بأس: NOVA تعمل Offline)"
        out.append(Check("OPENAI_API_KEY (اختياري)", OK, key_state))
    except Exception as e:
        out.append(Check("قراءة إعدادات NOVA", FAIL, f"{type(e).__name__}: {e}", "راجع logs\\nova.log"))
    return out


def _env_has_key() -> bool:
    from app.config.secrets import has_secret
    return has_secret("OPENAI_API_KEY")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    checks = run_checks()
    if "--deps" in sys.argv[1:]:
        checks += import_checks()
    for c in checks:
        line = f"[{c.status:4}] {c.name}" + (f" — {c.detail}" if c.detail else "")
        print(line)
        if c.status != OK and c.fix:
            print(f"        ما العمل: {c.fix}")
    fails = [c for c in checks if c.status == FAIL]
    print()
    print("كل شيء جاهز ✅" if not fails else f"{len(fails)} مشكلة تمنع التشغيل الكامل ❌ — نفّذ ما ورد أعلاه ثم أعد الفحص.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
