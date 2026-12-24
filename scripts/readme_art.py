"""Draw the README pictures in .github/readme (day and evening), from the sample villa's own plan.

    cd services/api && uv run python ../../scripts/readme_art.py <font folder>

The folder holds gloock.ttf, schib.ttf and plex.ttf (Gloock, Schibsted Grotesk, IBM Plex Mono; OFL 1.1, from
github.com/google/fonts). Text becomes outlines, because a picture on GitHub cannot load fonts.
Every animation sits under prefers-reduced-motion: without it the finished picture shows.
"""
import json
import math
import re
import sys
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from shapely.geometry import box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".github" / "readme"
# apps/web/src/styles/tokens.css, solid colours only
THEMES = {
    "day": {"page": "#F2F1EE", "panel": "#F9F8F6", "hair": "#DEDCD7", "ink": "#191A1C", "ink2": "#55575C", "accent": "#A3442A", "user": "#6B86B8",
                "top": "#FFFFFF", "left": "#B5B0A6", "right": "#D3CEC4", "floor": "#F0D9C6", "grid": "#E8E6E1", "warn": "#8A5A00"},
    "eve": {"page": "#17181A", "panel": "#1F2023", "hair": "#36373A", "ink": "#F1EFEA", "ink2": "#B9B7B3", "accent": "#F0A285", "user": "#6B86B8",
                "top": "#F1EFEA", "left": "#55565B", "right": "#7D7D80", "floor": "#6A4437", "grid": "#1F2022", "warn": "#F2C46D"},
}
FONTS: dict[str, TTFont] = {}


def text(x, y, s, size, fill, font="schib", anchor="start", spacing=0.0, extra=""):
    f = FONTS[font]
    glyphs, cmap, k = f.getGlyphSet(), f.getBestCmap(), size / f["head"].unitsPerEm
    names = [cmap[ord(c)] for c in s]
    width = sum(glyphs[n].width * k + spacing for n in names) - spacing
    cx = x - {"start": 0, "middle": width / 2, "end": width}[anchor]
    pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
    for n in names:
        glyphs[n].draw(TransformPen(pen, (k, 0, 0, -k, cx, y)))
        cx += glyphs[n].width * k + spacing
    return f'<path fill="{fill}" {extra} d="{pen.getCommands()}"/>'


def pts(points):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def line(points, closed=False):
    return "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points) + ("Z" if closed else "")


def sheet(w, h, t, title, css, body):
    grid = "".join(f"M{x} 0V{h}" for x in range(40, w, 40)) + "".join(f"M0 {y}H{w}" for y in range(40, h, 40))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="{title}">
<title>{title}</title>
<style>@media (prefers-reduced-motion: no-preference) {{{css}}}</style>
<defs><clipPath id="c"><rect width="{w}" height="{h}" rx="20"/></clipPath></defs>
<g clip-path="url(#c)"><rect width="{w}" height="{h}" fill="{t['page']}"/><path d="{grid}" stroke="{t['grid']}"/>
{body}</g>
<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="19.5" fill="none" stroke="{t['hair']}"/>
</svg>
"""


# ---------- isometric walls ----------
C, S = math.cos(math.radians(30)), 0.5


class Iso:
    """mm on the ground to picture px. The plan's y axis runs away from the viewer, so the plan is not mirrored."""

    def __init__(self, ox, oy, k, depth):
        self.ox, self.oy, self.k, self.depth = ox, oy, k, depth

    def __call__(self, x, y):
        y = self.depth - y
        return self.ox + (x - y) * C * self.k, self.oy + (x + y) * S * self.k

    def prism(self, r, h, t, delay=0.0):
        """A wall with its two visible faces. Faces are skewed rects, so scaleY alone raises them."""
        x0, y0, x1, y1 = r
        style = f'style="animation-delay:{delay:.2f}s"'
        (ax, ay), (bx, by) = self(x0, y0), self(x1, y0)
        lw, rw = (x1 - x0) * C * self.k, (y1 - y0) * C * self.k
        face = ('<g transform="translate({:.1f} {:.1f}) skewY({})"><rect class="rise" {} y="{:.1f}" width="{:.1f}" height="{:.1f}" '
                'fill="{}" stroke="{}" stroke-width=".5"/></g>')
        top = pts([self(x0, y0), self(x1, y0), self(x1, y1), self(x0, y1)])
        return (face.format(ax, ay, 30, style, -h, lw, h, t["left"], t["left"])
                + face.format(bx, by, -30, style, -h, rw, h, t["right"], t["right"])
                + f'<g transform="translate(0 {-h:.1f})"><polygon class="lift" {style} points="{top}" fill="{t["top"]}" stroke="{t["top"]}" stroke-width=".5"/></g>')


