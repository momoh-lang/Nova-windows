"""معاينة للدب ثلاثي الأبعاد بلا Qt: يرسم كل الحالات في PNG واحد بمنسِّق برمجي بسيط (للتطوير والمراجعة البصرية).

    python tools/preview_bear3d.py [out.png]
هذا ليس ما يراه المستخدم بالضبط (الودجت الحقيقي يرسم بـQPainter بتدرجات أنعم) لكنه يعرض نفس الهندسة والحركات.
"""
from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.character import bear3d as B  # noqa: E402

COL = {"fur": (248, 244, 252), "fur_light": (255, 255, 255), "fur_dark": (214, 205, 232), "ear_in": (150, 110, 240),
       "dark": (27, 27, 36), "nose": (42, 24, 70), "metal": (196, 203, 224), "accent": (160, 100, 255),
       "cheek": (255, 160, 205), "white": (255, 255, 255), "hood": (26, 26, 44), "hp": (34, 32, 62),
       "iris": (92, 70, 232), "pad": (150, 100, 240)}
SHADOW = (170, 150, 215)
L = (-0.4, -0.5, 0.77)
CELL, SC = 200, 1.9
BG = (245, 245, 250)


def put(img, w, h, x, y, c, a=1.0):
    if 0 <= x < w and 0 <= y < h:
        o = img[y * w + x]
        img[y * w + x] = tuple(int(o[i] * (1 - a) + c[i] * a) for i in range(3))


def ellipse(img, w, h, cx, cy, rx, ry, color, shaded):
    for y in range(int(cy - ry) - 1, int(cy + ry) + 2):
        for x in range(int(cx - rx) - 1, int(cx + rx) + 2):
            nx, ny = (x + .5 - cx) / max(rx, .01), (y + .5 - cy) / max(ry, .01)
            r2 = nx * nx + ny * ny
            if r2 <= 1:
                if shaded:
                    nz = math.sqrt(1 - r2)
                    k = 0.42 + 0.75 * max(0.0, nx * L[0] + ny * L[1] + nz * L[2])
                    if r2 > 0.86:
                        k *= 0.8
                    if k < 1.0:      # ظل بنفسجي بدل الرمادي
                        c = tuple(int(SHADOW[i] * (1 - k) + color[i] * k) for i in range(3))
                    else:
                        c = tuple(min(255, int(color[i] + (255 - color[i]) * (k - 1.0) * 1.2)) for i in range(3))
                else:
                    c = color
                put(img, w, h, x, y, c)


def line(img, w, h, x0, y0, x1, y1, c):
    n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    for i in range(n + 1):
        f = i / n
        put(img, w, h, int(x0 + (x1 - x0) * f), int(y0 + (y1 - y0) * f), c)


def draw_pose(img, w, h, ox, oy, pose, t):
    ds = B.project(B.build_prims(pose, t))
    ellipse(img, w, h, ox, oy + 21 * SC, 26 * SC, 4 * SC, (205, 205, 215), False)     # ظل
    for d in ds:
        cx, cy, rx, ry = ox + d.x * SC, oy + d.y * SC, d.rx * SC, d.ry * SC
        col = COL[d.color]
        if d.kind == "ball":
            ellipse(img, w, h, cx, cy, rx, ry, col, True)
        elif d.kind == "dot":
            ellipse(img, w, h, cx, cy, rx, ry, col, False)
        elif d.kind == "ring":
            for a in range(0, 360, 4):
                put(img, w, h, int(cx + rx * math.cos(math.radians(a))), int(cy + ry * math.sin(math.radians(a))), COL["accent"])
                put(img, w, h, int(cx + (rx - 1) * math.cos(math.radians(a))), int(cy + (ry - 1) * math.sin(math.radians(a))), COL["accent"])
        elif d.kind == "text":
            line(img, w, h, cx - rx * .5, cy, cx + rx * .5, cy, COL["accent"])
        elif d.kind == "eye":
            mode, op, look, side = d.extra
            if mode == "closed":
                line(img, w, h, cx - rx, cy, cx + rx, cy, COL["dark"])
            elif mode == "happy":
                for a in range(200, 341, 5):
                    put(img, w, h, int(cx + rx * math.cos(math.radians(a))), int(cy + ry * .5 + ry * .7 * math.sin(math.radians(a))), COL["dark"])
                    put(img, w, h, int(cx + rx * math.cos(math.radians(a))), int(cy + ry * .5 + ry * .7 * math.sin(math.radians(a))) + 1, COL["dark"])
            else:
                eh = max(ry * op, 1)
                ellipse(img, w, h, cx, cy, rx, eh, (28, 22, 70), False)
                ellipse(img, w, h, cx + look * rx * .15, cy, rx * .86, eh * .88, COL["iris"], True)
                ellipse(img, w, h, cx + look * rx * .15, cy + eh * .05, rx * .42, eh * .42, (15, 10, 40), False)
                ellipse(img, w, h, cx - rx * .3, cy - eh * .35, rx * .26, eh * .22, (255, 255, 255), False)
                ellipse(img, w, h, cx + rx * .3, cy + eh * .4, rx * .12, eh * .1, (255, 255, 255), False)
                if mode == "sad":
                    line(img, w, h, cx - rx, cy - eh * 1.1 + side * 2, cx + rx, cy - eh * 1.5 - side * 2, COL["dark"])
        elif d.kind == "mouth":
            mode, op = d.extra
            if mode == "open":
                ellipse(img, w, h, cx, cy + ry * .3, rx * .8, ry * (.3 + .9 * op), (74, 31, 31), False)
            elif mode == "flat":
                line(img, w, h, cx - rx * .6, cy, cx + rx * .6, cy, COL["dark"])
            elif mode == "dots":
                for i in (-1, 0, 1):
                    ellipse(img, w, h, cx + i * rx * .6, cy, 1.5, 1.5, COL["accent"], False)
            else:
                sgn = 1 if mode == "smile" else -1
                for i in range(-8, 9):
                    f = i / 8
                    put(img, w, h, int(cx + f * rx), int(cy + sgn * (1 - f * f) * ry * .6 - (0 if sgn > 0 else -ry * .6)), COL["dark"])
        elif d.kind == "rod" and d.end:
            line(img, w, h, cx, cy, ox + d.end[0] * SC, oy + d.end[1] * SC, COL["metal"])


def png(path, img, w, h):
    raw = b"".join(b"\x00" + bytes(v for px in img[y * w:(y + 1) * w] for v in px) for y in range(h))
    def ch(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b""))


def main(argv) -> int:
    out = argv[1] if len(argv) > 1 else "bear3d_preview.png"
    frames = [("IDLE", 1.0, False, False), ("LISTENING", 1.0, False, False), ("THINKING", 1.0, False, False),
              ("EXECUTING", 1.0, False, False), ("SPEAKING", 0.7, False, False), ("ERROR", 0.2, False, False),
              ("DONE", 0.15, False, True), ("WALK", 0.17, True, False)]
    cols = 4
    w, h = cols * CELL, 2 * CELL
    img = [BG] * (w * h)
    for i, (st, t, mv, done) in enumerate(frames):
        pose = B.compute_pose("IDLE" if st in ("DONE", "WALK") else st, t, 0.2, mv, done)
        draw_pose(img, w, h, (i % cols) * CELL + CELL // 2, (i // cols) * CELL + int(CELL * .60), pose, t)
    png(out, img, w, h)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
