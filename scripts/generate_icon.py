#!/usr/bin/env python3
"""
Generates packaging/AppIcon.icns: a flat MPC-style 4x4 pad grid, amber on
near-black, with one pad lit up brighter. Re-run after installing Pillow
(`pip install pillow`) if the design ever needs to change; the script then
shells out to macOS's `iconutil` to build the final .icns, so it only runs
on macOS.

    python3 scripts/generate_icon.py
"""

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

CANVAS = 1024
BG = (24, 22, 20, 255)
PAD = (255, 149, 0, 255)       # MPC-style amber
PAD_LIT = (255, 214, 64, 255)  # brighter amber for the "lit" pad
GRID = 4
MARGIN = 150            # safe-area padding so the design isn't clipped by
                         # the OS's own rounded-square icon mask
GAP = 28
LIT_PAD = (3, 1)         # (row, col) of the highlighted pad, 0-indexed


def draw_icon():
    img = Image.new("RGBA", (CANVAS, CANVAS), BG)
    draw = ImageDraw.Draw(img)

    grid_span = CANVAS - 2 * MARGIN
    cell = (grid_span - (GRID - 1) * GAP) / GRID
    radius = cell * 0.22

    for row in range(GRID):
        for col in range(GRID):
            x0 = MARGIN + col * (cell + GAP)
            y0 = MARGIN + row * (cell + GAP)
            x1, y1 = x0 + cell, y0 + cell
            color = PAD_LIT if (row, col) == LIT_PAD else PAD
            draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=color)

    return img


def build_iconset(img, iconset_dir):
    iconset_dir.mkdir(parents=True, exist_ok=True)
    sizes = [16, 32, 64, 128, 256, 512, 1024]
    for size in sizes:
        resized = img.resize((size, size), Image.LANCZOS)
        resized.save(iconset_dir / f"icon_{size}x{size}.png")
        if size <= 512:
            resized2x = img.resize((size * 2, size * 2), Image.LANCZOS)
            resized2x.save(iconset_dir / f"icon_{size}x{size}@2x.png")


def main():
    if sys.platform != "darwin":
        print("This script needs macOS (uses iconutil). Skipping.")
        return 1

    repo_root = Path(__file__).resolve().parent.parent
    iconset_dir = repo_root / "packaging" / "AppIcon.iconset"
    icns_path = repo_root / "packaging" / "AppIcon.icns"

    img = draw_icon()
    build_iconset(img, iconset_dir)

    subprocess.run(["iconutil", "-c", "icns", str(iconset_dir), "-o", str(icns_path)], check=True)
    print(f"Wrote {icns_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
