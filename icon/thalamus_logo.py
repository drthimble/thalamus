"""Thalamus logo, Vanilla-WoW style: a painted brain with a glowing thalamus.

The thalamus is the brain's relay: it routes signals to the right area and
gates what passes, as the proxy does for memory sources. Sister icon of Spine's
(spine/icon/spine_logo.py): same 64-unit grid, bevelled edge,
grain, vignette and mint or 405 nm violet glow.

Painterly instead of exact: the gyri are seeded meandering brush strokes (dark
furrow plus offset highlight), edges are displaced, the whole art is softened
like an upscaled 64 px texture.

    python3 icon/thalamus_logo.py src/thalamus/interfaces/web/static/thalamus-logo.svg
    python3 icon/thalamus_logo.py thalamus-logo-violet.svg violet

The optional second argument picks the glow: mint (default) or violet (405 nm).
Only the mint logo is kept in the repo; make the violet one when you need it.
"""
import math
import random
import sys

CEREBRUM = (
    "M8,36 C4,25 11,11 26,8 C39,5 54,11 57,24 C60,32 57,39 50,41 "
    "C46,42.5 42,41.5 38.5,42 C34,47 25,48 19,45 C13,43.5 10,40.5 8,36 Z"
)
CORE = (35.0, 33.0)

# Field (centre, middle), smoke (low left, high right, behind the brain),
# core (white, light, deep), rays.
PALETTES = {
    "violet": {"bg0": "#4b2f73", "bg1": "#1f1436", "sm1": "#6b2a7a", "sm2": "#3a2a8a", "sm3": "#9a4cff",
               "c0": "#fbf4ff", "c1": "#d2a6ff", "c2": "#8200c8", "ray": "#e8d2ff"},
    "mint": {"bg0": "#2c6a62", "bg1": "#0f2a2c", "sm1": "#1f5a55", "sm2": "#2a4a6a", "sm3": "#3fd8a8",
             "c0": "#f2fff8", "c1": "#a8f5d6", "c2": "#2f9e83", "ray": "#c8ffe4"},
}


def inside(x: float, y: float) -> bool:
    """Rough ellipse test for the cerebrum, enough to seed strokes."""
    return ((x - 32.5) / 25) ** 2 + ((y - 26) / 19) ** 2 < 1


def meanders(rnd: random.Random, n: int) -> list[str]:
    paths = []
    while len(paths) < n:
        x, y = rnd.uniform(8, 57), rnd.uniform(8, 46)
        if not inside(x, y):
            continue
        a = rnd.uniform(0, 2 * math.pi)
        d = f"M{x:.1f},{y:.1f}"
        for _ in range(rnd.randint(3, 5)):
            a += rnd.uniform(-1.6, 1.6)
            step = rnd.uniform(2.2, 3.6)
            cx, cy = x + math.cos(a) * step * 0.6, y + math.sin(a) * step * 0.6
            a += rnd.uniform(-1.2, 1.2)
            x, y = cx + math.cos(a) * step * 0.6, cy + math.sin(a) * step * 0.6
            d += f" Q{cx:.1f},{cy:.1f} {x:.1f},{y:.1f}"
        paths.append(d)
    return paths


def build(palette: str = "mint") -> str:
    rnd = random.Random(21)
    furrows = meanders(rnd, 34)
    dark = "".join(
        f'<path d="{d}" stroke-width="{rnd.uniform(0.9, 1.6):.2f}" opacity="{rnd.uniform(0.6, 0.95):.2f}"/>'
        for d in furrows
    )
    light = "".join(
        f'<path d="{d}" stroke-width="{rnd.uniform(0.6, 1.1):.2f}" opacity="{rnd.uniform(0.25, 0.55):.2f}"/>'
        for d in furrows
    )
    cx, cy = CORE
    rays = []
    for ex, ey in [(12, 24), (20, 13), (36, 9), (49, 14), (56, 26), (11, 35), (48, 37)]:
        mx = (cx + ex) / 2 + rnd.uniform(-3, 3)
        my = (cy + ey) / 2 + rnd.uniform(-3, 3)
        rays.append(f"M{cx:.1f},{cy:.1f} Q{mx:.1f},{my:.1f} {ex},{ey}")
    ray_d = " ".join(rays)
    return TEMPLATE.format(cerebrum=CEREBRUM, dark=dark, light=light, rays=ray_d, **PALETTES[palette])


TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="256" height="256" role="img" aria-labelledby="t">
<title id="t">Thalamus</title>
<defs>
<radialGradient id="bg" cx="0.5" cy="0.45" r="0.75">
<stop offset="0" stop-color="{bg0}"/><stop offset="0.45" stop-color="{bg1}"/><stop offset="1" stop-color="#050308"/>
</radialGradient>
<linearGradient id="flesh" x1="0.1" y1="0" x2="0.9" y2="1">
<stop offset="0" stop-color="#f2b9ae"/><stop offset="0.3" stop-color="#c97a82"/>
<stop offset="0.65" stop-color="#7c3550"/><stop offset="1" stop-color="#2a0c1c"/>
</linearGradient>
<radialGradient id="shade" cx="0.3" cy="0.2" r="0.95">
<stop offset="0" stop-color="#fff" stop-opacity="0.25"/><stop offset="0.45" stop-color="#000" stop-opacity="0"/>
<stop offset="1" stop-color="#000" stop-opacity="0.7"/>
</radialGradient>
<radialGradient id="core" cx="0.5" cy="0.5" r="0.5">
<stop offset="0" stop-color="{c0}"/><stop offset="0.25" stop-color="{c1}"/>
<stop offset="0.6" stop-color="{c2}" stop-opacity="0.75"/><stop offset="1" stop-color="{c2}" stop-opacity="0"/>
</radialGradient>
<radialGradient id="vig" cx="0.5" cy="0.5" r="0.72">
<stop offset="0.5" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity="0.85"/>
</radialGradient>
<filter id="lumpy" x="-10%" y="-10%" width="120%" height="120%">
<feTurbulence type="fractalNoise" baseFrequency="0.22" numOctaves="3" seed="3" result="n"/>
<feDisplacementMap in="SourceGraphic" in2="n" scale="2.4" xChannelSelector="R" yChannelSelector="G"/>
</filter>
<filter id="brush" x="-10%" y="-10%" width="120%" height="120%">
<feTurbulence type="fractalNoise" baseFrequency="0.6" numOctaves="2" seed="8" result="n"/>
<feDisplacementMap in="SourceGraphic" in2="n" scale="1.2" xChannelSelector="R" yChannelSelector="G" result="d"/>
<feGaussianBlur in="d" stdDeviation="0.25"/>
</filter>
<filter id="energy" x="-30%" y="-30%" width="160%" height="160%">
<feTurbulence type="fractalNoise" baseFrequency="0.5" numOctaves="2" seed="5" result="n"/>
<feDisplacementMap in="SourceGraphic" in2="n" scale="2" xChannelSelector="R" yChannelSelector="G" result="d"/>
<feGaussianBlur in="d" stdDeviation="0.9" result="b"/>
<feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="d"/></feMerge>
</filter>
<filter id="haze" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3"/></filter>
<filter id="drop" x="-20%" y="-20%" width="140%" height="140%">
<feDropShadow dx="1" dy="1.5" stdDeviation="1.2" flood-color="#000" flood-opacity="0.85"/>
</filter>
<filter id="soft"><feGaussianBlur stdDeviation="0.3"/></filter>
<filter id="grain" x="0" y="0" width="100%" height="100%">
<feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="11"/>
<feColorMatrix type="saturate" values="0"/>
</filter>
<clipPath id="ic"><rect x="2" y="2" width="60" height="60"/></clipPath>
<clipPath id="cb"><path d="{cerebrum}"/></clipPath>
</defs>
<rect width="64" height="64" fill="#000"/>
<g clip-path="url(#ic)">
<g filter="url(#soft)">
<rect x="2" y="2" width="60" height="60" fill="url(#bg)"/>
<g filter="url(#haze)" opacity="0.6">
  <ellipse cx="18" cy="52" rx="14" ry="6" fill="{sm1}"/>
  <ellipse cx="52" cy="10" rx="10" ry="5" fill="{sm2}"/>
  <ellipse cx="34" cy="28" rx="24" ry="19" fill="{sm3}" opacity="0.6"/>
</g>

<g filter="url(#drop)">
<g filter="url(#lumpy)">
  <path d="M33,38 C34,46 37,54 40,64 L47,64 C43,54 41.5,46 40.5,38 Z" fill="#6a3446" stroke="#12050b" stroke-width="1.4"/>
  <ellipse cx="49" cy="44.5" rx="8.2" ry="5.6" fill="url(#flesh)" stroke="#12050b" stroke-width="1.4"/>
  <path d="{cerebrum}" fill="url(#flesh)" stroke="#12050b" stroke-width="1.6"/>
</g>
</g>
<g filter="url(#lumpy)"><g clip-path="url(#cb)">
  <g filter="url(#brush)" fill="none" stroke-linecap="round">
    <g stroke="#ffd9cf" transform="translate(-0.7 -0.7)">{light}</g>
    <g stroke="#2a0a18">{dark}</g>
  </g>
  <rect x="2" y="2" width="60" height="60" fill="url(#shade)"/>
</g></g>
<g filter="url(#brush)" fill="none" stroke="#2a0a18" stroke-linecap="round" opacity="0.8">
  <path d="M41.5,43 Q48,41 55.5,43.2 M40.5,46 Q48,44.2 56.5,46.2" stroke-width="1"/>
</g>

<circle cx="35" cy="33" r="14" fill="url(#core)" style="mix-blend-mode:screen"/>
<path d="{rays}" fill="none" stroke="{ray}" stroke-width="1" stroke-linecap="round" filter="url(#energy)" opacity="0.85"/>
<g filter="url(#energy)" fill="{c0}">
  <ellipse cx="33.3" cy="33" rx="2.4" ry="3.3" transform="rotate(-20 33.3 33)"/>
  <ellipse cx="36.9" cy="33" rx="2.4" ry="3.3" transform="rotate(20 36.9 33)"/>
</g>
</g>

<rect x="2" y="2" width="60" height="60" fill="url(#vig)"/>
<rect x="2" y="2" width="60" height="60" filter="url(#grain)" opacity="0.3" style="mix-blend-mode:overlay"/>
<path d="M2,2 H62 L60,4 H4 V60 L2,62Z" fill="#fff" opacity="0.22"/>
<path d="M62,62 H2 L4,60 H60 V4 L62,2Z" fill="#000" opacity="0.55"/>
</g>
<rect x="1.5" y="1.5" width="61" height="61" fill="none" stroke="#3a3a3a" stroke-width="1"/>
</svg>
"""

if __name__ == "__main__":
    with open(sys.argv[1], "w") as f:
        f.write(build(sys.argv[2] if len(sys.argv) > 2 else "mint"))
