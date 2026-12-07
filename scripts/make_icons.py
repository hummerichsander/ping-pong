"""Draw the app icons: the orange ball buddy on paper, as a PNG at 192 and 512 px.

Run once and commit the results:

    uv run --with pillow python scripts/make_icons.py

The ball stays inside the central 60 % of the canvas, so the icons also work as maskable icons (a platform may
crop them to a circle of 80 % of the width). `app/static/img/icon.svg` is the same drawing by hand.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "app" / "static" / "img"
PAPER = "#f4efe6"
INK = "#1b2433"
BALL = "#ff8a3d"
SCALE = 4  # draw large, then shrink for smooth edges


def draw_icon(size: int) -> Image.Image:
    """The icon at `size` px: paper background, ball with ink outline, halftone shade, a happy face."""
    big = size * SCALE
    unit = big / 512  # all coordinates below are for a 512 px canvas
    image = Image.new("RGB", (big, big), PAPER)
    draw = ImageDraw.Draw(image)

    def px(value: float) -> float:
        return value * unit

    cx = cy = 256
    radius = 150
    # Ball and halftone crescent on its lower right, clipped to the ball by a mask.
    shade = Image.new("L", (big, big), 0)
    shade_draw = ImageDraw.Draw(shade)
    step = 16
    for gy in range(0, 512, step):
        for gx in range(0, 512, step):
            x = gx + (step / 2 if (gy // step) % 2 else 0)
            dist = ((x - (cx - 45)) ** 2 + (gy - (cy - 50)) ** 2) ** 0.5
            if dist > radius * 1.15:  # outside the lit area: a dot
                shade_draw.ellipse([px(x - 3.6), px(gy - 3.6), px(x + 3.6), px(gy + 3.6)], fill=255)
    ball = Image.new("L", (big, big), 0)
    ImageDraw.Draw(ball).ellipse(
        [px(cx - radius), px(cy - radius), px(cx + radius), px(cy + radius)], fill=255
    )
    draw.ellipse([px(cx - radius), px(cy - radius), px(cx + radius), px(cy + radius)], fill=BALL)
    dots = Image.new("RGB", (big, big), INK)
    shade.paste(0, mask=Image.eval(ball, lambda v: 255 - v))
    image.paste(dots, mask=shade)
    draw.ellipse(
        [px(cx - radius), px(cy - radius), px(cx + radius), px(cy + radius)], outline=INK, width=round(px(11))
    )
    # Highlight, cheeks, eyes and a smile.
    draw.ellipse([px(190), px(150), px(235), px(175)], fill="#ffe3cc")
    draw.ellipse([px(185), px(270), px(220), px(292)], fill="#ff6a5a")
    draw.ellipse([px(292), px(270), px(327), px(292)], fill="#ff6a5a")
    for ex in (214, 298):
        draw.ellipse([px(ex - 12), px(222), px(ex + 12), px(256)], fill=INK)
    draw.arc([px(222), px(255), px(290), px(315)], start=20, end=160, fill=INK, width=round(px(10)))
    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    """Write `icon-192.png` and `icon-512.png`."""
    for size in (192, 512):
        draw_icon(size).save(OUT / f"icon-{size}.png", optimize=True)
        print(f"wrote icon-{size}.png")


if __name__ == "__main__":
    main()
