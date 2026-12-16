"""مؤشر مستوى الصوت (Audio Level): تحويل RMS إلى 0..1 ثم إلى شريط نصي مثل ██████░░░░"""
from __future__ import annotations

import math

FULL_SCALE_RMS = 4000.0   # RMS يعتبر "أعلى مستوى" في المؤشر (كلام عالٍ قريب من الميكروفون)


def normalize_level(rms: float) -> float:
    """RMS (0..32768) ← مستوى 0..1. نستخدم الجذر التربيعي ليتحرك المؤشر بشكل مريح للعين."""
    if rms <= 0:
        return 0.0
    return min(1.0, math.sqrt(rms / FULL_SCALE_RMS))


def level_bar(level: float, width: int = 10) -> str:
    """شريط نصي: level_bar(0.6) ← ██████░░░░"""
    filled = max(0, min(width, round(level * width)))
    return "█" * filled + "░" * (width - filled)
