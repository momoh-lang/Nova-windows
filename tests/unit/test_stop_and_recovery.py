"""إيقاف طارئ: قبل/أثناء/بعد الخطوات، كتابة على دفعات، Esc العام، ركن الشاشة، تقارير صادقة، وتعافي الحالة."""
import threading
import time
import unittest

from app.ai.plan import Plan, Step
from app.computer.backend import FailSafeTriggered
from app.security.escape_watcher import EscapeWatcher
from app.security.stop import StopController, StopRequested, is_stop_phrase
from app.audio.microphone import MicrophoneBusyError
from app.audio.microphone import DeviceWatcher
from app.audio.wake_word import WakeWordListener
from app.config.settings import Settings
from tests.helpers.fakes import FakeBackend, make_core


class StopPhrases(unittest.TestCase):
    def test_recognised(self):
        for t in ("stop", "NOVA stop", "Nova, stop!", "وقف", "يا نوفا وقف", "نوفا بس", "توقف", "cancel"):
            self.assertTrue(is_stop_phrase(t), t)

    def test_not_confused_with_normal_sentences(self):
        for t in ("search for bus stop times", "open notepad", "don't stop the music please now", "ابحث عن وقف النار"):
            self.assertFalse(is_stop_phrase(t), t)

    def test_works_even_when_commands_disabled(self):
        core, _, _ = make_core(enabled=False)
        self.assertTrue(core.handle_text("stop").stopped)


class StopDuringPlans(unittest.TestCase):
    def test_stop_between_steps_skips_the_rest(self):
        be = FakeBackend()
        core, be, _ = make_core({"keyboard": True}, backend=be)
        be.on_call["type_text"] = lambda: core.emergency_stop("button")
        r = core.handle_text("type abc then press enter then type def")
        self.assertEqual(be.names(), ["type_text"])
        self.assertTrue(r.stopped)
        self.assertFalse(r.success)

    def test_typing_is_chunked_and_stops_mid_text(self):
        be = FakeBackend()
        core, be, _ = make_core({"keyboard": True}, backend=be)
        be.on_call["type_text"] = lambda: core.emergency_stop("button")     # بعد أول دفعة
        r = core.handle_text("type " + "x" * 200)
        self.assertEqual(len(be.calls), 1)                  # دفعة واحدة فقط من 10 دفعات
        self.assertEqual(len(be.calls[0][1][0]), 20)
        self.assertTrue(r.stopped)

    def test_stop_during_wait_is_prompt(self):
        core, be, _ = make_core()
        threading.Timer(0.2, lambda: core.emergency_stop("button")).start()
        t0 = time.time()
        r = core.handle_text("wait 10 seconds")
        self.assertLess(time.time() - t0, 2.0)
        self.assertTrue(r.stopped)

    def test_next_command_works_after_stop(self):
        core, be, _ = make_core()
        core.emergency_stop("button")
        r = core.handle_text("open notepad")
        self.assertTrue(r.success)

    def test_failsafe_corner_is_treated_as_stop(self):
        be = FakeBackend()
        core, be, _ = make_core({"mouse": True}, backend=be)

        def corner():
            raise FailSafeTriggered("corner")
        be.on_call["mouse_move"] = corner
        r = core.handle_text("move mouse to 10 10 then click")
        self.assertTrue(r.stopped)
        self.assertEqual(be.names(), ["mouse_move"])
        self.assertTrue(core.stop.is_set())

    def test_non_interruptible_step_is_reported_honestly(self):
        be = FakeBackend()
        core, be, _ = make_core(backend=be)
        be.on_call["launch"] = lambda: core.emergency_stop("button")   # STOP يصل أثناء launch (لا يُقاطَع)
        r = core.handle_text("open notepad then open calculator")
        self.assertEqual(be.names(), ["launch"])                       # الثانية لم تُنفَّذ
        self.assertTrue(r.stopped)
        self.assertIn("لا يمكن مقاطعتها", r.text.replace("cannot be interrupted", "لا يمكن مقاطعتها"))
        self.assertNotIn("cancelled", r.text.lower())

    def test_stop_after_last_step_does_not_claim_cancellation(self):
        be = FakeBackend()
        core, be, _ = make_core(backend=be)
        be.on_call["launch"] = lambda: core.emergency_stop("button")
        r = core.handle_text("open notepad")
        self.assertTrue(r.success)                                     # اكتملت فعلًا
        self.assertFalse(r.stopped)
        self.assertIn("nothing was cancelled", r.text.lower())

    def test_stop_before_start_message_is_clear_and_single_language(self):
        core, be, _ = make_core()
        core.stop.trigger("x")
        res = core.executor.run(Plan([Step("open_app", {"name": "notepad"})]))
        self.assertIn("قبل أن أبدأ", res.summary(1, arabic=True))
        self.assertIn("before I started", res.summary(1, arabic=False))

    def test_stop_before_start_runs_nothing(self):
        core, be, _ = make_core()
        core.stop.trigger("x")
        res = core.executor.run(Plan([Step("open_app", {"name": "notepad"})]))
        self.assertEqual(be.calls, [])
        self.assertTrue(res.stopped)


