"""Draw O3in's app icon and write it in every format the desktop builds need.

Run once after changing the design; the results are committed under packaging/icons/.
    python scripts/make_icons.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "packaging" / "icons"
BG, INK, DOT = (45, 91, 79), (255, 255, 255), (227, 238, 234)


def draw(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = round(size * 0.09)  # macOS-style margin around the rounded square
    d.rounded_rectangle((pad, pad, size - pad, size - pad), radius=round(size * 0.2), fill=BG)
    # A ring (the "O") with a small "3" tucked into its lower right: O3.
    c, r, w = size * 0.45, size * 0.235, round(size * 0.075)
    d.ellipse((c - r, c - r, c + r, c + r), outline=INK, width=w)
    font = ImageFont.load_default(size=round(size * 0.27))
    d.text((size * 0.70, size * 0.70), "3", font=font, fill=DOT, anchor="mm")
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    img = draw()
    img.save(OUT / "o3in.png")
    img.resize((256, 256), Image.LANCZOS).save(OUT / "o3in-256.png")
    img.save(OUT / "o3in.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    img.save(OUT / "o3in.icns")
    print("wrote", ", ".join(sorted(p.name for p in OUT.iterdir())))


if __name__ == "__main__":
    main()
