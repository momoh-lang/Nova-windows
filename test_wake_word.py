"""اختبار مستقل لكلمة التنبيه (بدون تشغيل NOVA).

أمثلة:
    python test_wake_word.py                      (يستخدم إعدادات NOVA: العربية + الإنجليزية)
    python test_wake_word.py --lang ar            (يا نوفا فقط)
    python test_wake_word.py --lang en            (Hey Nova فقط)
    python test_wake_word.py --lang fr es de      (لغات أخرى لها نموذج Offline)
    python test_wake_word.py --list               (عرض اللغات والنماذج المثبتة)
    python test_wake_word.py --allow-cloud        (السماح بالمحرك السحابي لهذا الاختبار فقط)
    python test_wake_word.py --then-command       (بعد التنبيه: سجّل الأمر وحوّله لنص)
    python test_wake_word.py --seconds 120        (مدة الاختبار، الافتراضي 60)
    python test_wake_word.py --phrase ar "يا مساعد"   (جرّب كلمة مخصصة بدل الافتراضية)
    python test_wake_word.py --privacy            (يتأكد أن Privacy Mode يمنع فتح الميكروفون)
"""
import argparse
import dataclasses
import logging
import sys
import threading
import time

from app.audio.microphone import MicrophoneError, MicrophoneRecorder, RecordingCancelled
from app.audio.speech_to_text import SpeechError, SpeechToText
from app.audio.wake_word import WakeWordListener
from app.config.languages import (
    all_languages,
    get_language,
    installed_vosk_models,
    wake_phrase_for,
)
from app.config.settings import Settings
from app.utils.logger import setup_logging


def say(msg: str = "") -> None:
    print(msg, flush=True)


def show_languages(settings: Settings) -> None:
    installed = set(installed_vosk_models())
    say("Languages with a wake phrase (Offline = Vosk model installed in models\\vosk):")
    for lang in all_languages():
        phrase = wake_phrase_for(lang.code, settings.wake_phrases)
        if not phrase:
            continue
        status = "Offline model: INSTALLED" if lang.code in installed else (
            f"Offline model: missing (~{lang.vosk_size_mb} MB)" if lang.vosk_model
            else "no Offline model available (cloud only)"
        )
        say(f"  {lang.code:3} {lang.name:11} \"{phrase}\"   [{status}]")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    setup_logging()
    for h in logging.getLogger().handlers:
        if type(h) is logging.StreamHandler:
            h.setLevel(logging.WARNING)

    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", nargs="+", choices=[l.code for l in all_languages()],
                        help="wake word languages to test")
    parser.add_argument("--engine", choices=("auto", "vosk", "google"), help="force an engine")
    parser.add_argument("--sensitivity", choices=("low", "medium", "high"))
    parser.add_argument("--allow-cloud", action="store_true",
                        help="allow the online (Google) engine for this test")
    parser.add_argument("--then-command", action="store_true",
                        help="after the wake word, record and transcribe a command")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--phrase", nargs=2, metavar=("LANG", "PHRASE"),
                        help="custom wake phrase for one language (not saved)")
    parser.add_argument("--privacy", action="store_true",
                        help="check that Privacy Mode blocks the wake word (no microphone is opened)")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    settings = Settings.load()
    changes = {}
    if args.lang:
        changes["wake_languages"] = args.lang
    if args.engine:
        changes["wake_engine"] = args.engine
    if args.sensitivity:
        changes["wake_sensitivity"] = args.sensitivity
    if args.allow_cloud:
        changes["allow_cloud_wake_word"] = True
    if args.phrase:
        phrases = dict(settings.wake_phrases)
        phrases[args.phrase[0]] = args.phrase[1]
        changes["wake_phrases"] = phrases
        changes.setdefault("wake_languages", [args.phrase[0]])
    if args.privacy:
        changes["privacy_mode"] = True
    settings = dataclasses.replace(settings, **changes)   # لا نحفظ هذه التغييرات

    say("=== NOVA wake word test ===")
    if args.list:
        show_languages(settings)
        return 0

    if args.privacy:
        listener = WakeWordListener(settings, lambda *a: None, lambda *a: None)
        listener.start()
        time.sleep(0.5)
        if listener.is_running() or listener.is_thread_alive():
            say("[FAIL] Privacy Mode is ON but the wake word started!")
            listener.stop()
            return 1
        say("[PASS] Privacy Mode ON: the wake word did NOT start and the microphone was NOT opened.")
        return 0

    detected = threading.Event()
    result: dict = {}
    errors: list[str] = []
    status_info: dict = {}

    def on_detect(lang: str, heard: str) -> None:
        result["lang"], result["heard"] = lang, heard
        detected.set()

    def on_error(msg: str, kind: str = "") -> None:
        errors.append(f"{msg} [{kind}]" if kind else msg)
        detected.set()

    def on_status(status: str, detail: str) -> None:
        status_info[status] = detail
        if status == "waiting":
            engine, _, mode = detail.partition("|")
            say(f"      Engine: {engine} ({'OFFLINE - no audio leaves your PC' if mode == 'offline' else 'ONLINE - short phrases are sent to Google'})")
            for code in settings.wake_languages:
                lang = get_language(code)
                phrase = wake_phrase_for(code, settings.wake_phrases)
                if lang and phrase:
                    say(f"      Say:  \"{phrase}\"   ({lang.name})")
            say(f"      Listening for {args.seconds} seconds... (Ctrl+C to stop)")

    listener = WakeWordListener(settings, on_detect, on_error, on_status)
    say("\n[1/2] Starting wake word engine (loading models can take a few seconds)...")
    listener.start()
    deadline = time.monotonic() + args.seconds
    count = 0
    try:
        while time.monotonic() < deadline:
            if not detected.wait(0.5):
                continue
            detected.clear()
            if errors:
                break
            count += 1
            lang = get_language(result["lang"])
            say("\n==============================")
            say("WAKE WORD DETECTED")
            say(f"Language: {lang.name if lang else result['lang']}")
            say("==============================")
            if args.then_command:
                say("Now say a command (e.g. 'open Google')...")
                try:
                    listener.wait_released(2.0)
                    rec = MicrophoneRecorder(device_name=settings.microphone_name,
                                             no_speech_timeout=settings.command_timeout_seconds)
                    audio = rec.record_phrase()
                    stt = SpeechToText(language=settings.stt_language, mode=settings.language_mode,
                                       candidates=settings.auto_languages, hint=result["lang"])
                    res = stt.transcribe_detailed(audio.pcm, audio.sample_rate, audio.sample_width)
                    d = get_language(res.language)
                    say(f"You said: {res.text}")
                    say(f"Language: {d.name if d else res.language}")
                except (MicrophoneError, SpeechError, RecordingCancelled) as e:
                    say(f"[command] {getattr(e, 'user_message', e)}")
            listener.resume()
            say("\nWaiting for the next wake word...")
    except KeyboardInterrupt:
        say("\nStopped by user.")
    finally:
        listener.stop()

    say("\n[2/2] Result:")
    if errors:
        say(f"[FAIL] {errors[0]}")
        say("       See README (wake word troubleshooting) and logs\\nova.log")
        return 1
    if count:
        say(f"[PASS] Wake word detected {count} time(s).")
        return 0
    say("[FAIL] No wake word detected. Check the microphone with test_microphone.py, "
        "speak clearly, or try --sensitivity high.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
