"""معالجة صوت نقية بلا اعتماديات (بايثون فقط): تغيير طبقة الصوت وتأثيرات الجرس لتمييز كل شخصية.

الفكرة: لا يمكن لـSystem.Speech تغيير الطبقة مباشرة، فنُنتج WAV من الصوت المثبّت ثم نعالجه هنا:
  * pitch_shift: إعادة أخذ عينات (طبقة أعمق/أحدّ) مع تعويض السرعة عند التوليد (انظر rate_compensation) كي لا تتغير المدة.
  * تأثيرات: deep (جسم صوت أعمق)، rough (خشونة خفيفة)، cinematic (صدى قصير)، robot (تعديل حلقي)، bright، atmosphere، warm.
جودة التوليد الأصلية تحددها الأصوات المثبتة على Windows؛ هذه المعالجة تغيّر الطابع لكنها لا تصنع صوتًا بشريًا من لا شيء.
الأداء: بايثون صرف (~ثانية لكل 10 ثوانٍ كلام)؛ لذلك يُحدّ طول النص المعالَج (انظر tts.MAX_PROCESSED_CHARS).
"""
from __future__ import annotations

import array
import math
import wave
from typing import Callable, Dict, List, Sequence, Tuple

MAX_SECONDS = 90          # حد أمان لطول الصوت المعالَج


