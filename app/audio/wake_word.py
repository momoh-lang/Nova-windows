"""كلمة التنبيه (Wake Word): "يا نوفا" / "Hey Nova" / ... بعدة لغات.

الملف لا يعتمد على Qt (حتى نختبره من test_wake_word.py). الواجهة تستخدمه عبر
app/audio/wake_controller.py.

التدفق:
    Microphone ← (دفعات صوت) ← Wake Engine ← "تم اكتشاف الكلمة" ← pause() ← (Speech-to-Text) ← resume()

المحركات (Engines) قابلة للتبديل:
  1) VoskWakeEngine  : Offline بالكامل. لا يُرسل أي صوت للإنترنت. يحتاج نموذج Vosk صغير لكل لغة.
  2) CloudWakeEngine : Online عبر Google. يرسل الجمل القصيرة التي يسمعها أثناء الانتظار.
                       لا يعمل إلا إذا فعّلت allow_cloud_wake_word صراحةً.

لا يُحفظ أي صوت على القرص: كل شيء في الذاكرة فقط.
"""
from __future__ import annotations

import json
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable, Optional

from app.audio.microphone import (
    AudioLibraryMissing,
    MicrophoneBusyError,
    MicrophoneDisconnectedError,
    MicrophoneError,
    MicrophonePermissionError,
    MicrophoneStream,
    RecordingError,
    Segmenter,
    resample_pcm16,
)
from app.audio.speech_to_text import (
    SpeechError,
    SpeechNoInternet,
    SpeechToText,
)
from app.config.languages import (
    Language,
    get_language,
    installed_vosk_models,
    vosk_model_path,
    wake_phrase_for,
)
from app.config.settings import Settings
from app.utils.logger import get_logger

log = get_logger("nova.wake")

# الحساسية: كلما قلّ الرقم زاد التساهل (تنبيه أسهل وتنبيه خاطئ أكثر)
SENSITIVITY_THRESHOLD = {"low": 0.90, "medium": 0.80, "high": 0.70}   # تشابه النص مع الكلمة
SENSITIVITY_MIN_CONF = {"low": 0.85, "medium": 0.60, "high": 0.0}     # ثقة Vosk في الكلمات
VOSK_RATE = 16000                                                      # معدل نماذج Vosk
SILENCE_WATCHDOG_SECONDS = 15.0   # صمت رقمي تام بهذا الطول = الميكروفون فُصل/كُتم
CHUNK_SECONDS = 0.1

# أنواع الأخطاء (تحدد هل تحاول NOVA التعافي أم لا)
KIND_MIC = "mic"          # مشكلة ميكروفون (فصل/مشغول/فشل قراءة): نعيد المحاولة بتأخير متزايد
KIND_ENGINE = "engine"    # عطل في المحرك: نعيد المحاولة بحد أقصى
KIND_FATAL = "fatal"      # لا فائدة من إعادة المحاولة (نموذج ناقص، مكتبة ناقصة، صلاحية Windows)
UNEXPECTED_MESSAGE = "حدث خطأ غير متوقع في كلمة التنبيه."


# ---------------------------------------------------------------- الأخطاء
class WakeWordError(Exception):
    user_message = "تعذر تشغيل كلمة التنبيه."
    kind = KIND_FATAL

    def __init__(self, detail: str = "", user_message: Optional[str] = None):
        if user_message:
            self.user_message = user_message
        super().__init__(detail or self.user_message)


class WakeWordUnavailable(WakeWordError):
    user_message = "كلمة التنبيه غير متاحة حاليًا."


class WakeModelMissing(WakeWordUnavailable):
    user_message = (
        "لا يوجد نموذج Offline لكلمة التنبيه. شغّل download_wake_models.py (انظر README)."
    )


class WakeEngineError(WakeWordError):
    """عطل أثناء تشغيل المحرك (يمكن المحاولة من جديد)."""

    user_message = "توقف محرك كلمة التنبيه."
    kind = KIND_ENGINE


class WakeWordNetworkError(WakeEngineError):
    user_message = "كلمة التنبيه السحابية تحتاج إنترنت ولا يوجد اتصال."


def error_kind(exc: BaseException) -> str:
    """يصنّف الخطأ: mic / engine / fatal (يحدد سلوك التعافي في AudioManager)."""
    if isinstance(exc, (MicrophonePermissionError, AudioLibraryMissing)):
        return KIND_FATAL
    if isinstance(exc, MicrophoneError):
        return KIND_MIC
    if isinstance(exc, WakeWordError):
        return exc.kind
    return KIND_ENGINE


