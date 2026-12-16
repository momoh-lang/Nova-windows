"""نسخة واحدة فقط من NOVA (يمنع أيقونتي Tray وميكروفونين يتنافسان).

قفل ملف يمسكه نظام التشغيل: يُحرَّر تلقائيًا عند إغلاق البرنامج أو انهياره (لا قفل عالق).
Windows: msvcrt.locking · غيره: fcntl.flock.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from app.utils.logger import get_logger
from app.utils.paths import DATA_DIR

log = get_logger("nova.instance")


class SingleInstance:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else DATA_DIR / "nova.lock"
        self._fh = None

    def acquire(self) -> bool:
        """True = نحن النسخة الوحيدة. False = نسخة أخرى تعمل."""
        if self._fh is not None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self.path, "a+b")
        except OSError:
            log.exception("cannot open lock file; continuing without single-instance protection")
            return True                       # لا نمنع المستخدم من العمل بسبب مشكلة صلاحيات
        try:
            if sys.platform == "win32":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        try:
            fh.seek(0)
            fh.truncate()
            fh.write(str(os.getpid()).encode("ascii"))
            fh.flush()
        except OSError:
            pass
        self._fh = fh
        return True

    def release(self) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            fh.close()
