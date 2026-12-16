"""فحوصات منطق الواجهة بدون Qt حقيقي (PySide6 وهمي في tests/helpers/qtstub).

ليست اختبار واجهة حقيقيًا: لا رسم ولا نوافذ. تكشف فقط أخطاء بايثون في التوصيل (أسماء، إشارات، تدفق الحالة).
تُشغَّل في عملية منفصلة بواسطة tests/unit/test_qt_logic_stubbed.py وتطبع PASS/FAIL لكل فحص.
"""
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["NOVA_TEST_MODE"] = "1"
os.environ.setdefault("NOVA_HOME", __import__("tempfile").mkdtemp(prefix="nova stub home "))
os.environ.pop("OPENAI_API_KEY", None)

from tests.helpers.fakes import FakeBackend                     # noqa: E402

RESULTS = []


def check(name):
    def deco(fn):
        try:
            fn()
            print(f"PASS {name}")
            RESULTS.append(True)
        except Exception:
            print(f"FAIL {name}: " + traceback.format_exc().strip().splitlines()[-1])
            RESULTS.append(False)
        return fn
    return deco


from app.config.settings import Settings                        # noqa: E402
from app.character.states import NovaState                      # noqa: E402
from app.ui.nova_window import NovaWindow                       # noqa: E402


def new_window(**kw):
    s = Settings(**kw)
    s.save = lambda: None
    w = NovaWindow(s)
    w._screen_rects = staticmethod(lambda: [(0, 0, 1920, 1080)])
    be = FakeBackend()
    w.bridge.core.backend = be
    w.bridge.core.ctx.backend = be
    return w, s, be