@dataclass
class WakeMatch:
    language: str     # كود اللغة التي سُمعت بها كلمة التنبيه
    heard: str        # النص الذي فُهم (للتجربة فقط؛ لا يُحفظ)


# ---------------------------------------------------------------- مطابقة النص
def normalize(text: str) -> str:
    """يوحّد النص للمقارنة: حروف صغيرة، بدون تشكيل/نقاط/مسافات، وتوحيد أشكال الحروف العربية."""
    text = unicodedata.normalize("NFKD", text.lower().replace("[unk]", " "))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    for src, dst in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه"), ("ـ", "")):
        text = text.replace(src, dst)
    return "".join(ch for ch in text if ch.isalnum())


def phrase_score(text: str, phrase: str) -> float:
    """أعلى تشابه (0..1) بين كلمة التنبيه وأي جزء من النص. يتجاهل المسافات."""
    p, t = normalize(phrase), normalize(text)
    if not p or not t:
        return 0.0
    if p in t:
        return 1.0
    best = 0.0
    for size in {max(1, len(p) - 1), len(p), len(p) + 1}:
        for start in range(0, max(1, len(t) - size + 1)):
            best = max(best, SequenceMatcher(None, p, t[start:start + size]).ratio())
    return best


def matches(text: str, phrase: str, threshold: float) -> bool:
    return phrase_score(text, phrase) >= threshold


# ---------------------------------------------------------------- المحركات
class WakeEngine:
    name = ""
    offline = False

    def prepare(self) -> None:
        """تجهيز المحرك (تحميل نماذج...). يرفع WakeWordError عند الفشل."""

    def feed(self, raw: bytes, rate: int, rms: float) -> Optional[WakeMatch]:
        """يستقبل دفعة صوت (0.1 ثانية). يرجع WakeMatch عند سماع الكلمة."""
        raise NotImplementedError

    def reset(self) -> None:
        """يُستدعى عند استئناف الانتظار (لننسى أي صوت قديم)."""

    def close(self) -> None:
        """تحرير الموارد."""


class _VoiceGate:
    """يوفّر المعالج: لا نُغذّي Vosk بالصمت.

    نغذّيه فقط أثناء الكلام + ثانية ونصف بعده (ليُنهي Vosk الجملة)، مع آخر 0.3 ثانية
    قبل الكلام حتى لا تضيع بداية الكلمة.
    """

    HANGOVER_CHUNKS = 15
    PREROLL_CHUNKS = 3

    def __init__(self, threshold: float):
        self.threshold = threshold
        self._pre: deque[bytes] = deque(maxlen=self.PREROLL_CHUNKS)
        self._hang = 0

    def filter(self, raw: bytes, rms: float) -> tuple[list[bytes], bool]:
        """يرجع (الدفعات المطلوب تغذيتها الآن, هل انتهت الجملة وصرنا في صمت؟)."""
        if rms > self.threshold:
            chunks = list(self._pre) + [raw]
            self._pre.clear()
            self._hang = self.HANGOVER_CHUNKS
            return chunks, False
        if self._hang > 0:
            self._hang -= 1
            return [raw], self._hang == 0
        self._pre.append(raw)
        return [], False

    def reset(self) -> None:
        self._pre.clear()
        self._hang = 0


