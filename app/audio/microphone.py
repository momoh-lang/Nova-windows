"""الميكروفون: اكتشاف الأجهزة + تسجيل جملة واحدة + تيار صوت مستمر لكلمة التنبيه.

- لا يعتمد على Qt إطلاقًا (عشان نقدر نختبره من test_microphone.py).
- التسجيل يبدأ فقط عند استدعاء record_phrase() وينتهي تلقائيًا
  بعد سكوت المستخدم، أو عند استدعاء stop() / cancel().
- مفيش تسجيل مستمر في الخلفية.
"""
from __future__ import annotations

import math
import sys
import threading
from array import array
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

from app.utils.logger import get_logger

log = get_logger("nova.mic")

SAMPLE_RATE = 16000          # مناسب للتعرف على الكلام
CHUNK_SECONDS = 0.1          # نقرأ الصوت على دفعات 0.1 ثانية
CALIBRATION_CHUNKS = 3       # أول 0.3 ثانية لقياس ضوضاء الغرفة
PREROLL_CHUNKS = 4           # نحتفظ بآخر 0.4 ثانية قبل بداية الكلام
START_CHUNKS = 2             # الكلام يبدأ بعد دفعتين عاليتين متتاليتين
MAX_THRESHOLD = 1500.0       # سقف حد الكلام (لو المستخدم تكلم من أول لحظة)


# ---------------------------------------------------------------- الأخطاء
class MicrophoneError(Exception):
    """أي مشكلة في الميكروفون. user_message = الرسالة التي تُعرض للمستخدم."""

    user_message = "لم أستطع استخدام الميكروفون."

    def __init__(self, detail: str = ""):
        super().__init__(detail or self.user_message)


class AudioLibraryMissing(MicrophoneError):
    user_message = "مكتبة الصوت غير مثبتة. شغّل: pip install -r requirements.txt"


class NoMicrophoneError(MicrophoneError):
    user_message = "الميكروفون غير متاح."


class MicrophonePermissionError(MicrophoneError):
    user_message = (
        "لم أستطع استخدام الميكروفون. تأكد أن Windows يسمح للتطبيقات بالوصول إليه."
    )


class MicrophoneBusyError(MicrophoneError):
    user_message = "لم أستطع استخدام الميكروفون: يبدو أن برنامجًا آخر يستخدمه."


class RecordingError(MicrophoneError):
    user_message = "لم أستطع استخدام الميكروفون: فشل التسجيل."


class MicrophoneDisconnectedError(MicrophoneError):
    """الميكروفون توقف عن إرسال الصوت (فُصل أو كُتم أو سُحبت صلاحيته)."""

    user_message = "الميكروفون غير متاح."


class NoSpeechError(MicrophoneError):
    user_message = "لم ألتقط أي صوت."


class RecordingCancelled(Exception):
    """المستخدم أوقف الاستماع قبل أن يتكلم (ليست خطأ)."""


# ---------------------------------------------------------------- أدوات
def _sd():
    """استيراد sounddevice بشكل مؤجّل مع رسالة واضحة لو غير متاحة."""
    try:
        import sounddevice as sd
    except ImportError as e:
        raise AudioLibraryMissing(f"sounddevice غير مثبتة: {e}") from e
    except OSError as e:  # مكتبة PortAudio غير موجودة
        raise AudioLibraryMissing(f"PortAudio غير متاحة: {e}") from e
    return sd


class _OpenStreams:
    """يعدّ تيارات الميكروفون المفتوحة (لا نُعيد تهيئة PortAudio أبدًا وفيه تيار مفتوح)."""

    def __init__(self) -> None:
        self._ids: set[int] = set()
        self._lock = threading.Lock()

    def add(self, stream) -> None:
        with self._lock:
            self._ids.add(id(stream))

    def remove(self, stream) -> None:
        with self._lock:
            self._ids.discard(id(stream))

    def count(self) -> int:
        with self._lock:
            return len(self._ids)


_STREAMS = _OpenStreams()
_AUDIO_LOCK = threading.Lock()   # يمنع إعادة التهيئة أثناء فتح تيار أو قراءة قائمة الأجهزة


def open_stream_count() -> int:
    return _STREAMS.count()


def reinitialize_audio() -> bool:
    """يعيد تهيئة PortAudio ليكتشف الأجهزة الجديدة/المفصولة (Windows يخزّن القائمة).

    لا يفعل شيئًا (ويرجع False) لو هناك تيار ميكروفون مفتوح. آمن للاستدعاء من أي Thread.
    """
    try:
        sd = _sd()
    except MicrophoneError:
        return False
    with _AUDIO_LOCK:
        if _STREAMS.count() > 0:
            return False
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            log.exception("Audio re-initialization failed")
            return False
    log.info("Audio system re-initialized")
    return True


