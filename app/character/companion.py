"""دورة حياة الرفيق (الدب) مع البوابة الأرجوانية — منطق بايثون صرف بلا Qt، فيُختبر بالكامل.

المراحل:
    VISIBLE   الدب ظاهر (حالاته البصرية: idle/listening/thinking/speaking/working تأتي من NovaState)
    DONE      مهمة اكتملت فعلًا: احتفال قصير (علامة ✓)
    ENTERING  البوابة تفتح والدب يدخلها
    HIDDEN    الدب مختفٍ (النافذة مخفية؛ NOVA والتنبيه الصوتي يعملان في الخلفية)
    EMERGING  البوابة تفتح والدب يخرج منها

قواعد الصدق (لا نمثّل نجاحًا غير حقيقي):
    * `task_completed(verified=True)` وحدها تبدأ الدخول إلى البوابة. فشل/إلغاء/مهمة جارية = لا بوابة أبدًا.
    * أي مهمة جديدة تبدأ أثناء DONE/ENTERING تُلغي الدخول فورًا ويعود الدب.
    * الاستدعاء (كلمة التنبيه/النقر على Tray/القائمة) أثناء HIDDEN أو ENTERING يبدأ الخروج.

الحركة تُقاد بـ `advance(dt)` من مؤقت الواجهة (لا threads ولا sleep)، فلا تحجب الواجهة.
`animations=False` = انتقال فوري بلا حركة (بديل آمن لو الشفافية/الحركة غير مدعومة أو مُعطَّلة).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional


class CompanionPhase(Enum):
    VISIBLE = "visible"
    DONE = "done"
    ENTERING = "entering_portal"
    HIDDEN = "hidden"
    EMERGING = "emerging_from_portal"


# مدد الحركة بالثواني
DONE_SECONDS = 1.4
ENTER_SECONDS = 1.7        # 0-0.35 تفتح البوابة، 0.35-0.8 الدب يدخل، 0.8-1.0 تُغلق
EMERGE_SECONDS = 1.7       # 0-0.3 تفتح البوابة، 0.3-0.8 الدب يخرج، 0.8-1.0 تُغلق
_OPEN_END = 0.35
_BEAR_END = 0.80


def _clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def _smooth(x: float) -> float:
    x = _clamp01(x)
    return x * x * (3 - 2 * x)


@dataclass(frozen=True)
class CompanionFrame:
    """ما يحتاجه الرسم في هذه اللحظة."""
    phase: CompanionPhase
    portal_open: float      # 0..1 اتساع البوابة (0 = لا تُرسم)
    bear_scale: float       # 0..1 حجم الدب (0 = غير مرئي)
    bear_spin: float        # درجات دوران إضافية أثناء الدخول/الخروج
    window_visible: bool    # هل يجب أن تكون النافذة ظاهرة
    done_fraction: float    # 0..1 تقدّم احتفال ✓ (0 خارج DONE)


class CompanionLifecycle:
    def __init__(self, animations: bool = True, portal_enabled: bool = True,
                 on_hidden: Optional[Callable[[], None]] = None,
                 on_visible: Optional[Callable[[], None]] = None,
                 on_phase: Optional[Callable[[CompanionPhase], None]] = None):
        self.animations = bool(animations)
        self.portal_enabled = bool(portal_enabled)
        self.on_hidden = on_hidden
        self.on_visible = on_visible
        self.on_phase = on_phase
        self._phase = CompanionPhase.VISIBLE
        self._t = 0.0

    # ------------------------------------------------------------ الحالة
    @property
    def phase(self) -> CompanionPhase:
        return self._phase

    def is_animating(self) -> bool:
        return self._phase in (CompanionPhase.DONE, CompanionPhase.ENTERING, CompanionPhase.EMERGING)

    def is_hidden(self) -> bool:
        return self._phase == CompanionPhase.HIDDEN

    def _set(self, phase: CompanionPhase) -> None:
        if phase != self._phase:
            self._phase = phase
            self._t = 0.0
            if self.on_phase:
                self.on_phase(phase)
        else:
            self._t = 0.0

    def _call(self, fn: Optional[Callable[[], None]]) -> None:
        if fn is not None:
            fn()

    # ------------------------------------------------------------ الأحداث
    def task_completed(self, verified: bool) -> bool:
        """مهمة انتهت. نبدأ البوابة فقط لو `verified` (نجاح حقيقي) والبوابة مفعّلة والدب ظاهر.
        يرجع True لو بدأ الاحتفال/الدخول."""
        if not verified or not self.portal_enabled or self._phase != CompanionPhase.VISIBLE:
            return False
        if not self.animations:
            self._set(CompanionPhase.HIDDEN)
            self._call(self.on_hidden)
            return True
        self._set(CompanionPhase.DONE)
        return True

    def task_started(self) -> None:
        """مهمة جديدة بدأت: نلغي أي احتفال/دخول جارٍ (الدب يبقى أو يعود)."""
        if self._phase in (CompanionPhase.DONE, CompanionPhase.ENTERING):
            self._set(CompanionPhase.VISIBLE)

    def task_failed(self) -> None:
        """فشل أو إلغاء: لا بوابة. لو كنا في احتفال/دخول (حدث متأخر) نعود فورًا."""
        self.task_started()

    def summon(self) -> bool:
        """استدعاء الدب (كلمة التنبيه أو واجهة Tray/القائمة). يرجع True لو بدأ خروج/ظهور."""
        if self._phase in (CompanionPhase.HIDDEN, CompanionPhase.ENTERING):
            if self._phase == CompanionPhase.HIDDEN:
                self._call(self.on_visible)       # النافذة تُظهر قبل أول إطار
            if not self.animations:
                self._set(CompanionPhase.VISIBLE)
                return True
            self._set(CompanionPhase.EMERGING)
            return True
        return False

    def hide_now(self) -> None:
        """إخفاء يدوي بلا بوابة (أمر المستخدم)."""
        if self._phase != CompanionPhase.HIDDEN:
            self._set(CompanionPhase.HIDDEN)
            self._call(self.on_hidden)

    # ------------------------------------------------------------ الزمن
    def advance(self, dt: float) -> None:
        if dt <= 0 or not self.is_animating():
            return
        self._t += min(dt, 0.25)                  # لا قفزات لو تأخر المؤقت
        if self._phase == CompanionPhase.DONE and self._t >= DONE_SECONDS:
            self._set(CompanionPhase.ENTERING)
        elif self._phase == CompanionPhase.ENTERING and self._t >= ENTER_SECONDS:
            self._set(CompanionPhase.HIDDEN)
            self._call(self.on_hidden)
        elif self._phase == CompanionPhase.EMERGING and self._t >= EMERGE_SECONDS:
            self._set(CompanionPhase.VISIBLE)

    # ------------------------------------------------------------ للرسم
    def frame(self) -> CompanionFrame:
        ph = self._phase
        if ph == CompanionPhase.VISIBLE:
            return CompanionFrame(ph, 0.0, 1.0, 0.0, True, 0.0)
        if ph == CompanionPhase.HIDDEN:
            return CompanionFrame(ph, 0.0, 0.0, 0.0, False, 0.0)
        if ph == CompanionPhase.DONE:
            return CompanionFrame(ph, 0.0, 1.0, 0.0, True, _clamp01(self._t / DONE_SECONDS))
        k = _clamp01(self._t / (ENTER_SECONDS if ph == CompanionPhase.ENTERING else EMERGE_SECONDS))
        if ph == CompanionPhase.ENTERING:
            openness = _smooth(k / _OPEN_END) if k < _BEAR_END else _smooth((1.0 - k) / (1.0 - _BEAR_END))
            bear = 1.0 - _smooth((k - _OPEN_END) / (_BEAR_END - _OPEN_END))
            spin = 360.0 * (1.0 - bear)
        else:
            openness = _smooth(k / 0.30) if k < _BEAR_END else _smooth((1.0 - k) / (1.0 - _BEAR_END))
            bear = _smooth((k - 0.30) / (_BEAR_END - 0.30))
            spin = -360.0 * (1.0 - bear)
        return CompanionFrame(ph, _clamp01(openness), _clamp01(bear), spin, True, 0.0)
