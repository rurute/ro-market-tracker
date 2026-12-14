import importlib.util
import tempfile
import unittest
from pathlib import Path

from PIL import Image

_SPEC = importlib.util.spec_from_file_location(
    "make_icon", Path(__file__).resolve().parent.parent / "packaging" / "make_icon.py")
make_icon = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(make_icon)

NAVY = (22, 58, 122)
GREEN = (79, 224, 166)


class MakeIconTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "icon.ico"
        make_icon.save_ico(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def frame(self, s: int) -> Image.Image:
        # Pillow's documented way to pick an ICO frame: set size, then load
        with Image.open(self.path) as im:
            im.size = (s, s)
            im.load()
            return im.convert("RGBA")

    def test_all_six_sizes(self):
        with Image.open(self.path) as im:
            self.assertEqual(im.info["sizes"], {(s, s) for s in (256, 48, 32, 24, 20, 16)})

    def test_each_frame_is_the_drawn_image(self):
        for s in make_icon.SIZES:
            with self.subTest(size=s):
                self.assertEqual(self.frame(s).tobytes(), make_icon.draw(s).tobytes())

    def test_16_is_grid_drawn_not_downscaled(self):
        self.assertEqual(self.frame(16).tobytes(), make_icon.draw_16().tobytes())
        scaled = make_icon.draw(256).resize((16, 16), Image.LANCZOS)
        self.assertNotEqual(self.frame(16).tobytes(), scaled.tobytes())

    def test_16_pixels(self):
        f = self.frame(16)
        self.assertEqual(f.getpixel((8, 1)), NAVY + (255,))     # background
        self.assertEqual(f.getpixel((2, 11)), GREEN + (255,))   # left end of the line
        self.assertEqual(f.getpixel((11, 6)), GREEN + (255,))   # exactly on the last segment (9,9)->(13,3)
        self.assertEqual(f.getpixel((0, 0))[3], 0)              # outside the rounded corner
        self.assertFalse(any(min(p[:3]) >= 240 for p in f.getdata()))  # no white dot at 16 px

    def test_fill_is_opaque_mix(self):
        fill = tuple(round(g * 0.35 + n * 0.65) for g, n in zip(GREEN, NAVY)) + (255,)
        self.assertEqual(self.frame(16).getpixel((12, 12)), fill)  # under the line, above y=13

    def test_inside_is_opaque_at_every_size(self):
        for s in make_icon.SIZES:
            with self.subTest(size=s):
                f = self.frame(s)
                lo, hi = round(s * 0.2), s - 1 - round(s * 0.2)  # inside the rounded corners
                self.assertEqual(f.crop((lo, lo, hi + 1, hi + 1)).getextrema()[3], (255, 255))

    def test_white_dot_only_from_32(self):
        for s, has_dot in ((256, True), (48, True), (32, True), (24, False), (20, False)):
            with self.subTest(size=s):
                x, y = round(0.84 * s), round(0.26 * s)
                r, g, b, _ = make_icon.draw(s).getpixel((x, y))
                self.assertEqual(min(r, g, b) >= 240, has_dot)


if __name__ == "__main__":
    unittest.main()
