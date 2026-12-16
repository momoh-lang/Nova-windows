"""منفّذ الخطط. الترتيب (مهم):

  1. Preflight: نتحقق من **الخطة كلها** قبل تنفيذ أي خطوة:
       الأداة موجودة ← مسموحة للغة الطبيعية ← الميزة مفعّلة ← الصلاحية ← المكتبات المطلوبة
       ← صحة المعاملات ← تصنيف الأمان (BLOCKED مرفوض دائمًا).
     أي خطوة غير صالحة أو غير آمنة = **لا نبدأ بشيء** (لا تنفيذ جزئي).
  2. التأكيدات: كل الخطوات الخطرة تُؤكَّد مقدمًا؛ رفض واحدة يلغي الخطة كلها قبل أن تبدأ.
  3. التنفيذ خطوة خطوة مع فحص STOP. فشل خطوة وقت التنفيذ (مثل: برنامج غير مفتوح) يوقف ما بعدها.

التقرير صادق: لا نقول «ألغيت» عن شيء اكتمل فعلًا (الأدوات غير القابلة للمقاطعة تُذكر صراحة).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional

from app.ai.plan import NL_SOURCES, Plan, Step
from app.core.activity_log import ActivityLog
from app.security.safety import Risk, classify
from app.security.stop import StopController, StopRequested
from app.tools.registry import ToolContext, ToolError, ToolRegistry
from app.utils.logger import get_logger

log = get_logger("nova.executor")

# confirm(prompt, step) -> bool . يُنفَّذ من thread التنفيذ؛ الواجهة تعرض حوارًا وتنتظر الجواب.
ConfirmFn = Callable[[str, Optional[Step]], bool]
MAX_PLAN_STEPS = 12

PERMISSION_LABELS = {
    "open_apps": "فتح البرامج", "close_apps": "إغلاق البرامج", "web": "الويب",
    "files": "الملفات", "delete_files": "حذف الملفات", "keyboard": "الكيبورد",
    "mouse": "الماوس", "windows": "النوافذ", "screenshots": "لقطات الشاشة",
    "system_commands": "أوامر النظام",
}
FEATURE_LABELS = {
    "screen_awareness_enabled": "Screen Awareness", "game_assistant_enabled": "Game Assistant",
}


@dataclass
class StepResult:
    step: Step
    status: str          # ok | failed | denied | blocked | invalid | declined | stopped
    message: str = ""
    uninterruptible_finished: bool = False   # اكتملت رغم طلب STOP لأنها لا تُقاطَع


@dataclass
class PlanResult:
    results: List[StepResult] = field(default_factory=list)
    total_steps: int = 0
    started: bool = False        # هل نُفِّذت أي خطوة فعلًا؟

    @property
    def success(self) -> bool:
        return (self.started and bool(self.results) and len(self.results) == self.total_steps
                and all(r.status == "ok" for r in self.results) and not self.stopped)

    @property
    def stopped(self) -> bool:
        return any(r.status == "stopped" for r in self.results)

    @property
    def executed(self) -> bool:
        return self.started

    def summary(self, total_steps: Optional[int] = None, arabic: bool = True) -> str:
        total = total_steps if total_steps is not None else self.total_steps
        done = [r for r in self.results if r.status == "ok"]
        bad = next((r for r in self.results if r.status != "ok"), None)
        L = (lambda ar, en: ar if arabic else en)
        late_note = next((r for r in self.results if r.uninterruptible_finished), None)
        if self.success:
            body = "؛ ".join(r.message for r in done)
            text = L(f"تم ✅ {body}", f"Done ✅ {body}")
            if late_note is not None:
                text += L(" (وصل الإيقاف بعد اكتمال الخطوة الأخيرة، فلم يُلغَ شيء)",
                          " (Stop arrived after the last step had already completed; nothing was cancelled)")
            return text
        parts = []
        if self.stopped and not self.started:
            return L("تم الإيقاف 🛑 قبل أن أبدأ، ولم أنفّذ شيئًا.", "Stopped 🛑 before I started; nothing was executed.")
        if bad is not None and not self.started:
            # لم نبدأ: نقول ذلك صراحة حتى لا يظن المستخدم أن شيئًا حدث
            reasons = " | ".join(r.message for r in self.results)
            return L(f"لم أنفّذ شيئًا. {reasons}", f"Nothing was executed. {reasons}")
        if done:
            parts.append(L(f"نُفِّذ {len(done)} من {total}: ", f"Executed {len(done)} of {total}: ")
                         + "؛ ".join(r.message for r in done))
        if bad is not None:
            if bad.status == "stopped":
                parts.append(L("تم الإيقاف 🛑 ولم أنفّذ بقية الخطوات.", "Stopped 🛑 the remaining steps were not run."))
            else:
                parts.append(L("توقفت: ", "Stopped: ") + bad.message)
        late = next((r for r in self.results if r.uninterruptible_finished), None)
        if late is not None:
            parts.append(L(f"ملاحظة: الخطوة «{late.step.tool}» لا يمكن مقاطعتها وقد اكتملت قبل أن يصلها الإيقاف.",
                           f"Note: step “{late.step.tool}” cannot be interrupted and had already completed."))
        return " | ".join(parts) or L("لم يُنفَّذ شيء", "Nothing was done")


@dataclass
class Issue:
    index: int
    status: str      # denied | blocked | invalid | failed
    message: str
    permission: str = ""   # للرفض بسبب صلاحية مطفأة: اسمها (يمكن طلب تفعيلها بموافقة المستخدم)


@dataclass
class Preflight:
    issues: List[Issue] = field(default_factory=list)
    confirmations: List[tuple] = field(default_factory=list)   # (index, Step, reason)

    @property
    def ok(self) -> bool:
        return not self.issues


class Executor:
    def __init__(self, registry: ToolRegistry, ctx: ToolContext, activity: ActivityLog,
                 confirm: Optional[ConfirmFn] = None):
        self.registry = registry
        self.ctx = ctx
        self.activity = activity
        self.confirm = confirm          # None = كل ما يحتاج تأكيدًا يُرفض
        self.ctx.confirm = lambda prompt: self._ask(prompt, None)   # تأكيدات وقت التنفيذ (مثل نافذة طرفية)

    def set_confirm(self, fn: Optional[ConfirmFn]) -> None:
        self.confirm = fn

    def _ask(self, prompt: str, step: Optional[Step]) -> bool:
        if self.confirm is None:
            return False
        try:
            return bool(self.confirm(prompt, step)) and not self.ctx.stop.is_set()
        except Exception:
            log.exception("confirm callback failed")
            return False

    # ------------------------------------------------------------------ طلب تفعيل صلاحية عند الحاجة
    GRANTABLE = ("close_apps", "windows", "screenshots", "keyboard", "mouse")

    def _offer_permissions(self, pf: "Preflight", plan: Plan) -> set[tuple[int, str]]:
        """يطلب موافقة مؤقتة لكل خطوة محددة ولا يغيّر الإعدادات المحفوظة."""
        approved: set[tuple[int, str]] = set()
        if self.confirm is None or not pf.issues:
            return approved
        for issue in pf.issues:
            if issue.status != "denied" or issue.permission not in self.GRANTABLE:
                return set()
            step = plan.steps[issue.index]
            label = PERMISSION_LABELS.get(issue.permission, issue.permission)
            prompt = (f"هذه الخطوة المحددة تحتاج صلاحية «{label}».\n"
                      f"الأداة: {step.tool}\nالطلب: {step.text or step.tool}\n"
                      "هل تسمح بهذه الخطوة فقط دون حفظ الصلاحية؟")
            self.activity.audit("permission_request", "pending", step.tool, label)
            if not self._ask(prompt, step):
                self.activity.audit("permission_request", "denied", step.tool, label)
                return set()
            approved.add((issue.index, issue.permission))
            self.activity.audit("permission_request", "approved_once", step.tool, label)
        return approved

    # ------------------------------------------------------------------ Preflight
    def preflight(self, plan: Plan, approved_permissions=frozenset()) -> Preflight:
        pf = Preflight()
        settings = self.ctx.settings
        if len(plan.steps) > MAX_PLAN_STEPS:
            pf.issues.append(Issue(0, "invalid", f"الخطة أطول من {MAX_PLAN_STEPS} خطوة"))
            return pf
        has_module = getattr(self.ctx.backend, "module_available", None)
        for i, step in enumerate(plan.steps):
            tool = self.registry.get(step.tool)
            if tool is None:
                pf.issues.append(Issue(i, "invalid", f"أداة غير معروفة: {step.tool}"))
                continue
            if getattr(settings, "safe_mode", False) and not self.registry.allowed_in_safe_mode(step.tool):
                pf.issues.append(Issue(i, "blocked", f"Safe Mode يمنع الأداة «{step.tool}»"))
                continue
            if plan.source in NL_SOURCES and not tool.nl_callable:
                pf.issues.append(Issue(i, "blocked", f"«{step.tool}» غير متاحة من الأوامر النصية/الصوتية"))
                continue
            if tool.requires and not getattr(settings, tool.requires, False):
                label = FEATURE_LABELS.get(tool.requires, tool.requires)
                pf.issues.append(Issue(i, "denied", f"الميزة «{label}» مطفأة في الإعدادات"))
                continue
            if tool.permission and not settings.permissions.get(tool.permission, False) \
                    and (i, tool.permission) not in approved_permissions:
                label = PERMISSION_LABELS.get(tool.permission, tool.permission)
                pf.issues.append(Issue(i, "denied", f"صلاحية «{label}» غير مفعّلة. فعّلها من الإعدادات إذا أردت.", tool.permission))
                continue
            if tool.needs_module and has_module is not None and has_module(tool.needs_module) is False:
                pip = {"PIL": "pillow"}.get(tool.needs_module, tool.needs_module)
                pf.issues.append(Issue(i, "invalid", f"المكتبة {pip} غير مثبتة. شغّل: pip install {pip}"))
                continue
            err = tool.check_args(self.ctx, step.args)
            if err:
                pf.issues.append(Issue(i, "invalid", err))
                continue
            decision = classify(step.tool, step.args)
            if decision.risk == Risk.BLOCKED:
                pf.issues.append(Issue(i, "blocked", f"مرفوض: {decision.reason}"))
            elif decision.risk == Risk.CONFIRM:
                pf.confirmations.append((i, step, decision.reason))
        return pf

    # ------------------------------------------------------------------ Run
    def run(self, plan: Plan) -> PlanResult:
        out = PlanResult(total_steps=len(plan.steps))
        stop = self.ctx.stop
        if not plan.steps:
            return out
        try:
            stop.check()
        except StopRequested:
            out.results.append(StepResult(plan.steps[0], "stopped", "أوقفتَني"))
            self.activity.add("stop", "تم الإيقاف قبل البدء")
            return out

        pf = self.preflight(plan)
        if not pf.ok and plan.source == "rules":
            approved = self._offer_permissions(pf, plan)
            if approved:
                pf = self.preflight(plan, approved)
        if not pf.ok:
            for issue in pf.issues[:4]:
                out.results.append(StepResult(plan.steps[issue.index] if plan.steps else Step("?"),
                                              issue.status, issue.message))
                self.activity.add("blocked", f"خطوة {issue.index + 1}: {issue.message}")
                self.activity.audit("preflight", issue.status, plan.steps[issue.index].tool, issue.message)
            self.activity.add("info", "لم تُنفَّذ أي خطوة (فشل التحقق المسبق من الخطة)")
            return out

        # كل التأكيدات مقدمًا، قبل تنفيذ أي شيء
        for idx, step, reason in pf.confirmations:
            self.activity.add("confirm", f"طلب تأكيد: {step.tool} — {reason}")
            if not self._ask(f"{reason}\n{step.text or step.tool}", step):
                out.results.append(StepResult(step, "declined", "لم يتم التأكيد، لم أنفّذ شيئًا"))
                self.activity.add("blocked", f"{step.tool}: المستخدم لم يؤكد؛ أُلغيت الخطة كلها")
                return out

        for pos, step in enumerate(plan.steps):
            tool = self.registry.get(step.tool)
            self.activity.add("step", self._describe(step))
            try:
                stop.check()
                out.started = True
                msg = tool.fn(self.ctx, **step.args)
            except StopRequested:
                out.results.append(StepResult(step, "stopped", "أوقفتَني"))
                self.activity.add("stop", "تم الإيقاف أثناء: " + step.tool)
                break
            except ToolError as e:
                out.results.append(StepResult(step, "failed", str(e)))
                self.activity.add("fail", f"{step.tool}: {e}")
                break
            except TypeError as e:           # لا يُفترض بعد preflight، لكن لا نبتلع الخطأ بصمت
                out.results.append(StepResult(step, "failed", f"معاملات غير صالحة لـ{step.tool}"))
                self.activity.add("fail", f"{step.tool}: bad args ({e})")
                break
            except Exception as e:
                log.exception("tool crashed: %s", step.tool)
                out.results.append(StepResult(step, "failed", f"خطأ غير متوقع في {step.tool}"))
                self.activity.add("fail", f"{step.tool}: {type(e).__name__}")
                break
            late = stop.is_set() and not tool.interruptible
            out.results.append(StepResult(step, "ok", msg, uninterruptible_finished=late))
            self.activity.add("ok", msg if self._log_details() else self._generic_ok(step))
            if stop.is_set() and pos + 1 < len(plan.steps):   # STOP وصل ويوجد خطوات متبقية: لا نكملها
                out.results.append(StepResult(plan.steps[pos + 1], "stopped", "أوقفتَني"))
                self.activity.add("stop", "تم الإيقاف بعد: " + step.tool)
                break
        return out

    # ------------------------------------------------------------------ السجل (بدون محتوى خاص)
    def _log_details(self) -> bool:
        return bool(getattr(self.ctx.settings, "log_command_details", False))

    @staticmethod
    def _generic_ok(step: Step) -> str:
        return f"{step.tool} ✓"

    def _describe(self, step: Step) -> str:
        """وصف الخطوة للسجل. افتراضيًا لا نكتب نص البحث/الروابط/المسارات/ما يُكتب (خصوصية)."""
        a = dict(step.args)
        if self._log_details() and step.tool != "type_text":
            return f"{step.tool} {a}"
        safe = {}
        for k, v in a.items():
            if step.tool in ("open_app", "close_app", "switch_window") and k in ("name", "title"):
                safe[k] = v                                   # أسماء برامج معروفة: غير حساسة
            elif k in ("x", "y", "clicks", "button", "amount", "seconds", "engine"):
                safe[k] = v
            elif isinstance(v, str):
                safe[k] = f"<{len(v)} chars>"
            else:
                safe[k] = "<…>"
        return f"{step.tool} {safe}"
