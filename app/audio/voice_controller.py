"""يربط الميكروفون + Speech-to-Text + الـThread بواجهة NOVA.

لا يلمس الواجهة مباشرة؛ فقط يرسل Signals، والنافذة هي التي تغيّر الحالة والنص.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal, Slot

from app.audio.listen_worker import ListenWorker
from app.audio.microphone import MicrophoneRecorder, NoSpeechError
from app.audio.speech_to_text import SpeechToText
from app.config.settings import Settings
from app.utils.levels import normalize_level
from app.utils.logger import get_logger

log = get_logger("nova.voice")

_DEBOUNCE_SECONDS = 0.4  # يمنع الضغط المزدوج السريع من إلغاء الاستماع بالغلط


class VoiceController(QObject):
    listening_started = Signal()
    processing_started = Signal()
    text_recognized = Signal(str)
    language_detected = Signal(str)   # كود لغة النص (يُرسل قبل text_recognized)
    listening_stopped = Signal()      # توقف بدون نتيجة (إلغاء)
    command_timeout = Signal()        # (وضع كلمة التنبيه) لم يتكلم المستخدم في المهلة
    error_occurred = Signal(str)      # رسالة جاهزة للعرض للمستخدم
    level_changed = Signal(float)     # مستوى الصوت 0..1 أثناء الاستماع

    def __init__(self, settings: Settings, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._settings = settings
        self._token = 0
        self._worker: Optional[ListenWorker] = None
        self._alive: set[ListenWorker] = set()   # threads لم تنتهِ بعد
        self._phase = "idle"                     # idle | opening | listening | processing
        self._started_at = 0.0
        self._command_mode = False
        self.last_language: Optional[str] = None
        # دالة تُنفَّذ داخل Thread الاستماع قبل فتح الميكروفون (تضبطها النافذة)
        self.before_open: Optional[Callable[[], None]] = None

    # ------------------------------------------------------------ حالة
    def is_active(self) -> bool:
        return self._worker is not None

    def is_listening(self) -> bool:
        return self._phase in ("opening", "listening")

    # ------------------------------------------------------------ أوامر
    def _mic_still_held(self) -> bool:
        """هل هناك Worker قديم (أُلغي للتو) ما زال يملك الميكروفون؟ نمنع فتح ميكروفون ثانٍ فوقه."""
        return any(w.mic_active and not w.isFinished() for w in self._alive)

    def toggle(self) -> None:
        if self._worker is None:
            if not self.start() and self._mic_still_held():
                self.error_occurred.emit("الميكروفون ما زال يُغلق من المحاولة السابقة. جرّب بعد لحظة.")
        elif time.monotonic() - self._started_at < _DEBOUNCE_SECONDS:
            return
        elif self.is_listening():
            self.finish_listening()
        else:
            self.cancel()

    def start(self, command_mode: bool = False, hint: Optional[str] = None) -> bool:
        """command_mode=True: بعد كلمة التنبيه (مهلة الأمر من الإعدادات، و hint = لغة الكلمة).

        يرجع False لو لم يبدأ (مشغول، أو Privacy Mode يمنع الميكروفون).
        """
        if self._worker is not None:
            return False
        s = self._settings
        if s.privacy_mode:
            log.info("Listening blocked: Privacy Mode is ON")
            return False
        if self._mic_still_held():
            log.warning("Listening deferred: a previous worker still holds the microphone")
            return False
        self._token += 1
        self._command_mode = command_mode
        recorder = MicrophoneRecorder(
            device_name=s.microphone_name,
            silence_seconds=s.silence_seconds,
            no_speech_timeout=s.command_timeout_seconds if command_mode else s.listen_timeout_seconds,
            max_seconds=s.max_record_seconds,
            min_threshold=s.speech_threshold,
        )
        stt = SpeechToText(
            language=s.stt_language,
            mode=s.language_mode,
            candidates=s.auto_languages,
            hint=hint,
        )
        worker = ListenWorker(self._token, recorder, stt, before_open=self.before_open)
        worker.listening.connect(self._on_listening)
        worker.processing.connect(self._on_processing)
        worker.recognized.connect(self._on_recognized)
        worker.cancelled.connect(self._on_cancelled)
        worker.timed_out.connect(self._on_timed_out)
        worker.failed.connect(self._on_failed)
        worker.level.connect(self._on_level)
        worker.finished.connect(self._reap)
        self._worker = worker
        self._alive.add(worker)
        self._phase = "opening"
        self._started_at = time.monotonic()
        log.info("بدء الاستماع (وضع اللغة=%s، أمر بعد التنبيه=%s)", s.language_mode, command_mode)
        worker.start()
        return True

    def finish_listening(self) -> None:
        """أوقف الاستماع وعالج ما سمعته (لو لم تسمع شيئًا يتم الإلغاء)."""
        if self._worker is not None and self.is_listening():
            log.info("المستخدم أوقف الاستماع")
            self._worker.finish_listening()

    def cancel(self) -> None:
        """إلغاء فوري (حتى أثناء تحويل الكلام لنص)."""
        worker, self._worker = self._worker, None
        if worker is None:
            return
        self._phase = "idle"
        log.info("تم إلغاء الاستماع")
        worker.cancel()
        self.listening_stopped.emit()

    def shutdown(self) -> None:
        """إيقاف آمن عند إغلاق البرنامج."""
        self._worker = None
        self._phase = "idle"
        for w in list(self._alive):
            w.cancel()
        for w in list(self._alive):
            if not w.wait(1500):
                log.warning("الـThread لم ينتهِ في الوقت المحدد؛ لن أُنهيه بالقوة حفاظًا على موارد الصوت")
        self._reap()

    # ------------------------------------------------------------ إشارات الـWorker
    def _is_current(self, token: int) -> bool:
        return self._worker is not None and token == self._token

    @Slot(int)
    def _on_listening(self, token: int) -> None:
        if self._is_current(token):
            self._phase = "listening"
            self.listening_started.emit()

    @Slot(int)
    def _on_processing(self, token: int) -> None:
        if self._is_current(token):
            self._phase = "processing"
            self.processing_started.emit()

    @Slot(int, str, str)
    def _on_recognized(self, token: int, text: str, language: str) -> None:
        if self._is_current(token):
            self._end()
            self.last_language = language
            self.language_detected.emit(language)
            self.text_recognized.emit(text)

    @Slot(int)
    def _on_timed_out(self, token: int) -> None:
        if self._is_current(token):
            command = self._command_mode
            self._end()
            if command:
                self.command_timeout.emit()
            else:   # الاستماع اليدوي: نفس سلوك Phase 2 (رسالة خطأ)
                self.error_occurred.emit(NoSpeechError.user_message)

    @Slot(int)
    def _on_cancelled(self, token: int) -> None:
        if self._is_current(token):
            self._end()
            self.listening_stopped.emit()

    @Slot(int, str)
    def _on_failed(self, token: int, message: str) -> None:
        if self._is_current(token):
            self._end()
            self.error_occurred.emit(message)

    @Slot(int, float)
    def _on_level(self, token: int, rms: float) -> None:
        if self._is_current(token) and self._phase == "listening":
            self.level_changed.emit(normalize_level(rms))

    @Slot()
    def _reap(self) -> None:
        for w in [w for w in self._alive if w.isFinished()]:
            self._alive.discard(w)
            w.deleteLater()

    def _end(self) -> None:
        self._worker = None
        self._phase = "idle"