def _classify(exc: BaseException) -> MicrophoneError:
    """يحوّل خطأ PortAudio الخام إلى خطأ NOVA مفهوم."""
    if isinstance(exc, MicrophoneError):
        return exc
    text = str(exc).lower()
    detail = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, ValueError) or any(
        k in text for k in ("invalid device", "no default", "error querying device", "-9996")
    ):
        return NoMicrophoneError(detail)
    if any(k in text for k in ("-9985", "unavailable", "busy", "in use", "exclusive")):
        return MicrophoneBusyError(detail)
    if any(k in text for k in ("-9999", "access", "denied", "permission", "unanticipated host")):
        return MicrophonePermissionError(detail)
    return RecordingError(detail)


def _levels(raw: bytes) -> tuple[float, int]:
    """يرجع (RMS, أعلى قيمة) لدفعة صوت 16-bit."""
    raw = raw[: len(raw) // 2 * 2]
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return 0.0, 0
    peak = max(max(samples), -min(samples))
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    return rms, peak


@dataclass
class MicDevice:
    index: int
    name: str
    is_default: bool = False


@dataclass
class RecordedAudio:
    pcm: bytes
    sample_rate: int
    sample_width: int = 2

    @property
    def seconds(self) -> float:
        return len(self.pcm) / (self.sample_rate * self.sample_width)


def list_input_devices() -> list[MicDevice]:
    """أجهزة الإدخال (ميكروفونات) المتاحة. نعرض أجهزة واجهة Windows الافتراضية فقط
    عشان الجهاز الواحد ما يظهرش 4 مرات."""
    sd = _sd()
    try:
        with _AUDIO_LOCK:
            host = sd.query_hostapis(sd.default.hostapi)
            default_in = host.get("default_input_device", -1)
            out: list[MicDevice] = []
            for idx, dev in enumerate(sd.query_devices()):
                if dev["hostapi"] != sd.default.hostapi or dev["max_input_channels"] < 1:
                    continue
                name = str(dev["name"])
                if name.lower().startswith("microsoft sound mapper"):
                    continue
                out.append(MicDevice(idx, name, idx == default_in))
            return out
    except MicrophoneError:
        raise
    except Exception as e:
        raise _classify(e) from e


def has_microphone() -> bool:
    try:
        return len(list_input_devices()) > 0
    except Exception:
        log.exception("فشل البحث عن الميكروفون")
        return False


def current_microphone_name(device_name: Optional[str] = None) -> str:
    """اسم الميكروفون الذي سيُستخدم فعلاً: المختار في الإعدادات، وإلا الافتراضي في Windows.
    يرجع "" لو لا يوجد ميكروفون."""
    try:
        devices = list_input_devices()
    except MicrophoneError:
        return ""
    if device_name and any(d.name == device_name for d in devices):
        return device_name
    for d in devices:
        if d.is_default:
            return d.name
    return devices[0].name if devices else ""


class DeviceWatcher:
    """يراقب تغيّر أجهزة التسجيل (توصيل/فصل/تغيير الافتراضي) في Thread خفيف.

    - يستيقظ كل `interval` ثانية فقط (وليس Polling سريعًا).
    - لا يعمل أثناء وجود تيار ميكروفون مفتوح (لا يمكن إعادة تهيئة الصوت حينها).
    - لا يفتح الميكروفون ولا يسجّل أي صوت؛ يقرأ قائمة الأجهزة فقط.
    """

    def __init__(self, on_change: Callable[[list[MicDevice]], None], interval: float = 6.0):
        self._on_change = on_change
        self._interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last: Optional[tuple] = None

    def start(self) -> None:
        if self.is_running():
            return
        self._stop = threading.Event()
        self._last = None
        self._thread = threading.Thread(
            target=self._run, args=(self._stop,), name="NovaDeviceWatcher", daemon=True
        )
        self._thread.start()

    def stop(self, join: bool = False) -> None:
        self._stop.set()
        thread = self._thread
        if join and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def _run(self, stop: threading.Event) -> None:
        first = True
        try:
            while not stop.is_set():
                try:
                    self._scan(first, stop)
                except AudioLibraryMissing:
                    log.warning("Device watcher stopped: audio library missing")
                    return
                except Exception:
                    log.debug("Device scan failed", exc_info=True)
                first = False
                if stop.wait(self._interval):
                    return
        finally:
            if self._thread is threading.current_thread():
                self._thread = None

    def _scan(self, first: bool, stop: threading.Event) -> None:
        if _STREAMS.count() > 0:
            return
        if not first and not reinitialize_audio():
            return
        try:
            devices = list_input_devices()
        except AudioLibraryMissing:
            raise
        except MicrophoneError:
            devices = []
        signature = tuple((d.name, d.is_default) for d in devices)
        if self._last is None:
            self._last = signature
            return
        if signature != self._last:
            self._last = signature
            log.info("Microphone devices changed (%d available)", len(devices))
            if not stop.is_set():
                self._on_change(devices)


@dataclass
class MicTestResult:
    status: str                 # ok | quiet | unavailable | silent | cancelled
    device: str = ""
    peak: int = 0
    average: float = 0.0
    detail: str = ""            # رسالة عربية جاهزة للعرض عند الفشل

    @property
    def ok(self) -> bool:
        return self.status in ("ok", "quiet")

    @property
    def headline(self) -> str:
        return {
            "ok": "Microphone: OK",
            "quiet": "Microphone: OK (very quiet)",
            "silent": "Microphone: Not Available (no signal)",
            "cancelled": "Microphone test cancelled",
        }.get(self.status, "Microphone: Not Available")


QUIET_PEAK = 400   # أقل من هذا = الميكروفون يعمل لكن صوته ضعيف جدًا


def run_mic_test(
    device_name: Optional[str] = None,
    seconds: float = 3.0,
    on_level: Optional[Callable[[float], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    stream_factory: Optional[Callable[[], "MicrophoneStream"]] = None,
) -> MicTestResult:
    """تسجيل قصير (في الذاكرة فقط، لا يُحفظ) لإثبات أن الميكروفون يعمل وقياس مستواه."""
    try:
        name = current_microphone_name(device_name)
    except Exception:
        name = ""
    stream = (stream_factory or (lambda: MicrophoneStream(device_name=device_name)))()
    try:
        stream.open()
        peak, total, count = 0, 0.0, 0
        for _ in range(max(1, int(seconds / CHUNK_SECONDS))):
            if should_stop is not None and should_stop():
                return MicTestResult("cancelled", name)
            raw, rms = stream.read()
            peak = max(peak, _levels(raw)[1])
            total += rms
            count += 1
            if on_level is not None:
                on_level(rms)
    except MicrophoneError as e:
        log.warning("Microphone test failed: %s", e)
        return MicTestResult("unavailable", name, detail=e.user_message)
    finally:
        stream.close()
    average = total / max(1, count)
    if peak == 0:
        return MicTestResult("silent", name, 0, 0.0, MicrophonePermissionError.user_message)
    status = "quiet" if peak < QUIET_PEAK else "ok"
    return MicTestResult(status, name, peak, average)


def resample_pcm16(raw: bytes, src_rate: int, dst_rate: int) -> bytes:
    """تغيير معدل العينات (تقريب خطي بسيط) لدفعة صوت 16-bit. يرجع نفس الدفعة لو المعدلان متساويان."""
    if src_rate == dst_rate or not raw:
        return raw
    src = array("h")
    src.frombytes(raw[: len(raw) // 2 * 2])
    if sys.byteorder == "big":
        src.byteswap()
    n_out = max(1, int(len(src) * dst_rate / src_rate))
    step = src_rate / dst_rate
    out = array("h")
    last = len(src) - 1
    for i in range(n_out):
        pos = i * step
        j = int(pos)
        frac = pos - j
        a = src[min(j, last)]
        b = src[min(j + 1, last)]
        out.append(int(a + (b - a) * frac))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


# ---------------------------------------------------------------- تيار مستمر (Phase 3)
class MicrophoneStream:
    """يفتح الميكروفون ويعطيك دفعات صوت (0.1 ثانية) واحدة تلو الأخرى.

    يعيد استخدام نفس كود فتح الجهاز وتصنيف الأخطاء الخاص بـ MicrophoneRecorder
    (نفس الأخطاء ونفس رسائلها). يستخدمه نظام كلمة التنبيه فقط.
    لا يُحفظ أي صوت: كل دفعة تُعالج في الذاكرة ثم تُنسى.
    """

    def __init__(self, device_name: Optional[str] = None, sample_rate: int = SAMPLE_RATE):
        self._rec = MicrophoneRecorder(device_name=device_name, sample_rate=sample_rate)
        self._stream = None
        self.sample_rate = sample_rate

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def open(self) -> int:
        if self._stream is None:
            self._stream, self.sample_rate = self._rec._open_stream(_sd())
        return self.sample_rate

    def read(self) -> tuple[bytes, float]:
        """يرجع (دفعة صوت 16-bit, RMS). يرفع MicrophoneDisconnectedError لو فشلت القراءة."""
        if self._stream is None:
            raise RecordingError("الميكروفون غير مفتوح")
        raw = self._rec._read(self._stream, int(self.sample_rate * CHUNK_SECONDS))
        return raw, _levels(raw)[0]

    def close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            MicrophoneRecorder._close(stream)


# ---------------------------------------------------------------- تقسيم الكلام
class Segmenter:
    """يقرر متى بدأ الكلام ومتى انتهى (بناءً على علو الصوت فقط)."""

    def __init__(self, threshold: float, silence_chunks: int, max_chunks: int):
        self.threshold = threshold
        self.silence_chunks = silence_chunks
        self.max_chunks = max_chunks
        self.pre: deque[bytes] = deque(maxlen=PREROLL_CHUNKS)
        self.audio = bytearray()
        self.started = False
        self._loud = 0
        self.silent = 0
        self._count = 0

    def feed(self, raw: bytes, rms: float) -> bool:
        """يرجع True عندما تنتهي الجملة."""
        if not self.started:
            self.pre.append(raw)
            self._loud = self._loud + 1 if rms > self.threshold else 0
            if self._loud >= START_CHUNKS:
                self.started = True
                for c in self.pre:
                    self.audio += c
                self._count = len(self.pre)
                self.pre.clear()
            return False
        self.audio += raw
        self._count += 1
        self.silent = 0 if rms > self.threshold else self.silent + 1
        return self.silent >= self.silence_chunks or self._count >= self.max_chunks


# ---------------------------------------------------------------- المسجّل
class MicrophoneRecorder:
    def __init__(
        self,
        device_name: Optional[str] = None,
        sample_rate: int = SAMPLE_RATE,
        silence_seconds: float = 1.2,
        no_speech_timeout: float = 8.0,
        max_seconds: float = 15.0,
        min_threshold: float = 250.0,
    ):
        self.device_name = device_name
        self.sample_rate = sample_rate
        self.silence_seconds = silence_seconds
        self.no_speech_timeout = no_speech_timeout
        self.max_seconds = max_seconds
        self.min_threshold = min_threshold
        self._stop = threading.Event()
        self._cancel = threading.Event()

    # ---- تحكم (آمن من أي Thread)
    def stop(self) -> None:
        """أنهِ التسجيل: لو فيه كلام اتسجّل يتم إرجاعه، وإلا يُلغى."""
        self._stop.set()

    def cancel(self) -> None:
        """ألغِ التسجيل وتجاهل كل ما تم تسجيله."""
        self._cancel.set()
        self._stop.set()

    # ---- فتح الجهاز
    def _resolve_device(self, sd) -> Optional[int]:
        if not self.device_name:
            return None
        for idx, dev in enumerate(sd.query_devices()):
            if dev["max_input_channels"] > 0 and str(dev["name"]) == self.device_name:
                return idx
        log.warning("الميكروفون المحفوظ غير موجود، سيتم استخدام الافتراضي")
        return None

    def _open_stream(self, sd):
        """يفتح الميكروفون. لو لم يوجد جهاز نعيد تهيئة الصوت مرة واحدة ونحاول ثانية
        (Windows يخزّن قائمة الأجهزة، فالجهاز الذي وُصل حديثًا قد لا يظهر قبل ذلك)."""
        try:
            return self._open_stream_once(sd)
        except NoMicrophoneError:
            if reinitialize_audio():
                return self._open_stream_once(_sd())
            raise

    def _open_stream_once(self, sd):
        with _AUDIO_LOCK:      # لا تُعاد تهيئة الصوت أثناء الفتح
            try:
                device = self._resolve_device(sd)
                rates = [self.sample_rate]
                info = sd.query_devices(device, "input")
                default_rate = int(info["default_samplerate"])
                if default_rate not in rates:
                    rates.append(default_rate)
            except Exception as e:
                raise _classify(e) from e

            last: Optional[BaseException] = None
            for rate in rates:
                stream = None
                try:
                    stream = sd.RawInputStream(
                        samplerate=rate,
                        channels=1,
                        dtype="int16",
                        blocksize=int(rate * CHUNK_SECONDS),
                        device=device,
                    )
                    stream.start()
                    _STREAMS.add(stream)
                    log.info("Microphone initialized: %s @ %d Hz", info.get("name", "?"), rate)
                    return stream, rate
                except Exception as e:
                    last = e
                    log.warning("Could not open microphone at %s Hz: %s", rate, e)
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass
            raise _classify(last) from last

    @staticmethod
    def _close(stream) -> None:
        _STREAMS.remove(stream)
        try:
            stream.stop()
            stream.close()
        except Exception:
            log.debug("خطأ أثناء إغلاق الميكروفون", exc_info=True)

    def _read(self, stream, frames: int) -> bytes:
        try:
            data, overflowed = stream.read(frames)
        except Exception as e:
            # الميكروفون كان يعمل ثم فشلت القراءة = غالبًا فُصل الجهاز
            log.warning("Microphone disconnected: %s: %s", type(e).__name__, e)
            raise MicrophoneDisconnectedError(f"{type(e).__name__}: {e}") from e
        if overflowed:
            log.debug("overflow أثناء التسجيل")
        return bytes(data)

    # ---- فحص سريع للجهاز
    def probe(self, seconds: float = 0.6) -> tuple[int, float, int]:
        """يفتح الميكروفون لحظات ويرجع (معدل العينات, RMS, أعلى قيمة)."""
        sd = _sd()
        stream, rate = self._open_stream(sd)
        try:
            rms_all, peak_all = 0.0, 0
            for _ in range(max(1, int(seconds / CHUNK_SECONDS))):
                rms, peak = _levels(self._read(stream, int(rate * CHUNK_SECONDS)))
                rms_all, peak_all = max(rms_all, rms), max(peak_all, peak)
        finally:
            self._close(stream)
        if peak_all == 0:
            raise MicrophonePermissionError("الميكروفون يعطي صمتًا تامًا (صلاحية Windows؟)")
        return rate, rms_all, peak_all

    # ---- تسجيل جملة
    def record_phrase(
        self,
        on_listening: Optional[Callable[[], None]] = None,
        on_level: Optional[Callable[[float], None]] = None,
    ) -> RecordedAudio:
        """يسجّل جملة واحدة ثم يتوقف.

        يرفع: MicrophoneError (وأنواعها) أو RecordingCancelled.
        """
        sd = _sd()
        stream, rate = self._open_stream(sd)
        try:
            if on_listening:
                on_listening()
            return self._capture(stream, rate, on_level)
        finally:
            self._close(stream)

    def _capture(self, stream, rate: int, on_level) -> RecordedAudio:
        frames = int(rate * CHUNK_SECONDS)
        silence_chunks = max(1, math.ceil(self.silence_seconds / CHUNK_SECONDS))
        max_chunks = max(5, int(self.max_seconds / CHUNK_SECONDS))
        max_wait = max(CALIBRATION_CHUNKS + 1, int(self.no_speech_timeout / CHUNK_SECONDS))

        calib: list[tuple[bytes, float]] = []
        seg: Optional[Segmenter] = None
        peak_all = 0
        n_read = 0

        while True:
            if self._cancel.is_set():
                raise RecordingCancelled()
            if self._stop.is_set():
                if seg is not None and seg.started:
                    break
                raise RecordingCancelled()

            raw = self._read(stream, frames)
            n_read += 1
            rms, peak = _levels(raw)
            peak_all = max(peak_all, peak)
            if on_level:
                try:
                    on_level(rms)
                except Exception:
                    log.debug("خطأ في on_level", exc_info=True)

            if seg is None:  # معايرة ضوضاء الغرفة
                calib.append((raw, rms))
                if len(calib) < CALIBRATION_CHUNKS:
                    continue
                noise = sorted(r for _, r in calib)[len(calib) // 2]
                threshold = min(max(self.min_threshold, noise * 2.5), MAX_THRESHOLD)
                seg = Segmenter(threshold, silence_chunks, max_chunks)
                log.info("معايرة الميكروفون: noise=%.0f threshold=%.0f", noise, threshold)
                done = False
                for c_raw, c_rms in calib:  # نعيد تمرير أول دفعات حتى لا نفقد بداية الكلام
                    done = seg.feed(c_raw, c_rms) or done
                if done:
                    break
                continue

            if seg.feed(raw, rms):
                break
            if not seg.started and n_read >= max_wait:
                if peak_all == 0:
                    raise MicrophonePermissionError("الميكروفون يعطي صمتًا تامًا")
                raise NoSpeechError("انتهت مهلة الانتظار بدون كلام")

        audio = bytearray(seg.audio)
        extra = (seg.silent - 3) * frames * 2  # نشيل سكوت النهاية الزائد (نترك 0.3 ثانية)
        if extra > 0:
            del audio[-extra:]
        result = RecordedAudio(bytes(audio), rate)
        log.info("تم تسجيل %.1f ثانية", result.seconds)
        return result
