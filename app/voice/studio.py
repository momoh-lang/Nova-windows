"""Independent voice profile storage (v2).

Every persona owns a full VoiceProfile (register, pitch, rate, timbre, expressiveness, effects...). The provider layer is
Windows System.Speech (+ the local DSP in app/voice/dsp.py for pitch/timbre). Cloud providers are represented only when a real
adapter exists; this module never pretends that a cloud voice is available.

Persistence: custom profiles + user overrides of built-in profiles live in voice_profiles.json (version 2). Opening a v1 file
creates one backup copy (voice_profiles.v1.bak) before the file is upgraded.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Dict, List, Optional

from app.utils.paths import DATA_DIR

_MAX_IMPORT_BYTES = 500_000
REGISTERS = ("very_low", "low", "mid", "high")
TIMBRES = ("neutral", "warm", "rough", "robotic", "bright", "airy")
EFFECT_NAMES = ("deep", "rough", "cinematic", "robot", "bright", "atmosphere", "warm")
GENDERS = ("", "male", "female", "neutral")
AGES = ("", "child", "teen", "adult", "senior")


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


@dataclass
class VoiceProfile:
    id: str
    name: str
    language: str = "en"
    gender: str = "neutral"
    provider: str = "windows"
    voice_name: Optional[str] = None
    rate: int = 0
    volume: int = 100
    # --- v2: هوية الصوت ---
    voice_names: Dict[str, str] = field(default_factory=dict)   # لغة ← اسم الصوت المعيَّن (يبقى عند تغيير اللغة)
    register: str = "mid"
    pitch: float = 0.0                 # نصف نغمة (يُطبَّق بمعالجة DSP؛ ليس كل المحركات تدعمه مباشرة)
    timbre: str = "neutral"
    expressiveness: float = 0.5
    stability: float = 0.7
    effects: List[str] = field(default_factory=list)
    preferred_gender: str = ""
    preferred_age: str = ""
    description: str = ""
    built_in: bool = False

    def __post_init__(self) -> None:
        self.id = str(self.id).strip().lower()
        self.name = str(self.name).strip()
        self.language = str(self.language or "en").strip().lower()
        self.gender = str(self.gender or "neutral").strip().lower()
        self.provider = str(self.provider or "windows").strip().lower()
        if not self.id or len(self.id) > 64 or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in self.id):
            raise ValueError("معرّف الصوت غير صالح")
        if not 1 <= len(self.name) <= 80 or self.language not in {"ar", "en", "auto"}:
            raise ValueError("إعدادات الصوت غير صالحة")
        self.rate = max(-10, min(10, int(self.rate)))
        self.volume = max(0, min(100, int(self.volume)))
        if self.voice_name is not None:
            self.voice_name = str(self.voice_name).strip()[:80] or None
        names = self.voice_names if isinstance(self.voice_names, dict) else {}
        self.voice_names = {str(k).lower(): str(v).strip()[:80] for k, v in names.items()
                            if str(k).lower() in ("ar", "en") and str(v).strip()}
        self.register = self.register if self.register in REGISTERS else "mid"
        self.timbre = self.timbre if self.timbre in TIMBRES else "neutral"
        self.pitch = _clamp(self.pitch, -12.0, 12.0, 0.0)
        self.expressiveness = _clamp(self.expressiveness, 0.0, 1.0, 0.5)
        self.stability = _clamp(self.stability, 0.0, 1.0, 0.7)
        self.effects = [e for e in (self.effects if isinstance(self.effects, list) else []) if e in EFFECT_NAMES][:6]
        self.preferred_gender = self.preferred_gender if self.preferred_gender in GENDERS else ""
        self.preferred_age = self.preferred_age if self.preferred_age in AGES else ""
        self.description = str(self.description or "")[:200]
        self.built_in = bool(self.built_in)

    def voice_for(self, language: str) -> Optional[str]:
        """الصوت المعيَّن للغة (يفوز على voice_name العام)."""
        return self.voice_names.get(language) or self.voice_name

    def needs_processing(self) -> bool:
        return abs(self.pitch) >= 0.5 or bool(self.effects)

    def signature(self) -> tuple:
        """بصمة الهوية الصوتية (للتأكد أن الشخصيات مختلفة فعلًا)."""
        return (self.register, round(self.pitch, 1), self.rate, self.timbre, tuple(sorted(self.effects)),
                round(self.expressiveness, 1), self.preferred_gender, self.preferred_age)


def _bp(pid, name, desc, register, pitch, rate, timbre, expr, stab, effects, gender, age, language="auto", volume=100) -> VoiceProfile:
    return VoiceProfile(pid, name, language, gender or "neutral", rate=rate, volume=volume, register=register, pitch=pitch,
                        timbre=timbre, expressiveness=expr, stability=stab, effects=list(effects),
                        preferred_gender=gender, preferred_age=age, description=desc, built_in=True)


def builtin_voice_profiles() -> List[VoiceProfile]:
    legacy = [VoiceProfile("windows_ar", "Windows Arabic", "ar", "neutral", built_in=True),
              VoiceProfile("windows_en", "Windows English", "en", "neutral", built_in=True)]
    persona = [
        _bp("voice_nova_original", "NOVA Original", "Warm, natural and friendly", "mid", 0.0, 0, "warm", 0.6, 0.8, [], "female", "adult"),
        _bp("voice_spiderman", "Spider-Man (original voice)", "Youthful, lively, expressive", "high", 2.5, 2, "bright", 0.95, 0.5, ["bright"], "male", "teen"),
        _bp("voice_batman", "Batman (original deep voice)", "Very deep, calm, cinematic and slightly rough", "very_low", -5.0, -2, "rough", 0.3, 0.95, ["deep", "rough", "cinematic"], "male", "senior"),
        _bp("voice_genius", "Genius", "Analytical, confident and articulate", "low", -1.0, 1, "neutral", 0.6, 0.8, [], "male", "adult"),
        _bp("voice_robot", "Robot", "Controlled electronic voice", "mid", -1.0, 0, "robotic", 0.15, 1.0, ["robot"], "neutral", "adult"),
        _bp("voice_shadow", "Shadow", "Deep, calm, atmospheric and slow", "low", -3.5, -3, "airy", 0.25, 0.9, ["deep", "atmosphere"], "male", "adult"),
        _bp("voice_hero", "Hero", "Confident, energetic and positive", "low", -1.5, 1, "neutral", 0.8, 0.7, [], "male", "adult"),
        _bp("voice_assistant", "Assistant", "Clear, warm and polished", "mid", 0.5, 0, "neutral", 0.5, 0.9, [], "female", "adult"),
        _bp("voice_funny", "Funny", "Playful, expressive, quick timing", "high", 1.5, 2, "bright", 1.0, 0.4, ["bright"], "", "teen"),
        _bp("voice_professor", "Professor", "Calm, clear, natural teaching rhythm", "low", -2.0, -1, "warm", 0.5, 0.9, ["warm"], "male", "senior"),
    ]
    return legacy + persona


class VoiceProfileManager:
    VERSION = 2
    DEFAULT_ACTIVE = "voice_nova_original"

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path is not None else DATA_DIR / "voice_profiles.json"
        self._defaults: Dict[str, VoiceProfile] = {p.id: p for p in builtin_voice_profiles()}
        self._profiles: Dict[str, VoiceProfile] = {k: copy.deepcopy(v) for k, v in self._defaults.items()}
        self._active_id = "windows_en"
        self.migrated_from: Optional[int] = None
        self._load()

    # ---------------------------------------------------------------- قراءة
    def list(self) -> List[VoiceProfile]:
        return list(self._profiles.values())

    def get(self, profile_id: str) -> Optional[VoiceProfile]:
        return self._profiles.get(str(profile_id).strip().lower())

    def default_of(self, profile_id: str) -> Optional[VoiceProfile]:
        d = self._defaults.get(str(profile_id).strip().lower())
        return copy.deepcopy(d) if d else None

    def active(self) -> VoiceProfile:
        return self._profiles.get(self._active_id, self._profiles["windows_en"])

    def for_reply(self, preferred_id: Optional[str] = None,
                  fallback_id: Optional[str] = None) -> VoiceProfile:
        """Resolve spoken replies: the user's explicit selection wins over the persona default."""
        return self.get(preferred_id) or self.get(fallback_id) or self.active()

    def select(self, profile_id: str) -> VoiceProfile:
        profile = self.get(profile_id)
        if profile is None:
            raise KeyError("ملف الصوت غير موجود")
        self._active_id = profile.id
        self._save()
        return profile

    # ---------------------------------------------------------------- تعديل
    def add(self, profile: VoiceProfile) -> None:
        if profile.id in self._profiles:
            raise ValueError("معرّف الصوت مستخدم بالفعل")
        profile.built_in = False
        self._profiles[profile.id] = profile
        self._save()

    def remove(self, profile_id: str) -> bool:
        profile = self.get(profile_id)
        if profile is None or profile.built_in or profile.id.startswith("windows_"):
            return False
        del self._profiles[profile.id]
        if self._active_id == profile.id:
            self._active_id = "windows_en"
        self._save()
        return True

    def update(self, profile_id: str, **changes) -> VoiceProfile:
        """تعديل أي إعداد (يعمل للمدمج أيضًا ويُحفظ كتجاوز). القيم تُتحقَّق عبر VoiceProfile نفسها."""
        cur = self.get(profile_id)
        if cur is None:
            raise KeyError("ملف الصوت غير موجود")
        data = asdict(cur)
        for k, v in changes.items():
            if k in ("id", "built_in") or k not in VoiceProfile.__dataclass_fields__:
                continue
            data[k] = v
        new = VoiceProfile(**data)
        new.built_in = cur.built_in
        self._profiles[new.id] = new
        self._save()
        return new

    def assign_voice(self, profile_id: str, language: str, voice_name: Optional[str]) -> VoiceProfile:
        """يعيّن صوتًا لغةً بعينها دون المساس بغيرها (تغيير اللغة لا يستبدل الصوت المعيَّن)."""
        cur = self.get(profile_id)
        if cur is None:
            raise KeyError("ملف الصوت غير موجود")
        names = dict(cur.voice_names)
        if voice_name:
            names[language] = voice_name
        else:
            names.pop(language, None)
        return self.update(profile_id, voice_names=names)

    def reset(self, profile_id: str) -> VoiceProfile:
        """استعادة الإعدادات الافتراضية للمدمج. غير المدمج يُرجع كما هو (لا افتراضي له)."""
        d = self.default_of(profile_id)
        if d is None:
            raise KeyError("لا إعدادات افتراضية لهذا الملف")
        self._profiles[d.id] = d
        self._save()
        return d

    def duplicate(self, profile_id: str, new_id: str, new_name: Optional[str] = None) -> VoiceProfile:
        cur = self.get(profile_id)
        if cur is None:
            raise KeyError("ملف الصوت غير موجود")
        data = asdict(cur)
        data.update(id=new_id, name=new_name or f"{cur.name} copy", built_in=False)
        p = VoiceProfile(**data)
        self.add(p)
        return p

    def export_profile(self, profile_id: str) -> dict:
        p = self.get(profile_id)
        if p is None:
            raise KeyError("ملف الصوت غير موجود")
        d = asdict(p)
        d.pop("built_in", None)
        return {"nova_voice_profile": 1, "profile": d}

    def import_profile(self, payload: dict, new_id: Optional[str] = None) -> VoiceProfile:
        if not isinstance(payload, dict) or not isinstance(payload.get("profile"), dict):
            raise ValueError("ملف صوت غير صالح")
        raw = {k: v for k, v in payload["profile"].items() if k in VoiceProfile.__dataclass_fields__}
        if new_id:
            raw["id"] = new_id
        raw["built_in"] = False
        p = VoiceProfile(**raw)
        n = 2
        base = p.id
        while p.id in self._profiles:
            p.id, n = f"{base}-{n}"[:64], n + 1
        self.add(p)
        return p

    # ---------------------------------------------------------------- حفظ/تحميل
    def _payload(self) -> dict:
        custom, overrides = [], {}
        for p in self._profiles.values():
            d = self._defaults.get(p.id)
            if d is None:
                custom.append(asdict(p))
            elif asdict(p) != asdict(d):
                overrides[p.id] = asdict(p)
        return {"version": self.VERSION, "active_id": self._active_id, "profiles": custom, "overrides": overrides}

    def _load(self) -> None:
        try:
            if not self.path.is_file() or self.path.stat().st_size > _MAX_IMPORT_BYTES:
                return
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("profiles"), list):
                return
            version = int(raw.get("version", 1)) if str(raw.get("version", 1)).isdigit() else 1
            if version < self.VERSION:
                self._backup(version)
                self.migrated_from = version
            for item in raw["profiles"]:
                p = self._parse(item)
                if p is not None and p.id not in self._defaults:
                    self._profiles[p.id] = p
            for pid, item in (raw.get("overrides") or {}).items() if isinstance(raw.get("overrides"), dict) else []:
                p = self._parse(item)
                if p is not None and p.id in self._defaults:
                    p.built_in = True
                    self._profiles[p.id] = p
            active = str(raw.get("active_id", "windows_en")).lower()
            if active in self._profiles:
                self._active_id = active
            if self.migrated_from is not None:
                self._save()                                    # يكتب نسخة v2 بعد أخذ النسخة الاحتياطية
        except (OSError, UnicodeError, ValueError, TypeError):
            return

    @staticmethod
    def _parse(item) -> Optional[VoiceProfile]:
        if not isinstance(item, dict):
            return None
        try:
            return VoiceProfile(**{k: v for k, v in item.items() if k in VoiceProfile.__dataclass_fields__})
        except (TypeError, ValueError):
            return None

    def _backup(self, version: int) -> None:
        try:
            bak = self.path.with_name(f"{self.path.stem}.v{version}.bak")
            if not bak.exists():
                shutil.copy2(self.path, bak)
        except OSError:
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self._payload(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
