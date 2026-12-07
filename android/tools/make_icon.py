"""Generate the Android adaptive-icon foreground (pixel "AI" + ticker bar).

    .venv\\Scripts\\python android\\tools\\make_icon.py

Background is the solid LCD blue in res/values/colors.xml. The foreground keeps
its artwork inside the 66/108 safe zone so every launcher mask shows it whole.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
FONT = ROOT / "desktop" / "assets" / "VT323-Regular.ttf"
OUT = ROOT / "android" / "app" / "src" / "main" / "res" / "drawable-nodpi"
LIGHT, DIM = (238, 242, 255, 255), (150, 172, 255, 255)


def foreground(size: int = 432, color=LIGHT, dim=DIM) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    safe = size * 66 / 108
    x0 = (size - safe) / 2
    font = ImageFont.truetype(str(FONT), int(safe * 0.78))
    box = d.textbbox((0, 0), "AI", font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], x0 + safe * 0.40 - h / 2 - box[1]), "AI", font=font, fill=color)
    cell, gap = safe * 0.075, safe * 0.035
    y = x0 + safe * 0.80
    x = (size - (8 * cell + 7 * gap)) / 2
    for i in range(8):
        d.rectangle((x, y, x + cell, y + cell), fill=color if i < 5 else dim)
        x += cell + gap
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    foreground().save(OUT / "ic_launcher_foreground.png")
    white = (255, 255, 255, 255)
    foreground(color=white, dim=white).save(OUT / "ic_launcher_monochrome.png")
    print("wrote", OUT / "ic_launcher_foreground.png", "and ic_launcher_monochrome.png")
