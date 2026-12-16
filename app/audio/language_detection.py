"""اكتشاف اللغة بعد تحويل الصوت إلى نص (بدون مكتبات إضافية).

محرك Google المجاني لا يكتشف اللغة بنفسه (لازم تحدد له اللغة). فنستخدم أفضل طريقة عملية:
1) نرسل نفس الصوت لعدة لغات مرشحة (اللغات التي اخترتها فقط).
2) نختار النتيجة الأعلى ثقة (confidence) مع تعديل بسيط بحسب نظام الكتابة
   (عربي/لاتيني/سيريلي/...) وبحسب لغة كلمة التنبيه إن وُجدت.

⚠️ هذا اكتشاف تقريبي: يعمل جيدًا بين لغات مختلفة النطق/الكتابة (عربي ↔ إنجليزي)،
وقد يخطئ أحيانًا بين لغتين لاتينيتين متقاربتين (مثل إسباني ↔ برتغالي) في الجمل القصيرة.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from app.config.languages import Language

_SCRIPT_RANGES: dict[str, tuple[tuple[int, int], ...]] = {
    "arabic": ((0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
    "latin": ((0x41, 0x5A), (0x61, 0x7A), (0xC0, 0x24F), (0x1E00, 0x1EFF)),
    "cyrillic": ((0x0400, 0x04FF),),
    "han": ((0x3400, 0x4DBF), (0x4E00, 0x9FFF)),
    "kana": ((0x3040, 0x30FF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF)),   # اليابانية تخلط كانا وهان
    "hangul": ((0x1100, 0x11FF), (0xAC00, 0xD7AF)),
    "devanagari": ((0x0900, 0x097F),),
    "hebrew": ((0x0590, 0x05FF),),
    "bengali": ((0x0980, 0x09FF),),
    "thai": ((0x0E00, 0x0E7F),),
    "greek": ((0x0370, 0x03FF),),
}


def script_ratio(text: str, script: str) -> Optional[float]:
    """نسبة الحروف التي تنتمي لنظام الكتابة المعطى (None لو النظام غير معروف)."""
    ranges = _SCRIPT_RANGES.get(script)
    if not ranges:
        return None
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    hits = sum(1 for ch in letters if any(lo <= ord(ch) <= hi for lo, hi in ranges))
    return hits / len(letters)


@dataclass
class Candidate:
    language: Language
    text: str
    confidence: float


def score(c: Candidate, order: int, hint: Optional[str]) -> float:
    s = c.confidence
    ratio = script_ratio(c.text, c.language.script)
    if ratio is not None:
        if ratio >= 0.7:
            s += 0.15
        elif ratio < 0.3:
            s -= 0.25
    if hint and c.language.code == hint:
        s += 0.05        # لغة كلمة التنبيه غالبًا هي لغة الأمر
    return s - 0.01 * order   # عند التعادل نفضّل ترتيب اللغات الذي اختاره المستخدم


def pick_best(candidates: Sequence[Candidate], hint: Optional[str] = None) -> Candidate:
    scored = [(score(c, i, hint), c) for i, c in enumerate(candidates)]
    return max(scored, key=lambda t: t[0])[1]
