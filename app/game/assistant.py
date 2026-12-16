"""Game Assistant (اختياري، مطفأ افتراضيًا) — لألعاب محلية وتجارب خاصة بك فقط.

ما يفعله: ينفّذ "إجراءات" (تسلسل ضغطات مفاتيح) عرّفتَها أنت في data/game_profiles.json داخل نافذة
لعبة محددة، بشرط أن تكون هي النافذة النشطة. زر STOP والأمر الصوتي يوقفانه فورًا.

ما لا يفعله ولن يفعله:
  * لا يتجاوز أي نظام حماية (Anti-Cheat) أو DRM أو عمليات محمية، ولا يحقن أو يقرأ ذاكرة أي لعبة.
  * يرفض العمل كليًا إذا اكتشف وجود برنامج Anti-Cheat معروف يعمل على الجهاز.
  * لا Aimbot ولا قراءة شاشة للعب تلقائيًا ولا أتمتة للألعاب التنافسية Online.
الكشف عن Anti-Cheat **بأفضل جهد فقط (best-effort)**: مطابقة أسماء عمليات معروفة. لا يعني غياب الاسم أن اللعبة بلا حماية،
ولا نعد بكشف كامل. مسؤوليتك ألا تستخدمه في لعبة تمنع الأتمتة في شروطها. وإذا تعذّر فحص العمليات أصلًا نرفض (فشل آمن).

شكل data/game_profiles.json:
{ "profiles": { "my_platformer": {
    "window_title": "My Platformer",
    "local_only": true,
    "actions": { "jump": [ {"key": "space", "hold": 0.1} ],
                 "run_right": [ {"key": "d", "hold": 1.0}, {"wait": 0.2} ] } } } }
"""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional

from app.tools.registry import ToolError
from app.utils.logger import get_logger
from app.utils.paths import DATA_DIR

log = get_logger("nova.game")

PROFILES_FILE = DATA_DIR / "game_profiles.json"
MAX_ACTION_STEPS = 50
MAX_ACTION_SECONDS = 30.0
MAX_HOLD = 5.0

# أسماء عمليات Anti-Cheat شائعة (قائمة تقريبية قابلة للتوسيع)
ANTICHEAT_PROCESSES = (
    "easyanticheat", "easyanticheat_eos", "beservice", "bedaisy", "battleye", "vgc", "vgtray",
    "faceitclient", "faceit", "esea", "eaanticheat", "xigncode", "nprotect", "gameguard",
    "equ8", "punkbuster", "pnkbstr", "mhyprot", "ricochet", "anticheat",
)
_ALLOWED_KEY = re.compile(
    r"^(?:[a-z0-9]|space|enter|esc|tab|shift|ctrl|up|down|left|right|f(?:[1-9]|1[0-2]))$"
)


class GameAssistant:
    def __init__(self, settings, backend, stop, profiles_path=None,
                 process_lister: Optional[Callable[[], List[str]]] = None):
        self.settings = settings
        self.backend = backend
        self.stop = stop
        self.path = profiles_path or PROFILES_FILE
        self._lister = process_lister

    # ------------------------------------------------------------ الملفات
    def load_profiles(self) -> Dict[str, dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            raise ToolError(f"ملف game_profiles.json غير صالح: {e}") from e
        profiles = data.get("profiles", {}) if isinstance(data, dict) else {}
        return profiles if isinstance(profiles, dict) else {}

    # ------------------------------------------------------------ الحماية
    def protected_software_running(self) -> Optional[List[str]]:
        """أسماء عمليات حماية معروفة تعمل الآن (بأفضل جهد). None = تعذّر الفحص (لا نخمّن)."""
        try:
            names = self._lister() if self._lister else self.backend.list_processes()
        except Exception:
            log.exception("process listing failed")
            return None
        if not names:                       # قائمة فارغة/غير متاحة ليست دليلًا على الأمان
            return None
        return sorted({n for n in names for p in ANTICHEAT_PROCESSES if p in n.lower()})

    def _require_ready(self) -> None:
        if not self.settings.game_assistant_enabled:
            raise ToolError("Game Assistant مطفأ في الإعدادات.")
        found = self.protected_software_running()
        if found is None:
            raise ToolError("رفضت للاحتياط: لا أستطيع فحص البرامج الجارية للتأكد من غياب أنظمة الحماية (Anti-Cheat). "
                            "الفحص تقريبي ولا يضمن شيئًا.")
        if found:
            raise ToolError("رفضت: يبدو أن نظام حماية/Anti-Cheat يعمل على جهازك (" + ", ".join(found[:3]) +
                            "). NOVA لا ترسل مدخلات للألعاب المحمية. (الكشف بأفضل جهد، وقد لا يشمل كل الأنظمة.)")

    # ------------------------------------------------------------ التنفيذ
    def list_actions(self) -> str:
        self._require_ready()
        profiles = self.load_profiles()
        if not profiles:
            return "لا توجد ملفات ألعاب. أنشئ data/game_profiles.json (انظر README)."
        return " | ".join(f"{name}: {', '.join(p.get('actions', {}))}" for name, p in profiles.items())

    def run_action(self, profile: str, action: str) -> str:
        self._require_ready()
        profiles = self.load_profiles()
        prof = profiles.get(profile) or next(
            (p for n, p in profiles.items() if n.lower() == str(profile).lower()), None)
        if prof is None:
            raise ToolError(f"لا يوجد ملف لعبة باسم «{profile}»")
        if prof.get("local_only") is not True:
            raise ToolError("الملف يجب أن يحتوي \"local_only\": true (لعبة محلية/تجربة خاصة، وليست Online تنافسية).")
        steps = (prof.get("actions") or {}).get(action)
        if not isinstance(steps, list) or not steps:
            raise ToolError(f"لا يوجد إجراء «{action}» في «{profile}»")
        if len(steps) > MAX_ACTION_STEPS:
            raise ToolError(f"الإجراء أطول من {MAX_ACTION_STEPS} خطوة")
        title = str(prof.get("window_title", "")).strip()
        if not title:
            raise ToolError("الملف بلا window_title")

        total = 0.0
        plan = []
        for st in steps:
            if not isinstance(st, dict):
                raise ToolError("خطوة غير صالحة في الإجراء")
            if "wait" in st:
                w = float(st["wait"])
                total += w
                plan.append(("wait", None, max(0.0, min(MAX_HOLD, w))))
            else:
                key = str(st.get("key", "")).lower()
                if not _ALLOWED_KEY.match(key):
                    raise ToolError(f"مفتاح غير مسموح في إجراءات الألعاب: {key!r}")
                hold = max(0.0, min(MAX_HOLD, float(st.get("hold", 0.05))))
                total += hold + 0.03
                plan.append(("key", key, hold))
        if total > MAX_ACTION_SECONDS:
            raise ToolError(f"الإجراء أطول من {MAX_ACTION_SECONDS:g} ثانية")

        active = self.backend.active_window_title()
        if title.lower() not in (active or "").lower():
            raise ToolError(f"نافذة اللعبة «{title}» ليست النشطة الآن. اجعلها في المقدمة ثم أعد المحاولة.")

        sent = 0
        for kind, key, secs in plan:
            self.stop.check()
            if kind == "wait":
                self.stop.wait(secs)
                continue
            self.backend.key_down(key)
            try:
                self.stop.wait(max(secs, 0.01))
            finally:
                self.backend.key_up(key)            # نرفع المفتاح دائمًا حتى عند STOP
            sent += 1
            self.stop.wait(0.03)
        return f"نفّذت «{action}» في «{profile}» ({sent} ضغطة)"
