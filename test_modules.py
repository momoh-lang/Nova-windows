"""اختبار وحدات TTS وإدراك الشاشة والـGame Assistant (بدون ويندوز ولا أجهزة)."""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

from app.audio.interruption import InterruptReason
from app.config.settings import Settings
from app.core.activity_log import ActivityLog
from app.core.assistant import AssistantCore
from app.game.assistant import GameAssistant
from app.screen.perception import ScreenDisabled, ScreenPerception, UIElement
from app.security.stop import StopController
from app.tools.registry import ToolError
from app.voice.tts import SpeechOutput, build_script

R = []


def check(name, ok, detail=""):
    R.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)


class FakeProc:
    def __init__(self):
        self.stdin = type("S", (), {"data": b"", "write": lambda s, d: setattr(s, "data", d),
                                    "close": lambda s: None})()
        self.killed = False
        self._done = threading.Event()

    def poll(self):
        return 0 if (self.killed or self._done.is_set()) else None

    def wait(self):
        self._done.wait(5)

    def kill(self):
        self.killed = True
        self._done.set()


def raises(fn, *a):
    try:
        fn(*a)
    except ToolError as e:
        return str(e)
    return None


def main():
    print("[1] Text-to-speech")
    s = Settings(tts_enabled=True)
    procs, scripts, events = [], [], []

    def launcher(script):
        scripts.append(script)
        p = FakeProc()
        procs.append(p)
        return p
    tts = SpeechOutput(s, launcher=launcher, on_started=lambda: events.append("start"),
                       on_finished=lambda: events.append("end"))
    check("speak starts", tts.speak("مرحبا") and tts.is_speaking())
    check("text sent as UTF-8 via stdin (no shell quoting)", procs[0].stdin.data.decode("utf-8") == "مرحبا")
    check("Arabic text picks an ar-* voice", "ar-*" in scripts[0])
    tts.speak("Hello")
    check("new speech interrupts the old", procs[0].killed and "en-*" in scripts[1])
    tts.on_interrupt(InterruptReason.USER_CLICK)
    check("interrupt kills speech immediately", procs[1].killed and not tts.is_speaking())
    time.sleep(0.1)
    check("finished callback fires", "end" in events)
    s2 = Settings(tts_enabled=False)
    check("disabled by default -> silent", not SpeechOutput(s2, launcher=launcher).speak("hi"))
    bad = build_script(0, 100, "en", "x'; Remove-Item C:\\ -Recurse; '")
    check("voice name injection rejected", "Remove-Item" not in bad)
    check("volume/rate clamped", "Rate = 10" in build_script(99, 100, "en", None) and "Volume = 0" in build_script(0, -5, None, None))
    from app.audio.interruption import InterruptionHandler  # protocol exists
    check("fits the existing InterruptionHandler contract",
          callable(tts.is_speaking) and callable(tts.on_interrupt))

    print("\n[2] Screen awareness")
    class Prov:
        calls = 0
        def elements(self):
            Prov.calls += 1
            return [UIElement("Save", "Button", 10, 10, 50, 30), UIElement("Name", "Edit", 0, 40, 100, 60),
                    UIElement("Save as…", "MenuItem", 0, 0, 5, 5)]
    st = Settings()
    sp = ScreenPerception(st, provider=Prov())
    try:
        sp.snapshot()
        ok = False
    except ScreenDisabled:
        ok = True
    check("disabled by default: refuses to look", ok and Prov.calls == 0)
    st.screen_awareness_enabled = True
    time.sleep(0.2)
    check("no background capture (provider untouched until asked)", Prov.calls == 0)
    check("describe lists buttons", "Save" in sp.describe())
    check("find returns exact button centre", sp.find("save").center == (30, 20))
    check("find missing -> None", sp.find("nothing here") is None)

    print("\n[3] Screen tools through the full safety path")
    st = Settings(commands_enabled=True, screen_awareness_enabled=True)
    st.permissions.update(screenshots=True, mouse=True)
    clicks = []
    class BE:
        def mouse_click(self, *a): clicks.append(a)
    core = AssistantCore(st, backend=BE(), activity=ActivityLog(to_file=False))
    core.ctx.screen = ScreenPerception(st, provider=Prov())
    r = core.handle_text("click on save")
    check("click on a visible button works", clicks == [(30, 20, "left", 1)] and r.success, (clicks, r.text))
    st.screen_awareness_enabled = False
    clicks.clear()
    core.handle_text("click on save")
    check("blocked again when feature turned off", not clicks)

    print("\n[4] Game Assistant")
    tmp = Path(tempfile.mkdtemp())
    pf = tmp / "g.json"
    pf.write_text(json.dumps({"profiles": {"demo": {
        "window_title": "Demo Game", "local_only": True,
        "actions": {"jump": [{"key": "space", "hold": 0.05}, {"wait": 0.01}],
                    "evil": [{"key": "alt"}], "fork": [{"key": "f4"}, {"key": "win"}]}},
        "online": {"window_title": "Online", "actions": {"a": [{"key": "a"}]}}}}), encoding="utf-8")
    keys = []
    class GBE:
        title = "Demo Game - v1"
        def active_window_title(self): return self.title
        def key_down(self, k): keys.append(("down", k))
        def key_up(self, k): keys.append(("up", k))
        def list_processes(self): return ["chrome.exe", "python"]
    stop = StopController()
    gs = Settings(game_assistant_enabled=False)
    g = GameAssistant(gs, GBE(), stop, profiles_path=pf)
    check("disabled by default", raises(g.run_action, "demo", "jump") is not None and not keys)
    gs.game_assistant_enabled = True
    out = g.run_action("demo", "jump")
    check("runs a defined action in the active game window", keys == [("down", "space"), ("up", "space")], keys)
    check("modifier keys like alt rejected", raises(g.run_action, "demo", "evil") is not None)
    check("system keys (win) rejected", raises(g.run_action, "demo", "fork") is not None)
    check("profile without local_only rejected", "local_only" in (raises(g.run_action, "online", "a") or ""))
    GBE.title = "Notepad"
    keys.clear()
    check("refuses when game window isn't focused", raises(g.run_action, "demo", "jump") is not None and not keys)
    GBE.title = "Demo Game"
    g2 = GameAssistant(gs, GBE(), stop, profiles_path=pf,
                       process_lister=lambda: ["EasyAntiCheat.exe", "game.exe"])
    keys.clear()
    msg = raises(g2.run_action, "demo", "jump")
    check("refuses entirely when an anti-cheat is running", msg and "Anti-Cheat" in msg and not keys, msg)
    for ac in ("BEService.exe", "vgc.exe", "EasyAntiCheat_EOS.exe", "FACEITClient.exe"):
        g3 = GameAssistant(gs, GBE(), stop, profiles_path=pf, process_lister=lambda a=ac: [a])
        check(f"detects {ac}", g3.protected_software_running())
    pf2 = tmp / "g2.json"
    pf2.write_text(json.dumps({"profiles": {"d": {"window_title": "Demo Game", "local_only": True,
                   "actions": {"hold": [{"key": "d", "hold": 3}]}}}}), encoding="utf-8")
    g4 = GameAssistant(gs, GBE(), stop, profiles_path=pf2)
    keys.clear()
    threading.Timer(0.2, lambda: stop.trigger("button")).start()
    t0 = time.time()
    try:
        g4.run_action("d", "hold")
        stopped = False
    except Exception:
        stopped = True
    check("STOP interrupts a held key quickly", stopped and time.time() - t0 < 1.5)
    check("held key is always released after STOP", keys[-1] == ("up", "d"), keys)
    stop.reset()

    print("\n[5] Game tools through the assistant")
    gs2 = Settings(commands_enabled=True, game_assistant_enabled=False)
    gs2.permissions["keyboard"] = True
    core = AssistantCore(gs2, backend=GBE(), activity=ActivityLog(to_file=False))
    core.ctx.game = GameAssistant(gs2, GBE(), core.stop, profiles_path=pf)
    keys.clear()
    core.handle_text("game demo jump")
    check("tool refuses while game assistant is off", not keys)
    gs2.game_assistant_enabled = True
    r = core.handle_text("game demo jump")
    check("tool works when enabled", r.success and keys, r.text)

    n = sum(R)
    print(f"\n{n}/{len(R)} checks passed.")
    print("[PASS] modules OK" if n == len(R) else "[FAIL] some checks failed")
    return 0 if n == len(R) else 1


if __name__ == "__main__":
    sys.exit(main())
