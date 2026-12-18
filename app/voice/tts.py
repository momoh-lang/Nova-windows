"""النطق (Text-to-Speech) عبر أصوات Windows المدمجة (System.Speech) — بدون أي مكتبة إضافية وبدون إنترنت.

المقاطعة: كل جملة تُنطق في عملية PowerShell مستقلة، فإيقافها = قتل العملية فورًا (مضمون).
يطبّق عقد InterruptionHandler الموجود في app/audio/interruption.py، فيُركَّب في AudioManager
دون تغيير أي شيء في مسار الميكروفون.

الأصوات: يُختار صوت مثبّت يطابق لغة النص (مثل ar-* أو en-*). لو لا يوجد صوت للغة، يُستخدم الافتراضي
(وقد لا ينطق العربية بوضوح — ثبّت حزمة صوت عربي من Windows Settings ← Time & language ← Speech).

DSP (هوية الشخصية): لو كان الملف الصوتي يحتاج طبقة/تأثيرات (needs_processing) على Windows،
نُولّد WAV إلى ملف مؤقت عبر System.Speech ثم نعالجه بـapp.voice.dsp (pitch + effects) ونشغّله
عبر SoundPlayer. أي فشل في هذا المسار يرجع تلقائيًا للبث المباشر القديم — لا كلام مفقود أبدًا.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
from typing import Callable, List, Optional, Tuple

from app.audio.interruption import InterruptReason
from app.utils.logger import get_logger
from app.utils.textnorm import is_arabic

log = get_logger("nova.tts")

MAX_SPEAK_CHARS = 600
MAX_PROCESSED_CHARS = 420   # حد النص المار بمسار DSP (بايثون صرف: ~ثانية لكل 10 ثوانٍ كلام)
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

# توليد إلى WAV ثم تشغيله بعد معالجة DSP (pitch/effects) — يفشل بأمان للبث المباشر لو أي خطوة انكسرت
_FILE_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$t = [Console]::In.ReadToEnd()
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = {rate}
$s.Volume = {volume}
{select}
$s.SetWaveFormat(22050, 16, 1)
$s.SetOutputToWaveFile('{out}')
$s.Speak($t)
$s.Dispose()
"""

