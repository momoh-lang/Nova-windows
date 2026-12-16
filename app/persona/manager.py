"""Persistent, validated persona configuration.

Personas contain behavior and presentation metadata only. They never contain
API keys, executable code, or bundled copyrighted character assets.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from app.utils.paths import DATA_DIR

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_MAX_IMPORT_BYTES = 1_000_000


@dataclass
class Persona:
    id: str
    name: str
    description: str = ""
    system_prompt: str = ""
    voice_profile_id: str = "windows_en"
    character_style: str = "teddy"
    visual_theme: str = "purple"
    animations: list[str] = field(default_factory=lambda: ["idle", "listening", "thinking", "speaking"])
    built_in: bool = False

    def __post_init__(self) -> None:
        self.id = str(self.id).strip().lower()
        self.name = str(self.name).strip()
        self.description = str(self.description or "").strip()
        self.system_prompt = str(self.system_prompt or "").strip()
        self.voice_profile_id = str(self.voice_profile_id or "windows_en").strip().lower()
        self.character_style = str(self.character_style or "teddy").strip().lower()
        self.visual_theme = str(self.visual_theme or "purple").strip().lower()
        if not _ID.fullmatch(self.id):
            raise ValueError("معرّف الشخصية غير صالح")
        if not 1 <= len(self.name) <= 80:
            raise ValueError("اسم الشخصية غير صالح")
        if len(self.description) > 500 or len(self.system_prompt) > 4000:
            raise ValueError("إعدادات الشخصية أطول من الحد المسموح")
        if self.character_style not in {"teddy", "orb", "custom"}:
            raise ValueError("نمط الشخصية غير مدعوم")
        if not isinstance(self.animations, list) or len(self.animations) > 32:
            raise ValueError("قائمة حركات الشخصية غير صالحة")
        self.animations = [str(x)[:40] for x in self.animations if str(x).strip()]

    @classmethod
    def original(cls) -> "Persona":
        return cls(
            id="nova_original", name="NOVA Original", description="الدب الأبيض بهوية NOVA الأرجوانية.",
            system_prompt="You are NOVA: warm, precise, privacy-conscious, and honest about limitations.",
            voice_profile_id="windows_ar", character_style="teddy", visual_theme="purple", built_in=True,
        )


class PersonaManager:
    VERSION = 1

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path is not None else DATA_DIR / "personas.json"
        self._personas: dict[str, Persona] = {"nova_original": Persona.original()}
        self._active_id = "nova_original"
        self._load()

    def list(self) -> list[Persona]:
        return list(self._personas.values())

    def get(self, persona_id: str) -> Optional[Persona]:
        return self._personas.get(str(persona_id).strip().lower())

    def active(self) -> Persona:
        return self._personas.get(self._active_id, self._personas["nova_original"])

    def select(self, persona_id: str) -> Persona:
        persona = self.get(persona_id)
        if persona is None:
            raise KeyError("الشخصية غير موجودة")
        self._active_id = persona.id
        self._save()
        return persona

    def add(self, persona: Persona) -> None:
        if persona.built_in:
            raise ValueError("لا يمكن إضافة شخصية مدمجة عبر مسار الشخصيات المخصصة")
        if persona.id in self._personas:
            raise ValueError("معرّف الشخصية مستخدم بالفعل")
        self._personas[persona.id] = persona
        self._save()

    def remove(self, persona_id: str) -> bool:
        persona = self.get(persona_id)
        if persona is None or persona.built_in:
            return False
        del self._personas[persona.id]
        if self._active_id == persona.id:
            self._active_id = "nova_original"
        self._save()
        return True

    def export_to(self, path: Path) -> None:
        target = Path(path)
        target.write_text(json.dumps(self._payload(), ensure_ascii=False, indent=2), encoding="utf-8")

    def import_from(self, path: Path, replace: bool = False) -> int:
        source = Path(path)
        if source.stat().st_size > _MAX_IMPORT_BYTES:
            raise ValueError("ملف الشخصيات كبير جدًا")
        raw = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("personas"), list):
            raise ValueError("ملف الشخصيات غير صالح")
        imported = [Persona(**{k: v for k, v in item.items() if k in Persona.__dataclass_fields__})
                    for item in raw["personas"] if isinstance(item, dict)]
        if replace:
            self._personas = {"nova_original": Persona.original()}
        count = 0
        for persona in imported:
            if persona.id == "nova_original":
                continue
            persona.built_in = False
            self._personas[persona.id] = persona
            count += 1
        self._save()
        return count

    def _payload(self) -> dict:
        return {"version": self.VERSION, "active_id": self._active_id,
                "personas": [asdict(p) for p in self._personas.values()]}

    def _load(self) -> None:
        try:
            if not self.path.is_file() or self.path.stat().st_size > _MAX_IMPORT_BYTES:
                return
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("personas"), list):
                return
            for item in raw["personas"]:
                if not isinstance(item, dict):
                    continue
                try:
                    p = Persona(**{k: v for k, v in item.items() if k in Persona.__dataclass_fields__})
                except (TypeError, ValueError):
                    continue
                if p.id == "nova_original":
                    continue
                p.built_in = False
                self._personas[p.id] = p
            active = str(raw.get("active_id", "nova_original")).lower()
            if active in self._personas:
                self._active_id = active
        except (OSError, UnicodeError, ValueError, TypeError):
            return

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self._payload(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
