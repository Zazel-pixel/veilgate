"""Draw the Windows icons: a shield, blue when veilgate protects, grey when it does not.

uv run --with pillow python tools/make_icons.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent.parent / "veilgate" / "data"
SIZES = [16, 20, 24, 32, 48, 64, 256]
SHIELD = [(128, 8), (232, 44), (232, 124), (208, 186), (128, 248), (48, 186), (24, 124), (24, 44)]


def draw(name: str, fill: str, bar: str) -> None:
    big = Image.new("RGBA", (1024, 1024))
    pen = ImageDraw.Draw(big)
    pen.polygon([(x * 4, y * 4) for x, y in SHIELD], fill=fill)
    # Two bars, like a line of text covered with ink.
    pen.rounded_rectangle((288, 336, 736, 456), 40, fill=bar)
    pen.rounded_rectangle((368, 552, 656, 672), 40, fill=bar)
    frames = [big.resize((n, n), Image.Resampling.LANCZOS) for n in SIZES]
    frames[-1].save(OUT / f"{name}.ico", sizes=[(n, n) for n in SIZES], append_images=frames[:-1])


draw("veilgate", "#1f5fbf", "white")
draw("veilgate-off", "#8a8f98", "white")
