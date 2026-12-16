"""صور الدب الجاهزة (PNG شفافة): تسلسلات حركة (flipbooks) مخبوزة بـtools/render_sprites.py، أو صور ثابتة اختيارية.

أصول المشروع في assets/character/sprites (sprites.json + ورقة PNG لكل حالة). يمكنك استبدالها بصورك: ضع الملفات نفسها في
<مجلد بيانات NOVA>/sprites (تُفضَّل على أصول المشروع حالةً بحالة). الناقص أو التالف يُرسم بالكود (احتياطي بلا انهيار).

صيغتان:
  1) ورقة + manifest:  sprites.json = {"version":1,"frame_size":192,"fps":12,"states":{"IDLE":{"file":"idle.png",
     "frames":36,"cols":6,"loop":true}, ...}}  — الإطارات في شبكة، بترتيب الصفوف.
  2) صورة ثابتة لكل حالة:  idle.png listening.png thinking.png executing.png speaking.png error.png sleeping.png
الحالات الإضافية: DONE (احتفال النجاح) و WALK (أثناء السحب).
  3) **صورة واحدة لكل شيء**: bear.png (PNG شفاف لدب واحد) تُستخدم لكل الحالات الناقصة وتُحرَّك بتحويلات (تنفّس، طفو، ميل،
     اهتزاز...) مع أيقونات الحالة. أسهل طريق لشكل مطابق لصورتك: جهّز دبك بخلفية شفافة (tools/import_sprites.py يساعد).
قيود الأمان/الأداء: PNG فقط، أسماء ملفات بسيطة بلا مسارات، الإطار ≤ 512، الورقة ≤ 4096×4096 و≤ 6 ميجا، ≤ 120 إطارًا.
"""
from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from app.utils.logger import get_logger
from app.utils.paths import ASSETS_DIR, HOME_DIR

log = get_logger("nova.sprites")

STATE_FILES = {"IDLE": "idle", "LISTENING": "listening", "THINKING": "thinking", "EXECUTING": "executing",
               "SPEAKING": "speaking", "ERROR": "error", "SLEEPING": "sleeping"}
EXTRA_CLIPS = ("DONE", "WALK")
MAX_BYTES = 6_000_000
MAX_SIDE = 1024            # للصور الثابتة
MAX_FRAME = 512
MAX_SHEET = 4096
MAX_FRAMES = 120
MANIFEST = "sprites.json"
BEAR_FILE = "bear.png"
_PNG = b"\x89PNG\r\n\x1a\n"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_\-]{1,40}\.png$")


@dataclass(frozen=True)
class Clip:
    state: str
    path: Path
    frames: int
    cols: int
    fw: int
    fh: int
    fps: float
    loop: bool
    static: bool = False       # صورة واحدة تُحرَّك بـmotion.py (بدل تسلسل إطارات)

    @property
    def rows(self) -> int:
        return math.ceil(self.frames / self.cols)


LOOKS = ("reference", "rendered", "drawn")


def dirs_for_look(look: str) -> List[Path]:
    """مجلدات الصور لكل مظهر. مجلد المستخدم (<بيانات NOVA>/sprites) أولًا دائمًا إلا في «drawn» (الرسم بالكود فقط).
    reference = الدب من الصورة المرجعية (صورة واحدة شفافة تُحرَّك) | rendered = تسلسلات 3D مخبوزة | drawn = مرسوم بالكود."""
    user = HOME_DIR / "sprites"
    if look == "drawn":
        return []
    if look == "rendered":
        return [user, ASSETS_DIR / "character" / "sprites"]
    return [user, ASSETS_DIR / "character" / "reference"]


def default_dirs() -> List[Path]:
    return [HOME_DIR / "sprites", ASSETS_DIR / "character" / "sprites"]