class VoskWakeEngine(WakeEngine):
    """Offline. يحتاج نموذج Vosk صغير لكل لغة في models/vosk/."""

    name = "vosk"
    offline = True

    def __init__(self, languages: list[Language], phrases: dict[str, str], sensitivity: str,
                 gate_threshold: float = 150.0):
        self._gate = _VoiceGate(gate_threshold)
        self._wanted = languages
        self._phrases = phrases
        self._threshold = SENSITIVITY_THRESHOLD.get(sensitivity, 0.80)
        self._min_conf = SENSITIVITY_MIN_CONF.get(sensitivity, 0.60)
        self._use_partial = sensitivity == "high"   # الأسرع لكن الأكثر عرضة للتنبيه الخاطئ
        self._vosk = None
        self._models: dict[str, tuple[object, str]] = {}
        self._recs: dict[str, tuple[object, str]] = {}
        self._rate = 0
        self.skipped: list[str] = []

    def prepare(self) -> None:
        try:
            import vosk
        except (ImportError, OSError) as e:
            raise WakeWordUnavailable(
                f"vosk غير متاحة: {e}",
                "مكتبة vosk غير مثبتة. شغّل: pip install -r requirements.txt",
            ) from e
        vosk.SetLogLevel(-1)
        self._vosk = vosk
        for lang in self._wanted:
            phrase = wake_phrase_for(lang.code, self._phrases)
            path = vosk_model_path(lang)
            if not phrase or path is None or not path.is_dir():
                self.skipped.append(lang.code)
                continue
            try:
                self._models[lang.code] = (vosk.Model(str(path)), phrase)
            except Exception as e:
                log.warning("تعذر تحميل نموذج %s: %s", lang.code, e)
                self.skipped.append(lang.code)
        if not self._models:
            raise WakeModelMissing("لا يوجد أي نموذج Vosk صالح للغات المختارة")
        log.info("Vosk جاهز للغات: %s (تم تخطي: %s)", list(self._models), self.skipped)

    def _grammar(self, model, phrase: str) -> Optional[str]:
        """قاموس صغير = كلمة التنبيه فقط (أدق وأخف). لو الكلمة غير موجودة في قاموس النموذج
        نرجع None فنستخدم التعرف الحر ثم المطابقة التقريبية."""
        words = phrase.lower().split()
        finder = getattr(model, "vosk_model_find_word", None)
        if finder is not None:
            try:
                missing = [w for w in words if finder(w) < 0]
            except Exception:
                missing = []
            if missing:
                log.info("كلمات غير موجودة في قاموس النموذج %s، سيتم التعرف الحر", missing)
                return None
        return json.dumps([" ".join(words), "[unk]"], ensure_ascii=False)

    def _ensure_recognizers(self) -> None:
        if self._recs:
            return
        for code, (model, phrase) in self._models.items():
            grammar = self._grammar(model, phrase)
            rec = (
                self._vosk.KaldiRecognizer(model, VOSK_RATE, grammar)
                if grammar
                else self._vosk.KaldiRecognizer(model, VOSK_RATE)
            )
            rec.SetWords(True)   # نحتاج ثقة كل كلمة لتطبيق الحساسية
            self._recs[code] = (rec, phrase)

    def _words_confident(self, result: dict, phrase: str) -> bool:
        """هل ثقة Vosk في الكلمات المطابقة للكلمة التنبيه كافية؟ (إن لم تتوفر الثقة نقبل)."""
        words = result.get("result") or []
        confs = [w.get("conf") for w in words if isinstance(w, dict) and normalize(w.get("word", ""))
                 and normalize(w.get("word", "")) in normalize(phrase)]
        confs = [c for c in confs if isinstance(c, (int, float))]
        return not confs or min(confs) >= self._min_conf

    def feed(self, raw: bytes, rate: int, rms: float) -> Optional[WakeMatch]:
        chunks, went_quiet = self._gate.filter(raw, rms)
        if not chunks:
            return None                       # صمت: لا نستهلك معالجًا
        self._ensure_recognizers()
        for chunk in chunks:
            pcm = resample_pcm16(chunk, rate, VOSK_RATE)
            for code, (rec, phrase) in self._recs.items():
                match = self._check(code, rec, phrase, pcm)
                if match is not None:
                    self._gate.reset()
                    return match
        if went_quiet:                        # انتهت الجملة: ننسى أي بقايا قبل الجملة التالية
            self._reset_recognizers()
        return None

    def _check(self, code: str, rec, phrase: str, pcm: bytes) -> Optional[WakeMatch]:
        try:
            if rec.AcceptWaveform(pcm):
                result = json.loads(rec.Result())
                text = result.get("text", "")
                confident = self._words_confident(result, phrase)
            elif self._use_partial:
                text = json.loads(rec.PartialResult()).get("partial", "")
                confident = True
            else:
                return None
        except Exception as e:
            raise WakeEngineError(f"Vosk failed: {type(e).__name__}: {e}") from e
        if text and confident and matches(text, phrase, self._threshold):
            rec.Reset()
            return WakeMatch(code, text)
        return None

    def reset(self) -> None:
        self._gate.reset()
        self._reset_recognizers()

    def _reset_recognizers(self) -> None:
        for rec, _ in self._recs.values():
            try:
                rec.Reset()
            except Exception:
                log.debug("تعذر Reset", exc_info=True)

    def close(self) -> None:
        self._recs.clear()
        self._models.clear()


