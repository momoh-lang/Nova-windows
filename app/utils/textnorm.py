"""توحيد النص العربي/الإنجليزي للمطابقة: حروف صغيرة، بدون تشكيل، توحيد الألف والياء والتاء المربوطة."""
import re

_TASHKEEL = re.compile("[\u064B-\u065F\u0670\u0640]")
_ALEF = re.compile("[أإآٱ]")
_SPACES = re.compile(r"\s+")


def norm(text: str) -> str:
    t = (text or "").lower()
    t = _TASHKEEL.sub("", t)
    t = _ALEF.sub("ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه")
    return _SPACES.sub(" ", t).strip()


def is_arabic(text: str) -> bool:
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return False
    ar = sum(1 for c in letters if "\u0600" <= c <= "\u06FF")
    return ar / len(letters) > 0.4
