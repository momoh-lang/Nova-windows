"""أدوات إضافية: إدراك الشاشة والـGame Assistant (كلها مطفأة افتراضيًا حتى تفعّلها في الإعدادات)."""
from __future__ import annotations

from app.screen.perception import ScreenDisabled, ScreenProviderMissing
from app.tools.registry import Tool, ToolContext, ToolError, ToolRegistry


def _screen(ctx: ToolContext):
    if ctx.screen is None:
        raise ToolError("وحدة إدراك الشاشة غير متاحة")
    return ctx.screen


def inspect_screen(ctx: ToolContext) -> str:
    try:
        return _screen(ctx).describe()
    except (ScreenDisabled, ScreenProviderMissing) as e:
        raise ToolError(str(e)) from e


def click_element(ctx: ToolContext, text: str, button: str = "left") -> str:
    try:
        el = _screen(ctx).find(text)
    except (ScreenDisabled, ScreenProviderMissing) as e:
        raise ToolError(str(e)) from e
    if el is None:
        raise ToolError(f"لم أجد «{text}» على الشاشة")
    x, y = el.center
    ctx.stop.check()
    ctx.backend.mouse_click(x, y, button if button in ("left", "right") else "left", 1)
    return f"ضغطت على «{el.name}»"


def game_list(ctx: ToolContext) -> str:
    if ctx.game is None:
        raise ToolError("Game Assistant غير متاح")
    return ctx.game.list_actions()


def game_action(ctx: ToolContext, profile: str, action: str) -> str:
    if ctx.game is None:
        raise ToolError("Game Assistant غير متاح")
    return ctx.game.run_action(profile, action)


def v_click_element(ctx, a):
    return None if str(a.get("text", "")).strip() else "على أي عنصر أضغط؟"


def v_game_action(ctx, a):
    if not str(a.get("profile", "")).strip() or not str(a.get("action", "")).strip():
        return "حدّد اسم ملف اللعبة والإجراء"
    return None


def register_extras(r: ToolRegistry) -> None:
    r.register(Tool("inspect_screen", "وصف الأزرار والحقول في النافذة الحالية (لحظة واحدة)", inspect_screen, {},
                    "screenshots", requires="screen_awareness_enabled"))
    r.register(Tool("click_element", "الضغط على زر/عنصر ظاهر بنصه", click_element,
                    {"text": "نص العنصر", "button": "left|right"}, "mouse", requires="screen_awareness_enabled",
                    validate=v_click_element, needs_module="pyautogui"))
    r.register(Tool("game_list", "عرض إجراءات الألعاب المعرّفة", game_list, {}, "keyboard",
                    requires="game_assistant_enabled"))
    r.register(Tool("game_action", "تنفيذ إجراء معرّف في لعبة محلية", game_action,
                    {"profile": "اسم الملف", "action": "اسم الإجراء"}, "keyboard",
                    requires="game_assistant_enabled", validate=v_game_action, interruptible=True,
                    needs_module="pyautogui"))
