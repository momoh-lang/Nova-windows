"""الأدوات المدمجة: فتح/إغلاق البرامج، الويب، الملفات، الكيبورد، الماوس، النوافذ، لقطة الشاشة.

كل أداة لها مدقّق (validate_*) يعمل **قبل** تنفيذ أي خطوة في الخطة، فلا تنفَّذ خطة نصفها غير صالح.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote_plus

from app.computer.backend import BackendError, FailSafeTriggered
from app.computer import installed
from app.computer.catalog import (APPS, SEARCH_ENGINES, normalize_url, resolve_app,
                                  resolve_folder, suggest_app)
from app.security.safety import TERMINAL_TITLE
from app.security.stop import StopRequested
from app.tools.registry import Tool, ToolContext, ToolError, ToolRegistry

MAX_TYPE_CHARS = 2000
TYPE_CHUNK = 20                      # نكتب على دفعات صغيرة حتى يقاطعنا STOP خلال أجزاء من الثانية
_KEY_ALIASES = {"control": "ctrl", "ctl": "ctrl", "windows": "win", "super": "win",
                "return": "enter", "escape": "esc", "del": "delete", "pgup": "pageup", "pgdn": "pagedown"}
_NAMED_KEYS = {"enter", "esc", "tab", "space", "backspace", "delete", "up", "down", "left", "right",
               "home", "end", "pageup", "pagedown", "ctrl", "alt", "shift", "win", "insert",
               "capslock", "printscreen"} | {f"f{i}" for i in range(1, 13)}
ALLOWED_ENGINES = tuple(SEARCH_ENGINES)


def _wrap(fn):
    """يحوّل BackendError إلى ToolError، وركن الأمان (FailSafe) إلى STOP طارئ."""
    def inner(ctx: ToolContext, **kw):
        try:
            return fn(ctx, **kw)
        except FailSafeTriggered as e:
            ctx.stop.trigger("failsafe-corner")
            raise StopRequested("failsafe-corner") from e
        except BackendError as e:
            raise ToolError(str(e)) from e
    inner.__name__ = fn.__name__
    inner.__wrapped__ = fn            # inspect.signature يتبع __wrapped__ فيتحقق من أسماء المعاملات الحقيقية
    return inner


# ================================================================ مدقّقات (قبل التنفيذ)
def _unknown_app_msg(name: str) -> str:
    hint = suggest_app(name)
    base = f"لا أعرف البرنامج «{name}»."
    return base + (f" هل تقصد «{hint}»؟" if hint else f" البرامج المعروفة: {', '.join(sorted(APPS))}")


def v_open_app(ctx, a: Dict[str, Any]) -> Optional[str]:
    return None if resolve_app(str(a.get("name", ""))) else _unknown_app_msg(str(a.get("name", "")))


def v_close_app(ctx, a) -> Optional[str]:
    key = resolve_app(str(a.get("name", "")))
    if key is None:
        return _unknown_app_msg(str(a.get("name", "")))
    return None if APPS[key][1] else f"{key} لا يُغلق بهذه الطريقة"


def v_open_website(ctx, a) -> Optional[str]:
    return None if normalize_url(str(a.get("url", ""))) else f"رابط غير صالح أو غير مسموح: {a.get('url')}"


def v_search_web(ctx, a) -> Optional[str]:
    if not str(a.get("query", "")).strip():
        return "ماذا أبحث عنه؟"
    if a.get("engine", "google") not in ALLOWED_ENGINES:
        return "محرك بحث غير مدعوم"
    return None


def _resolve_path(text: str) -> Path:
    folder = resolve_folder(text)
    if folder is not None:
        return folder
    return Path(str(text).strip().strip("\"'")).expanduser()


def _exists(ctx, path: Path) -> bool:
    fn = getattr(ctx.backend, "path_exists", None)
    return True if fn is None else bool(fn(str(path)))


def v_open_path(ctx, a) -> Optional[str]:
    if not str(a.get("path", "")).strip():
        return "أي ملف أو مجلد؟"
    p = _resolve_path(a["path"])
    return None if _exists(ctx, p) else f"المسار غير موجود: {p}"


def v_delete_path(ctx, a) -> Optional[str]:
    return v_open_path(ctx, a)


def v_type_text(ctx, a) -> Optional[str]:
    t = a.get("text")
    if not isinstance(t, str) or not t:
        return "ماذا أكتب؟"
    return f"النص أطول من {MAX_TYPE_CHARS} حرف" if len(t) > MAX_TYPE_CHARS else None


def _parse_keys(keys) -> list:
    if isinstance(keys, str):
        keys = [k for k in re.split(r"[+\s]+", keys.strip()) if k]
    if not isinstance(keys, (list, tuple)):
        return []
    return [_KEY_ALIASES.get(str(k).strip().lower(), str(k).strip().lower()) for k in keys]


def v_press_keys(ctx, a) -> Optional[str]:
    ks = _parse_keys(a.get("keys"))
    if not ks or len(ks) > 4:
        return "اختصار غير صالح"
    bad = [k for k in ks if not (len(k) == 1 and k.isalnum() or k in _NAMED_KEYS)]
    return f"مفتاح غير معروف: {bad[0]}" if bad else None


def _int_ok(v) -> bool:
    try:
        int(v)
        return not isinstance(v, bool)
    except (TypeError, ValueError):
        return False


def _in_screen(ctx, x, y) -> Optional[str]:
    w, h = ctx.backend.screen_size()
    return None if 0 <= int(x) < w and 0 <= int(y) < h else f"الإحداثيات خارج الشاشة ({w}×{h})"


def v_mouse_move(ctx, a) -> Optional[str]:
    if not (_int_ok(a.get("x")) and _int_ok(a.get("y"))):
        return "إحداثيات غير صالحة"
    return _in_screen(ctx, a["x"], a["y"])


def v_mouse_click(ctx, a) -> Optional[str]:
    if a.get("button", "left") not in ("left", "right", "middle"):
        return "زر ماوس غير صالح"
    if not _int_ok(a.get("clicks", 1)):
        return "عدد نقرات غير صالح"
    x, y = a.get("x"), a.get("y")
    if (x is None) != (y is None):
        return "الإحداثيات ناقصة"
    if x is not None:
        if not (_int_ok(x) and _int_ok(y)):
            return "إحداثيات غير صالحة"
        return _in_screen(ctx, x, y)
    return None


def v_mouse_scroll(ctx, a) -> Optional[str]:
    return None if _int_ok(a.get("amount")) else "مقدار التمرير غير صالح"


def v_wait(ctx, a) -> Optional[str]:
    try:
        s = float(a.get("seconds", 1))
    except (TypeError, ValueError):
        return "مدة الانتظار غير صالحة"
    return None if 0 <= s <= 10 else "الانتظار من 0 إلى 10 ثوانٍ"


# ================================================================ حارس الطرفية (Terminal)
def _terminal_guard(ctx: ToolContext, what: str) -> None:
    """الكتابة/Enter داخل نافذة طرفية قد تنفّذ أوامر؛ نطلب تأكيدًا صريحًا وقت التنفيذ."""
    try:
        title = ctx.backend.active_window_title() or ""
    except Exception:
        return                      # لا نستطيع معرفة النافذة النشطة (pygetwindow غير مثبتة): نوثّقها في README
    if TERMINAL_TITLE.search(title):
        ok = ctx.confirm(f"النافذة النشطة تبدو طرفية ({title[:40]}). {what}") if ctx.confirm else False
        if not ok:
            raise ToolError("لم أنفّذ: النافذة النشطة طرفية ولم يتم التأكيد")


# ================================================================ الأدوات
def open_app(ctx: ToolContext, name: str) -> str:
    key = resolve_app(name)
    if key is None:
        raise ToolError(_unknown_app_msg(name))
    ctx.backend.launch(APPS[key][0])
    ctx.session.last_app = key
    return f"فتحت {key}"


def v_open_installed(ctx, a: Dict[str, Any]) -> Optional[str]:
    name = str(a.get("name", ""))
    entry, sure = installed.find(name)
    if entry is None or not sure:
        return f"لم أجد «{name}» بين البرامج والألعاب المثبّتة بثقة كافية."
    if not installed.is_allowed_target(entry.target):
        return "رفضت: الهدف خارج القائمة المسموحة."
    return None


def open_installed(ctx: ToolContext, name: str) -> str:
    """يفتح برنامجًا/لعبة مثبّتة. يُعاد الحل من الاسم هنا (لا نثق بمسار قادم من الخطة) ويُتحقق من القائمة البيضاء."""
    entry, sure = installed.find(name)
    if entry is None or not sure:
        raise ToolError(f"لم أجد «{name}» بين البرامج والألعاب المثبّتة")
    if not installed.is_allowed_target(entry.target):
        raise ToolError("رفضت: الهدف خارج القائمة المسموحة")
    ctx.backend.launch_target(entry.target)
    return f"أرسلت أمر تشغيل {entry.name} (قد يستغرق التحميل لحظات؛ لا أستطيع التأكد أنه ظهر فعلًا)"


def close_app(ctx: ToolContext, name: str) -> str:
    key = resolve_app(name)
    if key is None:
        raise ToolError(_unknown_app_msg(name))
    proc = APPS[key][1]
    if not proc:
        raise ToolError(f"{key} لا يُغلق بهذه الطريقة")
    if not ctx.backend.terminate(proc):
        raise ToolError(f"{key} ليس مفتوحًا")
    return f"أرسلت أمر إغلاق لـ{key} (البرنامج قد يسألك عن حفظ عملك)"


def open_website(ctx: ToolContext, url: str) -> str:
    final = normalize_url(url)
    if final is None:
        raise ToolError(f"رابط غير صالح أو غير مسموح: {url}")
    ctx.backend.open_url(final)
    ctx.session.last_url = final
    return f"فتحت {final}"


def search_web(ctx: ToolContext, query: str, engine: str = "google") -> str:
    query = (query or "").strip()
    if not query:
        raise ToolError("ماذا أبحث عنه؟")
    tpl = SEARCH_ENGINES.get(engine, SEARCH_ENGINES["google"])
    ctx.backend.open_url(tpl.format(q=quote_plus(query)))
    return f"بحثت عن «{query}»"


def open_path(ctx: ToolContext, path: str) -> str:
    p = _resolve_path(path)
    ctx.backend.open_path(str(p))
    ctx.session.last_path = str(p)
    return f"فتحت {p}"


def delete_path(ctx: ToolContext, path: str) -> str:
    p = _resolve_path(path)
    ctx.backend.trash_path(str(p))
    return f"نقلت {p} إلى سلة المحذوفات"


def type_text(ctx: ToolContext, text: str) -> str:
    err = v_type_text(ctx, {"text": text})
    if err:
        raise ToolError(err)
    ctx.stop.check()
    _terminal_guard(ctx, "هل أكتب فيها؟")
    done = 0
    for i in range(0, len(text), TYPE_CHUNK):
        ctx.stop.check()                       # STOP يقاطعنا بين الدفعات (كل ~0.2 ثانية)
        chunk = text[i:i + TYPE_CHUNK]
        ctx.backend.type_text(chunk)
        done += len(chunk)
    return f"كتبت {done} حرفًا"


def press_keys(ctx: ToolContext, keys) -> str:
    ks = _parse_keys(keys)
    err = v_press_keys(ctx, {"keys": keys})
    if err:
        raise ToolError(err)
    ctx.stop.check()
    if "enter" in ks:
        _terminal_guard(ctx, "Enter قد ينفّذ أمرًا مكتوبًا. هل أضغطه؟")
    if "esc" in ks and ctx.escape_guard:
        ctx.escape_guard(0.6)                  # لا نعتبر Esc الذي نضغطه نحن طلب إيقاف
    ctx.backend.press_keys(ks)
    return "ضغطت " + "+".join(ks)


def _screen_xy(ctx: ToolContext, x, y):
    err = _in_screen(ctx, x, y)
    if err:
        raise ToolError(err)
    return int(x), int(y)


def mouse_move(ctx: ToolContext, x, y) -> str:
    x, y = _screen_xy(ctx, x, y)
    ctx.stop.check()
    ctx.backend.mouse_move(x, y)
    return f"حرّكت الماوس إلى {x},{y}"


def mouse_click(ctx: ToolContext, x=None, y=None, button: str = "left", clicks: int = 1) -> str:
    if button not in ("left", "right", "middle"):
        raise ToolError("زر ماوس غير صالح")
    clicks = max(1, min(3, int(clicks)))
    if x is not None and y is not None:
        x, y = _screen_xy(ctx, x, y)
    ctx.stop.check()
    ctx.backend.mouse_click(x, y, button, clicks)
    return "نقرت" + (f" عند {x},{y}" if x is not None else "")


def mouse_scroll(ctx: ToolContext, amount) -> str:
    amount = max(-2000, min(2000, int(amount)))
    ctx.stop.check()
    ctx.backend.mouse_scroll(amount)
    return "مررت الصفحة " + ("لأعلى" if amount > 0 else "لأسفل")


def switch_window(ctx: ToolContext, title: str = "") -> str:
    title = (title or "").strip()
    ctx.stop.check()
    if title:
        return "فعّلت النافذة: " + ctx.backend.focus_window(title)
    ctx.backend.press_keys(["alt", "tab"])
    return "بدّلت النافذة (Alt+Tab)"


def list_windows(ctx: ToolContext) -> str:
    titles = ctx.backend.list_windows()
    return "النوافذ المفتوحة: " + " | ".join(t[:40] for t in titles[:12]) if titles else "لا توجد نوافذ"


def take_screenshot(ctx: ToolContext) -> str:
    from app.computer.backend import screenshots_dir
    import time
    path = screenshots_dir() / time.strftime("nova_%Y%m%d_%H%M%S.png")
    if ctx.screen is not None:
        ctx.screen.notify_capture("screenshot")        # مؤشر مرئي + سجل: لا لقطة مخفية
    ctx.backend.screenshot(str(path))
    return f"حفظت لقطة الشاشة: {path}"


def wait(ctx: ToolContext, seconds=1) -> str:
    s = max(0.0, min(10.0, float(seconds)))
    ctx.stop.wait(s)
    return f"انتظرت {s:g} ثانية"


def run_command(ctx: ToolContext, command: str) -> str:
    """مسجَّلة كأداة **غير متاحة للغة الطبيعية** (nl_callable=False): تُستخدم برمجيًا فقط (Plan.source="api")."""
    out = ctx.backend.run_command(command, should_stop=ctx.stop.is_set)
    return f"نفّذت الأمر. الناتج: {out}" if out else "نفّذت الأمر."


def build_default_registry() -> ToolRegistry:
    r = ToolRegistry()
    T = Tool
    r.register(T("open_app", "فتح برنامج معروف", _wrap(open_app), {"name": "اسم البرنامج"}, "open_apps",
                 validate=v_open_app))
    r.register(T("open_installed", "فتح برنامج أو لعبة مثبّتة على الجهاز (من قائمة Start وSteam وEpic)", _wrap(open_installed),
                 {"name": "اسم البرنامج أو اللعبة"}, "open_apps", validate=v_open_installed))
    r.register(T("close_app", "إغلاق برنامج", _wrap(close_app), {"name": "اسم البرنامج"}, "close_apps",
                 validate=v_close_app))
    r.register(T("open_website", "فتح موقع", _wrap(open_website), {"url": "رابط أو اسم موقع"}, "web",
                 validate=v_open_website))
    r.register(T("search_web", "بحث على الويب", _wrap(search_web),
                 {"query": "نص البحث", "engine": "google|youtube|bing"}, "web", validate=v_search_web))
    r.register(T("open_path", "فتح ملف أو مجلد", _wrap(open_path), {"path": "مسار أو اسم مجلد معروف"}, "files",
                 validate=v_open_path))
    r.register(T("delete_path", "حذف ملف إلى سلة المحذوفات", _wrap(delete_path), {"path": "المسار"},
                 "delete_files", validate=v_delete_path, needs_module="send2trash"))
    r.register(T("type_text", "كتابة نص بالكيبورد", _wrap(type_text), {"text": "النص"}, "keyboard",
                 validate=v_type_text, interruptible=True, needs_module="pyautogui"))
    r.register(T("press_keys", "ضغط مفاتيح أو اختصار", _wrap(press_keys), {"keys": "مثل ctrl+c"}, "keyboard",
                 validate=v_press_keys, needs_module="pyautogui"))
    r.register(T("mouse_move", "تحريك الماوس", _wrap(mouse_move), {"x": "int", "y": "int"}, "mouse",
                 validate=v_mouse_move, needs_module="pyautogui"))
    r.register(T("mouse_click", "نقر بالماوس", _wrap(mouse_click),
                 {"x": "int?", "y": "int?", "button": "left|right|middle", "clicks": "1-3"}, "mouse",
                 validate=v_mouse_click, needs_module="pyautogui"))
    r.register(T("mouse_scroll", "تمرير الصفحة", _wrap(mouse_scroll), {"amount": "موجب لأعلى"}, "mouse",
                 validate=v_mouse_scroll, needs_module="pyautogui"))
    r.register(T("switch_window", "التبديل بين النوافذ", _wrap(switch_window),
                 {"title": "جزء من عنوان النافذة (اختياري)"}, "windows", needs_module="pyautogui"))
    r.register(T("list_windows", "عرض النوافذ المفتوحة", _wrap(list_windows), {}, "windows",
                 needs_module="pygetwindow", safe_mode_allowed=True))
    r.register(T("take_screenshot", "لقطة شاشة تُحفظ في data/screenshots (بطلب صريح فقط)",
                 _wrap(take_screenshot), {}, "screenshots", needs_module="PIL"))
    r.register(T("wait", "انتظار بالثواني (حتى 10)", _wrap(wait), {"seconds": "number"}, None,
                 validate=v_wait, interruptible=True, safe_mode_allowed=True))
    r.register(T("run_command", "أمر نظام (غير متاح للغة الطبيعية؛ برمجي فقط وبتأكيد)", _wrap(run_command),
                 {"command": "الأمر"}, "system_commands", nl_callable=False, interruptible=True))
    from app.tools.extras import register_extras
    register_extras(r)
    return r
