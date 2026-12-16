"""أداة استيراد صورة الدب (tools/import_sprites.py): قصّ الخلفية المسطّحة، الشفافية الأصلية، الحدود الأمنية. تُتخطّى بلا numpy/opencv."""
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    from PIL import Image, ImageDraw
    from tools import import_sprites as I
    HAVE = True
except ImportError:                                     # أدوات التوليد فقط؛ ليست شرطًا لتشغيل NOVA
    HAVE = False

from app.character import sprites as S


def scene(bg=(30, 24, 60), size=300):
    im = Image.new("RGB", (size, size), bg)
    d = ImageDraw.Draw(im)
    d.ellipse((80, 60, 220, 200), fill=(250, 245, 252))
    d.ellipse((120, 110, 140, 130), fill=bg)               # «عين» بلون الخلفية داخل الجسم
    d.rectangle((100, 190, 200, 270), fill=(200, 60, 80))
    return im


@unittest.skipUnless(HAVE, "numpy/opencv/pillow not installed (generation tools only)")
class Importer(unittest.TestCase):
    def test_flat_background_removed_holes_kept_and_edges_clean(self):
        out = I.to_sprite(scene(), 128)
        a = np.asarray(out)
        self.assertEqual(a[0, 0, 3], 0)
        self.assertEqual(a[0, -1, 3], 0)
        self.assertEqual(a[out.height // 2, out.width // 2, 3], 255)
        self.assertEqual(a[int(out.height * 0.35), int(out.width * 0.43), 3], 255)      # الثقب الداخلي لا يُقصّ
        self.assertLessEqual(max(out.size), 128)

    def test_light_background_and_explicit_color(self):
        im = scene(bg=(240, 240, 240))
        self.assertEqual(np.asarray(I.to_sprite(im, 96, "auto"))[0, 0, 3], 0)
        self.assertEqual(np.asarray(I.to_sprite(im, 96, "#F0F0F0"))[0, 0, 3], 0)

    def test_real_alpha_is_preserved_and_not_re_keyed(self):
        rgba = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(rgba).ellipse((50, 50, 150, 150), fill=(255, 255, 255, 255))
        out = np.asarray(I.to_sprite(rgba, 100))
        self.assertEqual(out[0, 0, 3], 0)
        self.assertEqual(out[out.shape[0] // 2, out.shape[1] // 2, 3], 255)

    def test_fails_clearly_when_nothing_remains(self):
        with self.assertRaises(SystemExit):
            I.to_sprite(Image.new("RGB", (80, 80), (10, 10, 10)), 64)

    def test_cli_writes_loadable_sprites_and_enforces_limits(self):
        src = Path(tempfile.mkdtemp(prefix="مصدر ")) / "pic.png"
        scene().save(src)
        out = Path(tempfile.mkdtemp(prefix="مخرج "))
        self.assertEqual(I.main([str(src), "--out", str(out), "--size", "200"]), 0)
        clips = S.load_clips([out])
        self.assertTrue(clips["IDLE"].static and clips["DONE"].static)
        self.assertEqual(I.main([str(src), "--out", str(out), "--state", "listening", "--size", "128"]), 0)
        self.assertEqual(S.load_clips([out])["LISTENING"].path.name, "listening.png")
        with self.assertRaises(SystemExit):
            I.main([str(src), "--out", str(out), "--size", "5000"])
        with self.assertRaises(SystemExit):
            I.main([str(src), "--out", str(out), "--state", "bogus"])

    def test_grabcut_mode_returns_a_subject(self):
        out = I.to_sprite(scene(), 128, rect=(60, 40, 180, 250), use_grabcut=True)
        a = np.asarray(out)
        self.assertEqual(a[out.height // 2, out.width // 2, 3], 255)


if __name__ == "__main__":
    unittest.main()
