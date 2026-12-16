import logging
import re
import sys
import threading
from logging.handlers import RotatingFileHandler
from typing import Set

from app.utils.paths import LOGS_DIR

_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}"                       # مفاتيح بصيغة OpenAI
    r"|(?i:bearer)\s+[A-Za-z0-9._\-]{8,}"           # Authorization: Bearer xxx
    r"|(?i:api[_-]?key|token|secret|password)\s*[=:]\s*\S+)"
)
_known_secrets: Set[str] = set()
_lock = threading.Lock()


def register_secret(value: str) -> None:
    """أي قيمة سرية تُحمَّل (من .env أو البيئة) تُخفى حرفيًا من كل السجلات."""
    if value and len(value) >= 6:
        with _lock:
            _known_secrets.add(value)


def redact(text: str) -> str:
    with _lock:
        known = sorted(_known_secrets, key=len, reverse=True)
    for s in known:
        text = text.replace(s, "[REDACTED]")
    return _SECRET.sub("[REDACTED]", text)


class RedactFilter(logging.Filter):
    """يخفي المفاتيح من رسالة السجل (الـTraceback يُخفى في RedactingFormatter)."""

    def filter(self, record):
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    """يخفي الأسرار من النص النهائي كله بما فيه الـTraceback."""

    def format(self, record):
        return redact(super().format(record))


def _file_handler(fmt):
    """ملف السجل. لو المجلد غير قابل للكتابة نكمل بالـConsole فقط بدل أن ينهار البرنامج."""
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(LOGS_DIR / "nova.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError as e:
        print(f"[NOVA] cannot write log file in {LOGS_DIR}: {e}", file=sys.stderr)
        return None
    h.setFormatter(fmt)
    h.addFilter(RedactFilter())
    return h


def setup_logging():
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = RedactingFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")

    fh = _file_handler(fmt)
    if fh is not None:
        root.addHandler(fh)

    if sys.stdout is not None:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        console.addFilter(RedactFilter())
        root.addHandler(console)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