def back_to_front(rects):
    """Painter's order for rectangles that do not overlap: high y and low x are farther away."""
    left, out = list(rects), []
    while left:
        for a in left:
            if not any(b is not a and (b[1] >= a[3] or b[2] <= a[0]) and not (a[1] >= b[3] or a[2] <= b[0]) for b in left):
                break
        else:
            raise ValueError("walls overlap: no drawing order")
        left.remove(a)
        out.append(a)
    return out


def villa():
    """Rooms, door gaps and wall rectangles from the landing page's plan data."""
    src = (ROOT / "apps/web/src/landing/data/hero/plan.js").read_text(encoding="utf8")
    plan = json.JSONDecoder().raw_decode(src[src.index("{"):])[0]
    rooms = [(min(x for x, _ in r["polygon"]), min(y for _, y in r["polygon"]), max(x for x, _ in r["polygon"]), max(y for _, y in r["polygon"]))
             for r in plan["rooms"]]
    half = min(r[0] for r in rooms)
    w, d = max(r[2] for r in rooms) + half, max(r[3] for r in rooms) + half
    gaps = []
    for o in plan["openings"]:
        (ax, ay), (bx, by) = o["start"], o["end"]
        gaps.append((ax, ay - half, bx, by + half) if ay == by else (ax - half, ay, bx + half, by))
    solid = box(-half, -half, w + half, d + half).difference(unary_union([box(*r) for r in rooms + gaps]))
    xs = sorted({v for r in rooms + gaps for v in (r[0], r[2])} | {-half, w + half})
    ys = sorted({v for r in rooms + gaps for v in (r[1], r[3])} | {-half, d + half})
    runs = []
    for y0, y1 in pairwise(ys):
        start = None
        for x0, x1 in [*pairwise(xs), (xs[-1], xs[-1] + 1)]:
            inside = solid.contains(box(x0, y0, x1, y1).centroid)
            if inside and start is None:
                start = x0
            elif not inside and start is not None:
                below = next((r for r in runs if (r[0], r[2], r[3]) == (start, x0, y0)), None)
                if below:
                    runs.remove(below)
                runs.append((start, below[1] if below else y0, x0, y1))
                start = None
    assert abs(sum((r[2] - r[0]) * (r[3] - r[1]) for r in runs) - solid.area) < 1, "wall rectangles do not add up to the plan"
    return rooms, plan["openings"], solid, runs, w, d


def wordmark(t, x, y, scale):
    letters = ["M0 0V100", "M0 0H62", "M0 50H50", "M0 100H62", "M120 0V100", "M120 100H80V76A40 40 0 0 1 120 36", "M140 36V100",
               "M133 16A7 7 0 0 1 147 16Z", "M160 100V28A20 20 0 0 1 180 8H188", "M148 36H176", "M200 68H264A32 32 0 1 0 256.5 88.6",
               "M278 36H334", "M278 36L310 86", "M334 36L290 128", "M346 68H410A32 32 0 1 0 402.5 88.6"]
    ticks = ["M58 4L66 -4", "M46 54L54 46", "M58 104L66 96", "M145 39L151 33", "M173 39L179 33", "M286 132L294 124"]
    drawn = "".join(f'<path class="pen" style="animation-delay:{.3 + i * .07:.2f}s" pathLength="1" d="{d}"/>' for i, d in enumerate(letters + ticks))
    return f"""<g transform="translate({x} {y}) scale({scale})"><defs><linearGradient id="f"><stop stop-color="{t['accent']}" stop-opacity=".15"/><stop offset="1" stop-color="{t['accent']}" stop-opacity=".9"/></linearGradient></defs>
<svg x="-196" y="-8" width="144" height="144" viewBox="81 645 254 254"><g class="in" stroke="{t['ink']}" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" fill="none"><path d="M166 751L196 762V832L166 841Z" fill="{t['ink']}" fill-opacity=".45" stroke="none"/><path d="M281 668V834M127 736L196 762V832M166 751V841"/><path d="M91 713L232 649L281 668L109 743V860L91 857Z" fill="{t['ink']}"/><path d="M109 852L166 835V842L110 861Z" fill="{t['ink']}" stroke="none"/><path d="M110 862L197 832L325 852L223 895Z" fill="url(#f)"/><circle cx="238" cy="776" r="14" fill="{t['accent']}" stroke="none"/></g></svg>
<path d="M-34 -2V130" stroke="{t['ink']}" stroke-opacity=".3" stroke-width="1.5"/><g fill="none" stroke="{t['ink']}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">{drawn}</g></g>"""


