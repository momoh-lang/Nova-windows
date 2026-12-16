"""جسر Qt ⇄ عقل NOVA (AssistantCore). كل المنطق في الـCore (مُختبَر بدون واجهة)؛ هنا فقط threads وإشارات.

- handle_text يعمل في thread خلفي حتى لا تتجمد الواجهة.
- STOP (زر/صوت) يُنفَّذ فورًا من thread الواجهة ولا ينتظر في الطابور.
- التأكيد: thread التنفيذ ينتظر (حتى 60 ثانية) جواب حوار تظهره الواجهة. لا جواب = رفض.
"""
from __future__ import annotations

import threading
from queue import Empty, Queue
from typing import Optional

from PySide6.QtCore import QObject, Signal, Slot

from app.core.activity_log import ActivityEntry, ActivityLog
from app.core.assistant import AssistantCore, Reply
from app.core.outcome import task_outcome_of
from app.security.stop import is_stop_phrase
from app.utils.logger import get_logger
from app.persona.manager import PersonaManager
from app.voice.studio import VoiceProfileManager
from app.voice.tts import SpeechOutput

log = get_logger("nova.bridge")
CONFIRM_TIMEOUT = 60.0


class AssistantBridge(QObject):
    state_changed = Signal(str)            # thinking | executing | idle
    replied = Signal(str, bool)            # (النص، نجاح؟)
    confirm_requested = Signal(str)        # نص السؤال → الواجهة تعرض حوارًا
    activity = Signal(str)                 # سطر جديد في سجل النشاط
    speaking_started = Signal()
    speaking_finished = Signal()
    stop_triggered = Signal(str)           # أي مصدر إيقاف (زر/صوت/Esc/ركن الماوس): الواجهة تغلق الحوارات وتحدّث الحالة
    stop_unconfirmed = Signal(str)         # الإيقاف طُلب لكن الخطوة الجارية لا تُقاطَع (نقول ذلك بصدق)
    screen_capture = Signal(str)           # مؤشر مرئي: «أفحص الشاشة الآن»
    question_asked = Signal(str)           # سؤال توضيحي: الجملة التالية هي الإجابة
    task_outcome = Signal(str)             # success | failed | cancelled — فقط لخطة نُفِّذ منها شيء فعلًا (للبوابة)

    def __init__(self, settings, audio, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.personas = PersonaManager()
        self.voice_profiles = VoiceProfileManager()
        persona = self.personas.get(settings.active_persona_id) or self.personas.active()
        self.activity_log = ActivityLog()
        self.activity_log.add_listener(lambda e: self.activity.emit(e.format()))
        if not settings.voice_profile_overridden and getattr(persona, "voice_profile_id", None):
            settings.active_voice_profile_id = persona.voice_profile_id
        self.core = AssistantCore(settings, confirm=self._confirm_from_worker,
                                  on_state=self.state_changed.emit, activity=self.activity_log,
                                  persona=persona)
        self.core.stop.add_listener(self.stop_triggered.emit)
        if self.core.ctx.screen is not None:
            self.core.ctx.screen.on_capture = self.screen_capture.emit
        self.tts = SpeechOutput(settings, on_started=self.speaking_started.emit,
                                on_finished=self.speaking_finished.emit)
        audio.interruption = self.tts          # يستخدمه AudioManager للمقاطعة (النقر/كلمة التنبيه/Privacy)
        self._queue: "Queue[str]" = Queue()
        self._confirm_event = threading.Event()
        self._shutdown_event = threading.Event()
        self._confirm_answer = False
        self._busy = False
        self._worker: Optional[threading.Thread] = None
        self._ensure_worker()

    # ------------------------------------------------------------ للواجهة
    def wants(self, text: str) -> bool:
        """هل نمرّر هذا النص للمساعد؟ (الأوامر مفعّلة، أو هي عبارة إيقاف)."""
        return self.settings.commands_enabled or is_stop_phrase(text)

    def is_busy(self) -> bool:
        return self._busy

    def set_persona(self, persona_id: str) -> bool:
        persona = self.personas.get(persona_id)
        if persona is None:
            return False
        self.personas.select(persona.id)
        self.settings.active_persona_id = persona.id
        if not self.settings.voice_profile_overridden:
            self.settings.active_voice_profile_id = persona.voice_profile_id or self.settings.active_voice_profile_id
        self.settings.save()
        self.core.set_persona(persona)
        return True

    def set_voice_profile(self, profile_id: str) -> bool:
        profile = self.voice_profiles.get(profile_id)
        if profile is None:
            return False
        self.voice_profiles.select(profile.id)
        self.settings.active_voice_profile_id = profile.id
        self.settings.voice_profile_overridden = True
        self.settings.save()
        return True

    def _ensure_worker(self) -> None:
        """لو مات الـthread لأي سبب نعيد تشغيله (تعافٍ ذاتي) بدل أن يتجمد المساعد بصمت."""
        if self._shutdown_event.is_set():
            return
        if self._worker is None or not self._worker.is_alive():
            if self._worker is not None:
                log.error("assistant worker had died; restarting it")
            self._worker = threading.Thread(target=self._loop, name="nova-assistant", daemon=True)
            self._worker.start()

    def submit(self, text: str) -> None:
        if self._shutdown_event.is_set():
            return
        if is_stop_phrase(text):
            busy = self.stop_now("voice")
            self.replied.emit("طلبت الإيقاف 🛑" if busy else "لا يوجد شيء يعمل الآن.", False)
            return
        self._ensure_worker()
        self._queue.put(text)

    def _drain_queue(self) -> int:
        n = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except Empty:
                return n
            if item:
                n += 1

    def stop_now(self, reason: str = "button") -> bool:
        """يلغي المهام المنتظرة ويطلب إيقاف الجارية. يرجع هل كان هناك شيء يعمل/ينتظر.

        نوقف الخطة عند أقرب نقطة قابلة للمقاطعة؛ الخطوة الجارية غير القابلة للمقاطعة (فتح برنامج مثلًا)
        تكتمل أولًا، ونخبر المستخدم بذلك صراحةً بدل ادّعاء أنها أُلغيت."""
        was_busy = self._busy
        cancelled = self._drain_queue()
        self.core.emergency_stop(reason)
        self.tts.stop()
        self.answer_confirm(False)             # لو كان ينتظر تأكيدًا يُرفض فورًا
        if was_busy:
            threading.Timer(3.0, self._check_stop_applied).start()
        return was_busy or cancelled > 0

    def _check_stop_applied(self) -> None:
        if self._busy:
            self.stop_unconfirmed.emit("الإيقاف مطلوب، لكن الخطوة الجارية لا يمكن مقاطعتها؛ سأتوقف فور انتهائها.")

    @Slot(bool)
    def answer_confirm(self, ok: bool) -> None:
        self._confirm_answer = bool(ok)
        self._confirm_event.set()

    def shutdown(self) -> None:
        self._shutdown_event.set()
        self.core.emergency_stop("shutdown")
        self.tts.stop()
        self.answer_confirm(False)             # أخرج من انتظار حوار التأكيد
        self._queue.put("")                    # يوقظ الـthread
        worker = self._worker
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2.5)
            if worker.is_alive():
                log.warning("assistant worker did not stop before shutdown timeout")

    # ------------------------------------------------------------ داخلي
    def _confirm_from_worker(self, prompt: str, step) -> bool:
        self._confirm_event.clear()
        self._confirm_answer = False
        self.confirm_requested.emit(prompt)
        if not self._confirm_event.wait(CONFIRM_TIMEOUT):
            log.info("confirmation timed out -> declined")
            return False
        return self._confirm_answer and not self.core.stop.is_set()

    def _loop(self) -> None:
        while True:
            try:
                text = self._queue.get(timeout=1.0)
            except Empty:
                if self._shutdown_event.is_set():
                    return
                continue
            if not text:
                if self._shutdown_event.is_set() or self.core.stop.last_reason == "shutdown":
                    return
                continue
            self._busy = True
            try:
                reply: Reply = self.core.handle_text(text)
                if reply.handled:
                    self.replied.emit(reply.text, reply.success)
                    outcome = task_outcome_of(reply)
                    if outcome:
                        self.task_outcome.emit(outcome)
                    if reply.needs_answer:
                        self.question_asked.emit(reply.text)
                    if reply.text and not reply.stopped:
                        persona = self.core.persona
                        profile = self.voice_profiles.for_reply(
                            self.settings.active_voice_profile_id,
                            getattr(persona, "voice_profile_id", None),
                        )
                        self.tts.speak(reply.text, voice_profile=profile)
                else:
                    self.replied.emit("", False)
            except BaseException:               # لا يموت الـthread أبدًا بصمت
                log.exception("assistant worker crashed")
                self.replied.emit("حدث خطأ داخلي، راجع السجل.", False)
            finally:
                self._busy = False
