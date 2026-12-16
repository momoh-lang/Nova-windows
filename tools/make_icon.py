"""يولّد assets/icons/nova.ico (دب أرجواني) برمجيًا بلا أي اعتماد خارجي: أيقونة أصلية من رسمنا، لا مواد مرخّصة.
قابل للتكرار بايت-ببايت (لا وقت ولا عشوائية). الاستخدام:  python tools/make_icon.py [المسار]
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

SIZES = (16, 32, 48, 64, 128, 256)
SS = 3  # supersampling


def _shapes():
    # (kind, cx, cy, rx, ry, rgba) على شبكة 0..1 ؛ الترتيب = ترتيب الرسم
    P, PD, PL = (142, 92, 240, 255), (91, 52, 184, 255), (201, 176, 255, 255)
    return [
        ("e", 0.50, 0.50, 0.50, 0.50, (26, 8, 56, 255)),        # خلفية داكنة دائرية (بوابة)
        ("e", 0.50, 0.50, 0.46, 0.46, (123, 47, 247, 255)),
        ("e", 0.50, 0.50, 0.40, 0.40, (26, 8, 56, 255)),
        ("e", 0.28, 0.27, 0.10, 0.10, PD), ("e", 0.72, 0.27, 0.10, 0.10, PD),   # الأذنان
        ("e", 0.28, 0.27, 0.06, 0.06, (255, 155, 214, 255)), ("e", 0.72, 0.27, 0.06, 0.06, (255, 155, 214, 255)),
        ("e", 0.50, 0.52, 0.27, 0.25, P),                         # الرأس
        ("e", 0.50, 0.62, 0.12, 0.09, PL),                        # الخطم
        ("e", 0.40, 0.46, 0.035, 0.045, (27, 27, 36, 255)), ("e", 0.60, 0.46, 0.035, 0.045, (27, 27, 36, 255)),
        ("e", 0.41, 0.445, 0.012, 0.012, (0, 229, 255, 255)), ("e", 0.61, 0.445, 0.012, 0.012, (0, 229, 255, 255)),
        ("e", 0.50, 0.585, 0.028, 0.02, (42, 18, 80, 255)),       # الأنف
        ("e", 0.50, 0.17, 0.018, 0.018, (0, 229, 255, 255)),      # كرة الهوائي
    ]


def render(size: int) -> bytes:
    shapes = _shapes()
    n = size * SS
    rows = []
    for y in range(size):
        row = bytearray([0])  # فلتر PNG: None
        for x in range(size):
            rgb, cov = [0, 0, 0], 0
            for sy in range(SS):
                for sx in range(SS):
                    u, v = (x * SS + sx + 0.5) / n, (y * SS + sy + 0.5) / n
                    px = None
                    for _, cx, cy, rx, ry, col in shapes:
                        if ((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2 <= 1.0:
                            px = col
                    if px is None:
                        continue
                    # تظليل خفيف يعطي إحساس الحجم
                    shade = 1.12 - 0.3 * ((u - 0.4) ** 2 + (v - 0.35) ** 2) ** 0.5
                    for i in range(3):
                        rgb[i] += max(0, min(255, int(px[i] * shade)))
                    cov += 1
            if cov:
                row += bytes((rgb[0] // cov, rgb[1] // cov, rgb[2] // cov, 255 * cov // (SS * SS)))
            else:
                row += bytes(4)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def build_ico() -> bytes:
    pngs = [(s, render(s)) for s in SIZES]
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for s, data in pngs:
        entries += struct.pack("<BBBBHHII", 0 if s >= 256 else s, 0 if s >= 256 else s, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


def main(argv) -> int:
    out = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1] / "assets" / "icons" / "nova.ico"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_ico())
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