def banner(t):
    W, H, T = 1200, 520, 18
    rooms, doors, solid, runs, w, d = villa()
    iso = Iso(806, 92, 0.0248, d)
    height = 1900 * iso.k  # cut below the door heads, so every door is a clean gap
    glow = "".join(f'<polygon class="glow" style="animation-delay:{i * .12:.2f}s" points="{pts([iso(r[0], r[1]), iso(r[2], r[1]), iso(r[2], r[3]), iso(r[0], r[3])])}" fill="{t["floor"]}"/>'
                   for i, r in enumerate(rooms))
    rings = [ring for g in getattr(solid, "geoms", [solid]) for ring in (g.exterior, *g.interiors)]
    rings.sort(key=lambda r: -r.length)
    plan = "".join(f'<path class="trace" style="animation-delay:{i * .16:.2f}s" pathLength="1" d="{line([iso(*p) for p in r.coords[:-1]], True)}"/>' for i, r in enumerate(rings))
    swings = ""
    for o in doors:
        (ax, ay), (bx, by) = o["start"], o["end"]
        n = math.hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / n, (by - ay) / n
        vx, vy = (0, 1) if o["toward"] == "+y" else (1, 0)
        arc = [iso(ax + n * (ux * math.cos(a) + vx * math.sin(a)), ay + n * (uy * math.cos(a) + vy * math.sin(a))) for a in (i * math.pi / 16 for i in range(9))]
        swings += f'<path class="swing" pathLength="1" d="{line(arc)}L{iso(ax, ay)[0]:.1f} {iso(ax, ay)[1]:.1f}"/>'
    walls = "".join(iso.prism(r, height, t, (r[0] - r[1] + d) / (w + d) * .9) for r in back_to_front(runs))

    def dim(a, b, out, label, skew):
        p, q = (iso(a[0] + out[0], a[1] + out[1]), iso(b[0] + out[0], b[1] + out[1]))
        ends = "".join(f"M{x - 4:.1f} {y + 4:.1f}L{x + 4:.1f} {y - 4:.1f}" for x, y in (p, q))
        mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
        return (f'<g class="dim"><path d="{line([p, q])}{ends}" stroke="{t["ink2"]}" fill="none"/><g transform="translate({mx:.1f} {my:.1f}) skewY({skew})">'
                + text(0, 21, label, 15, t["ink2"], "plex", "middle") + "</g></g>")

    # the pen follows the first outline at the same speed as its line
    pen_path = line([iso(*p) for p in rings[0].coords])
    pen = (f'<circle class="dot" opacity="0" r="5" fill="{t["accent"]}"><animateMotion dur="{T}s" repeatCount="indefinite" calcMode="linear" '
           f'keyTimes="0;.02;.16;1" keyPoints="0;0;1;1" path="{pen_path}"/></circle>')
    css = f"""
.pen{{stroke-dasharray:1 2;animation:pen 1.1s cubic-bezier(.65,0,.35,1) both}}
@keyframes pen{{0%{{stroke-dashoffset:1.02}}to{{stroke-dashoffset:0}}}}
.in{{animation:in 1.2s cubic-bezier(.16,1,.3,1) both}}
@keyframes in{{0%{{opacity:0}}}}
.trace,.swing,.dim,.rise,.lift,.glow,.dot{{animation:{T}s linear infinite both}}
.trace{{stroke-dasharray:1 2;animation-name:trace}}
@keyframes trace{{0%,2%{{stroke-dashoffset:1.01;opacity:1;stroke:{t['accent']}}}16%{{stroke-dashoffset:0;stroke:{t['accent']}}}24%,94%{{stroke-dashoffset:0;opacity:1;stroke:{t['ink2']}}}98%,to{{stroke-dashoffset:0;opacity:0;stroke:{t['ink2']}}}}}
.swing{{stroke-dasharray:1 2;animation-name:swing}}
@keyframes swing{{0%,17%{{stroke-dashoffset:1.01;opacity:1}}24%,94%{{stroke-dashoffset:0;opacity:1}}98%,to{{stroke-dashoffset:0;opacity:0}}}}
.dim{{animation-name:dim}}
@keyframes dim{{0%,20%{{opacity:0}}25%,94%{{opacity:1}}98%,to{{opacity:0}}}}
.rise{{animation-name:rise;animation-timing-function:cubic-bezier(.65,0,.35,1)}}
@keyframes rise{{0%,28%{{transform:scaleY(0);opacity:0}}28.1%{{transform:scaleY(0);opacity:1}}38%,84%{{transform:none;opacity:1}}91.9%{{transform:scaleY(0);opacity:1}}92%,to{{transform:scaleY(0);opacity:0}}}}
.lift{{animation-name:lift;animation-timing-function:cubic-bezier(.65,0,.35,1)}}
@keyframes lift{{0%,28%{{transform:translateY({height:.1f}px);opacity:0}}28.1%{{transform:translateY({height:.1f}px);opacity:1}}38%,84%{{transform:none;opacity:1}}91.9%{{transform:translateY({height:.1f}px);opacity:1}}92%,to{{transform:translateY({height:.1f}px);opacity:0}}}}
.glow{{animation-name:glow}}
@keyframes glow{{0%,42%{{opacity:0}}50%,80%{{opacity:1}}86%,to{{opacity:0}}}}
.dot{{animation-name:dot}}
@keyframes dot{{0%,1.5%{{opacity:0}}2.5%,15%{{opacity:1}}17%,to{{opacity:0}}}}"""
    body = f"""{glow}<g fill="none" stroke="{t['ink2']}" stroke-width="1.4" stroke-linejoin="round">{plan}<g stroke-width="1.1" stroke="{t['ink2']}">{swings}</g></g>
{walls}{dim((0, 0), (w, 0), (0, -1000), f"{w / 1000:.1f} m", 30)}{dim((w, 0), (w, d), (1000, 0), f"{d / 1000:.1f} m", -30)}{pen}
{wordmark(t, 178, 122, .62)}
{text(56, 288, "See your home", 52, t['ink'], "gloock")}{text(56, 344, "before it’s built.", 52, t['ink'], "gloock")}
{text(57, 390, "Floor plans become 3D homes you can walk", 18, t['ink2'])}{text(57, 415, "through, and every size says where it came from.", 18, t['ink2'])}"""
    return sheet(W, H, t, "Edifeye. See your home before it’s built. The sample villa’s floor plan draws itself, then its walls rise.", css, body)