def wait_until_executing(w, timeout=3.0):
    """ننتظر حتى تبدأ الخطوة الأولى فعلًا (سجل النشاط يحمل «step»)، بدل الاعتماد على التوقيت."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if any(e.kind == "step" for e in w.bridge.core.activity.entries()):
            return
        time.sleep(0.01)
    raise AssertionError("plan never started executing")


@check("window builds with teddy character by default")
def _():
    w, s, be = new_window()
    assert type(w.character).__name__ == "TeddyCharacterWidget"
    w.bridge.shutdown()


@check("orb style still selectable (backward compatible)")
def _():
    w, s, be = new_window(character_style="orb")
    assert type(w.character).__name__ == "CharacterWidget"
    w.bridge.shutdown()


@check("every window attribute used by the tray exists")
def _():
    w, s, be = new_window()
    refs = set(re.findall(r"self\.window\.(\w+)", (ROOT / "app/ui/tray.py").read_text(encoding="utf-8")))
    missing = [r for r in refs if not hasattr(w, r)]
    assert not missing, missing
    w.bridge.shutdown()


@check("teddy draws every state without falling back to the orb")
def _():
    w, s, be = new_window()
    ch = w.character
    ch.width = lambda: 140
    ch.height = lambda: 140
    for st in NovaState:
        ch._state = st
        ch._state_time = 0.5
        ch._t = 3.0
        ch._moving = st == NovaState.IDLE
        ch._draw(MagicMock())
        assert not ch._broken, f"teddy failed in state {st}"
    ch.flash_done()
    ch._draw(MagicMock())
    assert not ch._broken
    w.bridge.shutdown()


@check("assistant state flow shows/hides STOP and recovers")
def _():
    w, s, be = new_window(commands_enabled=True)
    w._on_assistant_state("thinking")
    w.stop_btn.show.assert_called()
    w._on_assistant_state("executing")
    w._on_assistant_state("idle")
    w.stop_btn.hide.assert_called()
    w.bridge.shutdown()


@check("STOP from any source closes an open confirmation dialog")
def _():
    w, s, be = new_window()
    box = MagicMock()
    w._confirm_box = box
    w._on_stop_triggered("escape")
    box.reject.assert_called_once()
    w.bridge.shutdown()


@check("stop when idle says nothing is running (no false 'stopped' claim)")
def _():
    w, s, be = new_window()
    msgs = []
    w.show_message = lambda t, ms=0: msgs.append(t)
    w.emergency_stop()
    assert msgs and "لا يوجد" in msgs[-1], msgs
    w.bridge.shutdown()


@check("stop while busy only says 'requested' (honest)")
def _():
    w, s, be = new_window(commands_enabled=True)
    msgs = []
    w.show_message = lambda t, ms=0: msgs.append(t)
    w.bridge._busy = True
    w.emergency_stop()
    w.bridge._busy = False
    assert "طلبت الإيقاف" in msgs[-1] and "تم الإيقاف" not in msgs[-1], msgs
    w.bridge.shutdown()


@check("bridge: STOP drains queued commands and interrupts the running plan promptly")
def _():
    w, s, be = new_window(commands_enabled=True)
    replies = []
    w.bridge.replied.connect(lambda t, ok: replies.append((t, ok)))
    w.bridge.submit("wait 10 seconds")
    wait_until_executing(w)
    w.bridge.submit("open notepad")
    w.bridge.submit("open calculator")
    t0 = time.time()
    was_busy = w.bridge.stop_now("button")
    assert was_busy
    deadline = time.time() + 3
    while w.bridge.is_busy() and time.time() < deadline:
        time.sleep(0.01)
    assert not w.bridge.is_busy() and time.time() - t0 < 2.0
    time.sleep(0.2)
    assert "launch" not in be.names(), be.names()               # الأوامر المنتظرة أُلغيت
    assert any("الإيقاف" in t or "Stopped" in t for t, _ in replies), replies
    assert not any("Nothing was executed" in t and "أوقفتَني" in t for t, _ in replies), replies
    w.bridge.shutdown()


@check("bridge: voice STOP is handled immediately even while a plan is running")
def _():
    w, s, be = new_window(commands_enabled=True)
    w.bridge.submit("wait 10 seconds")
    wait_until_executing(w)
    w.bridge.submit("نوفا وقف")
    deadline = time.time() + 3
    while w.bridge.is_busy() and time.time() < deadline:
        time.sleep(0.01)
    assert not w.bridge.is_busy()
    w.bridge.shutdown()


@check("bridge: dead worker thread is restarted automatically")
def _():
    w, s, be = new_window(commands_enabled=True)
    w.bridge.core.stop.last_reason = "shutdown"
    w.bridge._queue.put("")                                     # يقتل الـthread
    deadline = time.time() + 3
    while w.bridge._worker.is_alive() and time.time() < deadline:
        time.sleep(0.02)
    assert not w.bridge._worker.is_alive()
    w.bridge.core.stop.last_reason = ""
    replies = []
    w.bridge.replied.connect(lambda t, ok: replies.append((t, ok)))
    w.bridge.submit("open notepad")
    deadline = time.time() + 3
    while not replies and time.time() < deadline:
        time.sleep(0.02)
    assert replies and replies[0][1] is True, replies
    w.bridge.shutdown()


@check("bridge: a crash inside handle_text does not kill the worker")
def _():
    w, s, be = new_window(commands_enabled=True)
    real = w.bridge.core.handle_text
    calls = {"n": 0}

    def flaky(text):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return real(text)
    w.bridge.core.handle_text = flaky
    replies = []
    w.bridge.replied.connect(lambda t, ok: replies.append((t, ok)))
    w.bridge.submit("open notepad")
    w.bridge.submit("open calculator")
    deadline = time.time() + 3
    while len(replies) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert len(replies) == 2 and replies[1][1] is True, replies
    w.bridge.shutdown()


@check("bridge: confirmation times out to 'declined' when nobody answers")
def _():
    import app.ui.assistant_bridge as ab
    ab.CONFIRM_TIMEOUT = 0.2
    w, s, be = new_window(commands_enabled=True)
    s.permissions["close_apps"] = True
    replies = []
    w.bridge.replied.connect(lambda t, ok: replies.append((t, ok)))
    w.bridge.submit("close notepad")
    deadline = time.time() + 3
    while not replies and time.time() < deadline:
        time.sleep(0.02)
    assert replies and replies[0][1] is False and "terminate" not in be.names(), (replies, be.calls)
    w.bridge.shutdown()


@check("bridge: clarification question emits question_asked and next answer completes it")
def _():
    w, s, be = new_window(commands_enabled=True)
    qs, replies = [], []
    w.bridge.question_asked.connect(qs.append)
    w.bridge.replied.connect(lambda t, ok: replies.append((t, ok)))
    w.bridge.submit("open chrom")
    deadline = time.time() + 3
    while not qs and time.time() < deadline:
        time.sleep(0.02)
    assert qs and "chrome" in qs[0]
    w.bridge.submit("yes")
    deadline = time.time() + 3
    while len(replies) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert be.names() == ["launch"], be.calls
    w.bridge.shutdown()


@check("screen indicator label follows the setting; AI toggle refuses without a key")
def _():
    w, s, be = new_window()
    w.set_flag("screen_awareness_enabled", True)
    w.eye_label.setVisible.assert_called_with(True)
    w.set_flag("screen_awareness_enabled", False)
    w.eye_label.setVisible.assert_called_with(False)
    msgs = []
    w.show_message = lambda t, ms=0: msgs.append(t)
    w.set_ai_provider(True)
    assert s.ai_provider == "rules" and "OPENAI_API_KEY" in msgs[-1]
    w.bridge.shutdown()


@check("screen capture callback shows a visible message")
def _():
    w, s, be = new_window()
    msgs = []
    w.show_message = lambda t, ms=0: msgs.append(t)
    w.bridge.screen_capture.emit("screenshot")
    assert msgs and "👁" in msgs[-1], msgs
    w.bridge.shutdown()


@check("permission and flag changes are applied and saved")
def _():
    w, s, be = new_window()
    saved = []
    s.save = lambda: saved.append(1)
    w.set_permission("keyboard", True)
    w.set_flag("global_escape_stop", False)
    assert s.permissions["keyboard"] is True and s.global_escape_stop is False
    assert w.bridge.core.escape.enabled is False and len(saved) == 2
    w.bridge.shutdown()


@check("initial placement survives: no screens, offscreen saved position, normal position")
def _():
    w, s, be = new_window(pos_x=50000, pos_y=50000)
    w.width = lambda: 200
    w.height = lambda: 200
    moved = []
    w.move = lambda x, y: moved.append((x, y))
    w._screen_rects = staticmethod(lambda: [(0, 0, 1920, 1080)])
    w._place_initial()
    assert moved and 0 <= moved[-1][0] < 1920 and 0 <= moved[-1][1] < 1080, moved
    moved.clear()
    w._screen_rects = staticmethod(lambda: [])
    w._place_initial()
    assert moved == []
    s.pos_x, s.pos_y = 100, 120
    w._screen_rects = staticmethod(lambda: [(0, 0, 1920, 1080)])
    w._place_initial()
    assert moved[-1] == (100, 120)
    w.bridge.shutdown()


@check("assistant menu and full context menu build")
def _():
    w, s, be = new_window()
    w._add_assistant_menu(MagicMock())
    w.contextMenuEvent(MagicMock())
    w.bridge.shutdown()


@check("task completion flash is triggered on success only")
def _():
    w, s, be = new_window()
    w.character.flash_done = MagicMock()
    w._on_assistant_reply("ok", False)
    w.character.flash_done.assert_not_called()
    w._on_assistant_reply("ok", True)
    w.character.flash_done.assert_called_once()
    w.bridge.shutdown()


@check("legacy path: commands off => assistant untouched, text only")
def _():
    w, s, be = new_window(commands_enabled=False)
    got = []
    w.bridge.replied.connect(lambda t, ok: got.append(t))
    w._on_text_recognized("hello there", "en")
    time.sleep(0.2)
    assert got == [] and be.calls == []
    w.bridge.shutdown()


@check("VoiceController refuses a second microphone worker while the first still holds it")
def _():
    import app.audio.voice_controller as vc
    created = []

    class FakeWorker:
        def __init__(self, token, recorder, stt, before_open=None):
            self.mic_active = True
            self.finished = MagicMock()
            for n in ("listening", "processing", "recognized", "cancelled", "timed_out", "failed", "level"):
                setattr(self, n, MagicMock())
            created.append(self)

        def start(self): pass
        def isFinished(self): return False
        def cancel(self): pass
        def finish_listening(self): pass
        def is_recording(self): return True
    vc.ListenWorker = FakeWorker
    vc.MicrophoneRecorder = MagicMock()
    vc.SpeechToText = MagicMock()
    ctl = vc.VoiceController(Settings())
    assert ctl.start() is True and len(created) == 1
    ctl._worker = None                                        # كأن cancel() صفّر المرجع
    assert ctl.start() is False and len(created) == 1         # الميكروفون ما زال محجوزًا: لا Worker ثانٍ
    created[0].mic_active = False
    assert ctl.start() is True and len(created) == 2



# ============================================================ مسار البدء app.main.main()
import threading                                                  # noqa: E402
from unittest import mock                                         # noqa: E402
import app.main as M                                              # noqa: E402
from app.config import settings as SETTINGS_MOD                   # noqa: E402
from app.utils.single_instance import SingleInstance              # noqa: E402


def run_main(tray=True, window_factory=None):
    boxes = {"info": [], "critical": []}
    tray_ctor = MagicMock()
    import types

    class RealisticApp:
        """يمثّل QApplication الحقيقي: سمة غير موجودة تعطي AttributeError (لا MagicMock كما في الـstub العام)."""
        def __init__(self, argv):
            self.aboutToQuit = types.SimpleNamespace(connect=lambda f: None)

        def setApplicationName(self, n): pass
        def setQuitOnLastWindowClosed(self, b): pass
        def exec(self): return 0

    with mock.patch.object(M, "QApplication", RealisticApp), mock.patch.object(M, "QMessageBox") as MB, \
            mock.patch.object(M.QSystemTrayIcon, "isSystemTrayAvailable", return_value=tray), \
            mock.patch.object(M, "NovaTray", tray_ctor), \
            mock.patch.object(M, "NovaWindow", side_effect=window_factory or (lambda st: MagicMock())) as W:
        MB.information.side_effect = lambda *a, **k: boxes["info"].append(a[2])
        MB.critical.side_effect = lambda *a, **k: boxes["critical"].append(a[2])
        code = M.main()
    return code, boxes, tray_ctor, W


@check("startup: normal start builds one window and one tray, installs excepthooks")
def _():
    code, boxes, tray, W = run_main()
    assert code == 0 and W.call_count == 1 and tray.call_count == 1, (code, W.call_count, tray.call_count)
    assert sys.excepthook.__name__ == "handle_exception"
    assert threading.excepthook.__name__ == "handle_thread_exception"
    assert not boxes["critical"]


@check("startup: excepthooks are installed BEFORE the window is constructed")
def _():
    seen = {}

    def factory(st):
        seen["hook"] = sys.excepthook.__name__
        return MagicMock()
    run_main(window_factory=factory)
    assert seen["hook"] == "handle_exception", seen


@check("startup: a second instance exits cleanly (0), shows a message, builds nothing")
def _():
    held = SingleInstance()
    assert held.acquire()
    try:
        code, boxes, tray, W = run_main()
    finally:
        held.release()
    assert code == 0 and W.call_count == 0 and tray.call_count == 0 and len(boxes["info"]) == 1, (code, boxes)


@check("startup: window construction failure -> exit 1, critical box with the log path, lock released")
def _():
    def boom(st):
        raise RuntimeError("boom")
    code, boxes, tray, W = run_main(window_factory=boom)
    assert code == 1 and len(boxes["critical"]) == 1 and "nova.log" in boxes["critical"][0], (code, boxes)
    again = SingleInstance()
    assert again.acquire(), "lock was not released after a failed start"
    again.release()


@check("startup: no system tray -> still starts, no tray object created")
def _():
    code, boxes, tray, W = run_main(tray=False)
    assert code != 1 and tray.call_count == 0 and W.call_count == 1


@check("startup: corrupt settings.json is backed up and NOVA still starts")
def _():
    path = SETTINGS_MOD.SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{definitely not json", encoding="utf-8")
    code, boxes, tray, W = run_main()
    assert code != 1 and W.call_count == 1
    assert list(path.parent.glob("settings.corrupt-*.json")), "no backup of the corrupt file"


@check("startup: excepthooks never raise even if reporting the error to the UI fails")
def _():
    window = MagicMock()
    window.report_error.side_effect = RuntimeError("ui is gone")
    code, boxes, tray, W = run_main(window_factory=lambda st: window)
    try:
        raise ValueError("secret sk-test-abcdefghijklmnopqrstuvwxyz123456 leaked?")
    except ValueError:
        sys.excepthook(*sys.exc_info())                           # لا يجب أن يرفع
    window.report_error.assert_called()
    shown = window.report_error.call_args[0][0]
    assert "abcdefghijklmnop" not in shown, shown                 # المفتاح لا يصل لواجهة المستخدم


@check("startup: unhandled exception in a worker thread is logged, not raised")
def _():
    args = threading.ExceptHookArgs((RuntimeError, RuntimeError("x"), None, threading.current_thread()))
    threading.excepthook(args)



# ---------------------------------------------------------------- الرفيق والبوابة (بـQt وهمي: يكشف أخطاء التوصيل فقط)
from app.character.companion import CompanionPhase                # noqa: E402


def _settle(w):
    """ننفّذ مؤقتات QTimer.singleShot الوهمية بيدنا: نستدعي الدالة مباشرة."""
    w._maybe_start_portal()


@check("portal: drawing every companion frame never breaks the purple bear")
def _():
    w, s, be = new_window()
    ch = w.character
    ch.width = lambda: 140
    ch.height = lambda: 140
    for ph in (CompanionPhase.ENTERING, CompanionPhase.EMERGING):
        w.companion._set(ph)
        for k in range(0, 18):
            w.companion._t = k * 0.1
            ch.set_companion_frame(w.companion.frame())
            ch._draw(MagicMock())
            assert not ch._broken, (ph, k)
    ch.set_companion_frame(None)
    ch._draw(MagicMock())
    assert not ch._broken
    w.bridge.shutdown()


@check("portal: verified success starts DONE; failure/cancel never does")
def _():
    w, s, be = new_window()
    w._on_task_outcome("failed")
    _settle(w)
    assert w.companion.phase == CompanionPhase.VISIBLE
    w._on_task_outcome("cancelled")
    _settle(w)
    assert w.companion.phase == CompanionPhase.VISIBLE
    w._on_task_outcome("success")
    w._portal_ready = True
    w.bridge._busy = False
    w._speaking = False
    w.audio.is_listening_active = lambda: False
    _settle(w)
    assert w.companion.phase == CompanionPhase.DONE, w.companion.phase
    w.bridge.shutdown()


@check("portal: speaking or a running task delays the portal (never interrupts)")
def _():
    w, s, be = new_window()
    w._portal_ready = True
    w._speaking = True
    w.audio.is_listening_active = lambda: False
    _settle(w)
    assert w.companion.phase == CompanionPhase.VISIBLE and w._portal_ready
    w.bridge.shutdown()


@check("portal: wake word while hidden summons the bear and shows the window")
def _():
    w, s, be = new_window()
    w.companion.hide_now()
    assert w.companion.is_hidden()
    w._on_wake_detected("en")
    assert w.companion.phase == CompanionPhase.EMERGING
    w.bridge.shutdown()


@check("portal: a new task cancels a pending exit and summons a hidden bear")
def _():
    w, s, be = new_window()
    w.companion.task_completed(True)
    w._on_assistant_state("thinking")
    assert w.companion.phase == CompanionPhase.VISIBLE and not w._portal_ready
    w.companion.hide_now()
    w._on_assistant_state("thinking")
    assert w.companion.phase == CompanionPhase.EMERGING
    w.bridge.shutdown()


@check("portal: orb style disables the portal (no art) instead of vanishing silently")
def _():
    w, s, be = new_window(character_style="orb")
    assert w.companion.portal_enabled is False
    assert w.companion.task_completed(True) is False
    w.bridge.shutdown()


@check("portal: user hide/show via tray toggle uses the lifecycle")
def _():
    w, s, be = new_window()
    w.isVisible = lambda: True
    w.toggle_visibility()
    assert w.companion.is_hidden()
    w.toggle_visibility()
    assert w.companion.phase == CompanionPhase.EMERGING
    w.bridge.shutdown()


@check("memory: settings toggle updates the live store and the menu actions exist")
def _():
    w, s, be = new_window()
    assert w.bridge.core.memory.enabled is False
    w.set_persistent_memory(True)
    assert w.bridge.core.memory.enabled is True
    w.set_persistent_memory(False)
    assert w.bridge.core.memory.enabled is False
    for name in ("open_memory_dialog", "set_start_with_windows", "set_companion_option"):
        assert callable(getattr(w, name))
    w.bridge.shutdown()


@check("3d bear: every state and portal frame draws with the real 3D path (no silent flat fallback)")
def _():
    w, s, be = new_window()
    ch = w.character
    ch.width = lambda: 120
    ch.height = lambda: 120
    from app.character.states import NovaState
    for st in NovaState:
        ch.set_state(st)
        for moving in (False, True):
            ch._moving = moving
            for k in range(5):
                ch._t = k * 0.37
                ch._done_until = ch._t + 1.0 if k % 2 else 0.0     # مرّة بشارة ✓ ومرّة بدونها
                ch._draw(MagicMock())
    assert ch._flat_only is False, "3D drawing raised and fell back to the flat bear"
    assert not ch._broken
    w.bridge.shutdown()


# ---------------------------------------------------------------- تسلسلات الصور (sprites) بـQPixmap وهمي
class FakePixmap:
    """بديل QPixmap: يسجّل القصّ ويدّعي أن الصورة سليمة (أو تالفة/تفشل بحسب الإعداد)."""
    null = False
    fail_copy = False
    made = 0

    def __init__(self, path_or_none=None, rect=None):
        self.path, self.rect_ = path_or_none, rect
        FakePixmap.made += 1

    def isNull(self):
        return FakePixmap.null

    def copy(self, x, y, w, h):
        if FakePixmap.fail_copy:
            raise RuntimeError("cannot slice")
        return FakePixmap(None, (x, y, w, h))

    def width(self):
        return 192

    def height(self):
        return 192

    def rect(self):
        return MagicMock()


def _with_fake_pixmap(fn):
    import app.character.teddy_widget as tw
    old = tw.QPixmap
    tw.QPixmap = FakePixmap
    FakePixmap.null, FakePixmap.fail_copy, FakePixmap.made = False, False, 0
    try:
        return fn(tw)
    finally:
        tw.QPixmap = old
        FakePixmap.null = FakePixmap.fail_copy = False


def _sprite_char(w, size=120, look="rendered"):
    ch = w.character
    ch.width = lambda: size
    ch.height = lambda: size
    ch.set_look(look)                  # الافتراضي reference (صورة واحدة)؛ اختبارات التسلسلات تطلب rendered صراحة
    return ch


def _drawn_frames(painter):
    return [c.args[1] for c in painter.drawPixmap.call_args_list]


@check("sprites: the shipped flipbooks play (right clip per state/walk/done, loop + crossfade)")
def _():
    from app.character.states import NovaState

    def body(tw):
        w, s, be = new_window()
        ch = _sprite_char(w)
        ch.set_state(NovaState.IDLE)
        ch._t = 0.30                                    # 12fps: الموضع 3.6 ⇒ إطار 3 ثم مزج مع 4
        pt = MagicMock()
        assert ch._draw_sprite(pt) is True
        frames = _drawn_frames(pt)
        assert len(frames) == 2, frames                  # إطار + مزج
        assert frames[0].rect_[0:2] == (3 * 192 % (6 * 192), 0), frames[0].rect_   # الإطار 3: العمود 3 من الصف 0
        assert ch._sprite_key() == "IDLE"
        ch._moving = True
        assert ch._sprite_key() == "WALK"
        ch._moving = False
        ch._done_until = ch._t + 1.0
        assert ch._sprite_key() == "DONE"
        ch._done_until = 0.0
        for st in NovaState:                              # كل الحالات تعمل ولا تسقط للاحتياطي
            ch.set_state(st)
            for k in range(6):
                ch._t = k * 0.41
                ch._state_time = k * 0.3
                assert ch._draw_sprite(MagicMock()) is True, st
        w.bridge.shutdown()
    _with_fake_pixmap(body)


@check("sprites: ERROR clip plays once then holds its last frame (no wraparound)")
def _():
    from app.character.states import NovaState

    def body(tw):
        w, s, be = new_window()
        ch = _sprite_char(w)
        ch.set_state(NovaState.ERROR)
        ch._state_time = 99.0
        pt = MagicMock()
        assert ch._draw_sprite(pt)
        frames = _drawn_frames(pt)
        assert len(frames) == 1, frames                  # آخر إطار بلا مزج
        n = ch._clips["ERROR"].frames
        cols = ch._clips["ERROR"].cols
        assert frames[0].rect_[0:2] == (((n - 1) % cols) * 192, ((n - 1) // cols) * 192)
        w.bridge.shutdown()
    _with_fake_pixmap(body)


@check("sprites: corrupt images fall back to the procedural bear without errors or retry storms")
def _():
    def body(tw):
        w, s, be = new_window()
        ch = _sprite_char(w)
        FakePixmap.null = True                            # الصور تالفة/لا تُحمَّل
        pt = MagicMock()
        ch._draw(pt)
        assert ch._clips_loaded and ch._flat_only is False and not ch._broken
        made = FakePixmap.made
        for _ in range(5):
            ch._draw(MagicMock())
        assert FakePixmap.made <= made + 2, "must not reload the sheet on every frame"
        w.bridge.shutdown()
    _with_fake_pixmap(body)


@check("sprites: an exception while slicing never breaks drawing and disables sprites once")
def _():
    def body(tw):
        w, s, be = new_window()
        ch = _sprite_char(w)
        FakePixmap.fail_copy = True
        ch._draw(MagicMock())
        assert ch._clips == {} and ch._clips_loaded and ch._flat_only is False and not ch._broken
        FakePixmap.fail_copy = False
        before = FakePixmap.made
        ch._draw(MagicMock())
        assert FakePixmap.made == before, "sprites must stay disabled after a failure"
        w.bridge.shutdown()
    _with_fake_pixmap(body)


@check("sprites: portal frames over sprites + repeated entry/exit never raise and keep sprites loaded")
def _():
    from app.character.companion import CompanionPhase as P

    def body(tw):
        w, s, be = new_window()
        ch = _sprite_char(w)
        for rep in range(3):
            for ph in (P.ENTERING, P.EMERGING):
                w.companion._set(ph)
                for k in range(0, 18, 3):
                    w.companion._t = k * 0.1
                    ch.set_companion_frame(w.companion.frame())
                    ch._draw(MagicMock())
        ch.set_companion_frame(None)
        ch._draw(MagicMock())
        assert ch._clips and not ch._broken and ch._flat_only is False
        w.bridge.shutdown()
    _with_fake_pixmap(body)


@check("character: the animation timer stops while hidden and resumes when shown (no background work)")
def _():
    w, s, be = new_window()
    ch = w.character
    ch._timer.reset_mock() if hasattr(ch._timer, "reset_mock") else None
    ch.hideEvent(MagicMock())
    assert ch._timer.stop.called
    ch._timer.isActive = lambda: False
    ch.showEvent(MagicMock())
    assert ch._timer.start.called
    w.bridge.shutdown()


@check("window: size limits come from settings (80–500); default 110 is not clamped back to 120")
def _():
    import app.ui.nova_window as nw
    from app.config.settings import SIZE_RANGE
    assert (nw.MIN_SIZE, nw.MAX_SIZE) == SIZE_RANGE == (80, 500)
    w, s, be = new_window()
    w.settings.character_size = 110
    w._apply_size()
    assert w.settings.character_size == 110, w.settings.character_size
    w.settings.character_size = 80
    w._apply_size()
    assert w.settings.character_size == 80
    w.settings.character_size = 50
    w._apply_size()
    assert w.settings.character_size == 80
    w.bridge.shutdown()


@check("portal: repeated success events never stack animations or timers")
def _():
    from app.character.companion import CompanionPhase as P
    w, s, be = new_window()
    w.bridge._busy = False
    w._speaking = False
    w.audio.is_listening_active = lambda: False
    for _ in range(6):
        w._on_task_outcome("success")
        w._portal_ready = True
        w._maybe_start_portal()
    assert w.companion.phase == P.DONE
    w._on_task_outcome("failed")
    assert w.companion.phase == P.VISIBLE and not w._portal_ready
    w._maybe_start_portal()
    assert w.companion.phase == P.VISIBLE                 # فشل لاحق لا يفتح بوابة متأخرة
    w.bridge.shutdown()


@check("sprites: single-image mode (bear.png) draws every state with motion, icons, and a bounded transform")
def _():
    import tempfile
    from pathlib import Path
    from app.character import sprites as SP
    from app.character.states import NovaState

    tmp = Path(tempfile.mkdtemp(prefix="مستخدم "))
    import struct, zlib

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    (tmp / "bear.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 300, 420, 8, 6, 0, 0, 0))
                                    + chunk(b"IDAT", zlib.compress(b"\x00" * (1 + 4 * 300))) + chunk(b"IEND", b""))

    class Pm(FakePixmap):
        def width(self): return 300
        def height(self): return 420

    def body(tw):
        tw.QPixmap = Pm
        w, s, be = new_window()
        ch = _sprite_char(w)
        ch._clips = SP.load_clips([tmp])
        ch._frames = {}
        ch._clips_loaded = True
        for st in NovaState:
            ch.set_state(st)
            for moving in (False, True):
                ch._moving = moving
                for k in range(5):
                    ch._t = k * 0.37
                    ch._state_time = k * 0.4
                    ch._done_until = ch._t + 1 if k == 3 else 0.0
                    pt = MagicMock()
                    assert ch._draw_sprite(pt) is True, st
                    assert pt.drawPixmap.call_count == 1, "static image is drawn once (no flipbook crossfade)"
                    assert pt.rotate.called and pt.scale.called
        assert ch._flat_only is False and not ch._broken
        w.bridge.shutdown()
    _with_fake_pixmap(body)


@check("looks: reference (single image) is the default; rendered/drawn switch live without errors")
def _():
    from app.character.states import NovaState

    def body(tw):
        class Pm(FakePixmap):
            def width(self): return 399
            def height(self): return 512
        tw.QPixmap = Pm
        w, s, be = new_window()
        ch = _sprite_char(w)
        assert w.settings.character_look == "reference"
        ch.set_look("reference")
        pt = MagicMock()
        ch._draw_sprite(pt)
        assert ch._clips and all(c.static for c in ch._clips.values()), "reference look is the single exact image"
        w.set_character_look("rendered")
        assert w.settings.character_look == "rendered" and ch._look == "rendered" and ch._clips_loaded is False
        pt = MagicMock()
        assert ch._draw_sprite(pt) is True
        assert any(not c.static for c in ch._clips.values()), "rendered look uses flipbooks"
        w.set_character_look("drawn")
        pt = MagicMock()
        assert ch._draw_sprite(pt) is False and ch._clips == {}
        ch._draw(MagicMock())
        assert ch._flat_only is False and not ch._broken
        for look in ("reference", "bogus", "drawn", "rendered"):    # تبديلات متكررة وقيمة خاطئة
            w.set_character_look(look)
            for st in NovaState:
                ch.set_state(st)
                ch._draw(MagicMock())
        assert not ch._broken
        w.bridge.shutdown()
    _with_fake_pixmap(body)

print(f"SUMMARY {sum(RESULTS)}/{len(RESULTS)}")
sys.exit(0 if all(RESULTS) else 1)