def read_wav(path) -> Tuple[int, List[float]]:
    """(معدل العينات، عينات أحادية float في -1..1) من WAV بدقة 16-بت. مدخلات غير مدعومة ترفع ValueError."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("WAV 16-bit فقط")
        rate, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        if n > rate * MAX_SECONDS:
            raise ValueError("الصوت أطول من الحد المسموح للمعالجة")
        raw = w.readframes(n)
    a = array.array("h")
    a.frombytes(raw)
    if ch == 1:
        return rate, [x / 32768.0 for x in a]
    return rate, [sum(a[i:i + ch]) / (ch * 32768.0) for i in range(0, len(a) - ch + 1, ch)]


def write_wav(path, rate: int, samples: Sequence[float]) -> None:
    a = array.array("h", (max(-32768, min(32767, int(x * 32767.0))) for x in samples))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(a.tobytes())


def resample(samples: Sequence[float], ratio: float) -> List[float]:
    """ratio > 1: طبقة أعلى وأقصر؛ ratio < 1: طبقة أعمق وأطول. استيفاء خطي."""
    n = len(samples)
    if n < 2 or ratio <= 0:
        return list(samples)
    out_n = int((n - 1) / ratio)
    out = [0.0] * out_n
    for i in range(out_n):
        pos = i * ratio
        j = int(pos)
        frac = pos - j
        out[i] = samples[j] * (1.0 - frac) + samples[j + 1] * frac
    return out


def semitones_to_ratio(st: float) -> float:
    return 2.0 ** (st / 12.0)


def pitch_shift(samples: Sequence[float], semitones: float) -> List[float]:
    return resample(samples, semitones_to_ratio(semitones))


def rate_compensation(semitones: float) -> int:
    """تعويض معدل SAPI (-10..10) عند التوليد كي تبقى المدة بعد pitch_shift قريبة من الأصل (SAPI ≈ 3^(rate/10))."""
    if abs(semitones) < 1e-6:
        return 0
    ratio = semitones_to_ratio(semitones)                 # <1 ⇒ سيطول الصوت ⇒ نولّد أسرع
    return max(-10, min(10, round(10.0 * math.log(1.0 / ratio) / math.log(3.0))))


def _lowpass(samples: Sequence[float], rate: int, fc: float) -> List[float]:
    a = 1.0 - math.exp(-2.0 * math.pi * fc / rate)
    y, out = 0.0, [0.0] * len(samples)
    for i, x in enumerate(samples):
        y += a * (x - y)
        out[i] = y
    return out


def lowshelf(samples, rate: int, gain_db: float, fc: float = 200.0) -> List[float]:
    lp = _lowpass(samples, rate, fc)
    g = 10.0 ** (gain_db / 20.0) - 1.0
    return [x + g * l for x, l in zip(samples, lp)]


def bright(samples, rate: int, gain_db: float = 4.0, fc: float = 2500.0) -> List[float]:
    lp = _lowpass(samples, rate, fc)
    g = 10.0 ** (gain_db / 20.0) - 1.0
    return [x + g * (x - l) for x, l in zip(samples, lp)]


def soft_clip(samples, drive: float = 2.0) -> List[float]:
    d = math.tanh(drive) or 1.0
    return [math.tanh(drive * x) / d for x in samples]


def roughness(samples, rate: int, amount: float = 0.3, freq: float = 55.0) -> List[float]:
    """خشونة خفيفة: تعديل سعة بطيء + قصّ ناعم (لا يمسّ وضوح النطق)."""
    w = 2.0 * math.pi * freq / rate
    mod = [1.0 - amount * 0.5 * (1.0 + math.sin(w * i)) for i in range(len(samples))]
    return soft_clip([x * m for x, m in zip(samples, mod)], 1.6)


def ring_mod(samples, rate: int, freq: float = 70.0, mix: float = 0.55) -> List[float]:
    w = 2.0 * math.pi * freq / rate
    return [x * (1.0 - mix) + x * math.sin(w * i) * mix for i, x in enumerate(samples)]


def bitcrush(samples, bits: int = 9) -> List[float]:
    q = float(2 ** (bits - 1))
    return [round(x * q) / q for x in samples]


def reverb(samples, rate: int, decay: float = 0.3, mix: float = 0.22) -> List[float]:
    """صدى قصير (مرشحات comb) يعطي إحساس مكان سينمائي دون تشويش."""
    n = len(samples)
    wet = [0.0] * n
    for d in (0.029, 0.037, 0.041, 0.053):
        dl = int(rate * d)
        buf = [0.0] * n
        for i in range(n):
            prev = buf[i - dl] if i >= dl else 0.0
            buf[i] = samples[i] + decay * prev
        for i in range(n):
            wet[i] += buf[i] * 0.25
    return [x * (1.0 - mix) + w * mix for x, w in zip(samples, wet)]


def normalize(samples, peak: float = 0.9) -> List[float]:
    m = max((abs(x) for x in samples), default=0.0)
    if m < 1e-9:
        return list(samples)
    k = peak / m
    return [x * k for x in samples]


EFFECTS: Dict[str, Callable[[List[float], int], List[float]]] = {
    "deep": lambda s, r: lowshelf(s, r, 8.0, 170.0),
    "rough": lambda s, r: roughness(s, r, 0.35),
    "cinematic": lambda s, r: reverb(s, r, 0.3, 0.2),
    "atmosphere": lambda s, r: reverb(s, r, 0.45, 0.32),
    "robot": lambda s, r: bitcrush(ring_mod(s, r, 70.0, 0.6), 9),
    "bright": lambda s, r: bright(s, r, 4.0),
    "warm": lambda s, r: lowshelf(s, r, 3.0, 300.0),
}
EFFECT_ORDER = ("deep", "warm", "bright", "robot", "rough", "cinematic", "atmosphere")


def apply_effects(samples: List[float], rate: int, effects: Sequence[str]) -> List[float]:
    out = list(samples)
    wanted = set(effects)
    for name in EFFECT_ORDER:
        if name in wanted:
            out = EFFECTS[name](out, rate)
    return normalize(out)


def estimate_f0(samples: Sequence[float], rate: int, lo: float = 60.0, hi: float = 400.0) -> float:
    """تقدير تردد الأساس بالارتباط الذاتي (للاختبار والمقارنة؛ ليس أداة دقيقة للكلام الحقيقي)."""
    n = min(len(samples), int(rate * 0.4))
    seg = samples[:n]
    best_lag, best = 0, 0.0
    for lag in range(int(rate / hi), int(rate / lo) + 1):
        c = 0.0
        for i in range(n - lag):
            c += seg[i] * seg[i + lag]
        if c > best:
            best, best_lag = c, lag
    return rate / best_lag if best_lag else 0.0


def process(samples: List[float], rate: int, semitones: float, effects: Sequence[str]) -> List[float]:
    """الأنبوب الكامل: طبقة ثم تأثيرات ثم تطبيع."""
    out = pitch_shift(samples, semitones) if abs(semitones) > 1e-6 else list(samples)
    return apply_effects(out, rate, effects) if effects else normalize(out)


def envelope(samples: Sequence[float], rate: int, step: float = 0.05) -> List[float]:
    """مغلّف سعة 0..1 كل step ثانية (لتحريك الفم بما يتزامن مع الكلام)."""
    n = max(1, int(rate * step))
    out = []
    for i in range(0, len(samples), n):
        chunk = samples[i:i + n]
        out.append(math.sqrt(sum(x * x for x in chunk) / max(len(chunk), 1)))
    m = max(out, default=0.0)
    return [min(1.0, v / m) for v in out] if m > 1e-9 else out
