import json
import os
import time
from dataclasses import dataclass, asdict, field, fields
from typing import Any, Optional

from app.ai.providers import OLLAMA_DEFAULT_MODEL, validate_ollama_url
from app.config.languages import DEFAULT_LANGUAGE, is_known, sanitize_codes
from app.utils.logger import get_logger
from app.utils.paths import DATA_DIR

log = get_logger("nova.settings")
SETTINGS_FILE = DATA_DIR / "settings.json"

LANGUAGE_MODES = ("auto", "manual")
SENSITIVITIES = ("low", "medium", "high")
WAKE_ENGINES = ("auto", "vosk", "google")
AI_PROVIDERS = ("rules", "openai", "ollama")
OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_PERMISSIONS = {
    "open_apps": True,       # فتح البرامج
    "close_apps": False,     # إغلاق البرامج
    "web": True,             # المواقع والبحث
    "files": True,           # فتح الملفات والمجلدات
    "delete_files": False,   # حذف الملفات (دائمًا مع تأكيد)
    "keyboard": False,       # الكتابة والاختصارات
    "mouse": False,          # تحريك الماوس والنقر
    "windows": False,        # التنقل بين النوافذ
    "screenshots": False,    # لقطات الشاشة
    "system_commands": False,  # أوامر النظام (دائمًا مع تأكيد)
}
MAX_AUTO_LANGUAGES = 4   # كل لغة اكتشاف تلقائي = طلب إنترنت إضافي، فنحدّها


SCHEMA_VERSION = 6          # 6 = independent user voice-profile override
SIZE_RANGE = (80, 500)


def _clamp(value, low, high, default):
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if v != v:                       # NaN
        return default
    return max(low, min(high, v))


