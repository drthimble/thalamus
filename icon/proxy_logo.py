"""knowledge-proxy logo, Vanilla-WoW style: a gate with a half-raised portcullis.

Sister icon of Spine's (knowledge-pipeline/icon/spine_logo.py): same 64-unit
grid, bevelled edge, grain, vignette and mint glow; cold stone instead of teal.

    python3 icon/proxy_logo.py icon/proxy-logo.svg
    python3 icon/proxy_logo.py icon/proxy-logo-violet.svg violet

The optional second argument picks the glow: mint (default) or violet (405 nm).
"""
import sys

CX, SPRING, R_IN, R_OUT = 32, 32, 11, 15.5
BOTTOM = 60
GATE_BOTTOM = 45  # lower edge of the portcullis: raised halfway

# Glow through the gate: core, light, mid, edge, spill on the stone.
PALETTES = {
    "mint": ("#f2fff8", "#a8f5d6", "#2f9e83", "#103d3a", "#8ff0c8"),
    "violet": ("#f5ebff", "#c79bff", "#8200c8", "#2a0a4a", "#a45cf0"),  # 405 nm
}


def stone_joints() -> str:
    """Horizontal courses with staggered vertical joints across the wall."""
    out = []
    rows = list(range(19, BOTTOM, 6))
    for i, y in enumerate(rows):
        out.append(f"M4,{y} H60")
        top = y - 6
        start = 4 + (5 if i % 2 else 0)
        for x in range(start, 60, 10):
            out.append(f"M{x},{top} V{y}")
    out.append("M4,13 V19")  # first course under the merlons
    return " ".join(out)


def voussoir_joints() -> str:
    """Radial joints of the arch stones."""
    import math

    out = []
    for k in range(1, 8):
        a = math.pi * k / 8
        c, s = math.cos(a), math.sin(a)
        out.append(
            f"M{CX - R_IN * c:.2f},{SPRING - R_IN * s:.2f} L{CX - R_OUT * c:.2f},{SPRING - R_OUT * s:.2f}"
        )
    return " ".join(out)


def blotches() -> str:
    """Seeded light/dark patches per stone block: the painted, uneven look."""
    import random

    rnd = random.Random(7)
    out = []
    for i, y in enumerate(range(13, BOTTOM, 6)):
        start = 4 + (5 if i % 2 else 0) - 10
        for x in range(start, 60, 10):
            tone = rnd.choice(["#fff", "#000", "#000"])
            op = rnd.uniform(0.05, 0.2)
            out.append(f'<rect x="{x + 0.4}" y="{y + 0.4}" width="9.2" height="5.2" fill="{tone}" opacity="{op:.2f}"/>')
    return "".join(out)


def portcullis() -> str:
    bars = []
    for x in range(22, 44, 4):
        bars.append(f'<path d="M{x},14 V{GATE_BOTTOM}"/>')
        bars.append(f'<path class="tip" d="M{x - 1.1},{GATE_BOTTOM} L{x},{GATE_BOTTOM + 3} L{x + 1.1},{GATE_BOTTOM}Z"/>')
    for y in (26, 33, 40):
        bars.append(f'<path d="M18,{y} H46"/>')
    return "".join(bars)


def build(palette: str = "mint") -> str:
    core, light, mid, edge, spill = PALETTES[palette]
    opening = f"M{CX - R_IN},{BOTTOM} V{SPRING} A{R_IN},{R_IN} 0 0 1 {CX + R_IN},{SPRING} V{BOTTOM}Z"
    ring = (
        f"M{CX - R_OUT},{BOTTOM} V{SPRING} A{R_OUT},{R_OUT} 0 0 1 {CX + R_OUT},{SPRING} V{BOTTOM}"
        f" H{CX + R_IN} V{SPRING} A{R_IN},{R_IN} 0 0 0 {CX - R_IN},{SPRING} V{BOTTOM}Z"
    )
    return TEMPLATE.format(
        opening=opening,
        ring=ring,
        joints=stone_joints(),
        vjoints=voussoir_joints(),
        portcullis=portcullis(),
        blotches=blotches(),
        r_out=R_OUT,
        key_y=SPRING - R_OUT - 0.6,
        key_b=SPRING - R_IN + 0.4,
        spring=SPRING,
        core=core,
        light=light,
        mid=mid,
        edge=edge,
        spill=spill,
    )


TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="256" height="256" role="img" aria-labelledby="t">
<title id="t">knowledge-proxy</title>
<defs>
<radialGradient id="sky" cx="0.4" cy="0.2" r="0.8">
<stop offset="0" stop-color="#6d84a3"/><stop offset="0.5" stop-color="#2b3a52"/><stop offset="1" stop-color="#0a0d14"/>
</radialGradient>
<linearGradient id="stone" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#8f95a1"/><stop offset="0.45" stop-color="#525865"/><stop offset="1" stop-color="#1c1f26"/>
</linearGradient>
<linearGradient id="arch" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#b8b2a2"/><stop offset="0.5" stop-color="#77725f"/><stop offset="1" stop-color="#36332b"/>
</linearGradient>
<radialGradient id="light" cx="0.5" cy="0.62" r="0.6">
<stop offset="0" stop-color="{core}"/><stop offset="0.3" stop-color="{light}"/>
<stop offset="0.75" stop-color="{mid}"/><stop offset="1" stop-color="{edge}"/>
</radialGradient>
<radialGradient id="spill" cx="0.5" cy="0.62" r="0.5">
<stop offset="0" stop-color="{spill}" stop-opacity="0.55"/><stop offset="1" stop-color="{spill}" stop-opacity="0"/>
</radialGradient>
<radialGradient id="vig" cx="0.5" cy="0.5" r="0.72">
<stop offset="0.55" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity="0.8"/>
</radialGradient>
<filter id="wobble" x="-5%" y="-5%" width="110%" height="110%">
<feTurbulence type="fractalNoise" baseFrequency="0.35" numOctaves="2" seed="9" result="n"/>
<feDisplacementMap in="SourceGraphic" in2="n" scale="0.6" xChannelSelector="R" yChannelSelector="G"/>
</filter>
<filter id="haze" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.2"/></filter>
<filter id="shadow" x="-20%" y="-20%" width="140%" height="140%">
<feDropShadow dx="0.6" dy="0.9" stdDeviation="0.5" flood-color="#000" flood-opacity="0.8"/>
</filter>
<filter id="grain" x="0" y="0" width="100%" height="100%">
<feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="11"/>
<feColorMatrix type="saturate" values="0"/>
</filter>
<clipPath id="ic"><rect x="2" y="2" width="60" height="60"/></clipPath>
<clipPath id="wall"><path d="M4,62 V13 H60 V62Z"/></clipPath>
<clipPath id="door"><path d="{opening}"/></clipPath>
<style>
.j {{ fill: none; stroke: #1d1f25; stroke-width: 0.55; opacity: 0.75; }}
.hl {{ fill: none; stroke: #e6e9ef; stroke-width: 0.5; opacity: 0.35; }}
.bars path {{ fill: none; stroke: #1e1a16; stroke-width: 1.8; stroke-linecap: square; }}
.bars .tip {{ fill: #2a2520; stroke: #14110e; stroke-width: 0.4; }}
</style>
</defs>
<rect width="64" height="64" fill="#000"/>
<g clip-path="url(#ic)">
<rect x="2" y="2" width="60" height="60" fill="url(#sky)"/>
<g filter="url(#wobble)">
  <path d="M4,62 V7 H12 V13 H16 V7 H24 V13 H28 V7 H36 V13 H40 V7 H48 V13 H52 V7 H60 V62Z" fill="url(#stone)" stroke="#15171c" stroke-width="0.8"/>
  <path class="hl" d="M4.6,7.6 H11.4 M16.6,7.6 H23.4 M28.6,7.6 H35.4 M40.6,7.6 H47.4 M52.6,7.6 H59.4"/>
  <g clip-path="url(#wall)">{blotches}</g>
  <path class="j" d="{joints}"/>
  <path d="{ring}" fill="url(#arch)" stroke="#15171c" stroke-width="0.8"/>
  <path class="j" d="{vjoints}"/>
  <path d="M30,{key_y} H34 L33,{key_b} H31Z" fill="url(#arch)" stroke="#15171c" stroke-width="0.6"/>
  <path d="{opening}" fill="url(#light)" stroke="#0d0f12" stroke-width="1"/>
</g>
<g clip-path="url(#door)">
  <g class="bars" filter="url(#shadow)">{portcullis}</g>
  <path d="M22,{spring} A10,10 0 0 1 42,{spring}" fill="none" stroke="#000" stroke-width="2.2" opacity="0.45" transform="translate(0 0.8)"/>
</g>
<rect x="2" y="2" width="60" height="60" fill="url(#spill)" style="mix-blend-mode:screen"/>
<ellipse cx="32" cy="61" rx="15" ry="3.2" fill="{light}" opacity="0.55" filter="url(#haze)"/>
<rect x="2" y="2" width="60" height="60" fill="url(#vig)"/>
<rect x="2" y="2" width="60" height="60" filter="url(#grain)" opacity="0.22" style="mix-blend-mode:overlay"/>
<path d="M2,2 H62 L60,4 H4 V60 L2,62Z" fill="#fff" opacity="0.22"/>
<path d="M62,62 H2 L4,60 H60 V4 L62,2Z" fill="#000" opacity="0.55"/>
</g>
<rect x="1.5" y="1.5" width="61" height="61" fill="none" stroke="#3a3a3a" stroke-width="1"/>
</svg>
"""

if __name__ == "__main__":
    with open(sys.argv[1], "w") as f:
        f.write(build(sys.argv[2] if len(sys.argv) > 2 else "mint"))
