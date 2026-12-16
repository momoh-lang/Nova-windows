"""إيقاف طارئ بمفتاح Esc يعمل حتى لو نافذة NOVA ليست النشطة (وهو الوضع الطبيعي أثناء التحكم بالجهاز).

* يعمل **فقط أثناء تنفيذ خطة** (يبدأ مع التنفيذ ويتوقف بعده)، وليس في الخلفية طوال الوقت.
* يقرأ حالة مفتاح واحد فقط (Esc) عبر GetAsyncKeyState. لا يلتقط ما تكتبه ولا يسجّل أي مفتاح آخر.
* Windows فقط. على غيره يكون غير متاح (available=False) وتبقى بقية طرق الإيقاف (زر، صوت، ركن الشاشة).
* الضغط على Esc الذي ينفّذه NOVA بنفسه (press esc) لا يُحتسب (suppress).
* لا يعتمد على الضغط المستمر: يحتاج انتقالًا من «غير مضغوط» إلى «مضغوط»، فلا يُطلق بالخطأ لو كان Esc مضغوطًا أصلًا.
"""
from __future__ import annotations

import sys
import threading
import time
from typing import Callable, Optional

from app.utils.logger import get_logger

log = get_logger("nova.escape")
VK_ESCAPE = 0x1B


def _windows_key_state() -> Callable[[], bool]:
    import ctypes
    user32 = ctypes.windll.user32          # type: ignore[attr-defined]
    return lambda: bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


class EscapeWatcher:
    def __init__(self, stop, enabled: bool = True, key_state: Optional[Callable[[], bool]] = None,
                 poll: float = 0.03, clock: Callable[[], float] = time.monotonic):
        self._stop_ctl = stop
        self.enabled = enabled
        self._poll = poll
        self._clock = clock
        self._key_state = key_state
        if self._key_state is None and sys.platform == "win32":
            try:
                self._key_state = _windows_key_state()
            except Exception:
                log.exception("Escape watcher unavailable")
        self._quit = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._suppress_until = 0.0

    @property
    def available(self) -> bool:
        return self._key_state is not None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def suppress(self, seconds: float = 0.6) -> None:
        self._suppress_until = max(self._suppress_until, self._clock() + seconds)

    def start(self) -> bool:
        if not self.enabled or not self.available or self.is_running():
            return self.is_running()
        self._quit.clear()
        self._thread = threading.Thread(target=self._run, name="nova-escape-watch", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._quit.set()
        t, self._thread = self._thread, None
        if t is not None and t is not threading.current_thread():
            t.join(timeout=1.0)

    def _run(self) -> None:
        try:
            try:
                prev = bool(self._key_state())
            except Exception:
                prev = False
            while not self._quit.wait(self._poll):
                try:
                    down = bool(self._key_state())
                except Exception:
                    log.exception("Escape watcher failed; stopping it")
                    return
                if down and not prev and self._clock() >= self._suppress_until:
                    log.info("Escape pressed: emergency stop")
                    self._stop_ctl.trigger("escape")
                prev = down
        finally:
            # Clear the stale reference as soon as the worker exits. This makes
            # is_running() deterministic for recovery and status reporting.
            if self._thread is threading.current_thread():
                self._thread = None
