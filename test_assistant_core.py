"""اختبار عقل NOVA (الفهم + الصلاحيات + الأمان + التنفيذ + STOP) بدون واجهة ولا ميكروفون.

يستخدم Backend وهميًا يسجّل ما "كان سيفعله" فقط: لا يُفتح برنامج ولا يُضغط مفتاح فعليًا.
    python test_assistant_core.py
"""
import json
import os
import sys
import tempfile

from app.ai.llm_planner import LLMPlanner
from app.config.settings import Settings
from app.core.activity_log import ActivityLog
from app.core.assistant import AssistantCore
from app.security.stop import StopController, StopRequested
from app.tools.builtin import build_default_registry

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.fail_launch = False
        self.on_type = None

    READ_ONLY = {"module_available": True, "path_exists": True, "active_window_title": "Notepad",
                 "screen_size": (1920, 1080), "list_processes": []}

    def __getattr__(self, name):
        if name in self.READ_ONLY:                 # استعلامات قراءة فقط: لا تُسجَّل كإجراءات
            return lambda *a, **k: self.READ_ONLY[name]

        def rec(*a, **k):
            self.calls.append((name, a))
            if name == "terminate":
                return True
            if name == "screen_size":
                return (1920, 1080)
            if name == "run_command":
                return "ok"
            if name == "type_text" and self.on_type:
                self.on_type()
            if name == "launch" and self.fail_launch:
                from app.computer.backend import BackendError
                raise BackendError("no such app")
            return None
        return rec

    def names(self):
        return [c[0] for c in self.calls]


def make(perms=None, enabled=True, confirm=None, **kw):
    s = Settings(commands_enabled=enabled)
    if perms:
        s.permissions.update(perms)
    be = FakeBackend()
    core = AssistantCore(s, backend=be, confirm=confirm, activity=ActivityLog(to_file=False), **kw)
    return core, be, s


