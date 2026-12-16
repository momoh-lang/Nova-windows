"""يجهّز صورة دبك (من مولّد الصور أو أي أداة) لتستخدمها NOVA كشخصية: قصّ الخلفية، اقتصاص، توسيط، تصغير، ثم حفظ PNG شفاف.

    python tools/import_sprites.py bear.png                    # يكتب bear.png (لكل الحالات) في مجلد صور NOVA
    python tools/import_sprites.py idle.png --state IDLE       # صورة خاصة بحالة واحدة (idle/listening/thinking/executing/...)
    python tools/import_sprites.py pic.png --rect 60,70,540,670 --grabcut   # قصّ مشهد بإطار تقريبي حول الدب
    خيارات:  --out المجلد  --size 384  --bg auto|none|#RRGGBB  --tol 40

أفضل نتيجة: صورة PNG **شفافة أصلًا** (اطلب من مولّد الصور «خلفية شفافة») أو بخلفية **لون واحد مسطّح** (يقصّها --bg auto).
القصّ التلقائي لا يميّز جسمًا غامقًا (هودي أسود) عن خلفية غامقة بنفس اللون؛ في هذه الحالة استخدم صورة شفافة أو خلفية مسطّحة
بلون مختلف عن الملابس (مثل أخضر/وردي فاتح). المتطلبات: pillow, numpy, opencv-python-headless (requirements-sprites.txt).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.character import sprites as S  # noqa: E402

STATES = {k: v for k, v in S.STATE_FILES.items()}


def has_real_alpha(arr: np.ndarray) -> bool:
    return arr.shape[2] == 4 and arr[..., 3].min() < 250 and (arr[..., 3] < 10).mean() > 0.01


def estimate_bg(rgb: np.ndarray) -> np.ndarray:
    """لون الخلفية = وسيط عيّنات من الحواف الأربعة."""
    h, w = rgb.shape[:2]
    k = max(2, min(h, w) // 40)
    edge = np.concatenate([rgb[:k].reshape(-1, 3), rgb[-k:].reshape(-1, 3),
                           rgb[:, :k].reshape(-1, 3), rgb[:, -k:].reshape(-1, 3)])
    return np.median(edge, axis=0)


def remove_flat_background(rgb: np.ndarray, bg: np.ndarray, tol: float) -> np.ndarray:
    """alpha (0..1): الخلفية = بكسلات قريبة من bg ومتصلة بحدود الصورة. الثقوب الداخلية (كعيون بلون الخلفية) تبقى جزءًا من الدب."""
    h, w = rgb.shape[:2]
    dist = np.sqrt(((rgb.astype(np.float32) - bg.astype(np.float32)) ** 2).sum(-1))
    cand = (dist <= tol).astype(np.uint8)
    flood = np.zeros((h + 2, w + 2), np.uint8)
    seed = cand.copy()
    bgmask = np.zeros((h, w), np.uint8)
    for (x, y) in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)) + tuple((x, 0) for x in range(0, w, max(1, w // 16))) \
            + tuple((x, h - 1) for x in range(0, w, max(1, w // 16))):
        if seed[y, x] and not bgmask[y, x]:
            fm = np.zeros((h + 2, w + 2), np.uint8)
            cv2.floodFill(seed.copy(), fm, (x, y), 2, 0, 0, 4 | (1 << 8))
            bgmask |= fm[1:-1, 1:-1]
    alpha = 1.0 - bgmask.astype(np.float32)
    # حافة ناعمة: تدرّج حسب القرب من لون الخلفية قرب الحد
    soft = np.clip((dist - tol * 0.6) / (tol * 0.8), 0, 1)
    edge = cv2.dilate(bgmask, np.ones((5, 5), np.uint8)) & (1 - bgmask)
    alpha = np.where(edge > 0, np.minimum(1.0, soft + 0.0), alpha)
    return cv2.GaussianBlur(alpha, (0, 0), 0.8)


def grabcut_alpha(bgr: np.ndarray, rect: Tuple[int, int, int, int]) -> np.ndarray:
    mask = np.zeros(bgr.shape[:2], np.uint8)
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    cv2.grabCut(bgr, mask, rect, bgd, fgd, 8, cv2.GC_INIT_WITH_RECT)
    m = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        raise SystemExit("GrabCut found no subject; widen --rect")
    filled = np.zeros_like(m)
    cv2.drawContours(filled, [max(cnts, key=cv2.contourArea)], -1, 1, -1)
    return cv2.GaussianBlur(filled.astype(np.float32), (0, 0), 1.2)


def decontaminate(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """يزيل هالة لون الخلفية عند الحواف: ألوان الحواف تُستبدل بألوان الداخل القريب."""
    a = (alpha > 0.97).astype(np.float32)
    num = cv2.GaussianBlur(rgb.astype(np.float32) * a[..., None], (0, 0), 3.0)
    den = cv2.GaussianBlur(a, (0, 0), 3.0)[..., None]
    fill = num / np.maximum(den, 1e-3)
    mix = np.clip((1.0 - alpha)[..., None] * 1.6, 0, 1)
    return np.where(den > 0.02, rgb * (1 - mix) + fill * mix, rgb)


def to_sprite(img: Image.Image, size: int = 384, bg: str = "auto", tol: float = 40.0,
              rect: Optional[Tuple[int, int, int, int]] = None, use_grabcut: bool = False) -> Image.Image:
    arr = np.asarray(img.convert("RGBA"))
    rgb = arr[..., :3]
    if use_grabcut:
        x, y, w, h = rect if rect else (8, 8, arr.shape[1] - 16, arr.shape[0] - 16)
        alpha = grabcut_alpha(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), (x, y, w, h))
    elif has_real_alpha(arr):
        alpha = arr[..., 3].astype(np.float32) / 255.0
    elif bg == "none":
        alpha = np.ones(rgb.shape[:2], np.float32)
    else:
        color = estimate_bg(rgb) if bg == "auto" else np.array([int(bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], np.float32)
        alpha = remove_flat_background(rgb, color, tol)
    rgb = decontaminate(rgb, alpha) if not has_real_alpha(arr) else rgb.astype(np.float32)
    ys, xs = np.where(alpha > 0.04)
    if len(xs) == 0:
        raise SystemExit("nothing left after background removal; try --bg none, a different --tol, or a transparent PNG")
    pad = int(0.04 * max(xs.max() - xs.min(), ys.max() - ys.min()))
    x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad + 1, rgb.shape[1])
    y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad + 1, rgb.shape[0])
    out = np.dstack([np.clip(rgb[y0:y1, x0:x1], 0, 255), alpha[y0:y1, x0:x1] * 255]).astype(np.uint8)
    pil = Image.fromarray(out, "RGBA")
    pil.thumbnail((size, size), Image.LANCZOS)
    return pil


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--state", help="IDLE|LISTENING|THINKING|EXECUTING|SPEAKING|ERROR|SLEEPING (الافتراضي: bear.png لكل الحالات)")
    ap.add_argument("--out", help="مجلد الإخراج (الافتراضي: مجلد صور NOVA في بياناتك)")
    ap.add_argument("--size", type=int, default=384)
    ap.add_argument("--bg", default="auto", help="auto | none | #RRGGBB")
    ap.add_argument("--tol", type=float, default=40.0)
    ap.add_argument("--rect", help="x,y,w,h")
    ap.add_argument("--grabcut", action="store_true")
    a = ap.parse_args(argv)
    if not 64 <= a.size <= S.MAX_SIDE:
        raise SystemExit(f"--size must be between 64 and {S.MAX_SIDE}")
    rect = tuple(int(v) for v in a.rect.split(",")) if a.rect else None
    if rect is not None and len(rect) != 4:
        raise SystemExit("--rect needs x,y,w,h")
    if a.state and a.state.upper() not in STATES:
        raise SystemExit("unknown --state; choose from " + ", ".join(STATES))
    out_dir = Path(a.out) if a.out else S.default_dirs()[0]
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{STATES[a.state.upper()]}.png" if a.state else S.BEAR_FILE
    sprite = to_sprite(Image.open(a.input), a.size, a.bg, a.tol, rect, a.grabcut)
    dest = out_dir / name
    sprite.save(dest, optimize=True)
    if not S.valid_sprite(dest):
        dest.unlink(missing_ok=True)
        raise SystemExit("result exceeds the allowed sprite limits; use a smaller --size")
    print(f"wrote {dest} ({sprite.width}x{sprite.height}). Restart NOVA to use it. Delete the file to go back to the built-in bear.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
