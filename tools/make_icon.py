"""Generate the NOVA Job Hunter AI application icon (``assets/nova.ico``).

The icon is a rounded navy tile with a blue→green gradient monogram, matching
the dashboard's colour palette. It is used by the Windows desktop shortcut.

Usage::

    python tools/make_icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
ICON_PATH = ASSETS_DIR / "nova.ico"

# Palette (kept in sync with dashboard/theme.py).
NAVY_TOP = (17, 26, 46)
NAVY_BOTTOM = (10, 15, 30)
BLUE = (59, 130, 246)
GREEN = (34, 197, 94)
WHITE = (230, 237, 247)


def _vertical_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """Return a square image with a vertical gradient."""
    gradient = Image.new("RGB", (1, size))
    for y in range(size):
        ratio = y / max(size - 1, 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * ratio) for i in range(3))
        gradient.putpixel((0, y), color)
    return gradient.resize((size, size))


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def build_icon(size: int = 256) -> Image.Image:
    """Render the NOVA icon at ``size`` pixels (square, RGBA)."""
    background = _vertical_gradient(size, NAVY_TOP, NAVY_BOTTOM).convert("RGBA")
    background.putalpha(_rounded_mask(size, radius=int(size * 0.22)))

    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    # Accent ring (blue -> green) drawn as a thick arc.
    margin = int(size * 0.16)
    width = int(size * 0.075)
    draw.arc(
        (margin, margin, size - margin, size - margin),
        start=210, end=330, fill=BLUE + (255,), width=width,
    )
    draw.arc(
        (margin, margin, size - margin, size - margin),
        start=30, end=150, fill=GREEN + (255,), width=width,
    )

    # Monogram "N".
    bar_w = int(size * 0.09)
    top = int(size * 0.34)
    bottom = int(size * 0.66)
    left_x = int(size * 0.36)
    right_x = int(size * 0.62)
    draw.line((left_x, bottom, left_x, top), fill=WHITE + (255,), width=bar_w)
    draw.line((right_x, bottom, right_x, top), fill=WHITE + (255,), width=bar_w)
    draw.line((left_x, top, right_x, bottom), fill=BLUE + (255,), width=bar_w)

    composed = Image.alpha_composite(background, layer)
    return composed


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    base = build_icon(256)
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    base.save(ICON_PATH, format="ICO", sizes=sizes)
    print(f"Wrote icon: {ICON_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
