"""تسلسلات الصور (sprites): تحميل manifest والتحقق الأمني، أصول المشروع الفعلية، والألوان. منطق صرف بلا Qt."""
import colorsys
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from app.character import sprites as S
from app.character.states import STATE_COLORS, NovaState

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets" / "character" / "sprites"


def png_bytes(w, h):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" + b"\x00" * (4 * w))) + chunk(b"IEND", b""))


def write_pack(d: Path, states: dict, frame_size=32, fps=12):
    """states: اسم ← (frames, cols, loop)"""
    manifest = {"version": 1, "frame_size": frame_size, "fps": fps, "states": {}}
    for st, (frames, cols, loop) in states.items():
        rows = -(-frames // cols)
        (d / f"{st.lower()}.png").write_bytes(png_bytes(cols * frame_size, rows * frame_size))
        manifest["states"][st] = {"file": f"{st.lower()}.png", "frames": frames, "cols": cols, "loop": loop}
    (d / "sprites.json").write_text(json.dumps(manifest), encoding="utf-8")


class StaticSprites(unittest.TestCase):
    def setUp(self):
        self.a = Path(tempfile.mkdtemp(prefix="صور دب "))
        self.b = Path(tempfile.mkdtemp(prefix="assets "))

    def test_none_when_empty_or_missing(self):
        self.assertEqual(S.find_sprites([self.a, Path("/no/such")]), {})
        self.assertEqual(S.load_clips([self.a, Path("/no/such")]), {})

    def test_finds_valid_pngs_by_state_and_first_dir_wins(self):
        (self.a / "idle.png").write_bytes(png_bytes(64, 64))
        (self.b / "idle.png").write_bytes(png_bytes(32, 32))
        (self.b / "sleeping.png").write_bytes(png_bytes(32, 48))
        got = S.find_sprites([self.a, self.b])
        self.assertEqual(set(got), {"IDLE", "SLEEPING"})
        self.assertEqual(got["IDLE"].parent, self.a)

    def test_rejects_fake_huge_and_oversized_images(self):
        (self.a / "idle.png").write_bytes(b"not a png at all, just text")
        (self.a / "listening.png").write_bytes(png_bytes(2048, 64))
        (self.a / "thinking.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 10)
        (self.a / "error.png").write_bytes(png_bytes(64, 64) + b"0" * (S.MAX_BYTES + 1))
        (self.a / "speaking.png").write_bytes(png_bytes(1024, 1024))
        self.assertEqual(set(S.find_sprites([self.a])), {"SPEAKING"})

    def test_state_names_cover_every_nova_state(self):
        self.assertEqual(set(S.STATE_FILES), {s.value for s in NovaState})


class Manifest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="حزمة صور "))

    def test_valid_sheet_becomes_a_clip(self):
        write_pack(self.d, {"IDLE": (7, 3, True), "ERROR": (4, 4, False), "DONE": (2, 2, True), "WALK": (3, 3, True)})
        clips = S.load_clips([self.d])
        self.assertEqual(set(clips), {"IDLE", "ERROR", "DONE", "WALK"})
        c = clips["IDLE"]
        self.assertEqual((c.frames, c.cols, c.rows, c.fw, c.fh, c.loop), (7, 3, 3, 32, 32, True))
        self.assertFalse(clips["ERROR"].loop)

    def test_size_mismatch_is_rejected_and_others_survive(self):
        write_pack(self.d, {"IDLE": (4, 2, True), "THINKING": (4, 2, True)})
        (self.d / "idle.png").write_bytes(png_bytes(33, 64))          # لا يطابق cols*frame_size
        self.assertEqual(set(S.load_clips([self.d])), {"THINKING"})

    def test_hostile_manifest_values_are_ignored(self):
        (self.d / "idle.png").write_bytes(png_bytes(32, 32))
        for bad in ('{"frame_size": 32, "fps": 12, "states": {"IDLE": {"file": "../idle.png", "frames": 1, "cols": 1}}}',
                    '{"frame_size": 32, "fps": 12, "states": {"IDLE": {"file": "C:/idle.png", "frames": 1, "cols": 1}}}',
                    '{"frame_size": 9999, "fps": 12, "states": {"IDLE": {"file": "idle.png", "frames": 1, "cols": 1}}}',
                    '{"frame_size": 32, "fps": 0, "states": {"IDLE": {"file": "idle.png", "frames": 1, "cols": 1}}}',
                    '{"frame_size": 32, "fps": 12, "states": {"IDLE": {"file": "idle.png", "frames": 99999, "cols": 1}}}',
                    '{"frame_size": 32, "fps": 12, "states": {"BOGUS": {"file": "idle.png", "frames": 1, "cols": 1}}}',
                    '{"frame_size": "32", "fps": 12, "states": {}}', "[1,2,3]", "{not json", ""):
            (self.d / "sprites.json").write_text(bad, encoding="utf-8")
            clips = S.load_clips([self.d])
            # الصورة الثابتة idle.png تبقى صالحة كخيار احتياطي، لكن لا مقطع من manifest عدائي
            self.assertTrue(all(c.frames == 1 for c in clips.values()), bad)
            self.assertEqual(set(clips) - {"IDLE"}, set(), bad)

    def test_huge_manifest_file_is_ignored(self):
        (self.d / "sprites.json").write_text(" " * 70000 + "{}", encoding="utf-8")
        self.assertEqual(S.load_clips([self.d]), {})

    def test_user_dir_overrides_assets_state_by_state(self):
        user = Path(tempfile.mkdtemp(prefix="user "))
        write_pack(user, {"IDLE": (2, 2, True)}, frame_size=48)
        write_pack(self.d, {"IDLE": (3, 3, True), "SPEAKING": (3, 3, True)})
        clips = S.load_clips([user, self.d])
        self.assertEqual(clips["IDLE"].fw, 48)                      # مجلد المستخدم يفوز
        self.assertEqual(clips["SPEAKING"].fw, 32)                  # والناقص يُكمَّل من الأصول


