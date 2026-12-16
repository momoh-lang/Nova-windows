"""ذاكرة الجلسة: سياق المهمة الحالية فقط (في الذاكرة، لا تُحفظ على القرص)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Turn:
    user: str
    reply: str


@dataclass
class SessionMemory:
    max_turns: int = 12
    turns: List[Turn] = field(default_factory=list)
    last_app: Optional[str] = None       # آخر برنامج فتحته NOVA ("اقفلها" = هذا)
    last_url: Optional[str] = None
    last_path: Optional[str] = None
    last_plan_text: Optional[str] = None  # لـ"كرر ما فعلته"
    language: str = "ar"

    def remember_turn(self, user: str, reply: str) -> None:
        self.turns.append(Turn(user, reply))
        del self.turns[:-self.max_turns]

    def clear(self) -> None:
        self.turns.clear()
        self.last_app = self.last_url = self.last_path = self.last_plan_text = None

    def recent_for_llm(self, n: int = 6) -> List[dict]:
        out: List[dict] = []
        for t in self.turns[-n:]:
            out.append({"role": "user", "content": t.user})
            out.append({"role": "assistant", "content": t.reply})
        return out
