"""حركة الصورة الثابتة: لو استخدمت صورة واحدة للدب (bear.png أو صورة لكل حالة) نحرّكها بتحويلات هندسية حسب الحالة.

بلا Qt (رياضيات صرفة) فتُختبر. المحور (pivot) عند أسفل منتصف الصورة: التنفّس/الضغط يخرج من القدمين لا من الوسط.
dx, dy كنسبة من حجم الودجت، rot بالدرجات، sx, sy معاملا تكبير.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Motion:
    dx: float = 0.0
    dy: float = 0.0
    rot: float = 0.0
    sx: float = 1.0
    sy: float = 1.0


def static_motion(state: str, t: float, state_time: float = 99.0, done: bool = False, moving: bool = False) -> Motion:
    breathe = math.sin(t * 1.9)
    sy = 1.0 + 0.018 * breathe
    sx = 1.0 - 0.009 * breathe
    dy = -0.014 * (0.5 + 0.5 * math.sin(t * 1.5))          # طفو عائم
    dx = rot = 0.0

    if state == "IDLE":
        rot = 1.4 * math.sin(t * 0.55)
        dx = 0.006 * math.sin(t * 0.7)
    elif state == "LISTENING":
        rot = 5.0 + 1.0 * math.sin(t * 4)                    # يميل ليسمع
        dx = 0.012
        sy += 0.006 * math.sin(t * 6)
    elif state == "THINKING":
        rot = -4.0 + 1.2 * math.sin(t * 2.0)
        dy -= 0.008
    elif state == "EXECUTING":
        dy += -0.010 * abs(math.sin(t * 13))                 # اهتزاز كتابة سريع
        rot = 0.8 * math.sin(t * 13)
        sy -= 0.012
    elif state == "SPEAKING":
        k = abs(math.sin(t * 11))
        sy += 0.028 * k
        sx -= 0.012 * k
        rot = 1.6 * math.sin(t * 5.2)
    elif state == "ERROR":
        k = max(0.0, 1.0 - state_time / 1.4)
        dx = 0.03 * math.sin(t * 28) * k                     # يهتز ثم يهدأ منحنيًا قليلًا
        rot = -3.0 * (1 - k) + 2.0 * math.sin(t * 28) * k
        sy -= 0.03 * (1 - k)
        dy = 0.0
    elif state == "SLEEPING":
        sy = 1.0 + 0.03 * math.sin(t * 1.1)
        rot = 9.0
        dy = 0.02
        dx = -0.01

    if done:                                                 # احتفال: قفزات مع ضغط/تمدد
        h = abs(math.sin(t * 7))
        dy = -0.09 * h
        sy = 1.0 + 0.05 * (h - 0.5)
        sx = 1.0 - 0.03 * (h - 0.5)
        rot = 4.0 * math.sin(t * 7)

    if moving:                                               # يتمايل أثناء السحب
        s = math.sin(t * 9)
        dy = -0.05 * abs(s)
        rot = 7.0 * s
    return Motion(dx, dy, rot, sx, sy)
