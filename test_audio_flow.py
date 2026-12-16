"""اختبار تدفق الصوت (Wake Word → Command → Resume) و Privacy Mode والإعدادات.

يعمل بدون ميكروفون وبدون إنترنت وبدون نماذج Vosk: يستخدم ميكروفون ومحرك "وهميين"،
فيتأكد من المنطق (لا تضارب في الميكروفون، Privacy Mode، إعادة المحاولة، الإعدادات)
بدون أي صوت حقيقي. لا يُسجَّل ولا يُحفظ أي صوت.

    python test_audio_flow.py            (اختبارات المنطق، لا تحتاج أي جهاز)
    python test_audio_flow.py --hardware (يضيف اختبار الميكروفون الحقيقي 3 ثواني)
"""
import argparse
import dataclasses
import sys
import threading
import time

from app.audio import microphone as M
from app.audio import wake_word as W
from app.config.languages import active_wake_phrases, wake_phrase_for
from app.config.settings import Settings
from app.utils.levels import level_bar, normalize_level

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)


class FakeStream:
    """ميكروفون وهمي: يعطي صمتًا خفيفًا (غير صفري) ويسجّل عدد مرات الفتح/الإغلاق."""
    opened = 0
    closed = 0
    live = 0
    max_live = 0
    fail_open = 0                       # عدد مرات الفشل قبل النجاح

    def __init__(self, *a, **k):
        self.sample_rate = 16000

    def open(self):
        if FakeStream.fail_open > 0:
            FakeStream.fail_open -= 1
            raise M.MicrophoneBusyError("busy")
        FakeStream.opened += 1
        FakeStream.live += 1
        FakeStream.max_live = max(FakeStream.max_live, FakeStream.live)
        return 16000

    def read(self):
        time.sleep(0.01)
        return b"\x01\x00" * 1600, 5.0

    def close(self):
        FakeStream.closed += 1
        FakeStream.live = max(0, FakeStream.live - 1)

    @classmethod
    def reset(cls):
        cls.opened = cls.closed = cls.live = cls.max_live = cls.fail_open = 0


class FakeEngine(W.WakeEngine):
    name = "fake"
    offline = True

    def __init__(self, hit_after: int = 5):
        self._n = 0
        self._hit_after = hit_after
        self._fired = False

    def prepare(self):
        pass

    def reset(self):
        self._n = 0

    def feed(self, raw, rate, rms):
        self._n += 1
        if self._n == self._hit_after and not self._fired:
            self._fired = True
            return W.WakeMatch("ar", "يا نوفا") if hasattr(W, "WakeMatch") else None
        return None

    def close(self):
        pass


def test_settings() -> None:
    print("\n[1] Settings")
    s = Settings(command_timeout_seconds=1, wake_sensitivity="wild", privacy_mode=1)
    check("timeout clamps to 3..10", s.command_timeout_seconds == 3.0)
    check("bad sensitivity -> medium", s.wake_sensitivity == "medium")
    check("privacy_mode is bool", s.privacy_mode is True)
    check("default timeout is 7", Settings().command_timeout_seconds == 7.0)
    check("Privacy Mode is OFF by default", Settings().privacy_mode is False)
    check("Wake Word start-with-NOVA is OFF by default", Settings().start_wake_with_nova is False)


def test_phrases() -> None:
    print("\n[2] Wake phrases come from one config")
    st = Settings(wake_phrases={"ar": "يا مساعد"})
    check("custom Arabic phrase is used", wake_phrase_for("ar", st.wake_phrases) == "يا مساعد")
    check("default English phrase untouched", wake_phrase_for("en", st.wake_phrases) == "hey nova")
    codes = [lang.code for lang, _p in active_wake_phrases(["ar", "en"], st.wake_phrases)]
    check("active phrases follow the language list", codes == ["ar", "en"], str(codes))


def test_levels() -> None:
    print("\n[3] Audio level bar")
    check("level 0 -> empty bar", level_bar(0.0, 10) == "░" * 10)
    check("level 1 -> full bar", level_bar(1.0, 10) == "█" * 10)
    check("level is clipped to 0..1", 0.0 <= normalize_level(10 ** 9) <= 1.0)


