"""Draws the logo, the app icon and the social preview from one set of shapes.

    pip install pillow && python scripts/draw_logo.py     (needs rsvg-convert: brew install librsvg)

app/Sources/Flame.swift holds the same outline for the menu bar."""

import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FLAME = (
    "M54 4 C57 20 72 28 78 45 C86 68 72 93 48 94 C26 95 13 78 16 58 C18 45 27 38 30 26 C36 31 39 36 40 43 "
    "C49 34 55 20 54 4 Z"
)
TONGUE = (
    "M51 48 C53 58 62 62 62 74 C62 83 56 88 49 88 C41 88 35 82 36 73 C37 66 42 63 43 56 C46 58 48 60 49 63 "
    "C51 58 52 53 51 48 Z"
)
DEFS = """<defs>
<linearGradient id="flame" x1=".3" y1="0" x2=".7" y2="1"><stop offset="0" stop-color="#E9D5FF"/>\
<stop offset=".45" stop-color="#A974FF"/><stop offset="1" stop-color="#6D28D9"/></linearGradient>
<linearGradient id="halo"><stop offset="0" stop-color="#F0ABFC"/><stop offset="1" stop-color="#A78BFA"/></linearGradient>
</defs>"""
MARK = f"""<ellipse cx="50" cy="14" rx="23" ry="6.6" transform="rotate(-10 50 14)" fill="none" stroke="url(#halo)" stroke-width="4"/>
<path transform="translate(12.5 23) scale(.77)" d="{FLAME} {TONGUE}" fill="url(#flame)" fill-rule="evenodd"/>"""


def svg(view: str, body: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}">{DEFS}{body}</svg>\n'


def png(source: str, width: int, to: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".svg") as f:
        f.write(source)
        f.flush()
        subprocess.run(["rsvg-convert", "-w", str(width), f.name, "-o", str(to)], check=True)


def main() -> None:
    (ROOT / "assets" / "logo.svg").write_text(svg("0 0 100 100", MARK))
    # macOS icons sit on a rounded square with a margin around it.
    icon = svg(
        "0 0 1024 1024",
        '<rect x="100" y="100" width="824" height="824" rx="185" fill="#120E1D"/>'
        '<rect x="101.5" y="101.5" width="821" height="821" rx="184" fill="none" stroke="#fff" stroke-opacity=".10" stroke-width="3"/>'
        f'<g transform="translate(202 192) scale(6.2)">{MARK}</g>',
    )
    with tempfile.TemporaryDirectory() as tmp:
        big = Path(tmp) / "icon.png"
        png(icon, 1024, big)
        Image.open(big).save(ROOT / "app" / "icon.icns")
    social = svg(
        "0 0 1280 640",
        '<rect width="1280" height="640" fill="#0F0C18"/>'
        f'<g transform="translate(150 170) scale(3)">{MARK}</g>'
        '<g font-family="Helvetica Neue, Helvetica, Arial, sans-serif"><text x="500" y="318" font-size="104" font-weight="700" fill="#F3EEFF">Halo Jump</text>'
        '<text x="504" y="382" font-size="36" fill="#B9AED2">Say it. Your Mac does it.</text></g>',
    )
    png(social, 1280, ROOT / "assets" / "social.png")


if __name__ == "__main__":
    main()
