"""سجل النشاط: كل ما تفعله NOVA يُكتب هنا (للعرض في الواجهة وفي logs/activity.log).

الخصوصية: لا نسجّل النص الذي تكتبه NOVA بالكيبورد (قد يكون كلمة سر)، فقط عدد حروفه.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, List

import os

from app.utils.logger import get_logger, redact
from app.utils.paths import LOGS_DIR

log = get_logger("nova.activity")
MAX_FILE_BYTES = 1_000_000          # عند تجاوزه نحتفظ بنسخة واحدة قديمة (activity.log.1)


@dataclass
class ActivityEntry:
    ts: float
    kind: str        # info | step | ok | fail | confirm | stop | blocked | audit
    message: str

    def format(self) -> str:
        t = time.strftime("%H:%M:%S", time.localtime(self.ts))
        return f"[{t}] {self.kind.upper():7s} {self.message}"


class ActivityLog:
    def __init__(self, max_entries: int = 500, to_file: bool = True):
        self._entries: Deque[ActivityEntry] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self._listeners: List[Callable[[ActivityEntry], None]] = []
        self._to_file = to_file

    def add_listener(self, fn: Callable[[ActivityEntry], None]) -> None:
        self._listeners.append(fn)

    def add(self, kind: str, message: str) -> ActivityEntry:
        entry = ActivityEntry(time.time(), kind, redact(message))
        with self._lock:
            self._entries.append(entry)
        log.info("%s: %s", kind, entry.message)
        if self._to_file:
            try:
                LOGS_DIR.mkdir(parents=True, exist_ok=True)
                path = LOGS_DIR / "activity.log"
                if path.exists() and path.stat().st_size > MAX_FILE_BYTES:
                    os.replace(path, LOGS_DIR / "activity.log.1")
                with open(path, "a", encoding="utf-8") as f:
                    f.write(entry.format() + "\n")
            except OSError:
                pass
        for fn in list(self._listeners):
            try:
                fn(entry)
            except Exception:
                log.exception("activity listener failed")
        return entry

    def audit(self, action: str, decision: str, tool: str = "", reason: str = "") -> ActivityEntry:
        """يسجل قرارًا أمنيًا مختصرًا دون معاملات الأمر أو محتواه."""
        fields = [f"action={redact(str(action))}", f"decision={redact(str(decision))}"]
        if tool:
            fields.append(f"tool={redact(str(tool))}")
        if reason:
            fields.append(f"reason={redact(str(reason))}")
        return self.add("audit", " ".join(fields))

    def entries(self) -> List[ActivityEntry]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
