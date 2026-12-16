"""منسّق الصوت الموحّد: الميكروفون + كلمة التنبيه + الاستماع + Privacy Mode.

كل من النافذة والـTray وSettings يتكلمون مع هذا الكائن فقط، فلا يوجد تضارب:
  * ميكروفون واحد فقط مفتوح في أي لحظة (كلمة التنبيه *أو* الاستماع *أو* اختبار الميكروفون).
  * Privacy Mode يوقف كل شيء فورًا ويمنع أي فتح للميكروفون.
  * أخطاء كلمة التنبيه تُعالَج هنا: إعادة محاولة بتأخير متزايد وبحد أقصى، ثم إيقاف مع رسالة.

لا يُحفظ أي صوت. لا يوجد تنفيذ أوامر هنا (Phase 4+).
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from app.audio.interruption import InterruptReason, NullInterruptionHandler
from app.audio.mic_test_worker import MicTestWorker
from app.audio.microphone import DeviceWatcher, MicTestResult
from app.audio.voice_controller import VoiceController
from app.audio.wake_controller import WakeWordController
from app.audio.wake_word import KIND_FATAL
from app.config.languages import get_language
from app.config.settings import Settings
from app.utils.logger import get_logger

log = get_logger("nova.audio")

MAX_WAKE_RETRIES = 3
RETRY_DELAYS = (2000, 5000, 10000)       # ms، تأخير متزايد (Backoff)
STABLE_AFTER_MS = 60_000                 # بعد دقيقة استقرار نصفّر عدّاد المحاولات
RESTART_DEBOUNCE_MS = 400
START_DEFER_MS = 300
START_DEFER_MAX = 30                     # ~9 ثواني كحد أقصى لانتظار Thread قديم


class AudioManager(QObject):
    # --- للواجهة (النافذة)
    listening_started = Signal(bool)      # command_mode (بعد كلمة التنبيه؟)
    processing_started = Signal()
    text_recognized = Signal(str, str)    # (النص، كود اللغة)
    language_detected = Signal(str)       # آخر لغة تم اكتشافها
    level_changed = Signal(float)         # 0..1
    idle = Signal()                       # عدنا لحالة الراحة (انتهى أي استماع)
    notice = Signal(str, int)             # رسالة عادية (نص، مدة ms)
    problem = Signal(str, int)            # رسالة خطأ (نص، مدة ms) → حالة ERROR مؤقتًا
    wake_armed = Signal()                 # كلمة التنبيه تنتظر الآن (SLEEPING)
    wake_detected = Signal(str)           # (لغة) — الاستماع للأمر بدأ
    # --- للـTray وSettings
    status_changed = Signal(str)          # نص حالة مختصر (Tooltip)
    wake_enabled_changed = Signal(bool)
    privacy_changed = Signal(bool)
    mic_test_level = Signal(float)
    mic_test_finished = Signal(object)    # MicTestResult
    devices_changed = Signal(list)

    _devices_signal = Signal(list)        # من Thread المراقبة إلى الـUI thread

    def __init__(self, settings: Settings, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.settings = settings
        self.voice = VoiceController(settings, self)
        self.wake = WakeWordController(settings, self)
        self.interruption = NullInterruptionHandler()   # يستبدله TTS لاحقًا
        self.last_language: Optional[str] = None

        self._command_mode = False
        self._retries = 0
        self._gen = 0                      # يلغي المحاولات/البدايات المؤجلة القديمة
        self._wake_state = "off"           # off | loading | waiting | retrying | paused
        self._retry_info = ""
        self._mic_test: Optional[MicTestWorker] = None
        self._shutting_down = False

        self._stable_timer = QTimer(self)
        self._stable_timer.setSingleShot(True)
        self._stable_timer.timeout.connect(self._on_stable)
        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.timeout.connect(self._restart_now)

        v = self.voice
        v.listening_started.connect(self._on_listening_started)
        v.processing_started.connect(self._on_processing_started)
        v.text_recognized.connect(self._on_text_recognized)
        v.language_detected.connect(self._on_language_detected)
        v.listening_stopped.connect(self._on_listening_stopped)
        v.command_timeout.connect(self._on_command_timeout)
        v.error_occurred.connect(self._on_voice_error)
        v.level_changed.connect(self.level_changed)

        w = self.wake
        w.wake_detected.connect(self._on_wake_detected)
        w.loading.connect(self._on_wake_loading)
        w.waiting.connect(self._on_wake_waiting)
        w.error_occurred.connect(self._on_wake_error)
        w.stopped.connect(self._on_wake_stopped)
        # قبل فتح أي ميكروفون آخر ننتظر (داخل thread الاستماع) إغلاق ميكروفون كلمة التنبيه
        v.before_open = lambda: w.wait_released(2.0)

        self._watcher = DeviceWatcher(self._devices_signal.emit)
        self._devices_signal.connect(self._on_devices)

    # ------------------------------------------------------------ تشغيل/إيقاف عام
    def startup(self) -> None:
        """يُستدعى مرة واحدة بعد ظهور النافذة."""
        s = self.settings
        s.wake_word_enabled = bool(s.start_wake_with_nova)   # الحالة عند التشغيل تتبع الخيار
        self._watcher.start()
        if s.privacy_mode:
            log.info("Privacy Mode is ON at startup")
            self.notice.emit("Privacy Mode: ON 🔒 الميكروفون متوقف", 5000)
        elif s.wake_word_enabled:
            self._start_wake()
        self._emit_status()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._gen += 1
        # Shutdown is the one path where waiting is appropriate: do not leave
        # a device polling thread alive after the application window closes.
        self._watcher.stop(join=True)
        if self._mic_test is not None:
            self._mic_test.cancel()
            self._mic_test.wait(1500)
        self.wake.shutdown()
        self.voice.shutdown()

    # ------------------------------------------------------------ حالات للاستعلام
    def is_privacy(self) -> bool:
        return bool(self.settings.privacy_mode)

    def is_wake_enabled(self) -> bool:
        return bool(self.settings.wake_word_enabled)

    def is_wake_armed(self) -> bool:
        return self.wake.is_running() and self._wake_state == "waiting"

    def is_busy(self) -> bool:
        return self.voice.is_active() or self._mic_test is not None

    def status_text(self) -> str:
        s = self.settings
        if s.privacy_mode:
            return "Privacy Mode: ON 🔒"
        if self._wake_state == "waiting":
            return "Wake Word: ON — في الانتظار"
        if self._wake_state == "loading":
            return "Wake Word: جارٍ التجهيز..."
        if self._wake_state == "retrying":
            return f"Wake Word: إعادة المحاولة {self._retry_info}"
        if s.wake_word_enabled:
            return "Wake Word: ON"
        return "Wake Word: OFF"

    def _emit_status(self) -> None:
        self.status_changed.emit(self.status_text())

    # ------------------------------------------------------------ الاستماع اليدوي
    def toggle_listening(self) -> None:
        if self.settings.privacy_mode:
            self.notice.emit("Privacy Mode شغّال 🔒 الميكروفون متوقف.", 3500)
            return
        if self._mic_test is not None:
            self.notice.emit("اختبار الميكروفون يعمل الآن، انتظر لحظات.", 2500)
            return
        if not self.voice.is_active():
            if self.interruption.is_speaking():
                self.interruption.on_interrupt(InterruptReason.USER_CLICK)
            self._command_mode = False
            self.wake.pause()          # نحرر الميكروفون مؤقتًا
            self._wake_state_paused()
        self.voice.toggle()

    def is_listening_active(self) -> bool:
        return self.voice.is_active()

    # ------------------------------------------------------------ نهاية أي استماع
    def _finish_voice(self) -> None:
        self._command_mode = False
        self.level_changed.emit(0.0)
        if self.settings.wake_word_enabled and not self.settings.privacy_mode:
            self.wake.resume()
            if self.wake.is_running():
                self._wake_state = "waiting"
        self._emit_status()
        self.idle.emit()

    def _wake_state_paused(self) -> None:
        if self.wake.is_running():
            self._wake_state = "paused"
            self._emit_status()

    @Slot()
    def _on_listening_started(self) -> None:
        self.listening_started.emit(self._command_mode)

    @Slot()
    def _on_processing_started(self) -> None:
        self.level_changed.emit(0.0)
        self.processing_started.emit()

    @Slot(str)
    def _on_language_detected(self, code: str) -> None:
        self.last_language = code
        self.language_detected.emit(code)

    @Slot(str)
    def _on_text_recognized(self, text: str) -> None:
        # Phase 3.5: لا ننفّذ أي أمر. نعرض النص فقط.
        self._finish_voice()
        self.text_recognized.emit(text, self.last_language or "")

    @Slot()
    def _on_listening_stopped(self) -> None:
        self._finish_voice()
        self.notice.emit("تم إيقاف الاستماع.", 2500)

    @Slot()
    def _on_command_timeout(self) -> None:
        self._finish_voice()
        self.notice.emit("لم أسمع أمرًا. أعود للانتظار.", 3000)

    @Slot(str)
    def _on_voice_error(self, message: str) -> None:
        self._finish_voice()
        self.problem.emit(message, 5000)

    # ------------------------------------------------------------ كلمة التنبيه
    def set_wake_enabled(self, value: bool) -> None:
        """تشغيل/إيقاف كلمة التنبيه (من Settings أو Tray أو القائمة)."""
        value = bool(value)
        self.settings.wake_word_enabled = value
        self.settings.save()
        self.wake_enabled_changed.emit(value)
        self._gen += 1
        self._retries = 0
        if value:
            log.info("Wake Word enabled by the user")
            if self.settings.privacy_mode:
                self.notice.emit("Wake Word: ON — لكنه متوقف مؤقتًا لأن Privacy Mode شغّال 🔒", 5000)
            else:
                self._start_wake()
        else:
            log.info("Wake Word disabled by the user")
            self._stop_wake()
            if not self.voice.is_active():
                self.notice.emit("Wake Word: OFF", 2500)
                self.idle.emit()
        self._emit_status()

    def _start_wake(self, attempt: int = 0) -> None:
        s = self.settings
        if self._shutting_down or s.privacy_mode or not s.wake_word_enabled:
            return
        gen = self._gen
        self._wake_state = "loading"
        if self.wake.start():
            self._emit_status()
            if not self.voice.is_active():
                self.notice.emit("جارٍ تجهيز كلمة التنبيه...", 6000)
            return
        self._wake_state = "off"
        if self.wake.has_live_thread() and attempt < START_DEFER_MAX:
            QTimer.singleShot(START_DEFER_MS, lambda: gen == self._gen and self._start_wake(attempt + 1))

    def _stop_wake(self) -> None:
        self._stable_timer.stop()
        self._restart_timer.stop()
        self.wake.stop()
        self._wake_state = "off"

    def request_wake_restart(self) -> None:
        """بعد تغيير الإعدادات (الكلمات/الحساسية/اللغات/الميكروفون): نعيد التشغيل بتأخير قصير."""
        if self.settings.wake_word_enabled and not self.settings.privacy_mode:
            self._restart_timer.start(RESTART_DEBOUNCE_MS)

    def _restart_now(self) -> None:
        if not self.settings.wake_word_enabled or self.settings.privacy_mode:
            return
        if self.voice.is_active() or self._mic_test is not None:
            self._restart_timer.start(1000)      # ننتظر انتهاء الاستماع أولاً
            return
        self._gen += 1
        self._retries = 0
        self.wake.stop()
        log.info("Wake Word restarted (settings changed)")
        self._start_wake()

    @Slot()
    def _on_wake_loading(self) -> None:
        if self._wake_state != "paused":
            self._wake_state = "loading"
            self._emit_status()

    @Slot(str)
    def _on_wake_waiting(self, detail: str) -> None:
        self._wake_state = "waiting"
        self._stable_timer.start(STABLE_AFTER_MS)
        self._emit_status()
        if self.voice.is_active() or self._mic_test is not None:
            return
        online = detail.endswith("online")
        text = "Wake Word: ON — في انتظار كلمة التنبيه..."
        if online:
            text += "\n(سحابي: الجمل القصيرة تُرسل إلى Google)"
        self.notice.emit(text, 4500 if online else 3000)
        self.wake_armed.emit()

    @Slot()
    def _on_stable(self) -> None:
        if self._retries:
            log.info("Wake Word stable, retry counter reset")
        self._retries = 0

    @Slot(str)
    def _on_wake_detected(self, language: str) -> None:
        if self.settings.privacy_mode or self.voice.is_active() or self._mic_test is not None:
            return
        if self.interruption.is_speaking():
            self.interruption.on_interrupt(InterruptReason.WAKE_WORD)
        self._command_mode = True
        self.wake.pause()
        self._wake_state = "paused"
        self._emit_status()
        self.wake_detected.emit(language)
        if not self.voice.start(command_mode=True, hint=language):
            self._finish_voice()

    @Slot(str, str)
    def _on_wake_error(self, message: str, kind: str) -> None:
        """استرجاع الأخطاء: fatal = إيقاف. غير ذلك = إعادة محاولة بحد أقصى مع تأخير متزايد."""
        self._stable_timer.stop()
        self.wake.stop()
        self._wake_state = "off"
        if kind == KIND_FATAL or self._retries >= MAX_WAKE_RETRIES:
            reason = "غير قابل للإصلاح تلقائيًا" if kind == KIND_FATAL else \
                f"فشلت {MAX_WAKE_RETRIES} محاولات متتالية"
            log.warning("Wake Word disabled (%s): %s", reason, message)
            self.settings.wake_word_enabled = False
            self.settings.save()
            self.wake_enabled_changed.emit(False)
            self._emit_status()
            self.problem.emit(f"{message}\nتم تعطيل كلمة التنبيه.", 8000)
            return
        delay = RETRY_DELAYS[min(self._retries, len(RETRY_DELAYS) - 1)]
        self._retries += 1
        self._retry_info = f"{self._retries}/{MAX_WAKE_RETRIES}"
        self._wake_state = "retrying"
        log.info("Wake Word retry %s in %.0f s (%s)", self._retry_info, delay / 1000, message)
        self._emit_status()
        self.problem.emit(f"{message}\nإعادة المحاولة {self._retry_info}...", min(delay + 1500, 6000))
        gen = self._gen
        QTimer.singleShot(delay, lambda: gen == self._gen and self._retry_wake())

    def _retry_wake(self) -> None:
        if self.settings.wake_word_enabled and not self.settings.privacy_mode:
            self._start_wake()

    @Slot()
    def _on_wake_stopped(self) -> None:
        # توقف بدون خطأ (مثلاً بعد stop). لا نفعل شيئًا إن كنا نحن من أوقفه.
        if self._wake_state in ("waiting", "loading") and not self.wake.is_running():
            self._wake_state = "off"
            self._emit_status()

    # ------------------------------------------------------------ تغيّر الأجهزة
    @Slot(list)
    def _on_devices(self, devices: list) -> None:
        self.devices_changed.emit(devices)
        s = self.settings
        if not devices:
            self.notice.emit("Microphone: Not Available — الميكروفون غير متاح.", 4000)
            return
        # رجع ميكروفون: لو كلمة التنبيه مطلوبة ولا تعمل نبدأها فورًا
        if s.wake_word_enabled and not s.privacy_mode and not self.wake.is_running() \
                and self._wake_state in ("off", "retrying"):
            self._gen += 1
            self._retries = 0
            log.info("Microphone available again; restarting Wake Word")
            self._start_wake()

    # ------------------------------------------------------------ Privacy Mode
    def set_privacy(self, value: bool) -> None:
        value = bool(value)
        if value == self.settings.privacy_mode:
            return
        self.settings.privacy_mode = value
        self.settings.save()
        self._gen += 1
        if value:
            log.info("Privacy Mode enabled")
            if self.interruption.is_speaking():
                self.interruption.on_interrupt(InterruptReason.PRIVACY_ON)
            if self._mic_test is not None:
                self._mic_test.cancel()
            if self.voice.is_active():
                self.voice.cancel()
            self._stop_wake()
            self.level_changed.emit(0.0)
            self.notice.emit("Privacy Mode: ON 🔒 الميكروفون متوقف", 4000)
        else:
            log.info("Privacy Mode disabled")
            self.notice.emit("Privacy Mode: OFF", 2500)
            if self.settings.wake_word_enabled:
                self._retries = 0
                self._start_wake()
        self.privacy_changed.emit(value)
        self._emit_status()
        self.idle.emit()

    # ------------------------------------------------------------ اختبار الميكروفون
    def test_microphone(self) -> bool:
        """يبدأ اختبارًا لمدة 3 ثواني. يرجع False لو لم يبدأ (Privacy/مشغول)."""
        if self.settings.privacy_mode:
            self.mic_test_finished.emit(MicTestResult(
                "unavailable", detail="Privacy Mode شغّال: الميكروفون متوقف. أطفئه أولاً لاختبار الميكروفون."))
            return False
        if self._mic_test is not None or self.voice.is_active():
            return False
        self.wake.pause()
        self._wake_state_paused()
        worker = MicTestWorker(self.settings.microphone_name,
                               before_open=lambda: self.wake.wait_released(2.0), parent=self)
        worker.level.connect(self.mic_test_level)
        worker.result.connect(self._on_mic_test_result)
        worker.finished.connect(self._reap_mic_test)
        self._mic_test = worker
        log.info("Microphone test started")
        worker.start()
        return True

    def cancel_mic_test(self) -> None:
        if self._mic_test is not None:
            self._mic_test.cancel()

    @Slot(object)
    def _on_mic_test_result(self, result: MicTestResult) -> None:
        log.info("Microphone test finished: %s", result.status)
        self.mic_test_level.emit(0.0)
        self.mic_test_finished.emit(result)

    @Slot()
    def _reap_mic_test(self) -> None:
        worker, self._mic_test = self._mic_test, None
        if worker is not None:
            worker.deleteLater()
        if self.settings.wake_word_enabled and not self.settings.privacy_mode and not self.voice.is_active():
            self.wake.resume()
            if self.wake.is_running():
                self._wake_state = "waiting"
        self._emit_status()

    # ------------------------------------------------------------ معلومات
    def last_language_label(self) -> str:
        lang = get_language(self.last_language)
        return lang.label if lang is not None else "—"