def main():
    print("[1] Commands disabled by default (Phase 3.5 behaviour preserved)")
    core, be, _ = make(enabled=False)
    r = core.handle_text("open notepad")
    check("not handled when commands_enabled=False", not r.handled and not be.calls)
    check("default Settings has commands off", Settings().commands_enabled is False)
    check("default permissions are least-privilege",
          not Settings().permissions["keyboard"] and not Settings().permissions["mouse"]
          and not Settings().permissions["close_apps"] and Settings().permissions["open_apps"])

    print("\n[2] Multi-step plans (Arabic + English)")
    core, be, _ = make()
    r = core.handle_text("open notepad then search for python tutorials")
    check("two steps executed", be.names() == ["launch", "open_url"], be.names())
    check("reports success", r.success and r.executed, r.text)
    core, be, _ = make()
    r = core.handle_text("افتح الحاسبة ثم ابحث عن الطقس")
    check("Arabic multi-step", be.names() == ["launch", "open_url"] and r.success, r.text)
    check("reply is Arabic", "تم" in r.text, r.text)

    print("\n[3] Permissions")
    core, be, _ = make()
    r = core.handle_text("type hello")
    check("keyboard denied by default", not be.calls and not r.success and "صلاحية" in r.text, r.text)
    core, be, _ = make({"keyboard": True})
    r = core.handle_text("type Hello World")
    check("keyboard works when enabled", be.calls == [("type_text", ("Hello World",))], be.calls)
    core, be, _ = make({"mouse": True})
    core.handle_text("click 5000 5000")
    check("mouse coordinates validated against screen", "mouse_click" not in be.names(), be.calls)
    core, be, _ = make({"screenshots": False})
    core.handle_text("take a screenshot")
    check("screenshot denied by default", "screenshot" not in be.names())

    print("\n[4] Confirmation for risky actions")
    asked = []
    core, be, _ = make({"close_apps": True}, confirm=lambda p, s: asked.append(p) or False)
    r = core.handle_text("close notepad")
    check("close asks for confirmation", len(asked) == 1)
    check("declined -> not executed", "terminate" not in be.names() and not r.success, r.text)
    core, be, _ = make({"close_apps": True}, confirm=lambda p, s: True)
    core.handle_text("close notepad")
    check("confirmed -> executed", "terminate" in be.names())
    core, be, _ = make({"close_apps": True})
    core.handle_text("close notepad")
    check("no confirm handler -> denied (safe default)", "terminate" not in be.names())
    core, be, _ = make({"delete_files": True}, confirm=lambda p, s: True)
    core.handle_text("delete file C:\\Users\\me\\old.txt")
    check("delete goes to trash (never permanent)", be.names() == ["trash_path"], be.calls)
    core, be, _ = make({"delete_files": True}, confirm=lambda p, s: True)
    core.handle_text("delete file C:\\Windows\\System32")
    check("system paths blocked even if user confirms", not be.calls)
    core, be, _ = make({"close_apps": True}, confirm=lambda p, s: True)
    r = core.handle_text("close explorer")
    check("unknown/protected close never runs", "terminate" not in be.names())

    print("\n[5] Dangerous commands & hotkeys")
    core, be, _ = make({"system_commands": True, "keyboard": True}, confirm=lambda p, s: True)
    r = core.registry.get("run_command")
    from app.ai.plan import Plan, Step
    for bad in ("format C:", "del /s /q C:\\x", "rm -rf /", "reg delete HKLM\\x", "shutdown /s", "powershell -enc AAA"):
        be.calls.clear()
        core.executor.run(Plan([Step("run_command", {"command": bad})], source="api"))
        check(f"blocked: {bad}", not be.calls, be.calls)
    be.calls.clear()
    core.executor.run(Plan([Step("run_command", {"command": "echo hi"})], source="api"))
    check("benign command runs after confirm", be.names() == ["run_command"])
    asked = []
    core, be, _ = make({"keyboard": True}, confirm=lambda p, s: asked.append(1) or False)
    core.handle_text("press alt+f4")
    check("Alt+F4 needs confirmation", asked and not be.calls)
    core.handle_text("press ctrl+c")
    check("Ctrl+C does not", be.names() == ["press_keys"])

    print("\n[6] URL safety")
    core, be, _ = make()
    core.executor.run(Plan([Step("open_website", {"url": "javascript:alert(1)"})]))
    core.executor.run(Plan([Step("open_website", {"url": "file:///C:/Windows/win.ini"})]))
    check("javascript:/file: URLs rejected", not be.calls, be.calls)
    core.handle_text("open github.com")
    check("normal site opens", be.calls == [("open_url", ("https://github.com",))], be.calls)

    print("\n[7] Failure halts the plan")
    core, be, _ = make()
    be.fail_launch = True
    r = core.handle_text("open notepad then search for cats")
    check("later steps skipped after failure", be.names() == ["launch"] and not r.success, be.names())
    check("failure is reported", "توقفت" in r.text or "Stopped" in r.text, r.text)
    core, be, _ = make()
    r = core.handle_text("open notepad then do a backflip")
    check("unparseable part -> nothing executed at all", not be.calls and not r.executed, r.text)
    core, be, _ = make()
    core.handle_text("open unknownappxyz")
    check("unknown app is not executed (allow-list only)", not be.calls)

    print("\n[8] Emergency STOP")
    core, be, _ = make()
    r = core.handle_text("NOVA stop")
    check("voice stop phrase recognised (EN)", r.stopped)
    check("voice stop phrase recognised (AR)", core.handle_text("يا نوفا وقف").stopped)
    check("stop works even with commands disabled", make(enabled=False)[0].handle_text("stop").stopped)
    check("normal sentence containing stop isn't a stop", not core.handle_text("search for bus stop times").stopped)
    core, be, _ = make({"keyboard": True})
    be.on_type = lambda: core.emergency_stop("button")
    r = core.handle_text("type abc then press enter then type def")
    check("STOP mid-plan prevents remaining steps", be.names() == ["type_text"] and r.stopped, be.names())
    check("next command works after a stop", core.handle_text("open notepad").success)
    sc = StopController()
    sc.trigger("x")
    try:
        sc.wait(5)
        ok = False
    except StopRequested:
        ok = True
    check("interruptible wait", ok)

    print("\n[9] Session context")
    core, be, _ = make({"close_apps": True}, confirm=lambda p, s: True)
    core.handle_text("open notepad")
    core.handle_text("close it")
    check("'close it' refers to last opened app", be.calls[-1] == ("terminate", ("notepad",)), be.calls)
    be.calls.clear()
    core.handle_text("repeat")
    check("'repeat' reruns previous request", be.names()[:1] == ["terminate"], be.names())

    print("\n[10] Activity log & privacy")
    core, be, _ = make({"keyboard": True})
    core.handle_text("type my secret password 123")
    dump = "\n".join(e.message for e in core.activity.entries())
    check("typed text never written to the log", "secret" not in dump and "123" not in dump, dump)
    check("log has entries", len(core.activity.entries()) >= 2)

    print("\n[11] AI planner (fake transport, no network)")
    os.environ["OPENAI_API_KEY"] = "sk-test-not-real"
    reg = build_default_registry()
    good = json.dumps({"steps": [{"tool": "open_app", "args": {"name": "notepad", "evil": 1}}], "reply": ""})
    pl = LLMPlanner(reg, transport=lambda p, k: {"choices": [{"message": {"content": good}}]}).plan("make me notes")
    check("valid AI plan accepted, unknown args stripped", pl.steps and pl.steps[0].args == {"name": "notepad"}, pl)
    bad = json.dumps({"steps": [{"tool": "format_disk", "args": {}}]})
    pl = LLMPlanner(reg, transport=lambda p, k: {"choices": [{"message": {"content": bad}}]}).plan("x")
    check("AI inventing a tool is rejected", pl.error and not pl.steps)
    pl = LLMPlanner(reg).parse_response("not json")
    check("garbage AI output handled", pl.error is not None)
    many = json.dumps({"steps": [{"tool": "wait", "args": {"seconds": 1}}] * 50})
    check("AI plan capped at 8 steps", len(LLMPlanner(reg).parse_response(many).steps) == 8)
    s = Settings(commands_enabled=True, ai_provider="openai")
    s.permissions["keyboard"] = True
    be2 = FakeBackend()
    llm = LLMPlanner(reg, transport=lambda p, k: {"choices": [{"message": {"content": json.dumps(
        {"steps": [{"tool": "run_command", "args": {"command": "format C:"}}]})}}]})
    c2 = AssistantCore(s, backend=be2, llm=llm, activity=ActivityLog(to_file=False))
    c2.handle_text("please wipe my main drive thoroughly")
    check("AI-proposed dangerous command still blocked by safety layer", not be2.calls, be2.calls)
    del os.environ["OPENAI_API_KEY"]

    print("\n[12] Settings & secrets")
    import dataclasses
    settings_blob = dataclasses.asdict(Settings())
    secret_field_names = {name.lower() for name in settings_blob if "api_key" in name.lower() or name.lower() == "key"}
    check("settings JSON contains no API key fields", not secret_field_names)
    src = "".join(open(f, encoding="utf-8").read() for f in
                  [os.path.join(r, f) for r, _, fs in os.walk("app") for f in fs if f.endswith(".py")])
    import re
    check("no hard-coded keys in source", not re.search(r"(?<![A-Za-z])sk-[A-Za-z0-9]{16,}", src))
    old = {"always_on_top": False, "character_size": 200, "wake_word_enabled": True, "bogus": 1}
    from dataclasses import fields
    known = {f.name for f in fields(Settings)}
    s_old = Settings(**{k: v for k, v in old.items() if k in known})
    check("old Phase 3.5 settings.json still loads", s_old.character_size == 200 and not s_old.commands_enabled)

    n, total = sum(RESULTS), len(RESULTS)
    print(f"\n{n}/{total} checks passed.")
    print("[PASS] assistant core OK" if n == total else "[FAIL] some checks failed")
    return 0 if n == total else 1


if __name__ == "__main__":
    sys.exit(main())
