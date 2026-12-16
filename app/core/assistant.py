"""عقل NOVA (بدون Qt): نص ← فهم (أو توضيح) ← خطة ← تحقق مسبق ← تنفيذ آمن ← ردّ. قابل للاختبار بدون واجهة.

الواجهة تستدعي handle_text() من thread خلفي، وتمرّر دوال: confirm (حوار تأكيد)، on_state (تحديث حالة الشخصية).
لا شيء هنا يلمس Qt.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from app.ai.commands import CommandParser
from app.ai.llm_planner import LLMPlanner, LLMUnavailable
from app.ai.plan import Plan
from app.computer.backend import SystemBackend
from app.config.settings import Settings
from app.core.activity_log import ActivityLog
from app.core.executor import ConfirmFn, Executor, PlanResult
from app.game.assistant import GameAssistant
from app.memory.session import SessionMemory
from app.memory.store import PersistentMemory, handle_memory_command
from app.screen.perception import ScreenPerception
from app.security.escape_watcher import EscapeWatcher
from app.security.stop import StopController, is_stop_phrase
from app.tools.builtin import build_default_registry
from app.tools.registry import ToolContext, ToolRegistry
from app.utils.logger import get_logger
from app.utils.textnorm import is_arabic

log = get_logger("nova.assistant")
CLARIFY_TTL = 45.0          # ثوانٍ ننتظر فيها إجابة سؤال التوضيح


@dataclass
class Reply:
    text: str
    handled: bool = True        # False = الأوامر مطفأة، الواجهة تعرض النص فقط كما في Phase 3.5
    executed: bool = False
    success: bool = False
    stopped: bool = False
    needs_answer: bool = False  # سؤال توضيحي: الجملة التالية للمستخدم هي الإجابة


class AssistantCore:
    def __init__(self, settings: Settings, backend=None, registry: Optional[ToolRegistry] = None,
                 confirm: Optional[ConfirmFn] = None,
                 on_state: Optional[Callable[[str], None]] = None,
                 llm: Optional[LLMPlanner] = None,
                 activity: Optional[ActivityLog] = None,
                 escape_watcher: Optional[EscapeWatcher] = None,
                 memory: Optional[PersistentMemory] = None,
                 persona=None):
        self.settings = settings
        self.session = SessionMemory()                  # مؤقتة: تختفي بإغلاق NOVA
        try:                                            # دائمة واختيارية: لا تمنع التشغيل أبدًا
            self.memory = memory or PersistentMemory(enabled=settings.persistent_memory_enabled)
        except Exception:
            log.exception("persistent memory failed to initialise; continuing without it")
            self.memory = PersistentMemory(path=None, enabled=False)
        self.stop = StopController()
        self.activity = activity or ActivityLog()
        self.registry = registry or build_default_registry()
        self.backend = backend or SystemBackend()
        self.escape = escape_watcher if escape_watcher is not None else EscapeWatcher(
            self.stop, enabled=settings.global_escape_stop)
        self.ctx = ToolContext(self.backend, self.stop, settings, self.session,
                               screen=ScreenPerception(settings),
                               game=GameAssistant(settings, self.backend, self.stop),
                               escape_guard=self.escape.suppress)
        self.executor = Executor(self.registry, self.ctx, self.activity, confirm)
        self.parser = CommandParser(self.session)
        self.llm = llm
        self.persona = persona
        self._on_state = on_state or (lambda s: None)
        self._pending: Optional[tuple] = None          # (on_answer, expires_at)

    def set_confirm(self, fn: Optional[ConfirmFn]) -> None:
        self.executor.set_confirm(fn)

    def set_persona(self, persona) -> None:
        """Change personality metadata without rebuilding the executor or UI."""
        self.persona = persona

    def emergency_stop(self, reason: str = "button") -> None:
        """زر STOP أو الأمر الصوتي أو Esc. آمن للاستدعاء من أي thread."""
        self.stop.trigger(reason)
        self._pending = None
        self.activity.add("stop", f"STOP ({reason})")

    # ------------------------------------------------------------------
    def handle_text(self, text: str) -> Reply:
        text = (text or "").strip()
        ar = is_arabic(text)
        if is_stop_phrase(text):
            self.emergency_stop("voice")
            return Reply("تم الإيقاف 🛑" if ar else "Stopped 🛑", stopped=True)
        if not self.settings.commands_enabled:
            return Reply("", handled=False)

        self.stop.reset()
        self.session.language = "ar" if ar else "en"
        if self._pending is None:
            try:
                handled = handle_memory_command(text, self.memory, ar)
            except Exception:
                log.exception("memory command failed")
                handled = None
            if handled is not None:                     # أوامر الذاكرة محلية بالكامل؛ لا تنفيذ فلا بوابة
                return self._finish(text, Reply(handled[0], success=False))
        self._on_state("thinking")
        try:
            plan = self._next_plan(text)
            if plan.needs_clarification:
                self._pending = (plan.on_answer, time.monotonic() + CLARIFY_TTL)
                return self._finish(text, Reply(plan.question, needs_answer=True))
            if plan.reply and not plan.is_action:
                return self._finish(text, Reply(plan.reply))
            if plan.error or not plan.is_action:
                return self._finish(text, Reply(plan.error or ("لم أفهم" if ar else "I didn't understand")))

            self.session.last_plan_text = text
            self.activity.add("info", f"خطة ({plan.source}): " + " → ".join(s.tool for s in plan.steps))
            self._on_state("executing")
            self.escape.start()
            try:
                result: PlanResult = self.executor.run(plan)
            finally:
                self.escape.stop()
            summary = result.summary(len(plan.steps), ar)
            return self._finish(text, Reply(summary, executed=result.executed, success=result.success,
                                            stopped=result.stopped))
        except Exception:
            log.exception("handle_text crashed")
            return self._finish(text, Reply("حدث خطأ داخلي، راجع السجل." if ar else
                                            "Internal error, see the log."))
        finally:
            self._on_state("idle")

    # ------------------------------------------------------------------
    def _next_plan(self, text: str) -> Plan:
        """إجابة على سؤال توضيحي معلّق، أو خطة جديدة."""
        pending, self._pending = self._pending, None
        if pending is not None and time.monotonic() <= pending[1]:
            return pending[0](text)
        return self._make_plan(text)

    def _make_plan(self, text: str) -> Plan:
        low = text.lower().strip()
        if low in ("repeat", "again", "do it again", "كرر", "كررها", "اعد", "اعدها", "كمان مرة") \
                and self.session.last_plan_text:
            text = self.session.last_plan_text
        plan = self.parser.parse(text)
        if plan.is_action or plan.reply or plan.needs_clarification \
                or self.settings.ai_provider not in ("openai", "ollama"):
            return plan
        # لم يفهم المحلّل → نسأل المزود الاختياري. يبقى المحلّي يعمل Offline دائمًا.
        provider = self.settings.ai_provider
        model = (getattr(self.settings, "ollama_model", "llama3")
                 if provider == "ollama" else self.settings.ai_model)
        llm = self.llm or LLMPlanner(
            self.registry,
            model=model,
            provider_name=provider,
            provider_url=getattr(self.settings, "ollama_url", None),
            persona_instruction=getattr(self.persona, "system_prompt", ""),
        )
        if not llm.available():
            hint = "OPENAI_API_KEY في ملف .env" if self.settings.ai_provider == "openai" \
                else "شغّل Ollama محليًا وثبّت النموذج المحدد"
            plan.error = (plan.error or "") + f" (لتفعيل الفهم الحرّ: {hint})"
            return plan
        try:
            return llm.plan(text, self.session.recent_for_llm(), should_stop=self.stop.is_set)
        except LLMUnavailable as e:
            self.activity.add("fail", f"AI: {e}")
            plan.error = f"{plan.error} — {e}"
            return plan

    def _finish(self, user_text: str, reply: Reply) -> Reply:
        self.session.remember_turn(user_text, reply.text)
        return reply
