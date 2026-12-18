"""Draw the integration's original brand icon (water drop with a snowflake).

Usage: uv run python scripts/make_brand_icon.py custom_components/resideo_leak/brand
Writes icon.png (256x256) and icon@2x.png (512x512).
"""

from __future__ import annotations

import math
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFilter

SIZE = 2048  # Draw large, then downscale for smooth edges.
TOP_COLOR = (64, 181, 246)
BOTTOM_COLOR = (2, 119, 189)
WHITE = (255, 255, 255, 255)


def _drop_outline(cx: float, cy: float, r: float, apex_y: float) -> list[tuple]:
    """Return a drop: a circle joined by tangent lines to a pointed top."""
    theta = math.acos(r / (cy - apex_y))
    start = math.degrees(math.atan2(-r * math.cos(theta), r * math.sin(theta)))
    end = math.degrees(math.atan2(-r * math.cos(theta), -r * math.sin(theta))) + 360
    arc = [
        (cx + r * math.cos(math.radians(t)), cy + r * math.sin(math.radians(t)))
        for t in range(int(start), int(end) + 1)
    ]
    return [(cx, apex_y), *arc]


def _gradient() -> Image.Image:
    """Return a vertical gradient from TOP_COLOR to BOTTOM_COLOR."""
    grad = Image.new("RGBA", (SIZE, SIZE))
    draw = ImageDraw.Draw(grad)
    for y in range(SIZE):
        t = y / SIZE
        color = tuple(
            int(a + (b - a) * t) for a, b in zip(TOP_COLOR, BOTTOM_COLOR, strict=True)
        )
        draw.line([(0, y), (SIZE, y)], fill=(*color, 255))
    return grad


def _snowflake(draw: ImageDraw.ImageDraw, x: float, y: float, arm: float) -> None:
    """Draw a six-armed snowflake with a V branch on each arm."""
    width = int(SIZE * 0.024)
    for k in range(6):
        angle = math.radians(90 + k * 60)
        ux, uy = math.cos(angle), math.sin(angle)
        draw.line([(x, y), (x + arm * ux, y + arm * uy)], fill=WHITE, width=width)
        bx, by = x + arm * 0.58 * ux, y + arm * 0.58 * uy
        for offset in (math.radians(45), -math.radians(45)):
            ba = angle + offset
            tip = (bx + arm * 0.32 * math.cos(ba), by + arm * 0.32 * math.sin(ba))
            draw.line([(bx, by), tip], fill=WHITE, width=width)
    dot = width * 0.9
    draw.ellipse([x - dot, y - dot, x + dot, y + dot], fill=WHITE)


def draw_icon() -> Image.Image:
    """Return the full-size icon on a transparent background."""
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    cx, cy, r = SIZE / 2, SIZE * 0.62, SIZE * 0.30

    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).polygon(_drop_outline(cx, cy, r, SIZE * 0.10), fill=255)
    img.paste(_gradient(), (0, 0), mask)

    highlight = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(highlight).ellipse(
        [cx - r * 0.62, cy - r * 0.55, cx - r * 0.22, cy + r * 0.05], fill=150
    )
    highlight = highlight.filter(ImageFilter.GaussianBlur(SIZE * 0.012))
    img.paste(
        Image.new("RGBA", (SIZE, SIZE), WHITE),
        (0, 0),
        Image.composite(highlight, Image.new("L", (SIZE, SIZE), 0), mask),
    )

    _snowflake(ImageDraw.Draw(img), cx + r * 0.20, cy + r * 0.20, r * 0.40)
    return img


def main() -> None:
    """Write icon.png and icon@2x.png to the given brand folder."""
    out = Path(sys.argv[1])
    icon = draw_icon()
    for size, name in ((256, "icon.png"), (512, "icon@2x.png")):
        icon.resize((size, size), Image.Resampling.LANCZOS).save(
            out / name, optimize=True
        )


if __name__ == "__main__":
    main()
