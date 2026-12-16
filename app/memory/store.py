"""الذاكرة الدائمة (اختيارية): ملاحظات قصيرة تطلب أنت حفظها صراحةً، تُحفظ في data/memory.json.

المبادئ:
  * مطفأة افتراضيًا (`persistent_memory_enabled=False`): لا يُكتب شيء على القرص.
  * ذاكرة الجلسة (app/memory/session.py) مؤقتة في الذاكرة وتختفي بإغلاق NOVA؛ هذه الدائمة وحدها تبقى.
  * قابلة للفحص والتعديل والحذف: list / edit / delete / clear.
  * لا تحفظ كلمات مرور ولا مفاتيح ولا أرقام بطاقات/هويات (رفض بالنمط، بأفضل جهد)؛ لا تُرسل لأي خدمة سحابية.
  * أي خطأ (ملف تالف، قرص ممتلئ، صلاحيات) يُسجَّل ولا يمنع تشغيل NOVA: يبدأ بذاكرة فارغة.
"""
from __future__ import annotations

import json
import base64
import ctypes
import os
import re
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from app.utils.logger import get_logger
from app.utils.paths import DATA_DIR

log = get_logger("nova.memory")
MEMORY_FILE = DATA_DIR / "memory.json"
PROTECTED_VERSION = 2
MAX_ITEMS = 200
MAX_CHARS = 300

# أنماط معلومات حساسة نرفض حفظها (أفضل جهد وليست ضمانًا كاملًا)
_SENSITIVE = [
    re.compile(r"(?i)\b(password|passwd|pwd|passcode|pin|secret|token|api[\s_-]?key|private[\s_-]?key|cvv|cvc|otp)\b"),
    re.compile(r"(كلمة\s*(ال)?(سر|مرور)|الرقم\s*السري|رمز\s*(التحقق|الدخول)|مفتاح\s*(ال)?(api|خاص)|باسورد|الباسوورد)", re.I),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\b(?:ghp|gho|xox[bap]|AKIA|AIza)[A-Za-z0-9_\-]{10,}"),
    re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"),            # أرقام بطاقات/حسابات طويلة
    re.compile(r"(?i)\b(ssn|social security|passport|iban)\b"),
]


class MemoryRefused(ValueError):
    """نص مرفوض الحفظ (حساس أو فارغ أو طويل). الرسالة تُعرض للمستخدم."""


def _dpapi_transform(payload: bytes, protect: bool) -> Optional[bytes]:
    """Protect bytes with the current Windows user profile when available."""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

        raw = ctypes.create_string_buffer(payload)
        inp = Blob(len(payload), ctypes.cast(raw, ctypes.POINTER(ctypes.c_ubyte)))
        out = Blob()
        fn_name = "CryptProtectData" if protect else "CryptUnprotectData"
        fn = getattr(ctypes.windll.crypt32, fn_name)
        fn.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.POINTER(Blob),
                       wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(Blob)]
        fn.restype = wintypes.BOOL
        ok = fn(ctypes.byref(inp), "NOVA memory", None, None, None, 0, ctypes.byref(out))
        if not ok or not out.pbData:
            return None
        result = ctypes.string_at(out.pbData, out.cbData)
        ctypes.windll.kernel32.LocalFree(out.pbData)
        return result
    except Exception:
        log.warning("Windows memory protection unavailable: %s", type(sys.exc_info()[1]).__name__)
        return None


def _protect(payload: bytes) -> Optional[bytes]:
    return _dpapi_transform(payload, True)


def _unprotect(payload: bytes) -> Optional[bytes]:
    return _dpapi_transform(payload, False)


def looks_sensitive(text: str) -> bool:
    return any(p.search(text or "") for p in _SENSITIVE)


@dataclass
class MemoryItem:
    id: str
    text: str
    created: float


