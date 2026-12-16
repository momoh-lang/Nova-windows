"""تحويل الصوت إلى نص (Speech-to-Text) مع دعم عدة لغات واكتشاف اللغة تلقائيًا.

يستخدم مكتبة SpeechRecognition مع خدمة Google Web Speech المجانية.
⚠️ الخدمة تحتاج إنترنت: مقطع الصوت القصير يُرسل إلى خوادم Google للتحويل.
في وضع Auto Detect يُرسل نفس المقطع عدة مرات (مرة لكل لغة مرشحة، 2 افتراضيًا).
لا يوجد API Key في الكود (المفتاح الافتراضي المجاني الخاص بالمكتبة).

اللغات تأتي كلها من app/config/languages.py. إضافة لغة لا تحتاج تعديل هذا الملف.
الملف لا يعتمد على Qt، ويمكن لاحقًا استبدال المحرّك بآخر (مثل Whisper المحلي)
بتغيير SpeechToText فقط.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Optional, Sequence

from app.audio.language_detection import Candidate, pick_best
from app.config.languages import DEFAULT_LANGUAGE, Language, get_language
from app.utils.logger import get_logger

log = get_logger("nova.stt")


# ---------------------------------------------------------------- الأخطاء
class SpeechError(Exception):
    user_message = "فشل تحويل الكلام إلى نص."

    def __init__(self, detail: str = ""):
        super().__init__(detail or self.user_message)


class SpeechLibraryMissing(SpeechError):
    user_message = "مكتبة التعرف على الكلام غير مثبتة. شغّل: pip install -r requirements.txt"


class SpeechNotUnderstood(SpeechError):
    user_message = "لم أفهم الكلام."


class SpeechNoInternet(SpeechError):
    user_message = "لا يوجد اتصال بالإنترنت، والتعرف على الكلام يحتاجه."


class SpeechServiceError(SpeechError):
    user_message = "فشل تحويل الكلام إلى نص."


class UnsupportedLanguage(SpeechError):
    user_message = "اللغة المختارة غير مدعومة."


def _import_sr():
    try:
        import speech_recognition as sr
    except ImportError as e:
        raise SpeechLibraryMissing(f"speech_recognition غير مثبتة: {e}") from e
    return sr


@dataclass
class Transcription:
    text: str
    language: str            # كود اللغة داخل NOVA (مثل "ar")
    confidence: float
    auto_detected: bool = False


# ---------------------------------------------------------------- المحوّل
class SpeechToText:
    def __init__(
        self,
        language: str = DEFAULT_LANGUAGE,
        timeout: float = 15.0,
        mode: str = "manual",
        candidates: Optional[Sequence[str]] = None,
        hint: Optional[str] = None,
    ):
        """mode="manual": لغة واحدة (language). mode="auto": اختيار من candidates.

        hint = لغة مفضّلة (مثل لغة كلمة التنبيه التي سُمعت).
        """
        self.language = language
        self.timeout = timeout
        self.mode = mode if mode in ("manual", "auto") else "manual"
        self.candidates = list(candidates or [])
        self.hint = hint

    @property
    def language_code(self) -> str:
        """كود Google للغة اليدوية (للتوافق مع Phase 2)."""
        lang = get_language(self.language)
        if lang is None:
            raise UnsupportedLanguage(f"لغة غير معروفة: {self.language}")
        return lang.stt_code

    # ---- واجهة Phase 2 (نص فقط)
    def transcribe(self, pcm: bytes, sample_rate: int, sample_width: int = 2) -> str:
        return self.transcribe_detailed(pcm, sample_rate, sample_width).text

    # ---- Phase 3 (نص + لغة)
    def transcribe_detailed(self, pcm: bytes, sample_rate: int, sample_width: int = 2) -> Transcription:
        """يحوّل صوت PCM (16-bit, mono) إلى نص ولغته. يرفع SpeechError عند أي مشكلة."""
        sr = _import_sr()
        if not pcm:
            raise SpeechNotUnderstood("لا يوجد صوت")

        langs = self._languages_to_try()
        if len(langs) == 1:
            text, conf = self._recognize(sr, pcm, sample_rate, sample_width, langs[0])
            return self._finish(text, conf, langs[0], auto=False)

        # اكتشاف تلقائي: نفس الصوت لكل لغة مرشحة بالتوازي ثم نختار الأفضل
        results = self.recognize_all(pcm, sample_rate, sample_width, langs)
        ok = [r for r in results if isinstance(r, Candidate)]
        if not ok:
            errors = [r for r in results if isinstance(r, Exception)]
            for kind in (SpeechNoInternet, SpeechServiceError, UnsupportedLanguage):
                for e in errors:
                    if isinstance(e, kind):
                        raise e
            raise SpeechNotUnderstood("لا لغة مرشحة فهمت الكلام")
        best = pick_best(ok, self.hint)
        log.info("اكتشاف اللغة: %s من بين %s", best.language.code, [c.language.code for c in ok])
        return self._finish(best.text, best.confidence, best.language, auto=True)

    def recognize_all(
        self, pcm: bytes, sample_rate: int, sample_width: int, langs: Sequence[Language]
    ) -> list:
        """يرسل نفس الصوت لكل لغة بالتوازي. يرجع قائمة بنفس الترتيب:
        Candidate عند النجاح أو SpeechError عند الفشل (لا يرفع استثناءً)."""
        sr = _import_sr()
        with ThreadPoolExecutor(max_workers=max(1, len(langs))) as pool:
            futures = [
                pool.submit(self._recognize_safe, sr, pcm, sample_rate, sample_width, lang)
                for lang in langs
            ]
            raw = [f.result() for f in futures]
        return [
            r if isinstance(r, Exception) else Candidate(lang, r[0], r[1])
            for lang, r in zip(langs, raw)
        ]

    # ---- داخلي
    def _languages_to_try(self) -> list[Language]:
        if self.mode == "auto":
            codes: list[str] = []
            for c in ([self.hint] if self.hint else []) + self.candidates:
                if c and c not in codes:
                    codes.append(c)
            langs = [get_language(c) for c in codes]
            langs = [lang for lang in langs if lang is not None]
            if langs:
                return langs
        lang = get_language(self.language)
        if lang is None:
            raise UnsupportedLanguage(f"لغة غير معروفة: {self.language}")
        return [lang]

    def _recognize_safe(self, sr, pcm, rate, width, lang: Language):
        try:
            return self._recognize(sr, pcm, rate, width, lang)
        except SpeechError as e:
            return e
        except Exception as e:  # لا نترك أي استثناء يهرب من الـThread
            return SpeechServiceError(f"{type(e).__name__}: {e}")

    def _recognize(self, sr, pcm: bytes, rate: int, width: int, lang: Language) -> tuple[str, float]:
        recognizer = sr.Recognizer()
        recognizer.operation_timeout = self.timeout
        audio = sr.AudioData(pcm, rate, width)
        try:
            result = recognizer.recognize_google(audio, language=lang.stt_code, with_confidence=True)
        except sr.UnknownValueError as e:
            raise SpeechNotUnderstood(f"Google لم يتعرف على كلام ({lang.code})") from e
        except sr.RequestError as e:
            msg = str(e).lower()
            if "connection failed" in msg or "timed out" in msg or "timeout" in msg:
                raise SpeechNoInternet(str(e)) from e
            raise SpeechServiceError(str(e)) from e
        except OSError as e:  # socket.timeout / انقطاع الشبكة
            raise SpeechNoInternet(f"{type(e).__name__}: {e}") from e
        except Exception as e:
            raise SpeechServiceError(f"{type(e).__name__}: {e}") from e

        text, conf = result if isinstance(result, tuple) else (result, 0.5)
        text = (text or "").strip()
        if not text:
            raise SpeechNotUnderstood(f"نتيجة فارغة ({lang.code})")
        return text, float(conf)

    @staticmethod
    def _finish(text: str, conf: float, lang: Language, auto: bool) -> Transcription:
        if not text:
            raise SpeechNotUnderstood("نتيجة فارغة")
        log.info("تم التعرف على الكلام (%d حرف، لغة %s)", len(text), lang.stt_code)
        return Transcription(text, lang.code, conf, auto)
