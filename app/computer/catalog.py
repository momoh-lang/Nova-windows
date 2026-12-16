"""أسماء البرامج والمواقع والمجلدات المعروفة (عربي + إنجليزي). أضف هنا لتوسيع NOVA بسهولة."""
from __future__ import annotations

import difflib
import os
import re
from pathlib import Path
from typing import Optional

from app.utils.textnorm import norm

# اسم عام → (أمر التشغيل على Windows، اسم العملية للإغلاق)
APPS = {
    "notepad": ("notepad.exe", "notepad"),
    "calculator": ("calc.exe", "CalculatorApp"),
    "paint": ("mspaint.exe", "mspaint"),
    "explorer": ("explorer.exe", "explorer"),
    "chrome": ("chrome", "chrome"),
    "edge": ("msedge", "msedge"),
    "firefox": ("firefox", "firefox"),
    "word": ("winword", "WINWORD"),
    "excel": ("excel", "EXCEL"),
    "powerpoint": ("powerpnt", "POWERPNT"),
    "vscode": ("code", "Code"),
    "spotify": ("spotify", "Spotify"),
    "task manager": ("taskmgr.exe", "Taskmgr"),
    "settings": ("ms-settings:", ""),
}

APP_ALIASES = {
    "notepad": ["notepad", "note pad", "النوتباد", "نوتباد", "المفكرة", "مفكرة", "الملاحظات"],
    "calculator": ["calculator", "calc", "الحاسبة", "حاسبة", "الآلة الحاسبة", "الاله الحاسبة", "كالكيوليتر"],
    "paint": ["paint", "ms paint", "الرسام", "رسام", "بينت"],
    "explorer": ["file explorer", "explorer", "مستكشف الملفات", "مستكشف"],
    "chrome": ["chrome", "google chrome", "كروم", "جوجل كروم"],
    "edge": ["edge", "microsoft edge", "ايدج", "إيدج"],
    "firefox": ["firefox", "فايرفوكس"],
    "word": ["word", "microsoft word", "وورد"],
    "excel": ["excel", "microsoft excel", "اكسل", "إكسل"],
    "powerpoint": ["powerpoint", "power point", "بوربوينت"],
    "vscode": ["vscode", "vs code", "visual studio code", "فيجوال ستوديو كود"],
    "spotify": ["spotify", "سبوتيفاي"],
    "task manager": ["task manager", "مدير المهام"],
    "settings": ["settings", "windows settings", "الإعدادات", "الاعدادات"],
}

SITES = {
    "youtube": "https://www.youtube.com", "يوتيوب": "https://www.youtube.com",
    "google": "https://www.google.com", "جوجل": "https://www.google.com", "جووجل": "https://www.google.com",
    "gmail": "https://mail.google.com", "جيميل": "https://mail.google.com",
    "github": "https://github.com", "جيتهاب": "https://github.com",
    "facebook": "https://www.facebook.com", "فيسبوك": "https://www.facebook.com",
    "twitter": "https://x.com", "تويتر": "https://x.com",
    "wikipedia": "https://www.wikipedia.org", "ويكيبيديا": "https://www.wikipedia.org",
    "chatgpt": "https://chatgpt.com",
}

SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "bing": "https://www.bing.com/search?q={q}",
}

FOLDER_ALIASES = {
    "downloads": "Downloads", "التنزيلات": "Downloads", "التحميلات": "Downloads", "تنزيلات": "Downloads",
    "documents": "Documents", "المستندات": "Documents", "مستندات": "Documents", "ملفاتي": "Documents",
    "desktop": "Desktop", "سطح المكتب": "Desktop", "الديسكتوب": "Desktop",
    "pictures": "Pictures", "الصور": "Pictures",
    "music": "Music", "الموسيقى": "Music",
    "videos": "Videos", "الفيديوهات": "Videos",
}

_DOMAIN = re.compile(r"^(?:https?://)?([a-z0-9-]+\.)+[a-z]{2,}(?:[:/?#].*)?$", re.IGNORECASE)


def resolve_app(name: str) -> Optional[str]:
    """اسم المستخدم → المفتاح العام للبرنامج (أو None لو غير معروف)."""
    n = norm(name)
    for key, aliases in APP_ALIASES.items():
        if n == key or n in (norm(a) for a in aliases):
            return key
    return None


def resolve_site(name: str) -> Optional[str]:
    n = norm(name)
    for k, v in SITES.items():
        if norm(k) == n:
            return v
    return None


def normalize_url(text: str) -> Optional[str]:
    """يرجع رابط http(s) صالح أو None. يرفض أي مخطط آخر (file:, javascript:, ...)."""
    t = (text or "").strip().strip("\"'")
    if not t:
        return None
    low = t.lower()
    site = resolve_site(t)
    if site:
        return site
    if "://" in t or low.startswith(("javascript:", "file:", "data:", "vbscript:")):
        return t if low.startswith(("http://", "https://")) else None
    if _DOMAIN.match(t):
        return "https://" + t
    return None


def resolve_folder(name: str) -> Optional[Path]:
    key = norm(name)
    sub = next((v for k, v in FOLDER_ALIASES.items() if norm(k) == key), None)
    if sub is None:
        return None
    return Path(os.path.expanduser("~")) / sub


def suggest_app(name: str, cutoff: float = 0.72) -> Optional[str]:
    """أقرب برنامج معروف لاسم فيه خطأ إملائي (مثل chrom ← chrome). يرجع المفتاح العام أو None."""
    n = norm(name)
    if len(n) < 3:
        return None
    pool = {}
    for key, aliases in APP_ALIASES.items():
        for a in [key, *aliases]:
            pool[norm(a)] = key
    best = difflib.get_close_matches(n, list(pool), n=2, cutoff=cutoff)
    keys = {pool[b] for b in best}
    return pool[best[0]] if best and len(keys) == 1 else None
