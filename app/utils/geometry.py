"""هندسة الشاشات (بدون Qt، قابلة للاختبار): إبقاء الدب ظاهرًا بعد فصل شاشة أو تغيير الدقة."""
from __future__ import annotations

from typing import Iterable, Optional, Sequence, Tuple

Rect = Tuple[int, int, int, int]       # (left, top, width, height)


def _contains(rect: Rect, x: float, y: float) -> bool:
    l, t, w, h = rect
    return l <= x < l + w and t <= y < t + h


def clamp_position(x: Optional[int], y: Optional[int], win_w: int, win_h: int,
                   screens: Sequence[Rect], margin: int = 30) -> Optional[Tuple[int, int]]:
    """يرجع (x, y) صالحًا. لو المكان المحفوظ ما زال ظاهرًا (مركز النافذة داخل أي شاشة) نتركه كما هو،
    وإلا نضعه في الزاوية السفلية اليمنى من أول شاشة. None = لا توجد شاشات (بيئة بدون عرض)."""
    screens = [s for s in screens if s[2] > 0 and s[3] > 0]
    if not screens:
        return None
    if x is not None and y is not None and any(_contains(s, x + win_w / 2, y + win_h / 2) for s in screens):
        return int(x), int(y)
    l, t, w, h = screens[0]
    return max(l, l + w - win_w - margin), max(t, t + h - win_h - margin)


def random_target(screens: Sequence[Rect], win_w: int, win_h: int, rand_int) -> Optional[Tuple[int, int]]:
    """نقطة عشوائية داخل أول شاشة تتسع للنافذة (للتجوال). rand_int(a, b) مُمرَّرة للاختبار."""
    for l, t, w, h in screens:
        if w > win_w + 20 and h > win_h + 20:
            return rand_int(l + 10, l + w - win_w - 10), rand_int(t + 10, t + h - win_h - 10)
    return None