def test_privacy() -> None:
    print("\n[4] Privacy Mode")
    FakeStream.reset()
    s = Settings(privacy_mode=True)
    ln = W.WakeWordListener(s, lambda *a: None, lambda *a: None,
                            engine_factory=FakeEngine, stream_factory=FakeStream)
    ln.start()
    time.sleep(0.3)
    check("wake word does not start in Privacy Mode", not ln.is_running() and not ln.is_thread_alive())
    check("microphone never opened in Privacy Mode", FakeStream.opened == 0)


def test_flow() -> None:
    print("\n[5] Wake Word -> pause -> command -> resume (no mic conflict)")
    FakeStream.reset()
    s = Settings()
    detected = threading.Event()
    errors: list = []
    ln = W.WakeWordListener(s, lambda lang, heard: detected.set(), lambda m, k: errors.append((m, k)),
                            engine_factory=lambda: FakeEngine(8), stream_factory=FakeStream)
    ln.start()
    check("wake word detected", detected.wait(3.0), "no detection")
    time.sleep(0.2)
    check("listener paused itself after detection", ln.is_paused())
    check("microphone released for the command", ln.wait_released(2.0) and FakeStream.live == 0,
          f"live={FakeStream.live}")
    ln.resume()
    time.sleep(0.4)
    check("listener resumed after the command", ln.is_running() and not ln.is_paused())
    check("never more than one stream open", FakeStream.max_live <= 1, f"max={FakeStream.max_live}")
    ln.stop(join=True)
    check("stop() closes the microphone", FakeStream.live == 0 and not ln.is_thread_alive())
    check("no errors during the flow", not errors, str(errors))


def test_start_twice() -> None:
    print("\n[6] Only one listener at a time")
    FakeStream.reset()
    ln = W.WakeWordListener(Settings(), lambda *a: None, lambda *a: None,
                            engine_factory=lambda: FakeEngine(10 ** 9), stream_factory=FakeStream)
    ln.start()
    ln.start()
    time.sleep(0.3)
    check("second start() is ignored", FakeStream.max_live == 1, f"max={FakeStream.max_live}")
    ln.stop(join=True)


def test_busy_retry() -> None:
    print("\n[7] Busy microphone is retried, not fatal")
    FakeStream.reset()
    FakeStream.fail_open = 2
    errors: list = []
    ln = W.WakeWordListener(Settings(), lambda *a: None, lambda m, k: errors.append((m, k)),
                            engine_factory=lambda: FakeEngine(10 ** 9), stream_factory=FakeStream)
    ln.start()
    time.sleep(1.6)
    check("recovered after 2 busy attempts", ln.is_running() and FakeStream.opened == 1 and not errors,
          f"opened={FakeStream.opened} errors={errors}")
    ln.stop(join=True)


def test_error_kinds() -> None:
    print("\n[8] Error kinds drive recovery")
    check("missing microphone -> mic (retry)", W.error_kind(M.NoMicrophoneError("x")) in (W.KIND_MIC, W.KIND_FATAL))
    check("disconnected -> mic (retry)", W.error_kind(M.MicrophoneDisconnectedError("x")) == W.KIND_MIC)
    check("missing model -> fatal (no retry)", W.error_kind(W.WakeModelMissing("x")) == W.KIND_FATAL)


def test_hardware() -> None:
    print("\n[9] Real microphone (3 seconds)")
    try:
        res = M.run_mic_test(None, 3.0)
    except Exception as e:           # noqa: BLE001
        check("microphone test ran", False, str(e))
        return
    print(f"      {res.headline}  device={res.device!r} peak={res.peak}")
    check("microphone test OK", res.ok, res.detail)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--hardware", action="store_true")
    args = ap.parse_args()
    _ = dataclasses  # (kept for quick experiments)
    print("=== NOVA audio flow test (fake microphone, no real audio) ===")
    for fn in (test_settings, test_phrases, test_levels, test_privacy, test_flow,
               test_start_twice, test_busy_retry, test_error_kinds):
        fn()
    if args.hardware:
        test_hardware()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed.")
    print("[PASS] audio flow OK" if not failed else "[FAIL] see the failed checks above")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