def pipeline(t):
    W, H, T = 1200, 330, 10
    steps = [("Drawing", "DXF, DWG, PDF, IFC", "or a picture"), ("Read", "Walls, rooms, doors.", "The rest is listed."),
             ("Model", "Every size keeps", "its source."), ("Build", "Solid walls, floors,", "stairs and roofs."), ("Walk", "View it, or export", "GLB, OBJ, IFC.")]
    ink, ink2, acc = t["ink"], t["ink2"], t["accent"]
    # one room, 140 x 96, wall 9, door gap in the bottom wall: the same room at every step
    outer = "M89 96H140V0H0V96H55"
    inner = "M89 87H131V9H9V87H55"
    jambs = "M55 87V96M89 87V96"
    solid = "M89 96H140V0H0V96H55V87H9V9H131V87H89Z"
    arc = "M55 87V53A34 34 0 0 1 89 87"
    iso = Iso(70, -4, 0.0151, 4600)
    room = [(0, 4400, 6000, 4600), (0, 200, 200, 4400), (5800, 200, 6000, 4400), (0, 0, 2400, 200), (3600, 0, 6000, 200)]
    floor = pts([iso(0, 0), iso(6000, 0), iso(6000, 4600), iso(0, 4600)])
    art = [
        f'<path d="{outer}{inner}{jambs}" fill="none" stroke="{ink}" stroke-width="1.4"/><path d="{arc}" fill="none" stroke="{ink2}"/><path d="M96 24h20v20h-20zM96 24l20 20M116 24l-20 20" fill="none" stroke="{ink2}"/>',
        f'<path d="{solid}" fill="{acc}" fill-opacity=".85"/><path d="{arc}" fill="none" stroke="{acc}" stroke-width="1.4"/><path d="M96 24h20v20h-20zM96 24l20 20M116 24l-20 20" fill="none" stroke="{ink2}" opacity=".45"/><circle cx="106" cy="34" r="19" fill="none" stroke="{t["warn"]}" stroke-width="1.6" stroke-dasharray="4 4"/>',
        f'<path d="{solid}" fill="none" stroke="{ink}" stroke-width="1.4"/><path d="M0 -14H140M0 -19V-9M140 -19V-9" stroke="{acc}" stroke-width="2"/><path d="M55 108H89" stroke="{ink2}" stroke-width="2.4" stroke-dasharray="2.4 3"/><path d="M154 0V96M149 0H159M149 96H159" stroke="{acc}" stroke-width="2"/>'
        + text(70, 45, "23.5 m²", 17, ink, "plex", "middle"),
        f'<g transform="translate(5 24)"><polygon points="{floor}" fill="{t["floor"]}"/>' + "".join(iso.prism(r, 34, t) for r in back_to_front(room)) + "</g>",
        f'<path d="M0 0H140V96H0Z" fill="{t["panel"]}"/><path d="M0 96L38 70H102L140 96Z" fill="{t["floor"]}"/><path d="M0 0L38 22V70L0 96Z" fill="{t["left"]}"/><path d="M140 0L102 22V70L140 96Z" fill="{t["right"]}"/><path d="M38 22H102V70H38Z" fill="{t["top"]}"/><path d="M61 70V36H79V70Z" fill="{acc}"/><path d="M0 0H140V96H0Z" fill="none" stroke="{ink2}"/>',
    ]
    body = f'<path d="M120 208H1080" stroke="{t["hair"]}" stroke-width="2"/>'
    for i, (name, a, b) in enumerate(steps):
        cx = 120 + 240 * i
        style = f'style="animation-delay:{i * 1.6:.1f}s"'
        body += f'<g class="step" {style}><g transform="translate({cx - 70} 62)">{art[i]}</g></g><circle cx="{cx}" cy="208" r="6" fill="{t["page"]}" stroke="{ink2}" stroke-width="2"/><circle class="on" {style} cx="{cx}" cy="208" r="6" fill="{acc}"/>'
        body += text(cx, 252, name, 28, ink, "gloock", "middle") + text(cx, 281, a, 17, ink2, "schib", "middle") + text(cx, 303, b, 17, ink2, "schib", "middle")
    body += f'<circle class="go" opacity="0" cy="208" cx="120" r="4" fill="{acc}"/>'
    css = f"""
.step{{animation:step {T}s ease-in-out infinite both}}
@keyframes step{{0%{{opacity:.75}}6%,22%{{opacity:1}}34%,to{{opacity:.75}}}}
.on{{animation:on {T}s ease-in-out infinite both}}
@keyframes on{{0%{{opacity:0}}4%,16%{{opacity:1}}30%,to{{opacity:0}}}}
.go{{animation:go {T}s cubic-bezier(.65,0,.35,1) infinite both}}
@keyframes go{{0%,2%{{transform:none;opacity:1}}16%,18%{{transform:translateX(240px)}}32%,34%{{transform:translateX(480px)}}48%,50%{{transform:translateX(720px)}}64%{{transform:translateX(960px);opacity:1}}70%,to{{transform:translateX(960px);opacity:0}}}}"""
    return sheet(W, H, t, "Drawing, read, model, build, walk: one room at each step from floor plan to 3D.", css, body)


