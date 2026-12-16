"""الإيقاف الطارئ (Emergency STOP): زر + أمر صوتي. يوقف أي خطة تنفيذ فورًا.

أي أداة تعمل لفترة (كتابة نص طويل، انتظار...) تستدعي stop.check() بين الخطوات الصغيرة.
"""
from __future__ import annotations

import re
import threading
from typing import Callable, List


class StopRequested(Exception):
    """يُرفع داخل التنفيذ عند الضغط على STOP."""


# عبارات الإيقاف (عربي/إنجليزي/عامية). نطابق الجملة كلها قصيرة، لا كلمة داخل جملة طويلة.
_STOP_WORDS = (
    "stop", "stop it", "stop now", "emergency stop", "halt", "cancel", "abort", "freeze",
    "nova stop", "stop nova", "hey nova stop",
    "وقف", "قف", "توقف", "توقفي", "وقفي", "بس", "كفاية", "الغي", "إلغاء", "الغاء",
    "نوفا وقف", "نوفا توقف", "يا نوفا وقف", "يا نوفا توقف", "نوفا بس", "وقف يا نوفا",
)
_NORMALIZE = re.compile(r"[^\w\s]", re.UNICODE)


def is_stop_phrase(text: str) -> bool:
    cleaned = _NORMALIZE.sub(" ", (text or "").lower()).split()
    if not cleaned or len(cleaned) > 4:
        return False
    return " ".join(cleaned) in _STOP_WORDS


class StopController:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._listeners: List[Callable[[str], None]] = []
        self.last_reason = ""

    def add_listener(self, fn: Callable[[str], None]) -> None:
        self._listeners.append(fn)

    def trigger(self, reason: str = "user") -> None:
        self.last_reason = reason
        self._event.set()
        for fn in list(self._listeners):
            try:
                fn(reason)
            except Exception:
                pass

    def reset(self) -> None:
        self._event.clear()

    def is_set(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise StopRequested(self.last_reason or "stop")

    def wait(self, seconds: float) -> None:
        """نوم قابل للمقاطعة: يرفع StopRequested لو ضغط المستخدم STOP أثناء الانتظار."""
        if self._event.wait(seconds):
            raise StopRequested(self.last_reason or "stop")
