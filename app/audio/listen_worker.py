"""Thread يسجّل الصوت ويحوّله إلى نص بعيدًا عن واجهة NOVA (حتى لا تتجمد)."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal

from app.audio.microphone import (
    MicrophoneError,
    MicrophoneRecorder,
    NoSpeechError,
    RecordingCancelled,
)
from app.audio.speech_to_text import SpeechError, SpeechToText
from app.utils.logger import get_logger

log = get_logger("nova.listen")

UNEXPECTED_MESSAGE = "حدث خطأ غير متوقع أثناء الاستماع."


class ListenWorker(QThread):
    """يعمل مرة واحدة: تسجيل جملة ثم تحويلها لنص ثم ينتهي.

    كل الإشارات تحمل token عشان نتجاهل أي worker قديم تم إلغاؤه.
    """

    listening = Signal(int)              # الميكروفون اتفتح فعلاً
    processing = Signal(int)             # بدأ تحويل الكلام لنص
    recognized = Signal(int, str, str)   # (token, النص النهائي, كود اللغة)
    cancelled = Signal(int)              # المستخدم أوقف الاستماع بدون نتيجة
    timed_out = Signal(int)              # لم يتكلم المستخدم في المهلة
    failed = Signal(int, str)            # رسالة خطأ جاهزة للعرض
    level = Signal(int, float)           # (token, RMS) لمؤشر مستوى الصوت (في الذاكرة فقط)

    def __init__(
        self,
        token: int,
        recorder: MicrophoneRecorder,
        stt: SpeechToText,
        before_open: Optional[Callable[[], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.token = token
        self._recorder = recorder
        self._stt = stt
        self._before_open = before_open
        self._discard = False
        self._mic_active = False          # True من بدء التشغيل حتى انتهاء التسجيل (الميكروفون محجوز)

    # ---- تُستدعى من الـUI thread
    def finish_listening(self) -> None:
        """أوقف التسجيل الآن، وعالج ما سمعته (لو سمعت كلام)."""
        self._recorder.stop()

    @property
    def mic_active(self) -> bool:
        """هل هذا الـWorker ما زال يفتح/يسجّل من الميكروفون؟ (لمنع Worker ثانٍ من فتحه فوقه)"""
        return self._mic_active

    def cancel(self) -> None:
        """ألغِ كل شيء وتجاهل النتيجة."""
        self._discard = True
        self._recorder.cancel()

    # ---- داخل الـThread
    def run(self) -> None:
        t = self.token
        self._mic_active = True
        try:
            if self._before_open is not None:
                try:
                    self._before_open()      # مثل: انتظار إغلاق ميكروفون كلمة التنبيه
                except Exception:
                    log.exception("خطأ في before_open")
            if self._discard:
                self.cancelled.emit(t)
                return
            audio = self._recorder.record_phrase(
                on_listening=lambda: self.listening.emit(t),
                on_level=lambda rms: self.level.emit(t, float(rms)),
            )
            if self._discard:
                self.cancelled.emit(t)
                return
            self._mic_active = False          # التسجيل انتهى: الميكروفون حُرّر، والباقي تحويل كلام فقط
            self.processing.emit(t)
            result = self._stt.transcribe_detailed(audio.pcm, audio.sample_rate, audio.sample_width)
            if self._discard:
                self.cancelled.emit(t)
                return
            self.recognized.emit(t, result.text, result.language)
        except RecordingCancelled:
            self.cancelled.emit(t)
        except NoSpeechError:
            log.info("انتهت مهلة الانتظار بدون كلام")
            if self._discard:
                self.cancelled.emit(t)
            else:
                self.timed_out.emit(t)
        except (MicrophoneError, SpeechError) as e:
            log.warning("فشل الاستماع (%s): %s", type(e).__name__, e)
            if self._discard:
                self.cancelled.emit(t)
            else:
                self.failed.emit(t, e.user_message)
        except Exception:
            log.exception("خطأ غير متوقع داخل ListenWorker")
            if self._discard:
                self.cancelled.emit(t)
            else:
                self.failed.emit(t, UNEXPECTED_MESSAGE)
        finally:
            self._mic_active = False