class PersistentMemory:
    def __init__(self, path: Optional[Path] = None, enabled: bool = False):
        self.path = Path(path) if path else MEMORY_FILE
        self.enabled = bool(enabled)
        self._items: List[MemoryItem] = []
        self._lock = threading.Lock()
        self.load_error: Optional[str] = None
        if self.enabled:
            self._load()

    # ------------------------------------------------------------ تفعيل
    def set_enabled(self, value: bool) -> None:
        """تفعيل/تعطيل. التعطيل لا يمسح الملف (احذفه بـ clear()) لكنه يوقف القراءة والكتابة والاستخدام."""
        value = bool(value)
        with self._lock:
            if value and not self.enabled:
                self.enabled = True
                self._load_locked()
            elif not value:
                self.enabled = False
                self._items = []

    # ------------------------------------------------------------ قراءة/كتابة
    def _load(self) -> None:
        with self._lock:
            self._load_locked()

    def _load_locked(self) -> None:
        self._items = []
        self.load_error = None
        try:
            raw = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return
        except OSError as e:
            self.load_error = type(e).__name__
            log.warning("تعذر قراءة الذاكرة الدائمة: %s", type(e).__name__)
            return
        try:
            envelope = json.loads(raw)
            if isinstance(envelope, dict) and envelope.get("protected") == "dpapi":
                encoded = envelope.get("data")
                if not isinstance(encoded, str):
                    raise ValueError("bad protected shape")
                decoded = _unprotect(base64.b64decode(encoded.encode("ascii"), validate=True))
                if decoded is None:
                    raise ValueError("memory protection unavailable")
                data = json.loads(decoded.decode("utf-8"))
            else:
                data = envelope
            rows = data.get("items") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                raise ValueError("bad shape")
            for r in rows[:MAX_ITEMS]:
                if isinstance(r, dict) and isinstance(r.get("text"), str) and r["text"].strip():
                    self._items.append(MemoryItem(str(r.get("id") or uuid.uuid4().hex[:8]),
                                                  r["text"].strip()[:MAX_CHARS], float(r.get("created") or 0)))
        except (ValueError, TypeError):
            self.load_error = "corrupt"
            log.error("ملف الذاكرة تالف؛ سيُنسخ احتياطيًا وتبدأ NOVA بذاكرة فارغة")
            self._items = []
            try:
                os.replace(self.path, self.path.with_name(f"memory.corrupt-{time.strftime('%Y%m%d-%H%M%S')}.json"))
            except OSError:
                log.exception("تعذر نسخ ملف الذاكرة التالف")

    def _save_locked(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            plain = json.dumps({"version": 1, "items": [asdict(i) for i in self._items]},
                               ensure_ascii=False, indent=2).encode("utf-8")
            protected = _protect(plain)
            if protected is not None:
                payload = json.dumps({"version": PROTECTED_VERSION, "protected": "dpapi",
                                      "data": base64.b64encode(protected).decode("ascii")},
                                     ensure_ascii=False, indent=2)
            else:
                if sys.platform == "win32":
                    log.warning("حماية ذاكرة Windows غير متاحة؛ سيتم الحفظ بصيغة توافق غير مشفرة")
                payload = plain.decode("utf-8")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
            return True
        except Exception:
            log.exception("تعذر حفظ الذاكرة الدائمة")
            return False

    # ------------------------------------------------------------ واجهة
    def _require_enabled(self) -> None:
        if not self.enabled:
            raise MemoryRefused("الذاكرة الدائمة مطفأة. فعّلها من القائمة أولًا (المساعد ← الذاكرة الدائمة).")

    @staticmethod
    def validate(text: str) -> str:
        text = " ".join((text or "").split())
        if not text:
            raise MemoryRefused("لا يوجد نص لحفظه.")
        if len(text) > MAX_CHARS:
            raise MemoryRefused(f"النص أطول من {MAX_CHARS} حرفًا.")
        if looks_sensitive(text):
            raise MemoryRefused("لن أحفظ هذا: يبدو أنه يحتوي كلمة مرور أو مفتاحًا أو رقمًا حساسًا.")
        return text

    def add(self, text: str) -> MemoryItem:
        self._require_enabled()
        text = self.validate(text)
        with self._lock:
            if len(self._items) >= MAX_ITEMS:
                raise MemoryRefused(f"الذاكرة ممتلئة ({MAX_ITEMS}). احذف بعض العناصر أولًا.")
            item = MemoryItem(uuid.uuid4().hex[:8], text, time.time())
            self._items.append(item)
            if not self._save_locked():
                self._items.remove(item)
                raise MemoryRefused("تعذر الحفظ على القرص؛ لم يُحفظ شيء.")
            return item

    def list(self) -> List[MemoryItem]:
        with self._lock:
            return list(self._items) if self.enabled else []

    def edit(self, item_id: str, new_text: str) -> MemoryItem:
        self._require_enabled()
        new_text = self.validate(new_text)
        with self._lock:
            for it in self._items:
                if it.id == item_id:
                    old = it.text
                    it.text = new_text
                    if not self._save_locked():
                        it.text = old
                        raise MemoryRefused("تعذر الحفظ على القرص؛ لم يتغير شيء.")
                    return it
        raise MemoryRefused("لا يوجد عنصر بهذا الرقم.")

    def delete(self, item_id: str) -> bool:
        self._require_enabled()
        with self._lock:
            for i, it in enumerate(self._items):
                if it.id == item_id:
                    del self._items[i]
                    if not self._save_locked():
                        self._items.insert(i, it)
                        raise MemoryRefused("تعذر الحفظ على القرص؛ لم يُحذف شيء.")
                    return True
        return False

    def find(self, query: str) -> List[MemoryItem]:
        q = " ".join((query or "").lower().split())
        return [i for i in self.list() if q and q in i.text.lower()]

    def clear(self) -> int:
        """يحذف كل العناصر ويمسح الملف. يعمل حتى لو الميزة مطفأة (حقك في الحذف دائمًا)."""
        with self._lock:
            n = len(self._items)
            self._items = []
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                log.exception("تعذر حذف ملف الذاكرة")
            return n


# ---------------------------------------------------------------- أوامر نصية محلية
_REMEMBER = re.compile(r"^\s*(?:(?:يا\s*نوفا|نوفا|nova)[\s,،]+)?(?:تذكّ?ر|احفظ(?:\s+في\s+الذاكرة)?|remember(?:\s+that)?)\s+(?:أن\s+|ان\s+)?(.+)$", re.I | re.S)
_LIST = re.compile(r"^\s*(?:(?:يا\s*نوفا|نوفا|nova)[\s,،]+)?(?:ماذا\s+تتذكر|ماذا\s+تتذكرين|اعرض\s+الذاكرة|what\s+do\s+you\s+remember|show\s+(?:my\s+)?memory)\W*$", re.I)
_FORGET_ALL = re.compile(r"^\s*(?:(?:يا\s*نوفا|نوفا|nova)[\s,،]+)?(?:انسَ|انس|امسح)\s+(?:كل\s+شيء|الذاكرة)|^\s*(?:forget\s+everything|clear\s+(?:my\s+)?memory)\W*$", re.I)
_FORGET = re.compile(r"^\s*(?:(?:يا\s*نوفا|نوفا|nova)[\s,،]+)?(?:انسَ|انس|forget)\s+(?:أن\s+|ان\s+|that\s+)?(.+)$", re.I | re.S)


def handle_memory_command(text: str, memory: PersistentMemory, arabic: bool) -> Optional[Tuple[str, bool]]:
    """يرجع (الرد، نجح؟) لو كان النص أمر ذاكرة، وإلا None ليكمل المخطط المعتاد.
    لا يمرّ شيء من هنا إلى السحابة. «انسَ كل شيء» تعمل حتى لو الميزة مطفأة (حذف فقط)."""
    L = (lambda ar, en: ar if arabic else en)
    t = text or ""
    if _FORGET_ALL.search(t):
        n = memory.clear()
        return L(f"مسحت الذاكرة الدائمة ({n} عنصر).", f"Cleared persistent memory ({n} items)."), True
    if _LIST.match(t):
        if not memory.enabled:
            return L("الذاكرة الدائمة مطفأة، ولا أحتفظ بشيء بعد إغلاقي.", "Persistent memory is off; I keep nothing after I close."), True
        items = memory.list()
        if not items:
            return L("لا أتذكر شيئًا محفوظًا.", "I have nothing saved."), True
        body = "؛ ".join(f"[{i.id}] {i.text}" for i in items[:10])
        return body + (L(f" … (+{len(items) - 10})", f" … (+{len(items) - 10})") if len(items) > 10 else ""), True
    m = _FORGET.match(t)
    if m and memory.enabled:
        hits = memory.find(m.group(1))
        if len(hits) == 1:
            memory.delete(hits[0].id)
            return L("حذفتها من الذاكرة.", "Removed it from memory."), True
        if not hits:
            return L("لم أجد ذلك في الذاكرة.", "I couldn't find that in memory."), False
        return L(f"وجدت {len(hits)} عناصر مطابقة؛ كن أدق أو احذف من القائمة.",
                 f"{len(hits)} items match; be more specific."), False
    m = _REMEMBER.match(t)
    if m:
        if not memory.enabled:
            return L("الذاكرة الدائمة مطفأة؛ فعّلها من القائمة (المساعد ← الذاكرة الدائمة) وسأحفظ ما تطلبه.",
                     "Persistent memory is off; enable it from the menu first."), False
        try:
            memory.add(m.group(1))
        except MemoryRefused as e:
            return str(e), False
        return L("تم، سأتذكر ذلك.", "Okay, I'll remember that."), True
    return None
