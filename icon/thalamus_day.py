"""Thalamus's day icon: the light-mode counterpart of the painted night logo (icon/thalamus_logo.py).

The night logo explains what Thalamus is; the day icon is a sign. A white squircle (macOS
proportions: 52 of 64 units, corner 11.6) with a soft lift, one grey (#9aa1a9), one stroke weight
(2.4 units), round ends, almost no fills. The only colour is the one spot where the night logo
glows: an open, flat arc (the skull), a stroke down (the spinal cord) and the thalamus as a dot.
Mint (default) or violet (405 nm), like the night logo, but more saturated so that it carries on
white.

Sister icons, drawn by the same rules: Spine (knowledge-pipeline/icon/spine_day.py), Dr.Thimble
(drthimble/icon/drthimble_day.py) and Colliculus (drthimble/icon/colliculus/colliculus_day.py).

    python3 icon/thalamus_day.py                                    # the app's copy (mint)
    python3 icon/thalamus_day.py thalamus-day-violet.svg violet     # the violet one

The optional second argument picks the colour: mint (default) or violet. Only the app's copy,
src/thalamus/interfaces/web/static/thalamus-day.svg, is kept as a file;
icon/build_app_icons.py makes the tab icons from it.
"""
import math
import sys
from pathlib import Path

WHITE = "#ffffff"
MID = "#9aa1a9"     # the one grey: every stroke
SW = 2.4            # the one stroke weight, in 64-unit grid units
ACCENT = {"mint": "#12a883", "violet": "#7b2ff0"}
G = f'fill="none" stroke="{MID}" stroke-linecap="round" stroke-linejoin="round"'
APP_COPY = (Path(__file__).resolve().parent.parent / "src" / "thalamus" / "interfaces" / "web"
            / "static" / "thalamus-day.svg")


def f(x: float) -> str:
    return f"{x:.2f}"


def frame(inner: str, title: str) -> str:
    """The white squircle (macOS proportions: 52 of 64 units, corner 11.6) with a soft lift."""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="256" height="256" role="img" aria-labelledby="t">
<title id="t">{title}</title>
<defs>
<filter id="lift" x="-20%" y="-20%" width="140%" height="140%">
<feDropShadow dx="0" dy="0.8" stdDeviation="1" flood-color="#000" flood-opacity="0.18"/>
</filter>
</defs>
<rect x="6" y="6" width="52" height="52" rx="11.6" fill="{WHITE}" filter="url(#lift)"/>
{inner}
<rect x="6.25" y="6.25" width="51.5" height="51.5" rx="11.35" fill="none" stroke="#000" stroke-opacity="0.08" stroke-width="0.5"/>
</svg>
"""


def thalamus(acc: str) -> str:
    """An open oval arc (the skull), a stroke down (the spinal cord) and the dot (the thalamus)."""
    cx, cy, rx, ry, a = 32.0, 30.0, 18.0, 14.0, math.radians(28)
    lx, ly = cx - rx * math.cos(a), cy + ry * math.sin(a)
    rx_ = cx + rx * math.cos(a)
    return f"""<g {G} stroke-width="{SW}">
<path d="M{f(lx)},{f(ly)} A{rx},{ry} 0 1 1 {f(rx_)},{f(ly)}"/>
<path d="M32,40.5 V53"/>
</g>
<circle cx="32" cy="30" r="3.8" fill="{acc}"/>"""


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else APP_COPY
    palette = sys.argv[2] if len(sys.argv) > 2 else "mint"
    out.write_text(frame(thalamus(ACCENT[palette]), "Thalamus"), encoding="utf-8")