def provenance(t):
    src = (ROOT / "apps/web/src/landing/data/hero/plan.js").read_text(encoding="utf8")
    counts = json.loads(re.search(r'"provenance":(\{[^}]*\})', src)[1])
    rows = [("source_extracted", "From your plan"), ("user_provided", "Set by you"), ("defaulted", "Typical value"), ("inferred", "Worked out")]
    assert set(counts) == {r[0] for r in rows}, "provenance kinds changed"
    W, H, x, gap = 1200, 226, 56, 10
    total = sum(counts.values())
    scale = (W - 2 * x - 3 * gap) / total
    fills = {"source_extracted": t["accent"], "user_provided": t["user"], "defaulted": "url(#dash)", "inferred": "url(#dots)"}
    body = (f'<defs><pattern id="dash" width="14" height="22" patternUnits="userSpaceOnUse"><rect width="9" height="22" fill="{t["ink2"]}"/></pattern>'
            f'<pattern id="dots" width="7" height="22" patternUnits="userSpaceOnUse"><rect width="3.5" height="22" fill="{t["ink2"]}"/></pattern></defs>')
    body += text(x, 60, f"{total} values in the sample villa, by where they came from", 19, t["ink2"])
    for i, (key, label) in enumerate(rows):
        w = counts[key] * scale
        body += (f'<g transform="translate({x:.1f} 92)"><rect class="bar" style="animation-delay:{.3 + i * .25:.2f}s" width="{w:.1f}" height="22" rx="5" fill="{fills[key]}"/></g>'
                 + text(x, 162, str(counts[key]), 40, t["ink"], "gloock") + text(x, 194, label, 19, t["ink2"]))
        x += w + gap
    css = """
.bar{animation:bar .9s cubic-bezier(.16,1,.3,1) both}
@keyframes bar{0%{transform:scaleX(0)}}"""
    label = ", ".join(f"{r[1].lower()} {counts[r[0]]}" for r in rows)
    return sheet(W, H, t, f"Values in the sample villa: {label}.", css, body)


