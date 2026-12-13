"""Make a placeholder packaging/icon.ico: white "RO" on dark blue (needs Pillow; run in the build venv)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZES = (256, 48, 32, 16)
OUT = Path(__file__).with_name("icon.ico")


def _font(size: int):
    for name in ("arialbd.ttf", "arial.ttf", "segoeuib.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (16, 42, 94, 255))
    d = ImageDraw.Draw(img)
    font = _font(int(size * 0.55))
    box = d.textbbox((0, 0), "RO", font=font)
    x = (size - (box[2] - box[0])) / 2 - box[0]
    y = (size - (box[3] - box[1])) / 2 - box[1]
    d.text((x, y), "RO", fill=(255, 255, 255, 255), font=font)
    return img


def main() -> None:
    base = draw(256)
    base.save(OUT, format="ICO", sizes=[(s, s) for s in SIZES])
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
