"""Thread لاختبار الميكروفون (3 ثواني) بدون تجميد الواجهة. لا يُحفظ أي صوت."""
from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal

from app.audio.microphone import MicTestResult, run_mic_test
from app.utils.levels import normalize_level
from app.utils.logger import get_logger

log = get_logger("nova.mictest")


class MicTestWorker(QThread):
    level = Signal(float)       # 0..1
    result = Signal(object)     # MicTestResult

    def __init__(
        self,
        device_name: Optional[str],
        before_open: Optional[Callable[[], None]] = None,
        seconds: float = 3.0,
        parent=None,
    ):
        super().__init__(parent)
        self._device = device_name
        self._before_open = before_open
        self._seconds = seconds
        self._stop = threading.Event()

    def cancel(self) -> None:
        self._stop.set()

    def run(self) -> None:
        try:
            if self._before_open is not None:
                self._before_open()          # ننتظر إغلاق ميكروفون كلمة التنبيه
            res = run_mic_test(
                self._device,
                self._seconds,
                on_level=lambda rms: self.level.emit(normalize_level(rms)),
                should_stop=self._stop.is_set,
            )
        except Exception:
            log.exception("Unexpected error during the microphone test")
            res = MicTestResult("unavailable", detail="حدث خطأ غير متوقع أثناء اختبار الميكروفون.")
        self.result.emit(res)