class SingleImageMode(unittest.TestCase):
    """bear.png: صورة واحدة لكل الحالات الناقصة، تُحرَّك بتحويلات (motion.py)."""

    def setUp(self):
        self.user = Path(tempfile.mkdtemp(prefix="مستخدم "))
        self.assets = Path(tempfile.mkdtemp(prefix="assets "))
        write_pack(self.assets, {"IDLE": (4, 2, True), "SPEAKING": (4, 2, True)})

    def test_bear_png_fills_every_state_as_static(self):
        (self.user / "bear.png").write_bytes(png_bytes(300, 400))
        clips = S.load_clips([self.user])
        self.assertEqual(set(clips), set(S.STATE_FILES) | {"DONE", "WALK"})
        self.assertTrue(all(c.static and c.frames == 1 for c in clips.values()))
        self.assertEqual((clips["IDLE"].fw, clips["IDLE"].fh), (300, 400))

    def test_user_bear_overrides_all_baked_assets(self):
        (self.user / "bear.png").write_bytes(png_bytes(64, 64))
        clips = S.load_clips([self.user, self.assets])
        self.assertTrue(clips["IDLE"].static and clips["SPEAKING"].static)       # لا خليط شكلين مختلفين

    def test_specific_state_image_beats_bear_png_in_same_dir(self):
        (self.user / "bear.png").write_bytes(png_bytes(64, 64))
        (self.user / "error.png").write_bytes(png_bytes(80, 90))
        clips = S.load_clips([self.user])
        self.assertEqual(clips["ERROR"].path.name, "error.png")
        self.assertEqual(clips["IDLE"].path.name, "bear.png")

    def test_invalid_bear_png_is_ignored_and_assets_still_used(self):
        (self.user / "bear.png").write_bytes(b"definitely not a png")
        clips = S.load_clips([self.user, self.assets])
        self.assertFalse(clips["IDLE"].static)
        (self.user / "bear.png").write_bytes(png_bytes(4000, 4000))
        self.assertFalse(S.load_clips([self.user, self.assets])["IDLE"].static)

    def test_static_motion_is_bounded_distinct_per_state_and_finite(self):
        import math
        from app.character.motion import static_motion
        seen = set()
        for st in S.STATE_FILES:
            for done in (False, True):
                for moving in (False, True):
                    for k in range(120):
                        m = static_motion(st, k * 0.05, (k * 0.05) % 3, done, moving)
                        self.assertTrue(all(math.isfinite(v) for v in (m.dx, m.dy, m.rot, m.sx, m.sy)))
                        self.assertTrue(abs(m.dx) < 0.06 and abs(m.dy) < 0.12 and abs(m.rot) < 12, (st, m))
                        self.assertTrue(0.9 < m.sx < 1.1 and 0.9 < m.sy < 1.1, (st, m))
            seen.add(tuple(round(static_motion(st, 0.9, 0.5).rot, 2) for _ in range(1)) + (round(static_motion(st, 0.9, 0.5).sy, 3),))
        self.assertGreaterEqual(len(seen), 6)                                   # الحالات تتحرك بشكل مختلف
        self.assertGreater(static_motion("SLEEPING", 1.0).rot, 5)                # النائم مائل
        e0 = max(abs(static_motion("ERROR", k * 0.01, 0.05).dx) for k in range(100))
        e1 = max(abs(static_motion("ERROR", k * 0.01, 2.0).dx) for k in range(100))
        self.assertGreater(e0, 0.01)
        self.assertAlmostEqual(e1, 0.0, places=6)                                # الاهتزاز يخمد
        hop = min(static_motion("IDLE", k * 0.02, done=True).dy for k in range(100))
        self.assertLess(hop, -0.05)                                              # القفز عند الاحتفال


