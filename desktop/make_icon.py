"""Generate desktop/assets/icon.ico + icon.png (LCD-blue square, pixel "AI").

    .venv\\Scripts\\python desktop\\make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent / "assets"
BLUE, LIGHT, DIM = (27, 59, 255), (238, 242, 255), (150, 172, 255)


def draw(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = size // 6
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=r, fill=BLUE)
    font = ImageFont.truetype(str(ASSETS / "VT323-Regular.ttf"), int(size * 0.78))
    box = d.textbbox((0, 0), "AI", font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], size * 0.40 - h / 2 - box[1]), "AI", font=font, fill=LIGHT)
    bar_y = int(size * 0.80)  # ticker bar
    for i, x in enumerate(range(int(size * 0.14), int(size * 0.86), int(size * 0.09))):
        d.rectangle((x, bar_y, x + int(size * 0.06), bar_y + int(size * 0.06)), fill=LIGHT if i < 5 else DIM)
    return img


if __name__ == "__main__":
    img = draw()
    img.resize((256, 256), Image.LANCZOS).save(ASSETS / "icon.png")
    img.save(ASSETS / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", ASSETS / "icon.ico", "and icon.png")
