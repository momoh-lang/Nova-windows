"""اختبار مستقل للميكروفون + تحويل الكلام إلى نص (بدون تشغيل NOVA).

التشغيل:
    python test_microphone.py
    python test_microphone.py --lang en        (لغة محددة، مثل ar / en / fr ...)
    python test_microphone.py --auto           (اكتشاف اللغة تلقائيًا)
    python test_microphone.py --list
    python test_microphone.py --mic-only       (اختبار الميكروفون فقط 3 ثواني بدون إنترنت، مثل زر Settings)
"""
import argparse
import logging
import sys

from app.audio.microphone import (
    MicrophoneError,
    MicrophoneRecorder,
    RecordingCancelled,
    list_input_devices,
    run_mic_test,
)
from app.audio.speech_to_text import SpeechError, SpeechToText
from app.config.languages import all_languages, get_language
from app.config.settings import Settings
from app.utils.levels import level_bar, normalize_level
from app.utils.logger import setup_logging
from app.utils.paths import LOGS_DIR


def say(msg: str = "") -> None:
    print(msg, flush=True)


def fail(step: str, err: Exception) -> int:
    say()
    say(f"[FAIL] {step}")
    say(f"       {type(err).__name__}: {err}")
    user_msg = getattr(err, "user_message", None)
    if user_msg:
        say(f"       NOVA message: {user_msg}")
    say("       See README (troubleshooting) and logs/nova.log for details.")
    return 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    setup_logging()
    for h in logging.getLogger().handlers:  # نخفي رسائل الـLog من الشاشة (تبقى في الملف)
        if type(h) is logging.StreamHandler:
            h.setLevel(logging.WARNING)

    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=[lang.code for lang in all_languages()],
                        help="speech language code (default: saved setting)")
    parser.add_argument("--auto", action="store_true", help="auto-detect the language")
    parser.add_argument("--list", action="store_true", help="only list microphones")
    parser.add_argument("--mic-only", action="store_true",
                        help="3-second microphone test with a live level bar (no Internet needed)")
    args = parser.parse_args()

    settings = Settings.load()
    if args.lang:
        mode, lang = "manual", args.lang
    elif args.auto:
        mode, lang = "auto", settings.stt_language
    else:
        mode, lang = settings.language_mode, settings.stt_language
    mode_text = f"auto-detect among {settings.auto_languages}" if mode == "auto" else f"language: {lang}"

    say("=== NOVA microphone test ===")

    # 1) اكتشاف الميكروفون
    say("\n[1/5] Looking for microphones...")
    try:
        devices = list_input_devices()
    except MicrophoneError as e:
        return fail("Microphone detection", e)
    if not devices:
        return fail("Microphone detection", RuntimeError("No microphone found"))
    for d in devices:
        say(f"      - {d.name}{'   (default)' if d.is_default else ''}")
    if args.list:
        return 0
    say(f"      Using: {settings.microphone_name or 'Windows default microphone'}")

    if args.mic_only:
        say("\n[2/2] Microphone test (3 seconds) - speak normally...")

        def show_bar(rms_value: float) -> None:
            print(f"\r      {level_bar(normalize_level(rms_value), 30)}", end="", flush=True)

        res = run_mic_test(settings.microphone_name, 3.0, on_level=show_bar)
        say()
        say(f"      {res.headline}")
        if res.device:
            say(f"      Device: {res.device}   peak level: {res.peak}")
        if res.detail:
            say(f"      {res.detail}")
        say("\n[PASS] Microphone works." if res.ok else "\n[FAIL] Microphone test failed.")
        return 0 if res.ok else 1

    recorder = MicrophoneRecorder(
        device_name=settings.microphone_name,
        silence_seconds=settings.silence_seconds,
        no_speech_timeout=settings.listen_timeout_seconds,
        max_seconds=settings.max_record_seconds,
        min_threshold=settings.speech_threshold,
    )

    # 2) هل يعمل؟
    say("\n[2/5] Checking that the microphone works...")
    try:
        rate, rms, peak = recorder.probe()
    except MicrophoneError as e:
        return fail("Microphone check", e)
    say(f"      OK  (sample rate {rate} Hz, level {rms:.0f}, peak {peak})")

    # 3) التسجيل
    say("\n[3/5] Recording.")
    say(f"      >>> SPEAK NOW ({mode_text}) - stop talking for ~1 second to finish <<<")

    def show_level(rms_value: float) -> None:
        bar = "#" * min(40, int(rms_value / 100))
        print(f"\r      level: {bar:<40}", end="", flush=True)

    try:
        audio = recorder.record_phrase(on_level=show_level)
    except RecordingCancelled:
        return fail("Recording", RuntimeError("Recording cancelled"))
    except MicrophoneError as e:
        return fail("Recording", e)
    say(f"\n      Recorded {audio.seconds:.1f} seconds.")

    # 4) تحويل الكلام لنص
    say("\n[4/5] Converting speech to text (needs Internet)...")
    try:
        result = SpeechToText(
            language=lang, mode=mode, candidates=settings.auto_languages
        ).transcribe_detailed(audio.pcm, audio.sample_rate, audio.sample_width)
        text = result.text
    except SpeechError as e:
        return fail("Speech-to-text", e)

    # 5) النتيجة
    say("\n[5/5] Result:")
    say(f"      You said: {text}")
    detected = get_language(result.language)
    say(f"      Language: {detected.name if detected else result.language}"
        f"{' (auto-detected)' if result.auto_detected else ''}")
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        out = LOGS_DIR / "test_microphone_last.txt"
        out.write_text(text, encoding="utf-8")
        say(f"      (Arabic looks broken in CMD? Open this file in Notepad: {out})")
    except OSError:
        pass

    say("\n[PASS] Microphone + Speech-to-Text work.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
