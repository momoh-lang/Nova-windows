"""يربط نظام كلمة التنبيه (wake_word.py) بواجهة Qt عبر Signals.

الـThread الخلفي لا يلمس الواجهة؛ فقط يرسل Signals وتنفذها الواجهة في الـUI thread.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal

from app.audio.wake_word import WakeWordListener
from app.config.settings import Settings
from app.utils.logger import get_logger

log = get_logger("nova.wakectl")


class WakeWordController(QObject):
    wake_detected = Signal(str)          # كود اللغة
    loading = Signal()                   # جارٍ تجهيز المحرك
    waiting = Signal(str)                # "vosk|offline" أو "google|online"
    stopped = Signal()                   # توقف الـThread (لأي سبب)
    error_occurred = Signal(str, str)    # (رسالة جاهزة للعرض، نوع الخطأ: mic/engine/fatal)

    def __init__(self, settings: Settings, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._settings = settings
        self._listener: Optional[WakeWordListener] = None
        self._old: list[WakeWordListener] = []   # Listeners أُوقفت لكن threads لم تنتهِ بعد

    # ---- واجهة
    def _prune(self) -> None:
        self._old = [w for w in self._old if w.is_thread_alive()]

    def has_live_thread(self) -> bool:
        """هل هناك Thread قديم ما زال يملك الميكروفون؟ (يمنع تشغيل Listener ثانٍ فوقه)"""
        self._prune()
        return bool(self._old)

    def start(self) -> bool:
        """يرجع True لو بدأ فعلاً. False = ممنوع (Privacy) أو Thread قديم لم ينتهِ بعد."""
        if self.is_running():
            return True
        if self._settings.privacy_mode:
            log.info("Wake Word start blocked: Privacy Mode is ON")
            return False
        if self.has_live_thread():
            log.info("Wake Word start deferred: previous thread still alive")
            return False
        self._listener = WakeWordListener(
            self._settings,
            on_detect=lambda lang, heard: self.wake_detected.emit(lang),
            on_error=lambda message, kind: self.error_occurred.emit(message, kind),
            on_status=self._on_status,
        )
        self._listener.start()
        return True

    def stop(self, join: bool = False) -> None:
        """افتراضيًا لا ننتظر الـThread (حتى لا تتجمد الواجهة)."""
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.stop(join=join)
            if listener.is_thread_alive():
                self._old.append(listener)

    def pause(self) -> None:
        if self._listener is not None:
            self._listener.pause()

    def resume(self) -> None:
        if self._listener is not None:
            self._listener.resume()

    def is_running(self) -> bool:
        return self._listener is not None and self._listener.is_running()

    def is_paused(self) -> bool:
        return self._listener is not None and self._listener.is_paused()

    def wait_released(self, timeout: float = 2.0) -> bool:
        """يُستدعى من Thread الاستماع (ليس الواجهة) لضمان إغلاق ميكروفون كلمة التنبيه أولاً."""
        listener = self._listener
        ok = True if listener is None else listener.wait_released(timeout)
        for old in list(self._old):         # Threads قديمة قيد الإغلاق
            thread = getattr(old, "_thread", None)
            if thread is not None and thread.is_alive():
                thread.join(timeout)
        return ok

    def shutdown(self) -> None:
        self.stop(join=True)
        for old in list(self._old):
            thread = getattr(old, "_thread", None)
            if thread is not None and thread.is_alive():
                thread.join(1.0)
        self._old.clear()

    # ---- داخلي (يُستدعى من الـThread الخلفي؛ الإرسال عبر Signal آمن)
    def _on_status(self, status: str, detail: str) -> None:
        if status == "loading":
            self.loading.emit()
        elif status == "waiting":
            self.waiting.emit(detail)
        elif status == "stopped":
            self.stopped.emit()