class CloudWakeEngine(WakeEngine):
    """Online عبر Google: يلتقط الجمل القصيرة فقط (≤ 3 ثوانٍ) ويرسلها للتحويل ثم يطابق الكلمة.

    ⚠️ الخصوصية: كل جملة قصيرة تُسمع أثناء الانتظار تُرسل إلى Google. الجمل الطويلة (محادثات)
    لا تُرسل أبدًا. لهذا لا يعمل إلا بموافقتك الصريحة.
    """

    name = "google"
    offline = False
    MAX_UPLOAD_SECONDS = 3.2
    MIN_UPLOAD_SECONDS = 0.4
    MAX_FAILS = 3

    def __init__(self, languages: list[Language], phrases: dict[str, str], sensitivity: str,
                 min_threshold: float, stt: Optional[SpeechToText] = None):
        self._langs = [
            lang for lang in languages if wake_phrase_for(lang.code, phrases)
        ]
        self._phrases = phrases
        self._threshold = SENSITIVITY_THRESHOLD.get(sensitivity, 0.80)
        self._min_threshold = min_threshold
        self._stt = stt or SpeechToText(timeout=6.0)
        self._noise = 0.0
        self._seg: Optional[Segmenter] = None
        self._fails = 0
        self._skipping = False      # كلام طويل: نتجاهله كله حتى يسكت المتحدث
        self._quiet = 0

    def prepare(self) -> None:
        try:
            import speech_recognition  # noqa: F401
        except ImportError as e:
            raise WakeWordUnavailable(
                f"speech_recognition غير مثبتة: {e}",
                "مكتبة التعرف على الكلام غير مثبتة. شغّل: pip install -r requirements.txt",
            ) from e
        if not self._langs:
            raise WakeWordUnavailable("لا توجد لغة لها كلمة تنبيه")

    def _gate(self) -> float:
        return min(max(self._min_threshold, self._noise * 2.5), 1500.0)

    def feed(self, raw: bytes, rate: int, rms: float) -> Optional[WakeMatch]:
        if self._skipping:   # جزء من كلام طويل (محادثة): لا نرسل منه شيئًا أبدًا
            self._quiet = self._quiet + 1 if rms <= self._gate() else 0
            if self._quiet >= 6:
                self._skipping, self._quiet = False, 0
            return None
        if self._seg is None:
            self._seg = Segmenter(self._gate(), silence_chunks=6, max_chunks=40)
        seg = self._seg
        seg.threshold = self._gate()
        if not seg.started and rms <= seg.threshold:
            self._noise = rms if self._noise == 0 else 0.95 * self._noise + 0.05 * rms
        if not seg.feed(raw, rms):
            return None
        audio, self._seg = bytes(seg.audio), None
        seconds = len(audio) / (rate * 2)
        if seconds > self.MAX_UPLOAD_SECONDS:
            self._skipping, self._quiet = True, 0   # أطول من أن تكون كلمة تنبيه: لا نرسلها أبدًا
            return None
        if seconds < self.MIN_UPLOAD_SECONDS:
            return None
        return self._check(audio, rate)

    def _check(self, audio: bytes, rate: int) -> Optional[WakeMatch]:
        results = self._stt.recognize_all(audio, rate, 2, self._langs)
        offline_count = 0
        for lang, res in zip(self._langs, results):
            if isinstance(res, SpeechNoInternet):
                offline_count += 1
            elif hasattr(res, "text"):
                phrase = wake_phrase_for(lang.code, self._phrases)
                if matches(res.text, phrase, self._threshold):
                    self._fails = 0
                    return WakeMatch(lang.code, res.text)
        if offline_count == len(self._langs):
            self._fails += 1
            log.warning("كلمة التنبيه السحابية: لا يوجد إنترنت (%d)", self._fails)
            if self._fails >= self.MAX_FAILS:
                raise WakeWordNetworkError("فشل الاتصال بالإنترنت 3 مرات متتالية")
        else:
            self._fails = 0
        return None

    def reset(self) -> None:
        self._seg = None
        self._skipping, self._quiet = False, 0


