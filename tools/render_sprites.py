"""يخبز دب NOVA المجسّم (نفس الهيكل في app/character/bear3d.py) إلى صور PNG شفافة عالية الجودة (Flipbooks) لكل حالة.

    python tools/render_sprites.py [مجلد_الإخراج=assets/character/sprites] [--preview out.png]

لماذا؟ الرسم المباشر بـQPainter لا يعطي إضاءة وفراءً ناعمين. هنا مُصيِّر 3D برمجي (z-buffer على كرات إهليلجية) بإضاءة
بنفسجية/زرقاء وحواف مضيئة وفراء مضبّب وعيون لامعة ثم تُحفظ الإطارات كأوراق (sheets). هذا **ليس** نموذج 3D لحظيًا ولا
تحويلًا للصورة المرجعية؛ هو رسم ثلاثي الأبعاد مُحسوب سلفًا من نموذج الدب نفسه، ويحرّكه NOVA كتسلسل صور.
المتطلبات (للتوليد فقط، لا للتشغيل): numpy, opencv-python, pillow. قابل للتكرار (بذرة ثابتة).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.character import bear3d as B  # noqa: E402

F = 192           # حجم الإطار النهائي (بكسل)
S = 3             # تكبير داخلي للنعومة
FPS = 12

# (الحالة، المدة بالثواني، حلقة؟)
CLIPS = [("IDLE", 3.0, True), ("LISTENING", 2.0, True), ("THINKING", 2.0, True), ("EXECUTING", 1.0, True),
         ("SPEAKING", 1.0, True), ("ERROR", 1.5, False), ("SLEEPING", 3.0, True), ("DONE", 1.0, True), ("WALK", 0.75, True)]

RGB = {"fur": (248, 244, 252), "fur_light": (255, 255, 255), "fur_dark": (214, 205, 232), "hood": (30, 30, 50),
       "hp": (40, 38, 72), "pad": (160, 105, 245), "ear_in": (152, 112, 240), "nose": (46, 28, 78),
       "cheek": (255, 150, 205), "dark": (40, 28, 70), "accent": (160, 100, 255), "iris": (92, 70, 232)}
MAT_FUR, MAT_HOOD, MAT_HP, MAT_DECAL = 1, 2, 3, 4
MAT = {"fur": MAT_FUR, "fur_light": MAT_FUR, "fur_dark": MAT_FUR, "hood": MAT_HOOD, "hp": MAT_HP}

L_KEY = np.array([-0.50, -0.60, 0.62], np.float32)
L_KEY /= np.linalg.norm(L_KEY)
H_VEC = L_KEY + np.array([0, 0, 1], np.float32)
H_VEC /= np.linalg.norm(H_VEC)
RIM_BLUE = np.array([0.34, 0.62, 1.00], np.float32)
RIM_PURPLE = np.array([0.66, 0.40, 1.00], np.float32)


def _noise(shape, sigma, seed) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = rng.standard_normal(shape).astype(np.float32)
    n = cv2.GaussianBlur(n, (0, 0), sigma)
    return n / (np.abs(n).max() + 1e-6)


_NOISE_CACHE: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}


def _noises(W: int):
    if W not in _NOISE_CACHE:
        _NOISE_CACHE[W] = (_noise((W, W), 1.3, 7), _noise((F, F), 0.9, 11))
    return _NOISE_CACHE[W]


def _closest_ball(prims, p: "B.Prim", seen: int = -1) -> int:
    """الكرة التي يلتصق بها الملصق (decal): الكرة المرئية فعلًا عند مركزه لو كانت قريبة منه في العالم، وإلا الأقرب سطحًا."""
    if seen >= 0 and prims[seen].kind == "ball":
        b = prims[seen]
        rz = (b.rx + b.ry) / 2
        if math.sqrt(((p.x - b.x) / b.rx) ** 2 + ((p.y - b.y) / b.ry) ** 2 + ((p.z - b.z) / rz) ** 2) < 1.6:
            return seen
    best, bi = 1e9, -1
    for i, b in enumerate(prims):
        if b.kind != "ball":
            continue
        rz = (b.rx + b.ry) / 2
        d = math.sqrt(((p.x - b.x) / b.rx) ** 2 + ((p.y - b.y) / b.ry) ** 2 + ((p.z - b.z) / rz) ** 2)
        if d < 1.45 and abs(d - 1.0) < best:
            best, bi = abs(d - 1.0), i
    return bi


def _ellipse_mask(shape, cx, cy, rx, ry, feather=0.08):
    H, Wd = shape
    x0, x1 = max(int(cx - rx) - 2, 0), min(int(cx + rx) + 3, Wd)
    y0, y1 = max(int(cy - ry) - 2, 0), min(int(cy + ry) + 3, H)
    if x0 >= x1 or y0 >= y1:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    r = np.sqrt(((xx + 0.5 - cx) / max(rx, 0.5)) ** 2 + ((yy + 0.5 - cy) / max(ry, 0.5)) ** 2)
    m = np.clip((1.0 - r) / feather, 0, 1).astype(np.float32)
    return (y0, y1, x0, x1), m, r


def render_frame(pose: "B.Pose", t: float) -> np.ndarray:
    prims = B.build_prims(pose, t)
    drawn = B.project(prims)
    W = F * S
    u = W / 98.0
    ox, oy = W / 2.0, W * 0.5 - B.FIG_CY * u + 1.0 * u
    depth = np.full((W, W), -1e9, np.float32)
    owner = np.full((W, W), -1, np.int32)
    nrm = np.zeros((W, W, 3), np.float32)

    # --- 1) z-buffer لكرات الجسم
    for d in drawn:
        if d.kind != "ball":
            continue
        x, y, rx, ry = ox + d.x * u, oy + d.y * u, d.rx * u, d.ry * u
        x0, x1 = max(int(x - rx) - 1, 0), min(int(x + rx) + 2, W)
        y0, y1 = max(int(y - ry) - 1, 0), min(int(y + ry) + 2, W)
        if x0 >= x1 or y0 >= y1:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        nx, ny = (xx + 0.5 - x) / rx, (yy + 0.5 - y) / ry
        r2 = nx * nx + ny * ny
        inside = r2 <= 1.0
        nz = np.sqrt(np.clip(1.0 - r2, 0, 1))
        rz = (rx + ry) / 2.0
        dz = d.z * u + nz * rz
        sub = depth[y0:y1, x0:x1]
        upd = inside & (dz > sub)
        if not upd.any():
            continue
        sub[upd] = dz[upd]
        owner[y0:y1, x0:x1][upd] = d.idx
        v = np.stack([nx / rx, ny / ry, nz / rz], -1)
        v /= np.linalg.norm(v, axis=-1, keepdims=True) + 1e-8
        nrm[y0:y1, x0:x1][upd] = v[upd]

    covered = owner >= 0
    n_prims = len(prims)
    col_tab = np.zeros((n_prims + 1, 3), np.float32)
    mat_tab = np.zeros(n_prims + 1, np.int32)
    for i, pr in enumerate(prims):
        if pr.kind == "ball":
            col_tab[i] = np.array(RGB.get(pr.color, RGB["fur"]), np.float32) / 255.0
            mat_tab[i] = MAT.get(pr.color, MAT_FUR)
    alb = col_tab[owner]
    mat = mat_tab[owner].copy()

    # --- 2) ملصقات (decals) فوق سطح مالكها
    decal_shade = np.zeros((W, W), bool)
    emis = np.zeros((W, W, 3), np.float32)
    cheek_blend = np.zeros((W, W), np.float32)
    cheek_col = np.array(RGB["cheek"], np.float32) / 255.0
    overlays: List = []
    for d in drawn:
        pr = prims[d.idx]
        if d.kind not in ("dot", "ring", "text", "eye", "mouth"):
            continue
        x, y, rx, ry = ox + d.x * u, oy + d.y * u, d.rx * u, d.ry * u
        sx_, sy_ = int(round(x)), int(round(y))
        seen = int(owner[sy_, sx_]) if 0 <= sy_ < W and 0 <= sx_ < W else -1
        own = _closest_ball(prims, pr, seen)
        if own < 0:
            continue
        em = _ellipse_mask((W, W), x, y, rx, ry, 0.06 if d.kind == "dot" else 0.1)
        if em is None:
            continue
        (y0, y1, x0, x1), m, r = em
        vis = (owner[y0:y1, x0:x1] == own).astype(np.float32)
        m = m * vis
        if d.kind == "dot":
            if d.extra[:1] == ("logo",):
                ring = np.clip((1.0 - np.abs(r - 0.78) / 0.16), 0, 1) * vis
                emis[y0:y1, x0:x1] += ring[..., None] * np.array([0.62, 0.45, 1.0], np.float32) * 1.4
                core = np.clip((0.55 - r) / 0.12, 0, 1) * vis
                emis[y0:y1, x0:x1] += core[..., None] * np.array([0.78, 0.62, 1.0], np.float32) * 1.2
                alb[y0:y1, x0:x1] = alb[y0:y1, x0:x1] * (1 - m[..., None]) + np.array([0.09, 0.07, 0.2], np.float32) * m[..., None]
            elif d.color == "cheek":
                cheek_blend[y0:y1, x0:x1] = np.maximum(cheek_blend[y0:y1, x0:x1], m * 0.55 * (1.0 - 0.0 * r))
            else:
                c = np.array(RGB.get(d.color, RGB["pad"]), np.float32) / 255.0
                alb[y0:y1, x0:x1] = alb[y0:y1, x0:x1] * (1 - m[..., None]) + c * m[..., None]
                mat[y0:y1, x0:x1] = np.where(m > 0.5, MAT_DECAL, mat[y0:y1, x0:x1])
                if d.color == "nose":
                    overlays.append(("spec", x - rx * 0.3, y - ry * 0.35, rx * 0.3, ry * 0.25))
        elif d.kind == "ring":
            band = np.clip((1.0 - np.abs(r - 0.82) / 0.2), 0, 1) * vis
            disc = np.clip((0.85 - r) / 0.2, 0, 1) * vis
            hue = np.linspace(0, 1, y1 - y0, dtype=np.float32)[:, None, None]
            col = RIM_BLUE[None, None, :] * (1 - hue) + RIM_PURPLE[None, None, :] * hue
            emis[y0:y1, x0:x1] += band[..., None] * col * 1.7
            emis[y0:y1, x0:x1] += disc[..., None] * np.array([0.10, 0.06, 0.28], np.float32)
        elif d.kind == "text":
            overlays.append(("text", x, y, rx, ry, own))
        elif d.kind in ("eye", "mouth"):
            overlays.append((d.kind, x, y, rx, ry, own, d.extra))

    # --- 3) التظليل
    n = nrm
    nzc = np.clip(n[..., 2], 0, 1)
    ndl = np.clip((n * L_KEY).sum(-1), -1, 1)
    wrap = np.clip(ndl * 0.5 + 0.5, 0, 1) ** 1.25
    shadow_tint = np.array([0.74, 0.68, 0.93], np.float32)
    light_tint = np.array([1.02, 0.99, 1.03], np.float32)
    lit = shadow_tint * (1 - wrap[..., None]) + light_tint * wrap[..., None]
    bounce = np.clip((n * np.array([0, 0.8, 0.3], np.float32)).sum(-1), 0, 1)[..., None] * np.array([0.10, 0.07, 0.18], np.float32)
    fur_noise = _noises(W)[0]
    col = alb * lit + bounce * alb
    fur = (mat == MAT_FUR) | (mat == MAT_DECAL)
    col = np.where(fur[..., None], col * (1.0 + 0.035 * fur_noise[..., None]), col)
    hood = mat == MAT_HOOD
    spec = np.clip((n * H_VEC).sum(-1), 0, 1)
    col = np.where(hood[..., None], alb * (0.55 + 0.85 * np.clip(ndl, 0, 1))[..., None]
                   + (spec ** 20 * 0.30)[..., None] * np.array([0.55, 0.45, 1.0], np.float32), col)
    hp = mat == MAT_HP
    col = np.where(hp[..., None], alb * (0.6 + 0.9 * np.clip(ndl, 0, 1))[..., None]
                   + (spec ** 26 * 0.55)[..., None] * np.array([0.6, 0.5, 1.0], np.float32), col)
    rimf = ((1.0 - nzc) ** 2.3)[..., None]
    side = np.clip(n[..., 0] * 3.0, -1, 1)[..., None]
    rim_col = np.where(side < 0, RIM_BLUE, RIM_PURPLE) * (0.5 + 0.5 * np.abs(side))
    strength = np.where(hood | hp, 1.0, 0.75)[..., None]
    col = col + rimf * rim_col * strength * 0.62
    col = col * (1 - cheek_blend[..., None]) + (cheek_col * lit * 1.02) * cheek_blend[..., None]
    col = np.where(covered[..., None], col, 0)

    # --- 4) تفاصيل: لمعة الأنف، العيون، الفم، الشعار
    img = np.clip(col, 0, 1)
    pil = Image.fromarray((img * 255).astype(np.uint8), "RGB")
    for ov in overlays:
        if ov[0] == "spec":
            _, x, y, rx, ry = ov
            _soft_ellipse(img, x, y, rx, ry, (1, 1, 1), 0.9, owner >= 0)
    pil = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(pil)
    big = None
    try:
        big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(max(8, 9.0 * u * 0.62)))
    except OSError:
        pass
    for ov in overlays:
        if ov[0] == "text" and big is not None:
            _, x, y, rx, ry, own = ov
            tmp = Image.new("L", (W, W), 0)
            ImageDraw.Draw(tmp).text((x, y), "NOVA", font=big, fill=255, anchor="mm")
            tm = np.asarray(tmp, np.float32) / 255.0 * (owner == own)
            emis += tm[..., None] * np.array([0.78, 0.66, 1.0], np.float32) * 1.1
    img = np.asarray(pil, np.float32) / 255.0
    for ov in overlays:
        if ov[0] == "eye":
            _draw_eye(img, ov, owner, nrm)
        elif ov[0] == "mouth":
            _draw_mouth(img, ov, owner)

    # --- 5) خفض الدقة + حواف الفراء المضبّبة + التوهج
    rgb_s = np.clip(img + np.clip(emis, 0, 1.4) * 0.9, 0, 1)
    alpha_s = covered.astype(np.float32)
    rgb_p = cv2.resize(rgb_s * alpha_s[..., None], (F, F), interpolation=cv2.INTER_AREA)
    a = cv2.resize(alpha_s, (F, F), interpolation=cv2.INTER_AREA)
    ab = cv2.GaussianBlur(a, (0, 0), 0.9)
    fn = _noises(W)[1]
    a2 = np.clip((ab - 0.45 + 0.20 * fn) * 2.6 + 0.5, 0, 1)
    a_final = np.maximum(a2, a * 0.0)
    rgb_fill = cv2.GaussianBlur(rgb_p, (0, 0), 2.0) / (cv2.GaussianBlur(a, (0, 0), 2.0)[..., None] + 1e-4)
    rgb = np.where(a[..., None] > 0.02, rgb_p / (a[..., None] + 1e-4), rgb_fill)
    rgb = np.where(a[..., None] > 0.98, rgb_p, rgb)
    rgb = np.clip(rgb, 0, 1)
    e_small = cv2.resize(np.clip(emis, 0, 2.0), (F, F), interpolation=cv2.INTER_AREA)
    glow = cv2.GaussianBlur(e_small, (0, 0), 2.0) * 0.9 + cv2.GaussianBlur(e_small, (0, 0), 6.0) * 1.1
    rgb = np.clip(rgb + glow * 0.8, 0, 1)
    glow_a = np.clip(glow.max(-1) * 0.85, 0, 1)
    alpha = np.clip(np.maximum(a_final, glow_a), 0, 1)
    out = np.dstack([rgb, alpha])
    return (out * 255 + 0.5).astype(np.uint8)


def _soft_ellipse(img, cx, cy, rx, ry, color, strength, allowed):
    em = _ellipse_mask(img.shape[:2], cx, cy, rx, ry, 0.5)
    if em is None:
        return
    (y0, y1, x0, x1), m, _ = em
    m = m * allowed[y0:y1, x0:x1] * strength
    img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - m[..., None]) + np.array(color, np.float32) * m[..., None]


def _draw_eye(img, ov, owner, nrm):
    _, x, y, rx, ry, own, extra = ov
    mode, op, look, side = extra
    ix, iy = int(round(x)), int(round(y))
    if not (0 <= iy < img.shape[0] and 0 <= ix < img.shape[1]) or owner[iy, ix] != own:
        return
    nzv = float(np.clip(nrm[iy, ix, 2], 0.25, 1.0))
    rxe = rx * (0.55 + 0.45 * nzv)
    dark = np.array([40, 28, 70], np.float32) / 255
    if mode in ("closed", "happy"):
        arc = np.zeros(img.shape[:2], np.float32)
        thick = max(2, int(round(rxe * 0.28)))
        if mode == "closed":
            cv2.ellipse(arc, (ix, int(y - ry * 0.1)), (int(rxe), int(ry * 0.45)), 0, 20, 160, 1.0, thick, cv2.LINE_AA)
        else:
            cv2.ellipse(arc, (ix, int(y + ry * 0.35)), (int(rxe), int(ry * 0.8)), 0, 200, 340, 1.0, thick, cv2.LINE_AA)
        m = arc * (owner == own)
        img[...] = img * (1 - m[..., None]) + dark * m[..., None]
        return
    eh = max(ry * op, 1.2)
    em = _ellipse_mask(img.shape[:2], x, y, rxe, eh, 0.07)
    if em is None:
        return
    (y0, y1, x0, x1), m, r = em
    m = m * (owner[y0:y1, x0:x1] == own)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    px, py = (xx + 0.5 - (x + look * rxe * 0.12)) / rxe, (yy + 0.5 - y) / eh
    ri = np.sqrt(px * px + py * py)
    iris_m = np.clip((0.88 - ri) / 0.08, 0, 1)
    lowlight = np.clip(py * 0.5 + 0.5, 0, 1)[..., None]
    c_edge = np.array([52, 34, 160], np.float32) / 255
    c_mid = np.array([92, 70, 232], np.float32) / 255
    c_low = np.array([150, 125, 255], np.float32) / 255
    t1 = np.clip(ri / 0.9, 0, 1)[..., None]
    iris = c_mid * (1 - t1) + c_edge * t1
    iris = iris * (1 - lowlight * 0.55 * (1 - t1)) + c_low * lowlight * 0.55 * (1 - t1)
    pupil = np.clip((0.40 - ri) / 0.07, 0, 1)[..., None]
    iris = iris * (1 - pupil) + np.array([14, 9, 38], np.float32) / 255 * pupil
    base = dark * (1 - iris_m[..., None]) + iris * iris_m[..., None]
    lid = np.clip((-py - 0.35) / 0.4, 0, 1)[..., None] * 0.35
    base = base * (1 - lid)
    for hx, hy, hrx, hry, st in ((-0.30, -0.36, 0.30, 0.25, 1.0), (0.34, 0.40, 0.13, 0.11, 0.85)):
        hm = np.clip((1.0 - np.sqrt(((px - hx) / hrx) ** 2 + ((py - hy) / hry) ** 2)) / 0.25, 0, 1)[..., None] * st
        base = base * (1 - hm) + hm
    img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - m[..., None]) + base * m[..., None]
    if mode == "sad":
        brow = np.zeros(img.shape[:2], np.float32)
        bx0, bx1 = x - rxe * 1.05, x + rxe * 1.05
        yb = y - eh * 1.3
        p0 = (int(bx0), int(yb + side * ry * 0.18))
        p1 = (int(bx1), int(yb - side * ry * 0.22))
        cv2.line(brow, p0, p1, 1.0, max(2, int(rxe * 0.22)), cv2.LINE_AA)
        mm = brow * (owner == own)
        img[...] = img * (1 - mm[..., None]) + np.array([90, 70, 120], np.float32) / 255 * mm[..., None]


def _draw_mouth(img, ov, owner):
    _, x, y, rx, ry, own, extra = ov
    mode, opn = extra
    ix, iy = int(round(x)), int(round(y))
    if not (0 <= iy < img.shape[0] and 0 <= ix < img.shape[1]) or owner[iy, ix] != own:
        return
    lay = np.zeros(img.shape[:2], np.float32)
    col = np.array([88, 52, 110], np.float32) / 255
    th = max(2, int(round(rx * 0.16)))
    if mode == "open":
        h = max(2, int(ry * (0.6 + 1.5 * opn)))
        cv2.ellipse(lay, (ix, int(y + h * 0.1)), (int(rx * 0.85), h), 0, 0, 360, 1.0, -1, cv2.LINE_AA)
        mm = lay * (owner == own)
        img[...] = img * (1 - mm[..., None]) + np.array([96, 40, 74], np.float32) / 255 * mm[..., None]
        tg = np.zeros_like(lay)
        cv2.ellipse(tg, (ix, int(y + h * 0.65)), (int(rx * 0.5), max(1, int(h * 0.4))), 0, 0, 360, 1.0, -1, cv2.LINE_AA)
        tm = tg * mm
        img[...] = img * (1 - tm[..., None]) + np.array([255, 130, 165], np.float32) / 255 * tm[..., None]
        return
    if mode == "flat":
        cv2.line(lay, (int(x - rx * 0.6), iy), (int(x + rx * 0.6), iy), 1.0, th, cv2.LINE_AA)
    elif mode == "dots":
        for i in (-1, 0, 1):
            cv2.circle(lay, (int(x + i * rx * 0.6), iy), max(2, th), 1.0, -1, cv2.LINE_AA)
        col = np.array([160, 100, 255], np.float32) / 255
    elif mode == "sad":
        cv2.ellipse(lay, (ix, int(y + ry * 1.3)), (int(rx), int(ry * 0.9)), 0, 200, 340, 1.0, th, cv2.LINE_AA)
    else:                                   # smile: قوسان صغيران «ω»
        cv2.ellipse(lay, (int(x - rx * 0.5), int(y - ry * 0.1)), (int(rx * 0.55), int(ry * 0.8)), 0, 10, 170, 1.0, th, cv2.LINE_AA)
        cv2.ellipse(lay, (int(x + rx * 0.5), int(y - ry * 0.1)), (int(rx * 0.55), int(ry * 0.8)), 0, 10, 170, 1.0, th, cv2.LINE_AA)
    mm = lay * (owner == own)
    img[...] = img * (1 - mm[..., None]) + col * mm[..., None]


# ------------------------------------------------------------------ تسلسلات الحركة
_NUMERIC_TYPES = (int, float)


def blend_pose(a: "B.Pose", b: "B.Pose", w: float) -> "B.Pose":
    """مزج خطي للقيم الرقمية (للحلقات السلسة)؛ النصوص تؤخذ من a لو w<0.5 وإلا من b."""
    out = B.Pose()
    for name in a.__dataclass_fields__:
        va, vb = getattr(a, name), getattr(b, name)
        if isinstance(va, bool) or isinstance(va, str):
            setattr(out, name, va if w < 0.5 else vb)
        elif isinstance(va, _NUMERIC_TYPES):
            setattr(out, name, va * (1 - w) + vb * w)
        else:  # tuples متداخلة
            def lerp(x, y):
                if isinstance(x, tuple):
                    return tuple(lerp(i, j) for i, j in zip(x, y))
                return x * (1 - w) + y * w
            setattr(out, name, lerp(va, vb))
    return out


def clip_pose(state: str, k: int, n: int, dur: float, loop: bool) -> Tuple["B.Pose", float]:
    t = k * dur / n
    moving = state == "WALK"
    done = state == "DONE"
    base_state = "IDLE" if state in ("DONE", "WALK") else state

    def pose_at(tt):
        p = B.compute_pose(base_state, tt, state_time=tt, moving=moving, done=done)
        p.blink = 1.0                      # الرمش يُحسب بغلاف خاص بالمقطع (أدناه)
        return p

    p = pose_at(t)
    if loop:                                 # آخر 25% تمتزج مع بداية الحلقة => لا قفزة عند الإعادة
        tail = 0.25
        pos = k / n
        if pos > 1 - tail:
            w = (pos - (1 - tail)) / tail
            p = blend_pose(p, pose_at(t - dur), w)
    # رمشة واحدة في الحلقة للحالات المفتوحة العينين
    if base_state in ("IDLE", "LISTENING", "SPEAKING", "THINKING") and p.eyes == "open" and not done:
        c = 0.62 * n                         # مركز الرمشة
        d = abs(k - c)
        p.blink = 0.08 if d < 0.5 else (0.5 if d < 1.5 else 1.0)
    return p, t


def render_clip(state: str, dur: float, loop: bool) -> List[np.ndarray]:
    n = max(2, int(round(dur * FPS)))
    return [render_frame(*clip_pose(state, k, n, dur, loop)) for k in range(n)]


def build_sheet(frames: List[np.ndarray]) -> Tuple[Image.Image, int]:
    n = len(frames)
    cols = min(n, 6)
    rows = math.ceil(n / cols)
    sheet = Image.new("RGBA", (cols * F, rows * F), (0, 0, 0, 0))
    for i, fr in enumerate(frames):
        sheet.paste(Image.fromarray(fr, "RGBA"), ((i % cols) * F, (i // cols) * F))
    return sheet, cols


def main(argv) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else ROOT / "assets" / "character" / "sprites"
    preview = None
    if "--preview" in argv:
        preview = Path(argv[argv.index("--preview") + 1])
        args = [a for a in args if a != str(preview)]
        out = Path(args[0]) if args else ROOT / "assets" / "character" / "sprites"
    only = [a for a in argv[1:] if a.startswith("--only=")]
    wanted = set(only[0].split("=", 1)[1].split(",")) if only else None
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"version": 1, "frame_size": F, "fps": FPS, "states": {}}
    prev_frames = {}
    for state, dur, loop in CLIPS:
        if wanted and state not in wanted:
            continue
        frames = render_clip(state, dur, loop)
        sheet, cols = build_sheet(frames)
        fname = f"{state.lower()}.png"
        sheet.save(out / fname, optimize=True)
        manifest["states"][state] = {"file": fname, "frames": len(frames), "cols": cols, "loop": loop}
        prev_frames[state] = frames
        print(f"{state:10s} {len(frames):3d} frames  {(out / fname).stat().st_size // 1024} KB")
    if not wanted:
        (out / "sprites.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8", newline="\n")
    if preview:
        order = [s for s, _, _ in CLIPS if s in prev_frames]
        sheet = Image.new("RGBA", (F * len(order), F), (0, 0, 0, 0))
        bg = Image.new("RGBA", sheet.size, (236, 232, 248, 255))
        for i, s in enumerate(order):
            fr = prev_frames[s]
            sheet.paste(Image.fromarray(fr[len(fr) // 3], "RGBA"), (i * F, 0))
        Image.alpha_composite(bg, sheet).convert("RGB").save(preview)
        print("preview", preview)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
