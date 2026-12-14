"""Draw the app icon, a green line chart on a navy rounded square, into packaging/icon.ico.

Each size is drawn on its own: 32 px and up are drawn 8x and shrunk (smooth); 16 px is drawn
straight on the pixel grid so the tray icon stays sharp; 20 and 24 px are shrunk without the
white dot. Needs Pillow; run in the build venv.
"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZES = (256, 48, 32, 24, 20, 16)
OUT = Path(__file__).with_name("icon.ico")

NAVY = (22, 58, 122, 255)
GREEN = (79, 224, 166, 255)
WHITE = (255, 255, 255, 255)
# Opaque 35% green over navy. A translucent fill would replace the navy on an RGBA image, not blend.
FILL = tuple(round(g * 0.35 + n * 0.65) for g, n in zip(GREEN[:3], NAVY[:3])) + (255,)

LINE = ((0.16, 0.70), (0.36, 0.50), (0.54, 0.62), (0.84, 0.26))  # unit square
BOTTOM = 0.84
SS = 8  # supersampling factor for smooth sizes


def _smooth(size: int) -> Image.Image:
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=s * 0.2, fill=NAVY)
    pts = [(x * s, y * s) for x, y in LINE]
    d.polygon(pts + [(pts[-1][0], BOTTOM * s), (pts[0][0], BOTTOM * s)], fill=FILL)
    d.line(pts, fill=GREEN, width=round(s * 0.09), joint="curve")
    if size >= 32:
        x, y = pts[-1]
        r = s * 0.075
        d.ellipse((x - r, y - r, x + r, y + r), fill=WHITE)
    return img.resize((size, size), Image.LANCZOS)


def draw_16() -> Image.Image:
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, 15, 15), radius=3, fill=NAVY)
    pts = [(2, 11), (6, 7), (9, 9), (13, 3)]
    d.polygon(pts + [(13, 13), (2, 13)], fill=FILL)
    d.line(pts, fill=GREEN, width=2)
    return img


def draw(size: int) -> Image.Image:
    return draw_16() if size == 16 else _smooth(size)


def save_ico(path: Path) -> None:
    # Pillow uses an append_images frame only when its size is listed in sizes=.
    draw(SIZES[0]).save(path, format="ICO", sizes=[(s, s) for s in SIZES],
                        append_images=[draw(s) for s in SIZES[1:]])


def main() -> None:
    save_ico(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