class EscapeWatcherTests(unittest.TestCase):
    def make(self, states, **kw):
        stop = StopController()
        it = iter(states)
        last = {"v": states[-1]}

        def key_state():
            try:
                last["v"] = next(it)
            except StopIteration:
                pass
            return last["v"]
        return stop, EscapeWatcher(stop, key_state=key_state, poll=0.005, **kw)

    def test_press_triggers_stop(self):
        stop, w = self.make([False, False, True, True])
        w.start()
        time.sleep(0.15)
        w.stop()
        self.assertTrue(stop.is_set())
        self.assertEqual(stop.last_reason, "escape")

    def test_key_already_held_at_start_does_not_trigger(self):
        stop, w = self.make([True, True, True, True])
        w.start()
        time.sleep(0.1)
        w.stop()
        self.assertFalse(stop.is_set())

    def test_suppressed_when_nova_presses_escape_itself(self):
        stop, w = self.make([False, False, True, True])
        w.suppress(5)
        w.start()
        time.sleep(0.1)
        w.stop()
        self.assertFalse(stop.is_set())

    def test_disabled_or_unavailable_does_nothing(self):
        stop = StopController()
        self.assertFalse(EscapeWatcher(stop, enabled=False, key_state=lambda: True).start())
        w = EscapeWatcher(stop, key_state=None)
        if not w.available:                                   # على Linux
            self.assertFalse(w.start())

    def test_runs_only_during_execution(self):
        be = FakeBackend()
        stop_holder = {}
        core, be, _ = make_core(backend=be)
        events = []
        real_start, real_stop = core.escape.start, core.escape.stop
        core.escape.start = lambda: events.append("start") or real_start()
        core.escape.stop = lambda: events.append("stop") or real_stop()
        core.handle_text("open notepad")
        self.assertEqual(events, ["start", "stop"])
        events.clear()
        core.handle_text("hello")                              # محادثة: لا مراقبة
        self.assertEqual(events, [])

    def test_watcher_error_stops_polling_without_crashing(self):
        stop = StopController()
        n = {"i": 0}

        def flaky():
            n["i"] += 1
            if n["i"] > 2:
                raise OSError("boom")
            return False
        w = EscapeWatcher(stop, key_state=flaky, poll=0.005)
        w.start()
        time.sleep(0.1)
        self.assertFalse(w.is_running())
        w.stop()


class WakeWordCancellationTests(unittest.TestCase):
    def test_stop_interrupts_busy_microphone_retry_without_sleeping(self):
        class Engine:
            name = "fake"
            offline = True

            def prepare(self):
                return None

            def close(self):
                return None

        def busy_stream():
            class Stream:
                def open(self):
                    raise MicrophoneBusyError("busy")
            return Stream()

        listener = WakeWordListener(Settings(), lambda *a: None, lambda *a: None,
                                    engine_factory=Engine, stream_factory=busy_stream)
        listener.start()
        time.sleep(0.03)
        started = time.monotonic()
        listener.stop(join=True)
        self.assertLess(time.monotonic() - started, 0.25)
        self.assertFalse(listener.is_thread_alive())


class DeviceWatcherLifecycleTests(unittest.TestCase):
    def test_stopping_watcher_releases_thread_reference(self):
        watcher = DeviceWatcher(lambda devices: None, interval=0.01)
        watcher._scan = lambda first, stop: None
        watcher.start()
        deadline = time.monotonic() + 0.5
        while not watcher.is_running() and time.monotonic() < deadline:
            time.sleep(0.005)
        watcher.stop(join=True)
        self.assertFalse(watcher.is_running())
        self.assertIsNone(watcher._thread)

    def test_pressing_escape_key_tool_suppresses_watcher(self):
        be = FakeBackend()
        core, be, _ = make_core({"keyboard": True}, backend=be)
        core.handle_text("press esc")
        self.assertGreater(core.escape._suppress_until, 0)


class WorkerRecoveryLogic(unittest.TestCase):
    def test_tool_crash_does_not_kill_assistant(self):
        be = FakeBackend()

        def explode():
            raise ValueError("unexpected")
        be.on_call["launch"] = explode
        core, be, _ = make_core(backend=be)
        r = core.handle_text("open notepad")
        self.assertFalse(r.success)
        self.assertTrue(core.handle_text("hello").text)            # المساعد ما زال يرد بعد الانهيار
        be.on_call.clear()
        self.assertTrue(core.handle_text("open calculator").success)

    def test_state_returns_to_idle_after_error(self):
        states = []
        be = FakeBackend()
        be.fail_launch = True
        core, be, _ = make_core(backend=be)
        core._on_state = states.append
        core.handle_text("open notepad")
        self.assertEqual(states[-1], "idle")


if __name__ == "__main__":
    unittest.main()
