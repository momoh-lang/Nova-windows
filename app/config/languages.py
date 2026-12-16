"""سجل اللغات (مكان واحد فقط لكل إعدادات اللغات).

لإضافة لغة جديدة لا تعدّل أي كود: أنشئ الملف data/languages.json بهذا الشكل:

    [
      {"code": "he", "name": "Hebrew", "native": "עברית", "stt_code": "he-IL",
       "script": "hebrew", "wake_phrase": "", "vosk_model": "", "vosk_size_mb": 0}
    ]

لتعديل لغة موجودة اكتب نفس الـ code بقيم جديدة.

ملاحظة صريحة: مكتبة SpeechRecognition (محرك Google المجاني) لا توفر API يرجّع قائمة
اللغات، لذلك هذه القائمة جدول نحافظ عليه يدويًا بأكواد Google الموثقة. الاستثناء الوحيد
الذي نكتشفه ديناميكيًا هو نماذج Vosk المثبتة فعلاً على جهازك (installed_vosk_models).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from functools import lru_cache
from typing import Optional

from app.utils.logger import get_logger
from app.utils.paths import DATA_DIR, MODELS_DIR

log = get_logger("nova.languages")

EXTRA_LANGUAGES_FILE = DATA_DIR / "languages.json"
VOSK_MODELS_DIR = MODELS_DIR / "vosk"
DEFAULT_LANGUAGE = "ar"


@dataclass(frozen=True)
class Language:
    code: str                  # الكود المختصر داخل NOVA ("ar", "en", ...)
    name: str                  # الاسم بالإنجليزية
    native: str                # الاسم بلغته
    stt_code: str              # الكود الذي يُرسل لمحرك Speech-to-Text (BCP-47)
    script: str = ""           # نظام الكتابة: arabic / latin / cyrillic / han / kana / hangul / ...
    wake_phrase: str = ""      # كلمة التنبيه الافتراضية ("" = غير متاحة افتراضيًا)
    vosk_model: str = ""       # اسم نموذج Vosk الصغير (Offline) إن وُجد
    vosk_size_mb: int = 0      # حجمه التقريبي

    @property
    def label(self) -> str:
        return self.native if self.native == self.name else f"{self.native} ({self.name})"


def _L(code, name, native, stt, script, phrase="", model="", size=0) -> Language:
    return Language(code, name, native, stt, script, phrase, model, size)


# أكواد STT = أكواد Google الموثقة. نماذج Vosk من https://alphacephei.com/vosk/models
_BUILTIN: tuple[Language, ...] = (
    _L("ar", "Arabic", "العربية", "ar-EG", "arabic", "يا نوفا", "vosk-model-ar-mgb2-0.4", 318),
    _L("en", "English", "English", "en-US", "latin", "hey nova", "vosk-model-small-en-us-0.15", 40),
    _L("fr", "French", "Français", "fr-FR", "latin", "bonjour nova", "vosk-model-small-fr-0.22", 41),
    _L("es", "Spanish", "Español", "es-ES", "latin", "hola nova", "vosk-model-small-es-0.42", 39),
    _L("de", "German", "Deutsch", "de-DE", "latin", "hallo nova", "vosk-model-small-de-0.15", 45),
    _L("it", "Italian", "Italiano", "it-IT", "latin", "ciao nova", "vosk-model-small-it-0.22", 48),
    _L("pt", "Portuguese", "Português", "pt-BR", "latin", "olá nova", "vosk-model-small-pt-0.3", 31),
    _L("ru", "Russian", "Русский", "ru-RU", "cyrillic", "привет нова", "vosk-model-small-ru-0.22", 45),
    _L("zh", "Chinese", "中文", "zh-CN", "han", "你好诺娃", "vosk-model-small-cn-0.22", 42),
    _L("ja", "Japanese", "日本語", "ja-JP", "kana", "ねえ ノヴァ", "vosk-model-small-ja-0.22", 48),
    _L("ko", "Korean", "한국어", "ko-KR", "hangul", "안녕 노바", "vosk-model-small-ko-0.22", 83),
    _L("hi", "Hindi", "हिन्दी", "hi-IN", "devanagari", "हे नोवा", "vosk-model-small-hi-0.22", 43),
    _L("tr", "Turkish", "Türkçe", "tr-TR", "latin", "merhaba nova", "vosk-model-small-tr-0.3", 36),
    _L("nl", "Dutch", "Nederlands", "nl-NL", "latin", "hallo nova", "vosk-model-small-nl-0.22", 39),
    _L("pl", "Polish", "Polski", "pl-PL", "latin", "cześć nova", "vosk-model-small-pl-0.22", 51),
    _L("id", "Indonesian", "Bahasa Indonesia", "id-ID", "latin", "halo nova"),
    _L("vi", "Vietnamese", "Tiếng Việt", "vi-VN", "latin", "xin chào nova", "vosk-model-small-vn-0.4", 33),
    # لغات إضافية للتحويل فقط (بدون كلمة تنبيه افتراضية؛ يمكنك إضافتها من الإعدادات)
    _L("he", "Hebrew", "עברית", "he-IL", "hebrew"),
    _L("fa", "Persian", "فارسی", "fa-IR", "arabic"),
    _L("ur", "Urdu", "اردو", "ur-PK", "arabic"),
    _L("bn", "Bengali", "বাংলা", "bn-BD", "bengali"),
    _L("th", "Thai", "ไทย", "th-TH", "thai"),
    _L("el", "Greek", "Ελληνικά", "el-GR", "greek"),
    _L("uk", "Ukrainian", "Українська", "uk-UA", "cyrillic"),
    _L("cs", "Czech", "Čeština", "cs-CZ", "latin"),
    _L("sv", "Swedish", "Svenska", "sv-SE", "latin"),
    _L("ro", "Romanian", "Română", "ro-RO", "latin"),
)


@lru_cache(maxsize=1)
def _registry() -> dict[str, Language]:
    reg = {lang.code: lang for lang in _BUILTIN}
    try:
        raw = json.loads(EXTRA_LANGUAGES_FILE.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Language)}
        for item in raw:
            data = {k: v for k, v in item.items() if k in known}
            lang = Language(**data)
            reg[lang.code] = lang
            log.info("تمت إضافة/تعديل اللغة من languages.json: %s", lang.code)
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("ملف languages.json غير صالح، سيتم تجاهله")
    return reg


def reload_languages() -> None:
    _registry.cache_clear()


def all_languages() -> list[Language]:
    return list(_registry().values())


def get_language(code: Optional[str]) -> Optional[Language]:
    return _registry().get(code or "")


def is_known(code: Optional[str]) -> bool:
    return get_language(code) is not None


def wake_phrase_for(code: str, overrides: Optional[dict[str, str]] = None) -> str:
    """كلمة التنبيه للغة: تعديل المستخدم أولاً ثم الافتراضية ("" لو غير متاحة)."""
    custom = (overrides or {}).get(code, "")
    if isinstance(custom, str) and custom.strip():
        return custom.strip()
    lang = get_language(code)
    return lang.wake_phrase if lang else ""


def active_wake_phrases(codes, overrides: Optional[dict[str, str]] = None) -> list[tuple[Language, str]]:
    """[(اللغة, العبارة)] للغات المطلوبة. هذا هو المكان الوحيد الذي تُقرأ منه عبارات التنبيه."""
    out: list[tuple[Language, str]] = []
    for code in codes or []:
        lang = get_language(code)
        phrase = wake_phrase_for(code, overrides) if lang else ""
        if lang and phrase:
            out.append((lang, phrase))
    return out


def wake_capable_languages(overrides: Optional[dict[str, str]] = None) -> list[Language]:
    return [lang for lang in all_languages() if wake_phrase_for(lang.code, overrides)]


def vosk_model_path(lang: Language):
    return VOSK_MODELS_DIR / lang.vosk_model if lang.vosk_model else None


def installed_vosk_models() -> list[str]:
    """رموز اللغات التي نموذج Vosk الخاص بها موجود فعلاً على الجهاز (اكتشاف ديناميكي)."""
    out = []
    for lang in all_languages():
        path = vosk_model_path(lang)
        if path is not None and path.is_dir():
            out.append(lang.code)
    return out


def sanitize_codes(codes, limit: int, fallback: list[str]) -> list[str]:
    """ينظّف قائمة أكواد: يحذف المجهول والمكرر ويقص الطول."""
    result: list[str] = []
    if isinstance(codes, (list, tuple)):
        for c in codes:
            if isinstance(c, str) and is_known(c) and c not in result:
                result.append(c)
    return result[:limit] or list(fallback)