def system(t):
    W, H = 1200, 400
    ink, ink2, acc = t["ink"], t["ink2"], t["accent"]

    def node(x, y, w, h, name, lines, strong=False):
        s = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{t["panel"]}" stroke="{acc if strong else t["hair"]}" stroke-width="1.5"/>'
        s += text(x + 24, y + 42, name, 26, ink, "gloock")
        return s + "".join(text(x + 24, y + 71 + 24 * i, l, 16, ink2) for i, l in enumerate(lines))

    links = ["M316 200H440", "M740 200H800V118H864", "M740 200H800V282H864", "M590 268V318"]
    body = f'<g fill="none" stroke="{ink2}" stroke-width="1.5">' + "".join(f'<path d="{p}"/>' for p in links) + "</g>"
    for i, p in enumerate(links):
        body += (f'<circle class="go" opacity="0" r="4.5" fill="{acc}"><animateMotion dur="3.6s" begin="{i * .5}s" repeatCount="indefinite" '
                 f'calcMode="spline" keyTimes="0;.5;1" keyPoints="0;1;0" keySplines=".65 0 .35 1;.65 0 .35 1" path="{p}"/></circle>')
    body += node(56, 132, 260, 136, "Web app", ["Next.js and Three.js", "Shows the model, holds", "no geometry rules"])
    body += node(440, 132, 300, 136, "API", ["FastAPI", "Accounts, projects, sharing", "Jobs in one process"])
    body += node(864, 40, 280, 156, "Engine", ["Python, ezdxf, shapely", "All reading and geometry", "PDF and IFC files open in", "a limited child process"], True)
    body += node(864, 220, 280, 124, "Data folder", ["Uploads, models, reports", "GLB files and exports"])
    body += f'<rect x="440" y="318" width="300" height="56" rx="14" fill="{t["panel"]}" stroke="{t["hair"]}" stroke-width="1.5"/>' + text(464, 354, "PostgreSQL", 24, ink, "gloock")
    body += text(378, 188, "/api", 16, ink2, "plex", "middle")
    css = """
.go{animation:go .6s 1s both}
@keyframes go{0%{opacity:0}to{opacity:1}}"""
    return sheet(W, H, t, "The web app calls the API. The API runs the engine and stores its data in PostgreSQL and a data folder.", css, body)


def main():
    for name in ("gloock", "schib", "plex"):
        FONTS[name] = TTFont(Path(sys.argv[1]) / f"{name}.ttf")
    OUT.mkdir(parents=True, exist_ok=True)
    for draw in (banner, pipeline, provenance, system):
        for theme, t in THEMES.items():
            svg = draw(t)
            ElementTree.fromstring(svg)  # a broken file shows as a broken picture on GitHub
            (OUT / f"{draw.__name__}-{theme}.svg").write_text(svg, encoding="utf8", newline="\n")
            # browsers do not pass reduced motion on to an SVG in <img>, so the README picks this copy with <source media>
            still = re.sub(r"<style>.*?</style>|<animateMotion.*?/>", "", svg, flags=re.DOTALL)
            (OUT / f"{draw.__name__}-{theme}-still.svg").write_text(still, encoding="utf8", newline="\n")


if __name__ == "__main__":
    main()