def build_engine(settings: Settings) -> WakeEngine:
    """يختار المحرك: Offline (Vosk) أولاً، والسحابي فقط بموافقتك."""
    langs = [get_language(c) for c in settings.wake_languages]
    langs = [lang for lang in langs if lang and wake_phrase_for(lang.code, settings.wake_phrases)]
    if not langs:
        raise WakeWordUnavailable("لا توجد كلمة تنبيه للغات المختارة",
                                  "لا توجد كلمة تنبيه للغات المختارة. اختر لغة من قائمة كلمة التنبيه.")
    mode = settings.wake_engine
    installed = set(installed_vosk_models())
    has_models = any(lang.code in installed for lang in langs)

    if mode == "vosk" or (mode == "auto" and has_models):
        return VoskWakeEngine(langs, settings.wake_phrases, settings.wake_sensitivity,
                              gate_threshold=max(60.0, settings.speech_threshold * 0.6))

    if mode in ("google", "auto"):
        if not settings.allow_cloud_wake_word:
            raise WakeModelMissing(
                "لا نموذج Offline والتعرف السحابي غير مسموح",
                WakeModelMissing.user_message,
            )
        return CloudWakeEngine(langs, settings.wake_phrases, settings.wake_sensitivity,
                               settings.speech_threshold)
    raise WakeWordUnavailable(f"محرك غير معروف: {mode}")


