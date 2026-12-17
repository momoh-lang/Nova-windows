"""البرامج والألعاب المثبّتة على الجهاز: اختصارات قائمة Start وسطح المكتب + مكتبات Steam و Epic.

يسمح لـ«افتح ماينكرافت / شغل فالورانت / افتح steam» بالعمل دون إضافة كل لعبة يدويًا في catalog.py.

الأمان (أقل صلاحية):
  * لا نشغّل نصًا من كلام المستخدم أبدًا: نبحث عن اسم داخل قائمة بنيناها من ملفات المستخدم نفسه، ثم لا نشغّل إلا هدفًا من
    القائمة البيضاء: اختصار .lnk/.url داخل مجلدات الفحص، أو steam://rungameid/<رقم>، أو رابط Epic launcher بصيغته الرسمية.
  * يُعاد الحل وقت التنفيذ (الأداة تستقبل الاسم لا المسار) ويُتحقق من الهدف مرة ثانية.
المطابقة: نصية مباشرة، أو «هيكل صوتي» (حروف ساكنة فقط) يطابق النطق العربي باللاتيني: «فالورانت» ↔ Valorant، «ماينكرافت» ↔ Minecraft.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from app.utils.logger import get_logger

log = get_logger("nova.installed")

_SKIP_WORDS = ("uninstall", "readme", "release notes", "documentation", "manual", "website", "help", "license",
               "configure", "settings tool", "إلغاء", "تعليمات")
_STEAM_URI = re.compile(r"^steam://rungameid/\d{1,12}$")
_EPIC_URI = re.compile(r"^com\.epicgames\.launcher://apps/[\w%.\-]+\?action=launch&silent=true$")
CACHE_SECONDS = 300


@dataclass(frozen=True)
class Entry:
    name: str
    target: str          # مسار اختصار أو رابط steam/epic
    kind: str            # shortcut | steam | epic


# ------------------------------------------------------------------ مطابقة الأسماء
_AR = {"ا": "", "أ": "", "إ": "", "آ": "", "ء": "", "ئ": "", "ؤ": "", "ى": "", "ي": "", "و": "", "ع": "", "ة": "h",
       "ب": "b", "ت": "t", "ث": "s", "ج": "g", "ح": "h", "خ": "k", "د": "d", "ذ": "z", "ر": "r", "ز": "z", "س": "s",
       "ش": "x", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "غ": "g", "ف": "f", "ق": "k", "ك": "k", "ل": "l", "م": "m",
       "ن": "n", "ه": "h"}
_DIACRITICS = re.compile(r"[\u064B-\u0652\u0640]")


def key(s: str) -> str:
    """مفتاح نصي بسيط: أحرف صغيرة وأرقام فقط."""
    s = _DIACRITICS.sub("", (s or "").lower())
    return re.sub(r"[^0-9a-z\u0600-\u06FF]+", "", s)


def skeleton(s: str) -> str:
    """هيكل صوتي من الحروف الساكنة، موحّد بين العربية واللاتينية."""
    s = _DIACRITICS.sub("", (s or "").lower())
    s = "".join(_AR.get(ch, ch) for ch in s)
    for a, b in (("sh", "x"), ("ch", "x"), ("th", "t"), ("ph", "f"), ("kh", "k"), ("gh", "g"), ("ck", "k"), ("qu", "k")):
        s = s.replace(a, b)
    s = re.sub(r"c(?=[eiy])", "s", s)
    s = s.translate(str.maketrans({"v": "f", "p": "b", "j": "g", "q": "k", "c": "k"}))
    s = s.replace("x", "x")
    s = re.sub(r"[^a-z]", "", s)
    s = re.sub(r"[aeiouyw]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def _score(query: str, name: str) -> float:
    qk, nk = key(query), key(name)
    if not qk or not nk:
        return 0.0
    if qk == nk:
        return 1.0
    if len(qk) >= 3 and (nk.startswith(qk) or qk.startswith(nk)):
        # A prefix is only a candidate, never proof of identity. For example,
        # "powershell" must not silently launch a shortcut named "PowerShell 7 (x64)".
        return 0.88
    if len(qk) >= 4 and (qk in nk or nk in qk):
        # FIX (PR #1 CI investigation): partial containment alone is not strong enough
        # evidence for the "confident" threshold. "chrom" inside "Google Chrome" (a real
        # Start Menu shortcut on any machine) used to score 0.92, so the parser silently
        # planned open_installed() instead of asking the typo-confirmation question.
        # Keep it a strong candidate the user is asked about, but never auto-launch.
        return 0.88
    qs, ns = skeleton(query), skeleton(name)
    if len(qs) >= 3 and len(ns) >= 3:
        if qs == ns:
            return 0.93
        words = [w for w in re.split(r"[\s\-_:]+", name) if w]      # «Minecraft Launcher» ← «ماينكرافت»
        for i in range(1, len(words)):
            if skeleton("".join(words[:i])) == qs:
                return 0.92
        return 0.9 * difflib.SequenceMatcher(None, qs, ns).ratio()
    return 0.0


def best_matches(query: str, entries: Iterable[Entry]) -> List[Tuple[float, Entry]]:
    scored = [(_score(query, e.name), e) for e in entries]
    scored = [x for x in scored if x[0] > 0]
    scored.sort(key=lambda x: (-x[0], x[1].name))
    return scored


def match(query: str, entries: Iterable[Entry]) -> Tuple[Optional[Entry], bool]:
    """(أفضل مطابقة، واثق؟). واثق = درجة عالية وبلا منافس قريب باسم مختلف."""
    ranked = best_matches(query, entries)
    if not ranked:
        return None, False
    top_s, top = ranked[0]
    rivals = [e for s, e in ranked[1:] if s >= top_s - 0.04 and key(e.name) != key(top.name)]
    if top_s >= 0.9 and not rivals:
        return top, True
    if top_s >= 0.72:
        return top, False
    return None, False


# ------------------------------------------------------------------ الفحص
def default_roots() -> List[Path]:
    env = os.environ.get
    cands = [Path(env("ProgramData", "")) / "Microsoft/Windows/Start Menu/Programs" if env("ProgramData") else None,
             Path(env("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs" if env("APPDATA") else None,
             Path(env("USERPROFILE", "")) / "Desktop" if env("USERPROFILE") else None,
             Path(env("USERPROFILE", "")) / "OneDrive/Desktop" if env("USERPROFILE") else None,
             Path(env("PUBLIC", "")) / "Desktop" if env("PUBLIC") else None]
    return [p for p in cands if p is not None]


def default_steam_dirs() -> List[Path]:
    env = os.environ.get
    out: List[Path] = []
    for base in (env("ProgramFiles(x86)"), env("ProgramFiles")):
        if base:
            out.append(Path(base) / "Steam")
    return out


def default_epic_dir() -> Optional[Path]:
    pd = os.environ.get("ProgramData")
    return Path(pd) / "Epic/EpicGamesLauncher/Data/Manifests" if pd else None


def _clean_name(stem: str) -> str:
    return re.sub(r"\s*-\s*shortcut$", "", stem, flags=re.I).strip()


def _scan_shortcuts(roots: Iterable[Path]) -> List[Entry]:
    out: List[Entry] = []
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for p in root.rglob("*"):
                if p.suffix.lower() in (".lnk", ".url") and p.is_file():
                    name = _clean_name(p.stem)
                    if name and not any(w in name.lower() for w in _SKIP_WORDS):
                        out.append(Entry(name, str(p), "shortcut"))
        except OSError:
            log.warning("تعذر فحص %s", root.name)
    return out


def _steam_libraries(steam_dirs: Iterable[Path]) -> List[Path]:
    libs: List[Path] = []
    for sd in steam_dirs:
        apps = sd / "steamapps"
        if apps.is_dir():
            libs.append(apps)
        vdf = apps / "libraryfolders.vdf"
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            lib = Path(m.group(1).replace("\\\\", "\\")) / "steamapps"
            if lib.is_dir() and lib not in libs:
                libs.append(lib)
    return libs


def _scan_steam(steam_dirs: Iterable[Path]) -> List[Entry]:
    out: List[Entry] = []
    for lib in _steam_libraries(steam_dirs):
        try:
            for acf in lib.glob("appmanifest_*.acf"):
                text = acf.read_text(encoding="utf-8", errors="replace")
                appid = re.search(r'"appid"\s+"(\d+)"', text)
                name = re.search(r'"name"\s+"([^"]+)"', text)
                if appid and name and not any(w in name.group(1).lower() for w in ("redistributable", "steamworks", "proton")):
                    out.append(Entry(name.group(1), f"steam://rungameid/{appid.group(1)}", "steam"))
        except OSError:
            log.warning("تعذر قراءة مكتبة Steam")
    return out


def _scan_epic(epic_dir: Optional[Path]) -> List[Entry]:
    out: List[Entry] = []
    if not epic_dir or not epic_dir.is_dir():
        return out
    for item in epic_dir.glob("*.item"):
        try:
            d = json.loads(item.read_text(encoding="utf-8", errors="replace"))
            name, ns, cid, app = d.get("DisplayName"), d.get("CatalogNamespace"), d.get("CatalogItemId"), d.get("AppName")
            if name and ns and cid and app and not d.get("bIsIncompleteInstall"):
                uri = f"com.epicgames.launcher://apps/{ns}%3A{cid}%3A{app}?action=launch&silent=true"
                if _EPIC_URI.match(uri):
                    out.append(Entry(str(name), uri, "epic"))
        except (OSError, ValueError, AttributeError):
            continue
    return out


def scan(roots: Optional[Iterable[Path]] = None, steam_dirs: Optional[Iterable[Path]] = None,
         epic_dir: Optional[Path] = None) -> List[Entry]:
    """يرجع كل ما وجده (بلا تكرار بالاسم، الألعاب أولًا ثم الاختصارات). لا يرفع استثناء."""
    try:
        entries = (_scan_steam(default_steam_dirs() if steam_dirs is None else steam_dirs)
                   + _scan_epic(default_epic_dir() if epic_dir is None else epic_dir)
                   + _scan_shortcuts(default_roots() if roots is None else roots))
    except Exception:
        log.exception("فحص البرامج المثبتة فشل")
        return []
    seen, uniq = set(), []
    for e in entries:
        k = key(e.name)
        if k and k not in seen:
            seen.add(k)
            uniq.append(e)
    return uniq


_cache: Tuple[float, List[Entry]] = (0.0, [])
_lock = threading.Lock()


def entries(force: bool = False) -> List[Entry]:
    global _cache
    with _lock:
        if force or time.monotonic() - _cache[0] > CACHE_SECONDS or not _cache[1]:
            _cache = (time.monotonic(), scan())
        return list(_cache[1])


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = (0.0, [])


def find(query: str) -> Tuple[Optional[Entry], bool]:
    """(أفضل مطابقة، واثق؟) من البرامج المثبّتة، مع تفضيل تهجئة الفهرس عند الشك.

    FIX (PR #1 CI investigation): على أجهزة Windows حقيقية (مثل عدّاء CI) توجد اختصارات
    مثل «Google Chrome» في قائمة Start، فكان «open chrom» يجد مطابقة جزئية غير واثقة
    ويسأل عن «Google Chrome» بدل سؤال التهجئة المعروف «chrome»، بينما على Linux (لا
    اختصارات) كان يسأل «chrome» دائمًا. لضمان سلوك حتمي موحّد عبر الأجهزة: إذا كان
    الاسم يشبه خطأً إملائيًا لبرنامج معروف في catalog.py فلا نرجع المرشّح المثبّت
    الضبابي؛ يرجع المحلّل عندئذ لسؤال الفهرس الثابت (وبعد تأكيد المستخدم يفتح عبر open_app)."""
    entry, sure = match(query, entries())
    if entry is not None and not sure:
        from app.computer.catalog import suggest_app    # استيراد محلي: لا دورة استيراد
        if suggest_app(query):
            return None, False
    return entry, sure


def is_allowed_target(target: str, roots: Optional[Iterable[Path]] = None) -> bool:
    if _STEAM_URI.match(target) or _EPIC_URI.match(target):
        return True
    p = Path(target)
    if p.suffix.lower() not in (".lnk", ".url"):
        return False
    try:
        rp = p.resolve()
        return rp.is_file() and any(rp.is_relative_to(r.resolve()) for r in (default_roots() if roots is None else roots))
    except (OSError, ValueError):
        return False