"""What the imgview boot test looks for on the screen.

suite_drivers.py (projects/harland/tools) waits for imgview's first status
line, READY (the picture loaded, shown 1:1), then takes screendumps until one
shows the picture: at least its 64x48 pixels in its one colour, #E0307A,
which nothing else on the desktop is.
"""

from __future__ import annotations

READY = "imgview: imgview-sample.png  1/1  100%"
SAMPLE_RGB = bytes((0xE0, 0x30, 0x7A))   # projects/indium/assets/imgview-sample.png
SAMPLE_PIXELS = 64 * 48


def sample_pixels(rgb: bytes) -> int:
    """How many pixels of a screendump's RGB rows are the sample's colour."""
    return sum(1 for i in range(0, len(rgb) - 2, 3) if rgb[i:i + 3] == SAMPLE_RGB)