# ---------------------------------------------------------------- المستمع (Thread)
class _Run:
    """أدوات التحكم الخاصة بتشغيلة واحدة (حتى لا يتداخل Thread قديم مع جديد)."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.active = threading.Event()      # set = ينتظر الكلمة | clear = متوقف مؤقتًا
        self.released = threading.Event()    # set = الميكروفون مُغلق وجاهز لغيره
        self.thread: Optional[threading.Thread] = None


class WakeWordListener:
    """ينتظر كلمة التنبيه في Thread خلفي.

    start() / stop() / pause() / resume() / is_running()

    الـCallbacks تُستدعى من الـThread الخلفي (الواجهة تحوّلها إلى Signals).
    """

    def __init__(
        self,
        settings: Settings,
        on_detect: Callable[[str, str], None],
        on_error: Callable[[str, str], None],
        on_status: Optional[Callable[[str, str], None]] = None,
        engine_factory: Optional[Callable[[], WakeEngine]] = None,
        stream_factory: Optional[Callable[[], MicrophoneStream]] = None,
    ):
        self._settings = settings
        self._on_detect = on_detect
        self._on_error = on_error
        self._on_status = on_status or (lambda status, detail: None)
        self._engine_factory = engine_factory or (lambda: build_engine(settings))
        self._stream_factory = stream_factory or (
            lambda: MicrophoneStream(device_name=settings.microphone_name)
        )
        self._run_ctx: Optional[_Run] = None
        self._thread: Optional[threading.Thread] = None    # آخر Thread تم تشغيله (حتى لو أُوقف)
        self.engine_name = ""

    # ---- واجهة عامة
    def start(self) -> None:
        if self.is_running() or self.is_thread_alive():
            return                              # لا يوجد أكثر من Listener واحد أبدًا
        if self._settings.privacy_mode:
            log.info("Wake Word not started: Privacy Mode is ON")
            return
        ctx = _Run()
        ctx.active.set()
        ctx.thread = threading.Thread(target=self._run, args=(ctx,), name="NovaWakeWord", daemon=True)
        self._run_ctx = ctx
        self._thread = ctx.thread
        ctx.thread.start()

    def stop(self, join: bool = True) -> None:
        """join=False: لا ننتظر انتهاء الـThread (للاستخدام من الواجهة حتى لا تتجمد)."""
        ctx, self._run_ctx = self._run_ctx, None
        if ctx is None:
            return
        ctx.stop.set()
        ctx.active.set()            # نوقظ الـThread إن كان متوقفًا مؤقتًا
        thread = ctx.thread
        if join and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)
            if thread.is_alive():
                log.warning("Thread كلمة التنبيه لم ينتهِ في الوقت المحدد (daemon)")

    def pause(self) -> None:
        """يوقف الانتظار مؤقتًا ويحرر الميكروفون (لا ينتظر؛ استخدم wait_released)."""
        if self._run_ctx is not None:
            self._run_ctx.active.clear()

    def resume(self) -> None:
        ctx = self._run_ctx
        if ctx is not None and self.is_running():
            ctx.released.clear()
            ctx.active.set()

    def is_running(self) -> bool:
        ctx = self._run_ctx
        return ctx is not None and ctx.thread is not None and ctx.thread.is_alive() \
            and not ctx.stop.is_set()

    def is_thread_alive(self) -> bool:
        """هل الـThread ما زال حيًا (حتى بعد stop بدون join)؟ يمنع تشغيل Listener ثانٍ فوقه."""
        return self._thread is not None and self._thread.is_alive()

    def is_paused(self) -> bool:
        ctx = self._run_ctx
        return self.is_running() and ctx is not None and not ctx.active.is_set()

    def wait_released(self, timeout: float = 2.0) -> bool:
        """يمنع التضارب: ينتظر حتى يُغلق الميكروفون (يُستدعى من Thread غير الواجهة)."""
        ctx = self._run_ctx
        if ctx is None or not self.is_running() or ctx.active.is_set():
            return True
        return ctx.released.wait(timeout)

    # ---- الـThread
    def _open_stream_with_retry(self, ctx: _Run) -> Optional[MicrophoneStream]:
        """يفتح الميكروفون، ويعيد المحاولة قليلاً لو كان مشغولاً لحظيًا (بعد انتهاء استماع مثلاً)."""
        last: Optional[Exception] = None
        for attempt in range(4):
            if ctx.stop.is_set():
                return None
            stream = self._stream_factory()
            try:
                stream.open()
                return stream
            except (MicrophoneBusyError, RecordingError) as e:
                last = e
                log.info("الميكروفون مشغول، إعادة محاولة %d/4", attempt + 1)
                # Event.wait is interruptible; a STOP must not wait for the
                # fixed retry delay before releasing the microphone thread.
                if ctx.stop.wait(0.4):
                    return None
        raise last if last is not None else RecordingError("تعذر فتح الميكروفون")

    def _run(self, ctx: _Run) -> None:
        def current() -> bool:
            return ctx is self._run_ctx    # التشغيلة القديمة لا تُبلغ الواجهة بشيء

        stream: Optional[MicrophoneStream] = None
        engine: Optional[WakeEngine] = None
        was_paused = False
        try:
            if current():
                self._on_status("loading", "")
            engine = self._engine_factory()
            engine.prepare()
            self.engine_name = engine.name
            log.info("Wake Word started (engine=%s, offline=%s)", engine.name, engine.offline)
            silent_chunks = 0
            silent_limit = int(SILENCE_WATCHDOG_SECONDS / CHUNK_SECONDS)

            while not ctx.stop.is_set():
                if not ctx.active.is_set():            # متوقف مؤقتًا
                    if stream is not None:
                        stream.close()
                        stream = None
                    was_paused = True
                    ctx.released.set()
                    ctx.active.wait(0.2)
                    continue
                if stream is None:
                    stream = self._open_stream_with_retry(ctx)
                    if stream is None:
                        break
                    silent_chunks = 0
                    if was_paused:
                        engine.reset()
                        was_paused = False
                    ctx.released.clear()
                    if current():
                        mode = "offline" if engine.offline else "online"
                        self._on_status("waiting", f"{engine.name}|{mode}")
                raw, rms = stream.read()
                if rms == 0.0:       # صمت رقمي تام: لا يحدث مع ميكروفون سليم
                    silent_chunks += 1
                    if silent_chunks >= silent_limit:
                        log.warning("Microphone disconnected (no signal for %.0f s)",
                                    SILENCE_WATCHDOG_SECONDS)
                        raise MicrophoneDisconnectedError("no signal from the microphone")
                else:
                    silent_chunks = 0
                match = engine.feed(raw, stream.sample_rate, rms)
                if match is not None and not ctx.stop.is_set():
                    log.info("Wake Word detected (language=%s)", match.language)
                    ctx.active.clear()                 # نتوقف تلقائيًا قبل إبلاغ الواجهة
                    if current():
                        self._on_detect(match.language, match.heard)
        except (WakeWordError, MicrophoneError, SpeechError) as e:
            log.warning("Wake Word error (%s): %s", type(e).__name__, e)
            if current():
                self._on_error(e.user_message, error_kind(e))
        except Exception:
            log.exception("Unexpected error in the Wake Word thread")
            if current():
                self._on_error(UNEXPECTED_MESSAGE, KIND_ENGINE)
        finally:
            if stream is not None:
                stream.close()
            if engine is not None:
                try:
                    engine.close()
                except Exception:
                    log.debug("خطأ أثناء إغلاق المحرك", exc_info=True)
            ctx.released.set()
            if current():
                self._on_status("stopped", "")