class ShippedAssets(unittest.TestCase):
    EXPECTED = set(S.STATE_FILES) | {"DONE", "WALK"}

    def test_every_state_has_a_valid_sheet(self):
        clips = S.load_clips([ASSETS])
        self.assertEqual(set(clips), self.EXPECTED)
        for st, c in clips.items():
            self.assertGreaterEqual(c.frames, 9, st)
            self.assertEqual(c.fw, c.fh)
            self.assertLessEqual(c.path.stat().st_size, S.MAX_BYTES)
        self.assertFalse(clips["ERROR"].loop)

    def test_sheets_are_really_transparent_and_not_a_rectangle(self):
        try:
            from PIL import Image
        except ImportError:                                           # pillow ليس شرطًا لتشغيل NOVA نفسه
            self.skipTest("pillow not installed")
        for st, c in S.load_clips([ASSETS]).items():
            im = Image.open(c.path).convert("RGBA")
            self.assertEqual(im.size, (c.cols * c.fw, c.rows * c.fh))
            for k in range(c.frames):
                x0, y0 = (k % c.cols) * c.fw, (k // c.cols) * c.fh
                fr = im.crop((x0, y0, x0 + c.fw, y0 + c.fh))
                a = fr.getchannel("A")
                px = a.load()
                corners = [px[0, 0], px[c.fw - 1, 0], px[0, c.fh - 1], px[c.fw - 1, c.fh - 1]]
                self.assertEqual(corners, [0, 0, 0, 0], (st, k))           # لا خلفية مستطيلة
                self.assertGreater(px[c.fw // 2, int(c.fh * 0.6)], 200, (st, k))   # الجسم معتم في الوسط
                opaque = sum(a.histogram()[129:])
                self.assertTrue(0.12 < opaque / (c.fw * c.fh) < 0.62, (st, k, opaque))   # الشخصية لا تملأ الإطار

    def test_manifest_lists_the_same_files_that_exist(self):
        data = json.loads((ASSETS / "sprites.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data["states"]), self.EXPECTED)
        for st, info in data["states"].items():
            self.assertTrue((ASSETS / info["file"]).is_file(), st)


class ReferenceLook(unittest.TestCase):
    REF = ROOT / "assets" / "character" / "reference"

    def test_looks_and_directories(self):
        self.assertEqual(S.LOOKS, ("reference", "rendered", "drawn"))
        self.assertEqual(S.dirs_for_look("drawn"), [])                                   # مرسوم بالكود: لا صور إطلاقًا
        ref, rend = S.dirs_for_look("reference"), S.dirs_for_look("rendered")
        self.assertEqual(ref[0], rend[0])                                                # مجلد المستخدم أولًا
        self.assertEqual(ref[1].name, "reference")
        self.assertEqual(rend[1].name, "sprites")
        self.assertEqual(S.dirs_for_look("anything-else")[1].name, "reference")          # قيمة غريبة ⇒ الافتراضي

    def test_shipped_reference_bear_is_a_valid_transparent_static_sprite_for_every_state(self):
        clips = S.load_clips([self.REF])
        self.assertEqual(set(clips), set(S.STATE_FILES) | {"DONE", "WALK"})
        self.assertTrue(all(c.static for c in clips.values()))
        self.assertEqual(S.png_size(self.REF / "bear.png"), (399, 512))
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("pillow not installed")
        im = Image.open(self.REF / "bear.png").convert("RGBA")
        a = im.getchannel("A")
        px = a.load()
        w, h = im.size
        self.assertEqual([px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]], [0, 0, 0, 0])   # لا خلفية مستطيلة
        self.assertGreaterEqual(px[w // 2, h // 2], 240)
        self.assertGreater(sum(a.histogram()[200:]) / (w * h), 0.45)                    # الشخصية تملأ الإطار تقريبًا

    def test_settings_validate_look(self):
        from app.config.settings import Settings
        self.assertEqual(Settings().character_look, "reference")
        self.assertEqual(Settings(character_look="rendered").character_look, "rendered")
        self.assertEqual(Settings(character_look="nonsense").character_look, "reference")
        self.assertEqual(Settings(character_look=5).character_look, "reference")


class Palette(unittest.TestCase):
    def test_identity_is_purple_blue_with_red_only_for_errors(self):
        for st, hexv in STATE_COLORS.items():
            r, g, b = (int(hexv[i:i + 2], 16) / 255 for i in (1, 3, 5))
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            deg = h * 360
            if st == NovaState.ERROR:
                self.assertTrue(deg < 10 or deg > 340, hexv)
            else:
                self.assertTrue(200 <= deg <= 290, (st, hexv, deg))


if __name__ == "__main__":
    unittest.main()
