"""سجل الأدوات: كل قدرة لدى NOVA أداة مسجّلة هنا باسمها وصلاحيتها ومعاملاتها.

لإضافة قدرة جديدة: اكتب دالة ثم سجّلها بـ registry.register(Tool(...)). لا تعديل في أي مكان آخر
(الصلاحيات والأمان والتحقق المسبق وSTOP تُطبَّق تلقائيًا على كل أداة).

الحقول المهمة:
  validate       : دالة تتحقق من المعاملات قبل تنفيذ أي خطوة في الخطة (ترجع نص خطأ أو None).
  nl_callable    : False = لا يمكن استدعاؤها من أمر بلغة طبيعية (لا من المحلّل المحلي ولا من نموذج الذكاء الاصطناعي).
  interruptible  : هل يمكن لـSTOP مقاطعة الأداة أثناء عملها؟ (للتقارير الصادقة؛ لا ندّعي إلغاء ما لا يُلغى).
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


class ToolError(Exception):
    """فشل متوقع في الأداة، رسالته تُعرض للمستخدم."""


@dataclass
class ToolContext:
    backend: Any
    stop: Any                 # StopController
    settings: Any
    session: Any              # SessionMemory
    screen: Any = None        # ScreenPerception (اختياري)
    game: Any = None          # GameAssistant (اختياري)
    confirm: Optional[Callable[[str], bool]] = None   # تأكيد وقت التنفيذ (يضبطه Executor)
    escape_guard: Optional[Callable[[float], None]] = None   # يتجاهل Esc الذي نضغطه نحن


Validator = Callable[[ToolContext, Dict[str, Any]], Optional[str]]


@dataclass
class Tool:
    name: str
    description: str
    fn: Callable[..., str]
    params: Dict[str, str] = field(default_factory=dict)   # اسم → وصف/نوع
    permission: Optional[str] = None                       # مفتاح في settings.permissions
    requires: Optional[str] = None                         # ميزة إضافية في settings (مثل screen_awareness_enabled)
    validate: Optional[Validator] = None
    nl_callable: bool = True
    interruptible: bool = False
    needs_module: Optional[str] = None      # مكتبة بايثون مطلوبة (يُفحص وجودها قبل بدء الخطة)
    safe_mode_allowed: bool = False         # لا يُسمح إلا للأدوات المصنفة صراحة كآمنة

    def check_args(self, ctx: ToolContext, args: Dict[str, Any]) -> Optional[str]:
        """تحقق من شكل المعاملات (أسماء ناقصة/زائدة) ثم من قيمها. يرجع رسالة خطأ أو None."""
        try:
            inspect.signature(self.fn).bind(ctx, **args)
        except TypeError as e:
            return f"معاملات غير صالحة لـ{self.name}: {e}"
        if self.validate is not None:
            try:
                return self.validate(ctx, args)
            except Exception as e:                        # مدقق معطوب لا يجب أن يوقف النظام بصمت
                return f"تعذر التحقق من {self.name}: {type(e).__name__}"
        return None


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def names(self, nl_only: bool = False) -> List[str]:
        return sorted(n for n, t in self._tools.items() if t.nl_callable or not nl_only)

    def describe(self, nl_only: bool = True) -> str:
        """وصف مختصر للأدوات (يُرسل لنموذج الذكاء الاصطناعي). افتراضيًا بدون الأدوات غير المتاحة للغة الطبيعية."""
        lines = []
        for t in self._tools.values():
            if nl_only and not t.nl_callable:
                continue
            args = ", ".join(f"{k}: {v}" for k, v in t.params.items())
            lines.append(f"- {t.name}({args}) — {t.description}")
        return "\n".join(lines)

    def allowed_in_safe_mode(self, name: str) -> bool:
        tool = self.get(name)
        return bool(tool and tool.safe_mode_allowed)
