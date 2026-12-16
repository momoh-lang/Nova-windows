"""المحلّل المحلي للأوامر (Offline، بدون API): عربي + إنجليزي، يدعم خطوات متعددة.

"افتح كروم ثم ابحث عن الطقس" ← [open_app(chrome), search_web(الطقس)]

لو أي جزء من الجملة غير مفهوم، لا يُنفَّذ شيء (نرفض الخطة كلها بدل تنفيذ نصفها).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Union

from app.ai.plan import Plan, Step
from app.computer import installed
from app.computer.catalog import (normalize_url, resolve_app, resolve_folder, resolve_site,
                                  suggest_app)
from app.memory.session import SessionMemory
from app.utils.textnorm import is_arabic, norm

_PREFIX = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:nova|نوفا)\s*[,:،]?\s*|^يا\s+نوفا\s*[,:،]?\s*"
)
_POLITE_START = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+|please\s+|pls\s+|i\s+want\s+you\s+to\s+|i\s+need\s+you\s+to\s+|"
    r"لو\s+سمحت\s+|من\s+فضلك\s+|ممكن\s+|عايز\s+|عاوز\s+|عايزك\s+|عاوزك\s+|عايزه\s+|اريد\s+|ابي\s+|بدي\s+|تقدر\s+|تقدري\s+|"
    r"يلا\s+|طب\s+|بقي\s+|معلش\s+|لو\s+تكرمت\s+|انا\s+عايز\s+|انا\s+عاوز\s+|عايز\s+انت\s+|ينفع\s+|اقدر\s+)+"
)
_POLITE_END = re.compile(r"\s+(?:please|pls|لو\s+سمحت|من\s+فضلك|يا\s+نوفا)$")

_OPEN = r"(?:open|launch|start|run|go\s+to|navigate\s+to|take\s+me\s+to|افتح|افتحي|افتحلي|تفتح|تفتحلي|تفتح\s+لي|تشغل|تشغللي|افتح\s+لي|فتحلي|فتح|شغل|شغلي|شغللي|شغل\s+لي|روح\s+(?:علي|الي)|اذهب\s+الي|ادخل\s+(?:علي|الي))"
_CLOSE = r"(?:close|quit|exit|kill|اقفل|اقفلي|اقفللي|تقفل|تقفللي|تسكر|تسكرلي|اقفل\s+لي|قفل|قفللي|اغلق|اغلقي|سكر|سكري|سكرلي|سكر\s+لي)"
_SEARCH = r"(?:search(?:\s+the\s+web)?(?:\s+for)?|google|look\s+up|find\s+online|ابحث(?:\s+عن)?|تدور(?:\s+علي)?|تدورلي(?:\s+علي)?|ابحثلي(?:\s+عن)?|دور\s+علي|دورلي(?:\s+علي)?|دور\s+لي(?:\s+علي)?|سيرش(?:\s+عن)?|جوجل)"
_TYPE = r"(?:type|write|enter\s+text|اكتب|اكتبي|اكتبلي)"
_PRESS = r"(?:press|hit|use\s+shortcut|shortcut|اضغط|اضغطي|كبس)"
_DELETE = r"(?:delete|remove|trash|احذف|احذفي|امسح|امسحي|امسحلي|شيل|شيلي)"

_VERB_AHEAD = rf"(?={_OPEN}|{_CLOSE}|{_SEARCH}|{_TYPE}|{_PRESS}|{_DELETE})"
_SPLIT = re.compile(
    r"\s*(?:,\s*)?\b(?:and\s+then|then|after\s+that|afterwards|next)\b\s+|"
    r"\s+(?:ثم|وبعدين|وبعد\s+كده|وبعد\s+ذلك|وبعدها|بعدين|بعدها|بعد\s+كده)\s+|\s+ثم\s*|\s*;\s*|"
    # «افتح كروم وافتح الحاسبة» / «open chrome and open notepad» / «افتح كروم، افتح المفكرة»: نقسم فقط قبل فعل أمر معروف
    rf"\s*[,،]\s*{_VERB_AHEAD}|\s+(?:and|و)\s+{_VERB_AHEAD}|\s+و{_VERB_AHEAD}"
)

_KEY_WORDS = {"control": "ctrl", "ctl": "ctrl", "windows": "win", "return": "enter", "escape": "esc",
              "كونترول": "ctrl", "انتر": "enter", "الت": "alt", "شيفت": "shift", "تاب": "tab", "ايسكيب": "esc"}
_FOLDER_WORDS = r"(?:folder|directory|مجلد|فولدر|المجلد)"
_NUM = r"(-?\d{1,5})"


_OPEN_TOOLS = ("open_app", "open_website", "open_path", "open_installed")


@dataclass
class Clarify:
    """النية غير واضحة: نسأل المستخدم. build(answer) يرجع جملة بديلة نكمل بها، أو None = ألغِ."""
    question: str
    build: Callable[[str], Optional[str]]


_YES = {"yes", "y", "yeah", "yep", "ok", "okay", "sure", "correct", "right",
        "نعم", "ايوه", "ايوا", "اه", "اجل", "تمام", "اوكي", "صح", "ايوة"}
_CANCEL = {"no", "n", "nope", "cancel", "stop", "never mind", "nevermind", "لا", "الغي", "الغاء", "خلاص", "مش عايز"}


def is_yes(answer: str) -> bool:
    return norm(answer).strip(" .!؟?") in _YES


def is_cancel(answer: str) -> bool:
    return norm(answer).strip(" .!؟?") in _CANCEL


def _clean(text: str) -> str:
    t = norm(text)
    t = re.sub(r"[?!.؟،]+$", "", t).strip()
    t = _PREFIX.sub("", t).strip()
    t = _POLITE_START.sub("", t).strip()
    t = _POLITE_END.sub("", t).strip()
    return t


def _unquote(s: str) -> str:
    return s.strip().strip("\"'“”«»").strip()


def split_clauses(text: str) -> List[str]:
    t = _clean(text)
    parts = [p.strip() for p in _SPLIT.split(t) if p and p.strip()]
    return [_clean(p) for p in parts if _clean(p)]


class CommandParser:
    def __init__(self, session: Optional[SessionMemory] = None):
        self.session = session or SessionMemory()

    # ------------------------------------------------------------------ عام
    def parse(self, raw: str) -> Plan:
        raw = (raw or "").strip()
        if not raw:
            return Plan(error="لم أسمع شيئًا")
        ar = is_arabic(raw)
        chat = self._chitchat(_clean(raw), ar)
        if chat:
            return Plan(reply=chat)

        clauses = split_clauses(raw)
        raw_parts = [p.strip() for p in _SPLIT.split(raw.strip()) if p and p.strip()]
        if len(raw_parts) != len(clauses):
            raw_parts = clauses
        return self._build(clauses, raw_parts, 0, [], self.session.last_app, ar)

    def _build(self, clauses: List[str], raws: List[str], start: int, steps: List[Step],
               last_app: Optional[str], ar: bool) -> Plan:
        """يحلّل الجمل بالترتيب. last_app يُحدَّث أثناء البناء، فـ«افتح نوتباد ثم اقفلها» تفهم الضمير."""
        steps = list(steps)
        for i in range(start, len(clauses)):
            got = self._parse_clause(clauses[i], raws[i], last_app)
            if isinstance(got, Clarify):
                snapshot = list(steps)
                return Plan(
                    question=got.question,
                    on_answer=lambda answer, i=i, got=got, snap=snapshot, la=last_app:
                        self._resume(clauses, raws, i, got, answer, snap, la, ar),
                )
            if got is None and i > start and steps and steps[-1].tool in _OPEN_TOOLS:
                # جملة بلا فعل بعد أمر فتح: «افتح كروم وبعدين الحاسبة» ← نعيد استخدام «افتح»
                again = self._parse_clause(f"open {clauses[i]}", f"open {raws[i]}", last_app)
                if isinstance(again, list):
                    got = again
            if got is None:
                msg = (f"لم أفهم: «{clauses[i]}»" if ar else f"I didn't understand: “{clauses[i]}”")
                return Plan(error=msg)
            steps.extend(got)
            for st in got:
                if st.tool == "open_app":
                    last_app = resolve_app(st.args.get("name", "")) or last_app
        if not steps:
            return Plan(error="لم أفهم الأمر" if ar else "I didn't understand that")
        return Plan(steps=steps)

    def _resume(self, clauses, raws, i, clarify: Clarify, answer: str, steps, last_app, ar) -> Plan:
        if is_cancel(answer):
            return Plan(reply="تمام، ألغيت الأمر." if ar else "OK, cancelled.")
        replacement = clarify.build(answer.strip())
        if replacement is None:
            return Plan(reply="تمام، ألغيت الأمر." if ar else "OK, cancelled.")
        new_clauses = clauses[:i] + [norm(replacement)] + clauses[i + 1:]
        new_raws = raws[:i] + [replacement] + raws[i + 1:]
        return self._build(new_clauses, new_raws, i, steps, last_app, ar)

    # ------------------------------------------------------------------ محادثة
    def _chitchat(self, t: str, ar: bool) -> Optional[str]:
        if re.fullmatch(r"(?:hi|hello|hey|hola|مرحبا|اهلا|السلام عليكم|هاي|هلا|صباح الخير|مساء الخير)(?: nova| نوفا)?", t):
            return "أهلاً! كيف أساعدك؟" if ar else "Hi! How can I help?"
        if re.fullmatch(r"(?:thanks|thank you|thx|شكرا|شكرا لك|تسلم|يعطيك العافيه)", t):
            return "على الرحب والسعة!" if ar else "You're welcome!"
        if re.fullmatch(r"(?:what time is it|what is the time|time|كم الساعه|الساعه كام|كم الوقت)", t):
            now = time.strftime("%H:%M")
            return f"الساعة الآن {now}" if ar else f"It's {now}"
        if re.fullmatch(r"(?:what is the date|what day is it|date|today|ما هو التاريخ|ايش التاريخ|تاريخ اليوم|ما تاريخ اليوم)", t):
            d = time.strftime("%Y-%m-%d")
            return f"تاريخ اليوم {d}" if ar else f"Today is {d}"
        if re.fullmatch(r"(?:who are you|what can you do|help|مين انت|من انت|ماذا تستطيع ان تفعل|تقدر تعمل ايه|مساعده)", t):
            return ("أنا NOVA. أفتح البرامج والمواقع، أبحث، أكتب، أتحكم بالماوس والكيبورد وألتقط الشاشة — "
                    "حسب الصلاحيات التي فعّلتها. جرّب: «افتح الحاسبة ثم ابحث عن الطقس».") if ar else (
                    "I'm NOVA. I can open apps and sites, search, type, control mouse/keyboard and take "
                    "screenshots — within the permissions you enabled. Try: “open calculator then search weather”.")
        return None

    # ------------------------------------------------------------------ جملة واحدة
    def _parse_clause(self, t: str, raw_clause: str,
                      last_app: Optional[str] = None) -> Union[None, List[Step], Clarify]:
        m: Optional[re.Match]
        Q = (lambda ar_text, en_text: ar_text if is_arabic(raw_clause) else en_text)

        # ---- أوامر ناقصة: نسأل بدل التخمين
        if re.fullmatch(_OPEN, t):
            return Clarify(Q("ماذا تريد أن أفتح؟", "What should I open?"), lambda a: f"open {a}")
        if re.fullmatch(_CLOSE, t):
            return Clarify(Q("أي برنامج تريد أن أغلقه؟", "Which app should I close?"), lambda a: f"close {a}")
        if re.fullmatch(_SEARCH, t):
            return Clarify(Q("عن ماذا أبحث؟", "What should I search for?"), lambda a: f"search for {a}")
        if re.fullmatch(_TYPE, t):
            return Clarify(Q("ماذا أكتب؟", "What should I type?"), lambda a: f"type {a}")
        # حذف بضمير (احذفها/delete it): لا نخمّن أبدًا ما يُحذف
        if re.fullmatch(rf"{_DELETE}\s*(?:it|that|this|ها|ه|هذا|هذه|ذلك)?|(?:احذفها|امسحها|احذفه|امسحه|شيلها)", t):
            return Clarify(Q("أي ملف تريد حذفه؟ اكتب المسار الكامل.", "Which file should I delete? Give the full path."), lambda a: f"delete {a}")

        # ---- لقطة شاشة
        if re.fullmatch(r"(?:take\s+(?:a\s+)?screen\s?shot|screen\s?shot|capture\s+(?:the\s+)?screen|لقطه\s+(?:ال)?شاشه|خد\s+(?:لقطه|سكرين\s?شوت)|سكرين\s?شوت|صور\s+الشاشه)", t):
            return [Step("take_screenshot", {}, "لقطة شاشة")]

        # ---- تبديل النوافذ
        if re.fullmatch(r"(?:alt\s*\+?\s*tab|switch\s+(?:the\s+)?(?:window|windows|app)s?|next\s+window|بدل\s+(?:ال)?نافذه|غير\s+(?:ال)?نافذه|النافذه\s+(?:اللي\s+)?بعدها)", t):
            return [Step("switch_window", {}, "تبديل النافذة")]
        m = re.fullmatch(r"(?:switch\s+to|focus(?:\s+on)?|go\s+to\s+window|روح\s+(?:ل|الي)\s*نافذه|بدل\s+الي)\s+(.+)", t)
        if m and not re.search(_FOLDER_WORDS, t):
            target = _unquote(m.group(1))
            key = resolve_app(target)
            return [Step("switch_window", {"title": key or target}, f"تفعيل نافذة {target}")]
        if re.fullmatch(r"(?:list|show)\s+(?:open\s+)?windows|اعرض\s+النوافذ", t):
            return [Step("list_windows", {}, "عرض النوافذ")]

        # ---- انتظار
        m = re.fullmatch(rf"(?:wait|انتظر|استني)\s+(?:for\s+)?{_NUM}\s*(?:seconds?|secs?|s|ثانيه|ثواني|ثانية)?", t)
        if m:
            return [Step("wait", {"seconds": int(m.group(1))}, f"انتظار {m.group(1)} ثانية")]

        # ---- الشاشة
        if re.fullmatch(r"(?:what(?:'s| is)\s+on\s+(?:the\s+|my\s+)?screen|inspect\s+(?:the\s+)?screen|read\s+(?:the\s+)?screen|describe\s+(?:the\s+)?screen|ماذا\s+(?:يوجد\s+)?(?:علي|على)\s+(?:ال)?شاشه|اقرا\s+(?:ال)?شاشه|وصف\s+(?:ال)?شاشه)", t):
            return [Step("inspect_screen", {}, "فحص الشاشة")]
        m = re.fullmatch(r"(?:click\s+(?:on\s+)?|press\s+(?:the\s+)?button\s+|اضغط\s+(?:علي|على)\s+|انقر\s+(?:علي|على)\s+)(?:the\s+)?(.+?)(?:\s+button|\s+زر)?", t)
        if m and not re.match(r"(?:at\s+)?\d", m.group(1)):
            return [Step("click_element", {"text": _unquote(m.group(1))}, "الضغط على " + m.group(1))]

        # ---- Game Assistant
        m = re.fullmatch(r"game\s+(?:run\s+)?(\S+)\s+(\S+)", t)
        if m and m.group(1) != "list":
            return [Step("game_action", {"profile": m.group(1), "action": m.group(2)}, "إجراء لعبة")]
        if re.fullmatch(r"game\s+(?:list|actions)|اجراءات\s+(?:ال)?العاب", t):
            return [Step("game_list", {}, "عرض إجراءات الألعاب")]

        # ---- ماوس
        m = re.fullmatch(rf"(?:move\s+(?:the\s+)?(?:mouse|cursor)\s+to|حرك\s+(?:ال)?ماوس\s+(?:الي|ل))\s*{_NUM}\s*[, ]\s*{_NUM}", t)
        if m:
            return [Step("mouse_move", {"x": int(m.group(1)), "y": int(m.group(2))}, "تحريك الماوس")]
        m = re.fullmatch(rf"(double[\s-]+click|right[\s-]+click|middle[\s-]+click|click|انقر\s+مرتين|كليك\s+يمين|كليك\s+مزدوج|انقر|اضغط\s+كليك|كليك)(?:\s+(?:at|on)?\s*{_NUM}\s*[, ]\s*{_NUM})?", t)
        if m:
            kind = m.group(1)
            btn = "right" if ("right" in kind or "يمين" in kind) else ("middle" if "middle" in kind else "left")
            clicks = 2 if ("double" in kind or "مرتين" in kind or "مزدوج" in kind) else 1
            args = {"button": btn, "clicks": clicks}
            if m.group(2) is not None:
                args.update(x=int(m.group(2)), y=int(m.group(3)))
            return [Step("mouse_click", args, "نقر بالماوس")]
        m = re.fullmatch(r"(?:scroll|مرر)\s*(up|down|لاعلي|لفوق|لاسفل|لتحت)(?:\s+(\d{1,4}))?", t)
        if m:
            up = m.group(1) in ("up", "لاعلي", "لفوق")
            amt = int(m.group(2) or 500)
            return [Step("mouse_scroll", {"amount": amt if up else -amt}, "تمرير")]

        # ---- كتابة
        m = re.fullmatch(rf"{_TYPE}\s+(.+)", t)
        if m:
            original = self._after_verb(raw_clause, _TYPE, m.group(1))
            return [Step("type_text", {"text": _unquote(original)}, "كتابة نص")]

        # ---- مفاتيح
        m = re.fullmatch(rf"{_PRESS}\s+(?:the\s+)?(?:keys?\s+)?(.+)", t)
        if m:
            keys = self._keys_from(m.group(1))
            if keys:
                return [Step("press_keys", {"keys": keys}, "ضغط " + "+".join(keys))]

        # ---- حذف
        m = re.fullmatch(rf"{_DELETE}\s+(?:the\s+)?(?:file\s+|ملف\s+)?(.+)", t)
        if m:
            path = self._after_verb(raw_clause, _DELETE, m.group(1))
            path = re.sub(r"^(?:the\s+)?(?:file\s+|ملف\s+)?", "", path.strip(), flags=re.I)
            return [Step("delete_path", {"path": _unquote(path)}, "حذف " + path)]

        # ---- بحث
        m = re.fullmatch(rf"(?:(?:search|ابحث|دور|سيرش)\s+(?:on\s+|في\s+|علي\s+)?(youtube|يوتيوب|bing|google|جوجل)\s+(?:for\s+|عن\s+)?|(youtube|يوتيوب)\s+search\s+(?:for\s+)?){'(.+)'}", t)
        if m:
            eng = m.group(1) or m.group(2)
            engine = "youtube" if eng in ("youtube", "يوتيوب") else ("bing" if eng == "bing" else "google")
            return [Step("search_web", {"query": _unquote(m.group(3)), "engine": engine}, "بحث")]
        m = re.fullmatch(rf"{_SEARCH}\s+(.+)", t)
        if m:
            q = _unquote(m.group(1))
            q = re.sub(r"^(?:for|عن)\s+", "", q)
            if q:
                return [Step("search_web", {"query": q, "engine": "google"}, f"بحث عن {q}")]

        # ---- إغلاق
        m = re.fullmatch(rf"{_CLOSE}\s+(?:the\s+)?(.+)", t)
        if m:
            target = _unquote(m.group(1))
            if target in ("it", "that", "this", "ها", "هذا", "هذه", "ذلك"):
                if last_app:
                    return [Step("close_app", {"name": last_app}, f"إغلاق {last_app}")]
                return Clarify(Q("أي برنامج تريد أن أغلقه؟", "Which app should I close?"), lambda a: f"close {a}")
            if resolve_app(target):
                return [Step("close_app", {"name": target}, f"إغلاق {target}")]
            hint = suggest_app(target)
            if hint:
                return Clarify(Q(f"تقصد «{hint}»؟ (نعم/لا)", f"Did you mean “{hint}”? (yes/no)"), lambda a, h=hint: f"close {h}" if is_yes(a) else None)
            return None
        m = re.fullmatch(r"(?:اقفلها|اغلقها|سكرها|اقفله|اغلقه|سكره|close\s+it)", t)
        if m:
            if last_app:
                return [Step("close_app", {"name": last_app}, f"إغلاق {last_app}")]
            return Clarify(Q("أي برنامج تريد أن أغلقه؟", "Which app should I close?"), lambda a: f"close {a}")

        # ---- فتح (برنامج / موقع / مجلد / ملف)
        m = re.fullmatch(rf"{_OPEN}\s+(?:the\s+|app\s+|برنامج\s+|تطبيق\s+)?(.+)", t)
        if m:
            return self._open_target(_unquote(m.group(1)), raw_clause)

        return None

    # ------------------------------------------------------------------ مساعدات
    def _open_target(self, target: str, raw_clause: str) -> Union[None, List[Step], "Clarify"]:
        """«افتح كروم والحاسبة» / «open chrome, notepad and calculator»: قائمة أهداف تُقبل فقط لو كلها مفهومة."""
        if not re.search(r"[\\/~\"'«»“”]|^[a-z]:", target):
            parts = [x.strip() for x in re.split(r"\s*[,،]\s*|\s+(?:and|و)\s+|\s+و(?=\S)", target) if x.strip()]
            if len(parts) > 1:
                steps: List[Step] = []
                for part in parts:
                    got = self._open_single(part, raw_clause)
                    if not isinstance(got, list):
                        steps = []
                        break
                    steps += got
                if steps:
                    return steps
        return self._open_single(target, raw_clause)

    def _open_single(self, target: str, raw_clause: str) -> Union[None, List[Step], "Clarify"]:
        target = re.sub(r"^(?:لعبه|لعبة|game|the\s+game)\s+", "", target).strip() or target
        # مجلد/ملف صريح
        m = re.fullmatch(rf"{_FOLDER_WORDS}\s+(.+)", target)
        if m:
            return [Step("open_path", {"path": _unquote(m.group(1))}, "فتح المجلد")]
        m = re.fullmatch(r"(.+?)\s+(?:folder|directory)", target)
        if m and resolve_folder(m.group(1)):
            return [Step("open_path", {"path": m.group(1)}, "فتح المجلد")]
        if resolve_folder(target):
            return [Step("open_path", {"path": target}, "فتح المجلد")]
        if re.match(r"^(?:[a-z]:\\|~|/|\\\\)", target):
            path = self._after_verb(raw_clause, _OPEN, target)
            return [Step("open_path", {"path": _unquote(path)}, "فتح المسار")]
        # برنامج معروف قبل الموقع (كروم برنامج، يوتيوب موقع)
        if resolve_app(target):
            return [Step("open_app", {"name": target}, f"فتح {target}")]
        if resolve_site(target) or normalize_url(target):
            return [Step("open_website", {"url": target}, f"فتح {target}")]
        Q = (lambda ar_text, en_text: ar_text if is_arabic(raw_clause) else en_text)
        entry, sure = installed.find(target)             # ألعاب وبرامج مثبّتة (Start/Steam/Epic)
        if entry is not None and sure:
            return [Step("open_installed", {"name": entry.name}, f"فتح {entry.name}")]
        if entry is not None:
            return Clarify(Q(f"تقصد «{entry.name}»؟ (نعم/لا)", f"Did you mean “{entry.name}”? (yes/no)"),
                           lambda a, n=entry.name: f"open {n}" if is_yes(a) else None)
        hint = suggest_app(target)
        if hint:
            return Clarify(Q(f"تقصد «{hint}»؟ (نعم/لا)", f"Did you mean “{hint}”? (yes/no)"), lambda a, h=hint: f"open {h}" if is_yes(a) else None)
        return None

    @staticmethod
    def _after_verb(raw_clause: str, verb_pattern: str, fallback: str) -> str:
        """النص الذي يلي الفعل في الجملة الأصلية (بحالة الأحرف الأصلية)؛ وإلا النص الموحّد."""
        m = re.search(rf"(?:^|\s){verb_pattern}\s+(.+)$", raw_clause.strip(), flags=re.I | re.S)
        return m.group(1).strip() if m else fallback

    @staticmethod
    def _keys_from(text: str) -> List[str]:
        t = text.replace(" plus ", "+").replace("+", " ")
        keys = []
        for w in t.split():
            w = _KEY_WORDS.get(w, w)
            if w in ("and", "و", "the", "key"):
                continue
            keys.append(w)
        return keys if 0 < len(keys) <= 4 else []
