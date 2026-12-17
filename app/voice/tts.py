"""النطق (Text-to-Speech) عبر أصوات Windows المدمجة (System.Speech) — بدون أي مكتبة إضافية وبدون إنترنت.

المقاطعة: كل جملة تُنطق في عملية PowerShell مستقلة، فإيقافها = قتل العملية فورًا (مضمون).
يطبّق عقد InterruptionHandler الموجود في app/audio/interruption.py، فيُركَّب في AudioManager
دون تغيير أي شيء في مسار الميكروفون.

الأصوات: يُختار صوت مثبّت يطابق لغة النص (مثل ar-* أو en-*). لو لا يوجد صوت للغة، يُستخدم الافتراضي
(وقد لا ينطق العربية بوضوح — ثبّت حزمة صوت عربي من Windows Settings ← Time & language ← Speech).
"""
from __future__ import annotations

import re
import subprocess
import sys
import threading
from typing import Callable, Optional

from app.audio.interruption import InterruptReason
from app.utils.logger import get_logger
from app.utils.textnorm import is_arabic

log = get_logger("nova.tts")

MAX_SPEAK_CHARS = 600
_VOICE_NAME = re.compile(r"^[\w .()\-]{1,80}$", re.UNICODE)
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$t = [Console]::In.ReadToEnd()
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = {rate}
$s.Volume = {volume}
{select}
$s.Speak($t)
"""


def build_script(rate: int, volume: int, lang: Optional[str], voice: Optional[str]) -> str:
    rate = max(-10, min(10, int(rate)))
    volume = max(0, min(100, int(volume)))
    select = ""
    if voice and _VOICE_NAME.match(voice):
        select = f"try {{ $s.SelectVoice('{voice.replace(chr(39), '')}') }} catch {{}}"
    elif lang and re.fullmatch(r"[a-z]{2,3}", lang):
        select = (f"$v = $s.GetInstalledVoices() | Where-Object {{ $_.Enabled -and "
                  f"$_.VoiceInfo.Culture.Name -like '{lang}-*' }} | Select-Object -First 1; "
                  f"if ($v) {{ $s.SelectVoice($v.VoiceInfo.Name) }}")
    return _SCRIPT.format(rate=rate, volume=volume, select=select)


def _default_launcher(script: str) -> subprocess.Popen:
    return subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )


class SpeechOutput:
    """يطبّق InterruptionHandler: is_speaking() / on_interrupt(reason)."""

    def __init__(self, settings, launcher: Optional[Callable[[str], "subprocess.Popen"]] = None,
                 on_started: Optional[Callable[[], None]] = None,
                 on_finished: Optional[Callable[[], None]] = None):
        self.settings = settings
        self._launcher = launcher or _default_launcher
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._gen = 0
        self.on_started = on_started
        self.on_finished = on_finished

    # ---- InterruptionHandler
    def is_speaking(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def on_interrupt(self, reason: InterruptReason) -> None:
        log.info("TTS interrupted (%s)", getattr(reason, "value", reason))
        self.stop()

    # ---- الاستخدام
    def available(self) -> bool:
        return sys.platform == "win32"

    def speak(self, text: str, language: Optional[str] = None, voice_profile=None) -> bool:
        """ينطق النص (يقطع أي كلام سابق). يرجع False لو معطّل/غير متاح/Privacy."""
        s = self.settings
        text = (text or "").strip()
        if not text or not s.tts_enabled:
            return False
        if not self.available() and self._launcher is _default_launcher:
            return False
        self.stop()
        text = text[:MAX_SPEAK_CHARS]
        lang = language or ("ar" if is_arabic(text) else "en")
        rate = getattr(voice_profile, "rate", s.tts_rate)
        volume = getattr(voice_profile, "volume", s.tts_volume)
        resolver = getattr(voice_profile, "voice_for", None)
        voice = resolver(lang) if callable(resolver) else getattr(voice_profile, "voice_name", s.tts_voice)
        script = build_script(rate, volume, lang, voice)
        try:
            proc = self._launcher(script)
            proc.stdin.write(text.encode("utf-8"))
            proc.stdin.close()
        except Exception:
            log.exception("TTS launch failed")
            return False
        with self._lock:
            self._gen += 1
            gen = self._gen
            self._proc = proc
        if self.on_started:
            self.on_started()
        threading.Thread(target=self._wait, args=(proc, gen), daemon=True).start()
        return True

    def _wait(self, proc, gen: int) -> None:
        try:
            proc.wait()
        except Exception:
            pass
        with self._lock:
            if gen == self._gen:
                self._proc = None
        if self.on_finished:
            self.on_finished()

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