def png_size(path: Path) -> Optional[tuple]:
    """(عرض، ارتفاع) من ترويسة PNG بلا مكتبات، أو None لو الملف ليس PNG سليمًا."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != _PNG or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def _size_ok(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size <= MAX_BYTES
    except OSError:
        return False


def valid_sprite(path: Path) -> bool:
    size = png_size(path) if _size_ok(path) else None
    return bool(size) and 0 < size[0] <= MAX_SIDE and 0 < size[1] <= MAX_SIDE


def find_sprites(dirs: Optional[Iterable[Path]] = None) -> Dict[str, Path]:
    """صور ثابتة صالحة لكل حالة (أول مجلد فيه الملف الصالح يفوز). لا يرفع استثناء."""
    found: Dict[str, Path] = {}
    for d in (default_dirs() if dirs is None else dirs):
        for state, stem in STATE_FILES.items():
            if state in found:
                continue
            p = Path(d) / f"{stem}.png"
            if valid_sprite(p):
                found[state] = p
    return found


def _int(v, lo, hi) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def _read_manifest(d: Path):
    """(clips صالحة، حالات ادّعاها الـmanifest حتى لو رُفضت). المرفوضة لا تُعاد قراءتها كصور ثابتة."""
    mf = d / MANIFEST
    try:
        if not mf.is_file() or mf.stat().st_size > 65536:
            return {}, set()
        data = json.loads(mf.read_text(encoding="utf-8-sig"))
        fs = _int(data.get("frame_size"), 16, MAX_FRAME)
        fps = data.get("fps", 12)
        if fs is None or not isinstance(fps, (int, float)) or isinstance(fps, bool) or not 1 <= fps <= 60:
            return {}, set()
        out: Dict[str, Clip] = {}
        claimed = set()
        allowed = set(STATE_FILES) | set(EXTRA_CLIPS)
        for state, info in (data.get("states") or {}).items():
            if state not in allowed or not isinstance(info, dict):
                continue
            claimed.add(state)
            name, frames, cols = info.get("file"), _int(info.get("frames"), 1, MAX_FRAMES), _int(info.get("cols"), 1, MAX_FRAMES)
            if not isinstance(name, str) or not _SAFE_NAME.match(name) or frames is None or cols is None:
                continue
            clip = Clip(state, d / name, frames, min(cols, frames), fs, fs, float(fps), bool(info.get("loop", True)))
            size = png_size(clip.path) if _size_ok(clip.path) else None
            if size == (clip.cols * fs, clip.rows * fs) and max(size) <= MAX_SHEET:
                out[state] = clip
            else:
                log.warning("sprite sheet %s rejected (size/shape mismatch)", name)
        return out, claimed
    except (OSError, ValueError, AttributeError, TypeError):
        log.warning("sprites manifest in %s is unreadable; ignoring it", d.name)
        return {}, set()


def load_clips(dirs: Optional[Iterable[Path]] = None) -> Dict[str, Clip]:
    """state ← Clip. لكل مجلد (بالأولوية): manifest أولًا ثم صور ثابتة. الأول الصالح لكل حالة يفوز. لا يرفع استثناء."""
    clips: Dict[str, Clip] = {}
    for d in (default_dirs() if dirs is None else dirs):
        d = Path(d)
        found, claimed = _read_manifest(d)
        for state, clip in found.items():
            clips.setdefault(state, clip)
        for state, stem in STATE_FILES.items():
            if state in clips or state in claimed:
                continue
            p = d / f"{stem}.png"
            if valid_sprite(p):
                w, h = png_size(p)
                clips[state] = Clip(state, p, 1, 1, w, h, 1.0, True, True)
        # bear.png: صورة واحدة لكل الحالات الناقصة في هذا المجلد (يفوز مجلد المستخدم على الأصول كاملًا)
        bear = d / BEAR_FILE
        if valid_sprite(bear):
            w, h = png_size(bear)
            for state in list(STATE_FILES) + list(EXTRA_CLIPS):
                if state not in clips and state not in claimed:
                    clips[state] = Clip(state, bear, 1, 1, w, h, 1.0, True, True)
    return clips