def to_bool(value: Any, default: bool = False) -> bool:
    """تحويل صارم: لا يعتبر النص "false" أو "0" قيمة True (bool("false") كان يفعّل الصلاحيات!)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("true", "yes", "on", "1", "نعم"):
            return True
        if v in ("false", "no", "off", "0", "لا", ""):
            return False
    return default


def _to_int_or_none(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class Settings:
    # --- Phase 1 ---
    always_on_top: bool = True
    click_through: bool = False
    character_size: int = 110
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None

    # --- Phase 2: الصوت ---
    microphone_name: Optional[str] = None    # None = ميكروفون Windows الافتراضي
    stt_language: str = DEFAULT_LANGUAGE     # اللغة في الوضع اليدوي (أي كود من سجل اللغات)
    silence_seconds: float = 1.2             # كم ثانية سكوت تعني انتهاء الجملة
    listen_timeout_seconds: float = 8.0      # أقصى انتظار لبداية الكلام (الاستماع اليدوي)
    max_record_seconds: float = 15.0         # أقصى طول للجملة
    speech_threshold: float = 250.0          # حساسية الميكروفون (أقل = أكثر حساسية)

    # --- Phase 3: اللغات وكلمة التنبيه ---
    language_mode: str = "auto"              # "auto" اكتشاف تلقائي | "manual" يدوي
    auto_languages: list = field(default_factory=lambda: ["ar", "en"])   # مرشحات الاكتشاف التلقائي
    wake_word_enabled: bool = False          # تشغيل/إيقاف كلمة التنبيه
    wake_languages: list = field(default_factory=lambda: ["ar", "en"])   # لغات كلمة التنبيه
    wake_phrases: dict = field(default_factory=dict)   # تعديل الكلمة لكل لغة، مثل {"ar": "يا نوفا"}
    wake_sensitivity: str = "medium"         # low | medium | high
    command_timeout_seconds: float = 7.0     # الانتظار بعد كلمة التنبيه (3–10)
    wake_engine: str = "auto"                # auto | vosk (Offline) | google (Online)
    allow_cloud_wake_word: bool = False      # يسمح بإرسال الصوت لـ Google أثناء الانتظار

    # --- Phase 3.5: تحسينات الصوت ---
    privacy_mode: bool = False               # يوقف الميكروفون وكلمة التنبيه تمامًا
    start_wake_with_nova: bool = False       # تشغيل كلمة التنبيه مع بدء NOVA

    # --- Phase 4: المساعد والتحكم (كله مطفأ افتراضيًا حتى تفعّله أنت) ---
    commands_enabled: bool = False           # يسمح لـNOVA بتنفيذ ما تقوله
    permissions: dict = field(default_factory=lambda: dict(DEFAULT_PERMISSIONS))
    ai_provider: str = "rules"               # rules | openai | ollama (محلي اختياري)
    ai_model: str = "gpt-4o-mini"
    ollama_model: str = OLLAMA_DEFAULT_MODEL
    ollama_url: str = OLLAMA_DEFAULT_URL
    active_persona_id: str = "nova_original"
    active_voice_profile_id: str = "windows_en"
    voice_profile_overridden: bool = False  # True only after the user explicitly selects a voice
    tts_enabled: bool = False                # NOVA تتكلم بصوت
    tts_rate: int = 0                        # -10..10 (سرعة الصوت)
    tts_volume: int = 100                    # 0..100
    tts_voice: Optional[str] = None          # None = الصوت المناسب للغة تلقائيًا
    screen_awareness_enabled: bool = False   # لا التقاط للشاشة إلا لو فعّلته
    game_assistant_enabled: bool = False
    character_style: str = "teddy"           # teddy | orb (القديم)
    character_look: str = "reference"        # reference (من الصورة) | rendered (3D مخبوز) | drawn (مرسوم بالكود)
    roam_enabled: bool = False               # الدب يتحرك على سطح المكتب وحده عند الراحة

    # --- Phase 4.5 ---
    screen_ocr_enabled: bool = False         # OCR المحلي (اختياري، يحتاج Tesseract) — مطفأ افتراضيًا
    global_escape_stop: bool = True          # Esc يوقف التنفيذ حتى لو نافذة NOVA ليست النشطة (أثناء التنفيذ فقط)
    log_command_details: bool = False        # False = السجل لا يحفظ نص البحث/المسارات/الروابط الكاملة

    # --- Phase 5 (v5.0): الرفيق الأرجواني والبوابة، الذاكرة الدائمة، التشغيل مع Windows ---
    companion_portal: bool = True            # بعد اكتمال مهمة نُفِّذت وتحقّقنا منها فعلًا: بوابة ثم يختفي الدب
    companion_animations: bool = True        # False = إخفاء/إظهار فوري بلا حركة (للأجهزة الضعيفة أو بلا شفافية)
    low_performance_mode: bool = False       # يقلل معدل الرسم والبوابة دون تعطيل شخصية الدب
    safe_mode: bool = False                  # يسمح فقط بالأدوات المصنفة آمنة للقراءة/التشخيص
    persistent_memory_enabled: bool = False  # الذاكرة الدائمة اختيارية: لا يُحفظ شيء على القرص إلا لو فعّلتها
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        # --- Phase 1 (كانت بلا تحقق: قيمة تالفة كانت تُسقط النافذة عند البدء) ---
        self.always_on_top = to_bool(self.always_on_top, True)
        self.click_through = to_bool(self.click_through, False)
        self.character_size = int(_clamp(self.character_size, SIZE_RANGE[0], SIZE_RANGE[1], 110))
        self.pos_x, self.pos_y = _to_int_or_none(self.pos_x), _to_int_or_none(self.pos_y)
        if self.pos_x is None or self.pos_y is None:
            self.pos_x = self.pos_y = None
        # --- Phase 4 ---
        self.commands_enabled = to_bool(self.commands_enabled, False)
        perms = dict(DEFAULT_PERMISSIONS)
        if isinstance(self.permissions, dict):
            for k in DEFAULT_PERMISSIONS:
                if k in self.permissions:
                    perms[k] = to_bool(self.permissions[k], DEFAULT_PERMISSIONS[k])
        self.permissions = perms
        if self.ai_provider not in AI_PROVIDERS:
            self.ai_provider = "rules"
        if not isinstance(self.ai_model, str) or not self.ai_model.strip():
            self.ai_model = "gpt-4o-mini"
        if not isinstance(self.ollama_model, str) or not self.ollama_model.strip() \
                or len(self.ollama_model.strip()) > 200:
            self.ollama_model = OLLAMA_DEFAULT_MODEL
        else:
            self.ollama_model = self.ollama_model.strip()
        try:
            self.ollama_url = validate_ollama_url(self.ollama_url)
        except ValueError:
            self.ollama_url = OLLAMA_DEFAULT_URL
        for field_name, fallback in (("active_persona_id", "nova_original"),
                                     ("active_voice_profile_id", "windows_en")):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 64:
                setattr(self, field_name, fallback)
            else:
                setattr(self, field_name, value.strip().lower())
        self.voice_profile_overridden = to_bool(self.voice_profile_overridden, False)
        self.tts_enabled = to_bool(self.tts_enabled, False)
        self.tts_rate = int(_clamp(self.tts_rate, -10, 10, 0))
        self.tts_volume = int(_clamp(self.tts_volume, 0, 100, 100))
        if self.tts_voice is not None and not isinstance(self.tts_voice, str):
            self.tts_voice = None
        self.screen_awareness_enabled = to_bool(self.screen_awareness_enabled, False)
        self.game_assistant_enabled = to_bool(self.game_assistant_enabled, False)
        if self.character_look not in ("reference", "rendered", "drawn"):
            self.character_look = "reference"
        if self.character_style not in ("orb", "teddy"):
            self.character_style = "teddy"
        self.roam_enabled = to_bool(self.roam_enabled, False)
        if not is_known(self.stt_language):
            self.stt_language = DEFAULT_LANGUAGE
        if self.microphone_name is not None and not isinstance(self.microphone_name, str):
            self.microphone_name = None
        self.silence_seconds = _clamp(self.silence_seconds, 0.5, 5.0, 1.2)
        self.listen_timeout_seconds = _clamp(self.listen_timeout_seconds, 2.0, 30.0, 8.0)
        self.max_record_seconds = _clamp(self.max_record_seconds, 3.0, 60.0, 15.0)
        self.speech_threshold = _clamp(self.speech_threshold, 50.0, 3000.0, 250.0)

        if self.language_mode not in LANGUAGE_MODES:
            self.language_mode = "auto"
        self.auto_languages = sanitize_codes(self.auto_languages, MAX_AUTO_LANGUAGES, ["ar", "en"])
        self.wake_languages = sanitize_codes(self.wake_languages, 6, ["ar", "en"])
        if not isinstance(self.wake_phrases, dict):
            self.wake_phrases = {}
        self.wake_phrases = {
            k: v.strip() for k, v in self.wake_phrases.items()
            if isinstance(k, str) and isinstance(v, str) and v.strip()
        }
        if self.wake_sensitivity not in SENSITIVITIES:
            self.wake_sensitivity = "medium"
        self.command_timeout_seconds = _clamp(self.command_timeout_seconds, 3.0, 10.0, 7.0)
        if self.wake_engine not in WAKE_ENGINES:
            self.wake_engine = "auto"
        self.wake_word_enabled = to_bool(self.wake_word_enabled, False)
        self.allow_cloud_wake_word = to_bool(self.allow_cloud_wake_word, False)
        self.privacy_mode = to_bool(self.privacy_mode, False)
        self.start_wake_with_nova = to_bool(self.start_wake_with_nova, False)
        self.screen_ocr_enabled = to_bool(self.screen_ocr_enabled, False)
        self.log_command_details = to_bool(self.log_command_details, False)
        self.global_escape_stop = to_bool(self.global_escape_stop, True)
        self.companion_portal = to_bool(self.companion_portal, True)
        self.companion_animations = to_bool(self.companion_animations, True)
        self.low_performance_mode = to_bool(self.low_performance_mode, False)
        self.safe_mode = to_bool(self.safe_mode, False)
        self.persistent_memory_enabled = to_bool(self.persistent_memory_enabled, False)
        self.schema_version = SCHEMA_VERSION

    @classmethod
    def load(cls) -> "Settings":
        """يقرأ الإعدادات بتسامح: حقل تالف يرجع لقيمته الافتراضية فقط، وملف تالف يُنسخ احتياطيًا قبل استبداله."""
        try:
            raw = SETTINGS_FILE.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return cls()
        except OSError:
            log.exception("تعذر قراءة ملف الإعدادات")
            return cls()
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("settings.json is not a JSON object")
        except ValueError:
            log.error("ملف الإعدادات تالف؛ سيُنسخ احتياطيًا ويُستخدم الافتراضي")
            cls._backup_corrupt()
            return cls()
        data = cls._migrate(data)
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        try:
            return cls(**clean)
        except Exception:
            # آخر ملاذ: نجرّب كل حقل وحده ونُسقط التالف فقط (لا نخسر بقية الإعدادات)
            log.exception("قيمة غير صالحة في الإعدادات؛ سيتم تجاهل الحقول التالفة")
            ok = {}
            for k, v in clean.items():
                try:
                    cls(**{k: v})
                    ok[k] = v
                except Exception:
                    log.warning("تم تجاهل الحقل التالف: %s", k)
            return cls(**ok)

    @staticmethod
    def _migrate(data: dict) -> dict:
        """ترحيل ملفات الإعدادات القديمة إلى الشكل الحالي (آمن لتشغيله أكثر من مرة)."""
        data = dict(data)
        version = _to_int_or_none(data.get("schema_version")) or 1
        if "start_wake_with_nova" not in data and to_bool(data.get("wake_word_enabled"), False):
            data["start_wake_with_nova"] = True          # Phase 3 → 3.5
        if version < 2:
            # Phase 4 أضافت الصلاحيات: ملف قديم لا يحمل صلاحيات؛ نبدأ بالافتراضي الآمن (لا نفعّل شيئًا تلقائيًا)
            data.setdefault("commands_enabled", False)
        if version < 3 and "character_style" not in data:
            data["character_style"] = "teddy"
        data["schema_version"] = SCHEMA_VERSION
        return data

    @staticmethod
    def _backup_corrupt() -> None:
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            target = SETTINGS_FILE.with_name(f"settings.corrupt-{stamp}.json")
            os.replace(SETTINGS_FILE, target)
            log.info("Corrupt settings saved as %s", target.name)
        except OSError:
            log.exception("تعذر عمل نسخة احتياطية من الإعدادات التالفة")

    def save(self) -> None:
        """حفظ ذرّي: نكتب ملفًا مؤقتًا ثم نستبدل، فلا يتلف الملف لو انقطع الكمبيوتر أثناء الكتابة."""
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = SETTINGS_FILE.with_name(SETTINGS_FILE.name + ".tmp")
            tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, SETTINGS_FILE)
        except Exception:
            log.exception("تعذر حفظ الإعدادات")
