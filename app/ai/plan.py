"""نموذج الخطة: قائمة خطوات، كل خطوة = أداة + معاملات. نفس الشكل للمحلّل المحلي ولنموذج الذكاء الاصطناعي."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

NL_SOURCES = ("rules", "llm")      # مصادر لغة طبيعية: لا تستطيع استدعاء أدوات nl_callable=False


@dataclass
class Step:
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)
    text: str = ""            # وصف بشري للخطوة (للسجل)


@dataclass
class Plan:
    steps: List[Step] = field(default_factory=list)
    reply: Optional[str] = None     # رد محادثة بدون تنفيذ (تحية، سؤال...)
    error: Optional[str] = None     # لم أفهم / غير مدعوم
    source: str = "rules"           # rules | llm | api (api = استدعاء برمجي مباشر من الكود، ليس من كلام المستخدم)
    question: Optional[str] = None  # سؤال توضيحي للمستخدم (لا يُنفَّذ شيء حتى يجيب)
    on_answer: Optional[Callable[[str], "Plan"]] = None   # كيف نكمل بعد إجابة المستخدم

    @property
    def is_action(self) -> bool:
        return bool(self.steps)

    @property
    def needs_clarification(self) -> bool:
        return self.question is not None and self.on_answer is not None