_PLAY_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
$p = New-Object System.Windows.Media.SoundPlayer($args[0])
$p.PlaySync()
"""


def _select_clause(lang: Optional[str], voice: Optional[str]) -> str:
    if voice and _VOICE_NAME.match(voice):
        return f"try {{ $s.SelectVoice('{voice.replace(chr(39), '')}') }} catch {{}}"
    if lang and re.fullmatch(r"[a-z]{2,3}", lang):
        return (f"$v = $s.GetInstalledVoices() | Where-Object {{ $_.Enabled -and "
                f"$_.VoiceInfo.Culture.Name -like '{lang}-*' }} | Select-Object -First 1; "
                f"if ($v) {{ $s.SelectVoice($v.VoiceInfo.Name) }}")
    return ""


def build_script(rate: int, volume: int, lang: Optional[str], voice: Optional[str]) -> str:
    rate = max(-10, min(10, int(rate)))
    volume = max(0, min(100, int(volume)))
    return _SCRIPT.format(rate=rate, volume=volume, select=_select_clause(lang, voice))


def build_file_script(rate: int, volume: int, lang: Optional[str], voice: Optional[str]) -> str:
    """سكريبت توليد WAV؛ مسار الإخراج يُقرأ من سطر stdin الأول (لا حقن مسارات في نص السكريبت)."""
    rate = max(-10, min(10, int(rate)))
    volume = max(0, min(100, int(volume)))
    script = _FILE_SCRIPT.replace("$t = [Console]::In.ReadToEnd()",
                                  "$o = [Console]::In.ReadLine()\n$t = [Console]::In.ReadToEnd()")
    script = script.replace("'{out}'", "$o")
    return script.format(rate=rate, volume=volume, select=_select_clause(lang, voice))


def build_play_script() -> str:
    return _PLAY_SCRIPT


def _default_launcher(script: str) -> subprocess.Popen:
    return subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )


def _default_argv_launcher(argv: list) -> "subprocess.Popen":
    return subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )


def register_to_semitones(register: str) -> float:
    """إزاحة الطبقة الأساسية حسب السجل (register) — تُجمع مع pitch الشخصي."""
    return {"very_low": -4.0, "low": -2.0, "mid": 0.0, "high": 2.5}.get(register, 0.0)


def dsp_plan(profile) -> Optional[Tuple[float, list]]:
    """(نصف نغمة، تأثيرات) لو الملف يحتاج معالجة DSP فعلًا؛ None بخلاف ذلك (بما فيها بلا ملف)."""
    if profile is None or not getattr(profile, "needs_processing", lambda: False)():
        return None
    semitones = float(getattr(profile, "pitch", 0.0)) + register_to_semitones(getattr(profile, "register", "mid"))
    effects = list(getattr(profile, "effects", []) or [])
    if abs(semitones) < 0.5 and not effects:
        return None
    return max(-12.0, min(12.0, semitones)), effects


class SpeechOutput:
    """يطبّق InterruptionHandler: is_speaking() / on_interrupt(reason)."""

    def __init__(self, settings, launcher: Optional[Callable[[str], "subprocess.Popen"]] = None,
                 on_started: Optional[Callable[[], None]] = None,
                 on_finished: Optional[Callable[[], None]] = None,
                 argv_launcher: Optional[Callable[[list], "subprocess.Popen"]] = None):
        self.settings = settings
        self._launcher = launcher or _default_launcher
        self._argv_launcher = argv_launcher or _default_argv_launcher
        self._proc: Optional[subprocess.Popen] = None
        self._wav_path: Optional[str] = None
        self._dsp_wavs_dir: Optional[str] = None   # مجلد DSP في الاختبارات فقط؛ الإنتاج يستخدم tempdir النظام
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
        """ينطق النص (يقطع أي كلام سابق). يرجع False لو معطّل/غير متاح/Privacy.

        على Windows فقط: لو كان الملف الصوتي يحتاج طبقة/تأثيرات، جرّب مسار DSP
        (توليد WAV ← معالجة ← تشغيل). أي فشل يعيد المحاولة مباشرة بالبث القديم.
        """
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
        if self.available() and len(text) <= MAX_PROCESSED_CHARS:
            plan = dsp_plan(voice_profile)
            if plan is not None:
                if self._speak_dsp(text, rate, volume, lang, voice, plan[0], plan[1]):
                    return True
                log.info("DSP path unavailable, falling back to direct speak")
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

    # ---- مسار DSP (توليد ← معالجة ← تشغيل)
    def _new_dsp_wav(self):
        """(fd, path) لملف WAV مؤقت؛ الاختبارات توجهه لمجلد قابل للفحص عبر _dsp_wavs_dir."""
        if self._dsp_wavs_dir:
            fd, path = tempfile.mkstemp(prefix="nova-tts-", suffix=".wav", dir=self._dsp_wavs_dir)
            return fd, path
        return tempfile.mkstemp(prefix="nova-tts-", suffix=".wav")

    def _speak_dsp(self, text: str, rate: int, volume: int, lang: str,
                   voice: Optional[str], semitones: float, effects: List[str]) -> bool:
        from app.voice import dsp  # استيراد متأخر: المسار اختياري ولا يكسر المنصات الأخرى

        raw_path = out_path = None
        try:
            fd, raw_path = self._new_dsp_wav()
            os.close(fd)
            out_path = raw_path + ".dsp.wav"
            script = build_file_script(rate + dsp.rate_compensation(semitones), volume, lang, voice)
            payload = (raw_path.replace("\\", "/") + "\n").encode("utf-8") + text.encode("utf-8")
            proc = self._launcher(script)
            proc.stdin.write(payload)
            proc.stdin.close()
            if proc.wait(timeout=120) != 0:
                raise RuntimeError(f"synthesize exit {proc.returncode}")
            rate_w, samples = dsp.read_wav(raw_path)
            processed = dsp.process(samples, rate_w, semitones, effects)
            dsp.write_wav(out_path, rate_w, processed)
        except Exception:
            log.debug("TTS DSP synthesis failed", exc_info=True)
            self._cleanup_wavs(raw_path, out_path)
            return False
        self._cleanup_wavs(raw_path)
        play_path = out_path
        try:
            proc = self._argv_launcher(["powershell", "-NoProfile", "-NonInteractive",
                                        "-Command", build_play_script(), play_path])
        except Exception:
            log.debug("TTS DSP playback launch failed", exc_info=True)
            self._cleanup_wavs(play_path)
            return False
        with self._lock:
            self._gen += 1
            gen = self._gen
            self._proc = proc
            self._wav_path = play_path
        if self.on_started:
            self.on_started()
        threading.Thread(target=self._wait, args=(proc, gen), daemon=True).start()
        return True

    def _cleanup_wavs(self, *paths) -> None:
        for p in paths:
            if not p:
                continue
            try:
                os.unlink(p)
            except OSError:
                pass

    def _wait(self, proc, gen: int) -> None:
        try:
            proc.wait()
        except Exception:
            pass
        with self._lock:
            wav = None
            if gen == self._gen:
                self._proc = None
                wav, self._wav_path = self._wav_path, None
        if wav:
            self._cleanup_wavs(wav)
        if self.on_finished:
            self.on_finished()

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            wav, self._wav_path = self._wav_path, None
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        if wav:
            # قد يكون القفل ما زال يمسح الملف لحظة القتل؛ حذف مؤقت بأقصى محاولة
            def _late_unlink(path=wav):
                timer = threading.Timer(1.0, lambda: SpeechOutput._try_unlink(path))
                timer.daemon = True
                timer.start()
            _late_unlink()

    @staticmethod
    def _try_unlink(path: str) -> None:
        for _ in range(5):
            try:
                os.unlink(path)
                return
            except OSError:
                threading.Event().wait(0.5)
