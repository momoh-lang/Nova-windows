"""إدراك الشاشة (Screen Awareness) — عند الطلب فقط، لا التقاط مستمر أبدًا.

- لا يعمل إلا لو settings.screen_awareness_enabled = True (مطفأ افتراضيًا).
- كل استدعاء = لقطة/فحص واحد بطلب صريح من المستخدم. لا حلقة خلفية ولا مؤقّت.
- لا شيء يُرسل خارج الجهاز: الفحص يتم محليًا عبر UI Automation (pywinauto) لقراءة الأزرار والنصوص
  في النافذة النشطة، وOCR محلي اختياري (pytesseract + برنامج Tesseract).
- OCR مفتاح منفصل (screen_ocr_enabled) مطفأ افتراضيًا؛ ولا يعمل إلا لو فشل UI Automation وكان OCR مفعّلًا.
- كل التقاط (فحص أو OCR أو لقطة شاشة) يستدعي on_capture(kind) أولًا لتُظهر الواجهة مؤشرًا واضحًا ويُسجَّل في Activity Log.
  لا يوجد أي التقاط بلا استدعاء on_capture (لا التقاط مخفي).
- لا نحفظ الصور: الفحص يقرأ عناصر الواجهة في الذاكرة فقط. (لقطة الشاشة الصريحة تُحفظ في data/screenshots بطلبك.)
- المزوّدات (providers) قابلة للاستبدال: أضف مزوّدًا جديدًا دون تعديل بقية البرنامج.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional, Protocol

from app.utils.logger import get_logger
from app.utils.textnorm import norm

log = get_logger("nova.screen")


class ScreenDisabled(Exception):
    pass


class ScreenProviderMissing(Exception):
    pass


@dataclass
class UIElement:
    name: str
    kind: str            # Button | Edit | Text | MenuItem | ...
    left: int
    top: int
    right: int
    bottom: int

    @property
    def center(self) -> tuple:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


class ElementProvider(Protocol):
    def elements(self) -> List[UIElement]: ...


class UIAutomationProvider:
    """يقرأ عناصر النافذة النشطة (أزرار، حقول، نصوص) عبر Windows UI Automation. يحتاج: pip install pywinauto"""

    KINDS = {"Button", "Edit", "Text", "MenuItem", "TabItem", "CheckBox", "RadioButton",
             "ComboBox", "ListItem", "Hyperlink"}

    def elements(self) -> List[UIElement]:
        try:
            from pywinauto import Desktop
        except ImportError as e:
            raise ScreenProviderMissing("pywinauto غير مثبتة. شغّل: pip install pywinauto") from e
        out: List[UIElement] = []
        win = Desktop(backend="uia").window(active_only=True)
        for el in win.descendants():
            try:
                info = el.element_info
                kind = info.control_type
                name = (info.name or "").strip()
                r = el.rectangle()
                if kind in self.KINDS and name and r.width() > 0 and r.height() > 0:
                    out.append(UIElement(name[:80], kind, r.left, r.top, r.right, r.bottom))
            except Exception:
                continue
            if len(out) >= 300:
                break
        return out


class OcrProvider:
    """OCR محلي اختياري: pip install pytesseract pillow + تثبيت Tesseract-OCR على Windows."""

    def __init__(self, backend):
        self.backend = backend

    def elements(self) -> List[UIElement]:
        try:
            import pytesseract
            from PIL import ImageGrab
        except ImportError as e:
            raise ScreenProviderMissing("pytesseract/pillow غير مثبتتين") from e
        try:
            img = ImageGrab.grab()
            data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
        except Exception as e:
            raise ScreenProviderMissing(f"تعذر تشغيل OCR (هل Tesseract مثبّت؟): {e}") from e
        out = []
        for i, word in enumerate(data["text"]):
            if word.strip() and float(data["conf"][i]) > 50:
                l, t, w, h = (data[k][i] for k in ("left", "top", "width", "height"))
                out.append(UIElement(word.strip(), "Text", l, t, l + w, t + h))
        return out


class ScreenPerception:
    def __init__(self, settings, provider: Optional[ElementProvider] = None,
                 fallback: Optional[ElementProvider] = None,
                 on_capture: Optional[Callable[[str], None]] = None):
        self.settings = settings
        self.provider = provider or UIAutomationProvider()
        self._fallback = fallback
        self.on_capture = on_capture          # تضبطه الواجهة لعرض مؤشر «👁 جارٍ الفحص»
        self.capture_count = 0

    def notify_capture(self, kind: str) -> None:
        """يُستدعى قبل أي التقاط. الواجهة تعرض المؤشر، والسجل يسجّل الحدث (بدون أي محتوى)."""
        self.capture_count += 1
        log.info("screen capture: %s", kind)
        cb = self.on_capture
        if cb is not None:
            try:
                cb(kind)
            except Exception:
                log.exception("on_capture callback failed")

    def _require_enabled(self) -> None:
        if not self.settings.screen_awareness_enabled:
            raise ScreenDisabled("Screen Awareness مطفأ. فعّله من الإعدادات أولًا.")

    def _fallback_provider(self) -> Optional[ElementProvider]:
        if self._fallback is not None:
            return self._fallback
        if getattr(self.settings, "screen_ocr_enabled", False):
            return OcrProvider(None)
        return None

    def snapshot(self) -> List[UIElement]:
        """فحص واحد للشاشة الآن (بطلب المستخدم). لا يعمل لو الميزة مطفأة."""
        self._require_enabled()
        self.notify_capture("ui-automation")
        try:
            els = self.provider.elements()
        except ScreenProviderMissing:
            fb = self._fallback_provider()
            if fb is None:
                raise
            self.notify_capture("ocr")
            els = fb.elements()
        log.info("screen snapshot: %d elements", len(els))
        return els

    def describe(self, limit: int = 15) -> str:
        els = self.snapshot()
        if not els:
            return "لم أجد عناصر واضحة في النافذة الحالية."
        buttons = [e.name for e in els if e.kind == "Button"][:limit]
        fields = [e.name for e in els if e.kind == "Edit"][:limit]
        texts = [e.name for e in els if e.kind == "Text"][:limit]
        parts = []
        if buttons:
            parts.append("الأزرار: " + "، ".join(buttons))
        if fields:
            parts.append("الحقول: " + "، ".join(fields))
        if texts:
            parts.append("نصوص: " + "، ".join(texts))
        return " | ".join(parts) or f"{len(els)} عنصر"

    def find(self, query: str) -> Optional[UIElement]:
        q = norm(query)
        if not q:
            return None
        els = self.snapshot()
        exact = [e for e in els if norm(e.name) == q]
        partial = [e for e in els if q in norm(e.name)]
        pool = exact or partial
        pool.sort(key=lambda e: (e.kind != "Button", len(e.name)))
        return pool[0] if pool else None
