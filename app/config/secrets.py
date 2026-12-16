"""مفاتيح الـAPI: تُقرأ فقط من متغيرات البيئة أو ملف .env (خارج الكود وخارج settings.json).

لا تُحفظ المفاتيح في أي ملف يكتبه NOVA، ولا تُطبع في السجل (كل مفتاح يُحمَّل يُسجَّل في logger لإخفائه حرفيًا).
متغيرات النظام لها الأولوية على ملف .env.
"""
from __future__ import annotations

import os
import re
import sys
import importlib.util
from typing import Optional

from app.utils.logger import get_logger, register_secret
from app.utils.paths import BASE_DIR, HOME_DIR

log = get_logger("nova.secrets")
_loaded = False
_INLINE_COMMENT = re.compile(r"\s+#.*$")
_PLACEHOLDERS = {"", "your_key_here", "changeme", "xxx", "sk-..."}
_SECRET_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def secure_storage_available() -> bool:
    """True only when optional OS-backed keyring support exists on Windows."""
    return sys.platform == "win32" and importlib.util.find_spec("keyring") is not None


def _secure_get(name: str) -> Optional[str]:
    if not secure_storage_available():
        return None
    try:
        import keyring
        return keyring.get_password("NOVA", name)
    except Exception:
        log.warning("secure secret lookup unavailable: %s", type(sys.exc_info()[1]).__name__)
        return None


def store_secret(name: str, value: str) -> bool:
    """Store a secret in the optional OS-backed keyring; never logs its value."""
    if not _SECRET_NAME.fullmatch(str(name)) or not value or value.lower() in _PLACEHOLDERS:
        return False
    if not secure_storage_available():
        return False
    try:
        import keyring
        keyring.set_password("NOVA", name, value)
        register_secret(value)
        return True
    except Exception:
        log.warning("secure secret store unavailable: %s", type(sys.exc_info()[1]).__name__)
        return False


def delete_secret(name: str) -> bool:
    if not _SECRET_NAME.fullmatch(str(name)) or not secure_storage_available():
        return False
    try:
        import keyring
        keyring.delete_password("NOVA", name)
        return True
    except Exception:
        return False


def _parse_line(line: str):
    line = line.strip().lstrip("\ufeff")
    if not line or line.startswith("#") or "=" not in line:
        return None
    if line.lower().startswith("export "):
        line = line[7:].lstrip()
    key, _, value = line.partition("=")
    key, value = key.strip(), value.strip()
    if value[:1] in ("'", '"') and value.count(value[0]) >= 2:      # قيمة بين علامتي اقتباس
        q = value[0]
        value = value[1:value.index(q, 1)]
    else:
        value = _INLINE_COMMENT.sub("", value).strip()
    if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        return None
    return key, value


def _load_env_file(force: bool = False) -> None:
    global _loaded
    if _loaded and not force:
        return
    _loaded = True
    path = next((c for c in (HOME_DIR / ".env", BASE_DIR / ".env") if c.is_file()), HOME_DIR / ".env")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return
    except UnicodeDecodeError:
        log.warning(".env ليس بترميز UTF-8؛ تم تجاهله (احفظه بترميز UTF-8)")
        return
    except OSError as e:
        log.warning("تعذر قراءة .env: %s", type(e).__name__)
        return
    for line in text.splitlines():
        parsed = _parse_line(line)
        if parsed is None:
            continue
        key, value = parsed
        if value.lower() in _PLACEHOLDERS:
            continue
        if key not in os.environ:                 # متغيرات النظام لها الأولوية
            os.environ[key] = value


def reload_env() -> None:
    """يعيد قراءة .env (للاختبارات أو بعد تعديل الملف أثناء التشغيل)."""
    _load_env_file(force=True)


def get_secret(name: str) -> Optional[str]:
    value = os.environ.get(name, "").strip()
    if not value or value.lower() in _PLACEHOLDERS:
        value = (_secure_get(name) or "").strip()
    if not value or value.lower() in _PLACEHOLDERS:
        _load_env_file()
        value = os.environ.get(name, "").strip()
    if not value or value.lower() in _PLACEHOLDERS:
        return None
    register_secret(value)            # من الآن أي ظهور لهذه القيمة في السجل يُخفى
    return value


def has_secret(name: str) -> bool:
    return get_secret(name) is not None
