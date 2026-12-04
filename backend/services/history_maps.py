"""Accurate maps for Ages of India (plan section 6): Natural Earth data (public domain, storage/geo) and real
coordinates for every place (GAZETTEER — each entry checked), drawn on the CPU as a printed-atlas map. Never AI-drawn:
a generated map invents coastlines and puts cities in the wrong places.

render(view, places, routes, title, out, subtitle="")
  view    {"center": [lon, lat], "span_km": 900} or {"bbox": [lon0, lat0, lon1, lat1]} — framed to 16:9, widened to
          fit every place and to at least MIN_KM across (one dot on blank paper told the viewer nothing)
  places  [{"name": "Hampi", "kind": "capital|city|battle|site", "label": "Vijayanagara"}] (coords from the gazetteer)
          or with explicit "lon"/"lat". The map always prints the place's real name; a label is shown only when it is
          itself a verified alias or a short descriptive line (role words like "Sultanate", "Target", "The Border"
          are dropped — owner 2026-11-22: "the maps … not of professional grade"). A "… River" place is not a dot:
          its river is named along its course.
  routes  [{"from": "Bijapur", "to": "Talikota", "curve": 0.2}]
Drawn: shaded relief (SR_HR) on land, water lining along coasts, 10 m coastline, rivers by rank and named along
their course, seas and physical regions (Deccan Plateau, Western Ghats…) named, graticule, title cartouche, scale
bar, north arrow, locator inset of the subcontinent, neat line. No modern borders (anachronistic)."""
import json
import math
import random
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

GEO = Path(__file__).resolve().parents[2] / "storage" / "geo"
FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
W, H = 1920, 1080
MIN_KM = 650

SEA = (168, 186, 184)
SEA_DEEP = (139, 162, 164)
SEA_PALE = (214, 222, 214)
LAND = (232, 219, 188)
LAND_HI = (240, 226, 190)
PAPER = (241, 232, 208)
COAST = (82, 66, 46)
RIVER = (62, 112, 150)
RIVER_INK = (52, 88, 110)
SEA_INK = (66, 92, 104)
REGION_INK = (120, 96, 66)
INK = (44, 32, 22)
INK_SOFT = (96, 76, 56)
RED = (156, 34, 22)
CTX_INK = (118, 104, 88)
CONTEXT_PLACES = 5
CONTEXT_SKIP = {"Magadha"}   # a region, not a town: never a dot

# lon, lat (decimal degrees, WGS84) — verified against Wikipedia/Wikidata coordinates, 2026-11-21
GAZETTEER = {
    "Hampi": (76.460, 15.335), "Vijayanagara": (76.460, 15.335), "Talikota": (76.313, 16.473),
    "Bijapur": (75.710, 16.830), "Ahmadnagar": (74.740, 19.095), "Golconda": (78.401, 17.383),
    "Bidar": (77.518, 17.913), "Raichur": (77.356, 16.203), "Penukonda": (77.596, 14.084), "Goa": (73.828, 15.491),
    "Chandragiri": (79.316, 13.586), "Vellore": (79.133, 12.917), "Krishna River": (76.95, 16.25),
    "Tungabhadra River": (76.45, 15.45), "Delhi": (77.209, 28.614), "Guwahati": (91.736, 26.144),
    "Saraighat": (91.700, 26.170), "Thanjavur": (79.137, 10.787), "Gangaikondacholapuram": (79.449, 11.206),
    "Kadaram (Kedah)": (100.36, 5.85), "Palembang": (104.756, -2.976), "Ullal": (74.860, 12.806),
    "Mangalore": (74.856, 12.914), "Nalanda": (85.444, 25.137), "Pataliputra (Patna)": (85.138, 25.594),
    "Colachel": (77.256, 8.178), "Padmanabhapuram": (77.330, 8.250), "Roopkund": (79.731, 30.262),
    "Maheshwar": (75.588, 22.176), "Indore": (75.857, 22.720), "Panipat": (76.968, 29.391), "Pune": (73.856, 18.520),
    "Kabul": (69.178, 34.556), "Taxila": (72.787, 33.746), "Magadha": (85.5, 25.0),
}


# ---- data -------------------------------------------------------------------------------------------------------
def _load(name: str) -> dict:
    return json.loads((GEO / f"{name}.geojson").read_text())


@lru_cache(maxsize=1)
def _layers():
    land = _load("ne_50m_land")
    rivers = _load("ne_10m_rivers_lake_centerlines")
    lakes = _load("ne_50m_lakes")
    return land, rivers, lakes


@lru_cache(maxsize=1)
def _detail():
    """10 m coastline, seas and physical regions for South / Southeast Asia (40-130°E, 20°S-50°N), Natural Earth."""
    def opt(name):
        p = GEO / f"{name}.geojson"
        return json.loads(p.read_text()) if p.exists() else {"features": []}
    return opt("ne_10m_land_asia"), opt("ne_10m_geography_marine_polys_asia"), opt("ne_10m_geography_regions_polys_asia")


@lru_cache(maxsize=1)
def _relief():
    """Natural Earth SR_HR shaded relief (public domain, 1 arc-minute) cropped to the Asia box; None when missing."""
    p, meta = GEO / "sr_hr_asia.png", GEO / "sr_hr_asia.json"
    if not (p.exists() and meta.exists()):
        return None
    Image.MAX_IMAGE_PIXELS = None
    return Image.open(p).convert("L"), json.loads(meta.read_text())["bbox"]


def _rings(geom: dict) -> list:
    t, c = geom["type"], geom["coordinates"]
    if t == "Polygon":
        return c
    if t == "MultiPolygon":
        return [r for poly in c for r in poly]
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return c
    return []


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()


# ---- framing ----------------------------------------------------------------------------------------------------
def frame(view: dict) -> tuple:
    """(lon0, lat0, lon1, lat1) widened to 16:9 on the ground (equirectangular scaled by cos(mid latitude))."""
    if "bbox" in view:
        lon0, lat0, lon1, lat1 = view["bbox"]
    else:
        (lon, lat), km = view["center"], float(view.get("span_km", 800))
        dlat = km / 111.0 / 2 * (H / W)
        dlon = km / (111.0 * math.cos(math.radians(lat))) / 2
        lon0, lat0, lon1, lat1 = lon - dlon, lat - dlat, lon + dlon, lat + dlat
    mid = math.cos(math.radians((lat0 + lat1) / 2))
    wx, hy = (lon1 - lon0) * mid, lat1 - lat0
    if wx / hy < W / H:
        extra = (hy * W / H - wx) / mid / 2
        lon0, lon1 = lon0 - extra, lon1 + extra
    else:
        extra = (wx * H / W - hy) / 2
        lat0, lat1 = lat0 - extra, lat1 + extra
    return lon0, lat0, lon1, lat1


def fit(box: tuple, pts: list, margin: float = 0.12) -> tuple:
    """The view widened (never narrowed) so every place sits inside it with a margin, kept 16:9."""
    if not pts:
        return box
    lon0, lat0, lon1, lat1 = box
    dx, dy = (lon1 - lon0) * margin, (lat1 - lat0) * margin
    lon0, lon1 = min(lon0, min(p[0] for p in pts) - dx), max(lon1, max(p[0] for p in pts) + dx)
    lat0, lat1 = min(lat0, min(p[1] for p in pts) - dy), max(lat1, max(p[1] for p in pts) + dy)
    return frame({"bbox": [lon0, lat0, lon1, lat1]})


def _proj(box: tuple, w: int, h: int):
    """Equirectangular with the x axis scaled by cos(mid latitude) — the same metric frame() uses."""
    lon0, lat0, lon1, lat1 = box
    return lambda lon, lat: ((lon - lon0) / (lon1 - lon0) * w, (lat1 - lat) / (lat1 - lat0) * h)


def _km_wide(box: tuple) -> float:
    lon0, lat0, lon1, lat1 = box
    return (lon1 - lon0) * 111.32 * math.cos(math.radians((lat0 + lat1) / 2))


def coords(p: dict) -> tuple:
    if "lon" in p and "lat" in p:
        return float(p["lon"]), float(p["lat"])
    if p["name"] not in GAZETTEER:
        raise KeyError(f"no verified coordinates for {p['name']!r} — add it to the gazetteer")
    return GAZETTEER[p["name"]]


# ---- labels -----------------------------------------------------------------------------------------------------
# role words a script sometimes put on a map instead of a name ("Sultanate", "Target", "The Border", "Imperial
# Capital" — ep. 1 pilot, owner 2026-11-22: "the maps … not of professional grade"); a map always names the place
GENERIC = re.compile(r"\b(sultanates?|kingdoms?|empires?|capital|target|border|frontier|circuit|city|cities|town|"
                     r"ruins?|camp|enemy|allies|allied|confederacy|confederation|league|forces?|army|armies|fort|"
                     r"stronghold|base|homeland|region|territory|here|the)\b|\d", re.I)


def is_river(name: str) -> bool:
    return bool(re.search(r"\b(river|nadi)\b", str(name or ""), re.I))


def place_labels(p: dict) -> tuple:
    """(main label, small second line or '') — always a real place name first."""
    name, label = str(p.get("name") or ""), str(p.get("label") or "").strip()
    if label and label != name and label in GAZETTEER:
        main = label                                   # an alias with its own verified entry (Vijayanagara / Hampi)
    else:
        main = name
    sub = ""
    if label and label not in (main, name) and not GENERIC.search(label) and len(label) <= 28:
        sub = label
    return main, sub


RIVER_ALIASES = {"kaveri": "cauvery", "ganga": "ganges", "jamuna": "yamuna", "sindhu": "indus", "krishna": "krishna",
                 "penna": "penner", "pennar": "penner", "mahanadi": "mahanadi", "chambal": "chambal"}


def _river_key(name: str) -> str:
    k = re.sub(r"\b(river|nadi|the)\b", "", str(name or ""), flags=re.I).strip().lower()
    return RIVER_ALIASES.get(k, k)


# ---- drawing helpers --------------------------------------------------------------------------------------------
def _font(size: int, bold: bool = False):
    return ImageFont.truetype(str(FONTS / ("Mukta-Medium.ttf" if bold else "Marcellus-Regular.ttf")), max(8, int(size)))


def _spaced(text: str, track: float) -> str:
    return text if track <= 0 else (" " * int(track)).join(text)


def _text_layer(text: str, font, fill, halo=None, halo_w=0, spacing: int = 0) -> Image.Image:
    """A tight RGBA image of `text` (optional letter spacing in px), for rotation and pasting."""
    widths = [font.getlength(ch) for ch in text]
    asc, desc = font.getmetrics()
    tw = int(sum(widths) + spacing * max(0, len(text) - 1)) + 2 * halo_w + 4
    th = asc + desc + 2 * halo_w + 4
    im = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = halo_w + 2
    for ch, cw in zip(text, widths):
        d.text((x, halo_w + 2), ch, font=font, fill=fill, stroke_width=halo_w, stroke_fill=halo or fill)
        x += cw + spacing
    return im


class _Boxes:
    """Placed label rectangles; a new label takes the first candidate position that overlaps none."""
    def __init__(self, w, h):
        self.w, self.h, self.rects = w, h, []

    def free(self, r, pad=6):
        x0, y0, x1, y1 = r
        m = self.h * 0.035   # inside the neat line
        if x0 < m or y0 < m or x1 > self.w - m or y1 > self.h - m:
            return False
        return all(x1 + pad < a or x0 - pad > c or y1 + pad < b or y0 - pad > d for a, b, c, d in self.rects)

    def take(self, r):
        self.rects.append(r)


def _paper(w: int, h: int) -> Image.Image:
    rnd = random.Random(7)
    noise = Image.effect_noise((w // 4, h // 4), 18).resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2))
    base = Image.new("RGB", (w, h), SEA)
    return Image.blend(base, Image.merge("RGB", [noise.point(lambda v: v * 0.55 + 90 + rnd.random())] * 3), 0.06)


def _arrow(d: ImageDraw.ImageDraw, a: tuple, b: tuple, curve: float, colour, width: int, gap: float = 0.0):
    """Dashed curved route a → b; `gap` px are left free at both ends so the arrow never covers a place marker."""
    (x0, y0), (x1, y1) = a, b
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    nx, ny = -(y1 - y0), x1 - x0
    cx, cy = mx + nx * curve, my + ny * curve
    pts = [((1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t ** 2 * x1, (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t ** 2 * y1)
           for t in [i / 120 for i in range(121)]]
    if gap:
        pts = [p for p in pts if math.dist(p, a) > gap and math.dist(p, b) > gap] or pts
    if len(pts) < 8:
        return
    halo = tuple(min(255, c + 70) for c in LAND)
    for i in range(0, len(pts) - 10, 7):  # dashes with a pale casing, like a printed atlas
        d.line(pts[i:i + 5], fill=halo, width=width + 4)
    for i in range(0, len(pts) - 10, 7):
        d.line(pts[i:i + 5], fill=colour, width=width)
    (ax, ay), (bx, by) = pts[-9], pts[-1]
    ang = math.atan2(by - ay, bx - ax)
    size = width * 4.5
    head = [(bx, by), (bx - size * math.cos(ang - 0.42), by - size * math.sin(ang - 0.42)),
            (bx - size * 0.6 * math.cos(ang), by - size * 0.6 * math.sin(ang)),
            (bx - size * math.cos(ang + 0.42), by - size * math.sin(ang + 0.42))]
    d.polygon(head, fill=colour, outline=halo)


def _scale_bar(img, d, box, k):
    km_w = _km_wide(box)
    target = km_w / 6
    step = next(s for s in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000) if s >= target * 0.6)
    px = step / km_w * img.width
    x0, y0 = int(60 * k), img.height - int(66 * k)
    seg = px / 4
    for i in range(4):
        d.rectangle([x0 + i * seg, y0, x0 + (i + 1) * seg, y0 + int(10 * k)], fill=INK if i % 2 == 0 else PAPER,
                    outline=INK, width=max(1, int(2 * k)))
    f = _font(22 * k)
    for i, v in ((0, "0"), (2, f"{step / 2:g}"), (4, f"{step:g} km")):
        d.text((x0 + i * seg, y0 - int(8 * k)), v, font=f, fill=INK, anchor="ls" if i == 4 else "ms",
               stroke_width=int(3 * k), stroke_fill=PAPER)
    return (x0 - 10, y0 - int(34 * k), x0 + px + int(110 * k), y0 + int(20 * k))


def _north(d, x, y, k):
    s = 34 * k
    d.polygon([(x, y - s), (x + s * 0.32, y + s * 0.35), (x, y + s * 0.12)], fill=INK)
    d.polygon([(x, y - s), (x - s * 0.32, y + s * 0.35), (x, y + s * 0.12)], fill=PAPER, outline=INK)
    d.text((x, y - s - 6 * k), "N", font=_font(26 * k), fill=INK, anchor="ms", stroke_width=int(3 * k), stroke_fill=PAPER)
    return (x - s, y - s - 34 * k, x + s, y + s * 0.4)


def _locator(img, box, k):
    """Inset of the subcontinent with the map's area outlined — the viewer always knows where they are."""
    lon0, lat0, lon1, lat1 = box
    if _km_wide(box) > 2600:
        return None
    cx, cy = (lon0 + lon1) / 2, (lat0 + lat1) / 2
    ref = (60.0, 0.0, 110.0, 40.0) if cx > 92 or cy < 6 else (64.0, 4.0, 100.0, 38.0)
    ref = frame({"bbox": list(ref)})
    iw = int(330 * k)
    ih = int(iw * 9 / 16)
    inset = Image.new("RGB", (iw, ih), SEA_DEEP)
    di = ImageDraw.Draw(inset)
    P = _proj(ref, iw, ih)
    land, _, _ = _layers()
    for f in land["features"]:
        for ring in _rings(f["geometry"]):
            if _hits(ring, ref):
                di.polygon([P(*p) for p in ring], fill=LAND, outline=COAST)
    a, b = P(lon0, lat1), P(lon1, lat0)
    di.rectangle([a[0], a[1], b[0], b[1]], outline=RED, width=max(2, int(3 * k)))
    if b[0] - a[0] < 10:
        di.ellipse([a[0] - 6, a[1] - 6, b[0] + 6, b[1] + 6], outline=RED, width=2)
    frame_im = Image.new("RGB", (iw + int(12 * k), ih + int(12 * k)), PAPER)
    frame_im.paste(inset, (int(6 * k), int(6 * k)))
    ImageDraw.Draw(frame_im).rectangle([0, 0, frame_im.width - 1, frame_im.height - 1], outline=INK, width=max(2, int(3 * k)))
    x, y = img.width - frame_im.width - int(46 * k), img.height - frame_im.height - int(46 * k)
    img.paste(frame_im, (x, y))
    return (x, y, x + frame_im.width, y + frame_im.height)


def _hits(ring, box):
    lon0, lat0, lon1, lat1 = box
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return not (max(xs) < lon0 or min(xs) > lon1 or max(ys) < lat0 or min(ys) > lat1)


def _clip_line(pts, w, h):
    """Runs of consecutive points inside the canvas."""
    runs, cur = [], []
    for x, y in pts:
        if 0 <= x <= w and 0 <= y <= h:
            cur.append((x, y))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


def _label_along(img, boxes, run, text, font, fill, halo, k, min_straight: float = 0.72):
    """Put `text` along the straightest stretch of a river run that is long enough and free."""
    tl = _text_layer(text, font, fill, halo, max(2, int(3 * k)), spacing=int(3 * k))
    need = tl.width * 1.1
    cands = []
    n = len(run)
    j = 0
    for i in range(0, n, 2):
        while j < n and math.dist(run[i], run[j]) < need:
            j += 1
        if j >= n:
            break
        path = sum(math.dist(run[t], run[t + 1]) for t in range(i, j))
        straight = math.dist(run[i], run[j]) / max(1.0, path)
        mid = ((run[i][0] + run[j][0]) / 2, (run[i][1] + run[j][1]) / 2)
        centred = 1 - abs(mid[0] - img.width / 2) / img.width - abs(mid[1] - img.height / 2) / img.height
        if straight > min_straight:
            cands.append((straight * 2 + centred, run[i], run[j]))
    for _, (x0, y0), (x1, y1) in sorted(cands, reverse=True)[:60]:   # best stretch that is free of other labels
        if x1 < x0:
            (x0, y0), (x1, y1) = (x1, y1), (x0, y0)
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
        if abs(ang) > 60:
            continue
        rot = tl.rotate(-ang, resample=Image.BICUBIC, expand=True)
        nx, ny = math.sin(math.radians(ang)), -math.cos(math.radians(ang))   # sit just above the line
        cx, cy = (x0 + x1) / 2 + nx * 16 * k, (y0 + y1) / 2 + ny * 16 * k
        r = (cx - rot.width / 2, cy - rot.height / 2, cx + rot.width / 2, cy + rot.height / 2)
        if boxes.free(r, pad=2):
            break
    else:
        return False
    img.paste(rot, (int(r[0]), int(r[1])), rot)
    boxes.take(r)
    return True


def _centroid_in_view(ring_sets, box):
    lon0, lat0, lon1, lat1 = box
    pts = [(x, y) for ring in ring_sets for x, y in ring if lon0 <= x <= lon1 and lat0 <= y <= lat1]
    if len(pts) < 3:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def _sea_point(box, mask, P, poly_rings, w, h):
    """A point of this sea that is on water inside the view, far from the coast (sampled on a grid)."""
    best = None
    lon0, lat0, lon1, lat1 = box
    for gx in range(1, 12):
        for gy in range(1, 8):
            lon = lon0 + (lon1 - lon0) * gx / 12
            lat = lat0 + (lat1 - lat0) * gy / 8
            if not any(_inside_ring(lon, lat, r) for r in poly_rings):
                continue
            x, y = P(lon, lat)
            if mask.getpixel((int(min(w - 1, x)), int(min(h - 1, y)))) > 0:
                continue   # land here
            dist = min(x, w - x, y, h - y)
            if best is None or dist > best[0]:
                best = (dist, x, y)
    return best[1:] if best else None


def _inside_ring(x, y, ring):
    c = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            c = not c
        j = i
    return c


# ---- the map ----------------------------------------------------------------------------------------------------
def render(view: dict, places: list = (), routes: list = (), title: str = "", out: Path = None,
           w: int = W, h: int = H, subtitle: str = "") -> Image.Image:
    """A finished documentary map: relief-shaded land, water lining on the coast, named seas, physical regions and
    rivers for context, the story's places with real names (never role words), routes, a title cartouche, scale bar,
    north arrow and a locator inset. Every coordinate is real; nothing is drawn by a model."""
    k = h / 1080
    places = list(places or [])
    river_places = [p for p in places if is_river(p.get("name"))]
    places = [p for p in places if not is_river(p.get("name"))]
    pts = [coords(p) for p in places] + [coords({"name": r[e]} if isinstance(r[e], str) else r[e])
                                        for r in routes for e in ("from", "to")]
    pts += [coords(p) for p in river_places if p.get("name") in GAZETTEER]
    box = fit(frame(view), pts, margin=0.16)
    if _km_wide(box) < MIN_KM:  # one dot on empty paper tells nothing: show at least the surrounding region
        lon0, lat0, lon1, lat1 = box
        box = frame({"center": [(lon0 + lon1) / 2, (lat0 + lat1) / 2], "span_km": MIN_KM})
    # room for the title cartouche: no place may sit under it
    lon0, lat0, lon1, lat1 = box
    if pts and title:
        top_lat = max(p[1] for p in pts)
        if (lat1 - top_lat) / (lat1 - lat0) < 0.22:
            lat1 = top_lat + (lat1 - lat0) * 0.25
            box = frame({"bbox": [lon0, lat0, lon1, lat1]})
    lon0, lat0, lon1, lat1 = box
    P = _proj(box, w, h)
    km_w = _km_wide(box)
    land50, rivers, lakes = _layers()
    land10, seas, regions = _detail()
    land = land10 if land10["features"] and km_w < 3000 and lon0 > 40 and lon1 < 130 else land50

    # land mask
    mask = Image.new("L", (w, h), 0)
    dm = ImageDraw.Draw(mask)
    for f in land["features"]:
        for ring in _rings(f["geometry"]):
            if _hits(ring, box) and len(ring) > 2:
                dm.polygon([P(*p) for p in ring], fill=255)
    for f in lakes["features"]:
        for ring in _rings(f["geometry"]):
            if _hits(ring, box) and len(ring) > 2:
                dm.polygon([P(*p) for p in ring], fill=0)

    # sea: deeper away from the coast, with the engraved "water lining" of old atlases near it
    sea = Image.new("RGB", (w, h), SEA_DEEP)
    near = mask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(int(60 * k)))
    sea = Image.composite(Image.new("RGB", (w, h), SEA), sea, near.point(lambda v: min(255, v * 3)))
    sd = ImageDraw.Draw(sea)
    edge = mask.filter(ImageFilter.FIND_EDGES)
    for i, rad in enumerate((7, 15, 25)):
        ring = edge.filter(ImageFilter.MaxFilter(2 * int(rad * k) + 1)).filter(ImageFilter.FIND_EDGES)
        line_col = tuple(int(c * (0.86 + 0.04 * i)) for c in SEA)
        sea.paste(Image.new("RGB", (w, h), line_col), (0, 0), ring.point(lambda v: 150 if v > 40 else 0))
    del sd

    # land: paper tone × shaded relief
    land_im = Image.new("RGB", (w, h), LAND)
    rel = _relief()
    if rel:
        r_im, (rb0, rb1, rb2, rb3) = rel
        ppd = r_im.width / (rb2 - rb0)
        crop = (int((lon0 - rb0) * ppd), int((rb3 - lat1) * ppd), int((lon1 - rb0) * ppd), int((rb3 - lat0) * ppd))
        if crop[0] >= 0 and crop[1] >= 0 and crop[2] <= r_im.width and crop[3] <= r_im.height:
            shade = r_im.crop(crop).filter(ImageFilter.GaussianBlur(0.8)).resize((w, h), Image.LANCZOS).filter(
                ImageFilter.GaussianBlur(max(1.5, 0.6 * w / max(1, crop[2] - crop[0])) * k))
            # SR_HR: flat ground ≈ 203 (Deccan), slopes 60-250 — contrast around the flat value so the Ghats and
            # hills read, clamped so lettering stays readable
            lut = [int(255 * max(0.74, min(1.0, 0.97 + (v - 203) / 203 * 1.05))) for v in range(256)]
            shade = shade.point(lut)
            land_im = ImageChops.multiply(land_im, Image.merge("RGB", [shade] * 3))
            # warm the lit slopes a little (a hand-coloured relief look)
            land_im = Image.blend(land_im, Image.new("RGB", (w, h), LAND_HI), 0.10)
    img = Image.composite(land_im, sea, mask)
    grain = Image.effect_noise((w // 3, h // 3), 40).resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(1.5))
    grain = grain.point(lambda v: int(236 + 19 * min(1.0, max(0.0, v / 255))))   # paper grain: 0.93-1.0 multiply
    img = ImageChops.multiply(img, Image.merge("RGB", [grain] * 3))
    d = ImageDraw.Draw(img)

    # graticule
    step = next(s for s in (0.5, 1, 2, 5, 10) if (lon1 - lon0) / s <= 9)
    grat = tuple(int(c * 0.9) for c in LAND)
    gl = math.floor(lon0 / step) * step
    while gl <= lon1:
        x = P(gl, lat0)[0]
        for y in range(0, h, int(14 * k)):
            d.line([(x, y), (x, y + 6 * k)], fill=grat, width=1)
        gl += step
    gl = math.floor(lat0 / step) * step
    while gl <= lat1:
        y = P(lon0, gl)[1]
        for x in range(0, w, int(14 * k)):
            d.line([(x, y), (x + 6 * k, y)], fill=grat, width=1)
        gl += step

    # coast and rivers
    for f in land["features"]:
        for ring in _rings(f["geometry"]):
            if _hits(ring, box):
                d.line([P(*p) for p in ring] + [P(*ring[0])], fill=COAST, width=max(2, int(2.5 * k)))
    max_rank = 7 if km_w < 900 else 6 if km_w < 1800 else 4 if km_w < 4000 else 2
    river_runs = {}
    wanted = {_river_key(p.get("name")) for p in river_places}
    for f in rivers["features"]:
        rank = int(f["properties"].get("scalerank") or 9)
        nm = _ascii(f["properties"].get("name") or "")
        if rank > max_rank and _river_key(nm) not in wanted:
            continue
        wid = max(2, int((5.2 - rank * 0.4) * k)) if km_w < 2000 else max(1, int((3.6 - rank * 0.3) * k))
        for line in _rings(f["geometry"]):
            if _hits(line, box):
                xy = [P(*p) for p in line]
                d.line(xy, fill=RIVER, width=wid, joint="curve")
                if nm:
                    river_runs.setdefault(nm, []).extend(_clip_line(xy, w, h))
    for f in lakes["features"]:
        for ring in _rings(f["geometry"]):
            if _hits(ring, box):
                d.line([P(*p) for p in ring] + [P(*ring[0])], fill=RIVER, width=max(1, int(2 * k)))

    boxes = _Boxes(w, h)
    # reserved: title cartouche, scale bar, north arrow, locator inset
    f_title = _font(54 * k)
    title_txt = _ascii(title).upper().strip()
    if title_txt:
        tl = _text_layer(title_txt, f_title, INK, spacing=int(4 * k))
        sub_f = _font(28 * k)
        sub_w = sub_f.getlength(_ascii(subtitle)) if subtitle else 0
        cw = max(tl.width, sub_w) + int(70 * k)
        ch = tl.height + int(46 * k) + (int(40 * k) if subtitle else 0)
        cx0, cy0 = int(44 * k), int(40 * k)
        cart = (cx0, cy0, cx0 + cw, cy0 + ch)
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        do = ImageDraw.Draw(ov)
        do.rectangle([cart[0] + 6 * k, cart[1] + 8 * k, cart[2] + 6 * k, cart[3] + 8 * k], fill=(0, 0, 0, 60))
        img.paste(Image.alpha_composite(img.convert("RGBA"), ov.filter(ImageFilter.GaussianBlur(6 * k))).convert("RGB"))
        d = ImageDraw.Draw(img)
        d.rectangle(cart, fill=PAPER, outline=INK, width=max(2, int(3 * k)))
        d.rectangle([cart[0] + 8 * k, cart[1] + 8 * k, cart[2] - 8 * k, cart[3] - 8 * k], outline=INK, width=1)
        img.paste(tl, (cart[0] + int(35 * k), cart[1] + int(22 * k)), tl)
        if subtitle:
            d.text((cart[0] + int(37 * k), cart[1] + int(26 * k) + tl.height + int(4 * k)), _ascii(subtitle), font=sub_f,
                   fill=INK_SOFT, anchor="la")
        boxes.take(cart)
    boxes.take(_scale_bar(img, d, box, k))
    boxes.take(_north(d, int(90 * k), h - int(150 * k), k))
    loc = _locator(img, box, k)
    if loc:
        boxes.take(loc)
    d = ImageDraw.Draw(img)

    # the story: routes, then places (markers first so labels avoid every marker)
    markers = []
    for p in places:
        x, y = P(*coords(p))
        markers.append((p, x, y))
        r = 22 * k
        boxes.take((x - r, y - r, x + r, y + r))
    for r_ in routes:
        a = P(*coords({"name": r_["from"]} if isinstance(r_["from"], str) else r_["from"]))
        b = P(*coords({"name": r_["to"]} if isinstance(r_["to"], str) else r_["to"]))
        _arrow(d, a, b, float(r_.get("curve", 0.18)), RED, max(3, int(5 * k)), gap=24 * k)
    for p, x, y in markers:
        kind = p.get("kind", "city")
        if kind == "battle":
            s = 15 * k
            for wd, col in ((int(11 * k), PAPER), (int(6 * k), RED)):
                d.line([(x - s, y - s), (x + s, y + s)], fill=col, width=wd)
                d.line([(x - s, y + s), (x + s, y - s)], fill=col, width=wd)
        elif kind == "capital":
            r = 15 * k
            d.ellipse([x - r - 3 * k, y - r - 3 * k, x + r + 3 * k, y + r + 3 * k], fill=PAPER)
            d.ellipse([x - r, y - r, x + r, y + r], outline=INK, width=int(4 * k), fill=PAPER)
            d.ellipse([x - r / 2, y - r / 2, x + r / 2, y + r / 2], fill=RED)
        elif kind == "site":
            r = 11 * k
            d.rectangle([x - r - 3 * k, y - r - 3 * k, x + r + 3 * k, y + r + 3 * k], fill=PAPER)
            d.rectangle([x - r, y - r, x + r, y + r], fill=INK)
        else:
            r = 10 * k
            d.ellipse([x - r - 3 * k, y - r - 3 * k, x + r + 3 * k, y + r + 3 * k], fill=PAPER)
            d.ellipse([x - r, y - r, x + r, y + r], fill=INK)
    seen = set()
    for p, x, y in markers:
        main, sub = place_labels(p)
        if main in seen:
            continue
        seen.add(main)
        kind = p.get("kind", "city")
        f_main = _font((46 if kind == "capital" else 38) * k)
        f_sub = _font(24 * k)
        halo = max(3, int(5 * k))
        mw = f_main.getlength(main) + 2 * halo
        sw = f_sub.getlength(sub.upper()) + 2 * halo + len(sub) * 2 * k if sub else 0
        bw = max(mw, sw)
        bh = (52 if kind == "capital" else 44) * k + (30 * k if sub else 0)
        g = 26 * k
        cands = [(x + g, y - bh / 2), (x - g - bw, y - bh / 2), (x - bw / 2, y - g - bh), (x - bw / 2, y + g),
                 (x + g * 0.7, y - bh - g * 0.4), (x - g * 0.7 - bw, y - bh - g * 0.4), (x + g * 0.7, y + g * 0.4),
                 (x - g * 0.7 - bw, y + g * 0.4)]
        spot = next((c for c in cands if boxes.free((c[0], c[1], c[0] + bw, c[1] + bh))), cands[0])
        bx, by = spot
        right_aligned = bx + bw <= x
        ax = bx + bw if right_aligned else (bx + bw / 2 if bx < x < bx + bw else bx)
        anchor = "r" if right_aligned else ("m" if bx < x < bx + bw else "l")
        d.text((ax, by), main, font=f_main, fill=INK, anchor=anchor + "a", stroke_width=halo, stroke_fill=PAPER)
        if sub:
            sl = _text_layer(sub.upper(), f_sub, INK_SOFT, PAPER, max(2, int(3 * k)), spacing=int(2 * k))
            sx = int(ax - sl.width if anchor == "r" else ax - sl.width / 2 if anchor == "m" else ax)
            img.paste(sl, (sx, int(by + bh - 34 * k)), sl)
        boxes.take((bx, by, bx + bw, by + bh))

    # context labels: rivers the story names first, then major rivers, seas, physical regions
    f_river = _font(26 * k)

    def river_labels(names, limit, min_straight=0.72):
        done = 0
        for nm in names:
            if done >= limit:
                break
            runs = sorted(river_runs[nm], key=lambda r: -sum(math.dist(r[i], r[i + 1]) for i in range(len(r) - 1)))
            label = f"{nm} River" if not is_river(nm) else nm
            if any(_label_along(img, boxes, run, label, f_river, RIVER_INK, (*SEA_PALE,), k, ms)
                   for ms in (min_straight, min_straight - 0.2) for run in runs[:3]):
                done += 1
    river_labels([nm for nm in river_runs if _river_key(nm) in wanted], 9, 0.62)
    # context: other verified places inside the view, small and grey, so a one-place map still orients the viewer
    shown = {coords(p) for p, _, _ in markers}
    f_ctx = _font(26 * k)
    n_ctx = 0
    for nm, (clon, clat) in sorted(GAZETTEER.items(), key=lambda kv: (kv[1][0] - (lon0 + lon1) / 2) ** 2
                                   + (kv[1][1] - (lat0 + lat1) / 2) ** 2):
        if n_ctx >= CONTEXT_PLACES or is_river(nm) or "(" in nm or nm in CONTEXT_SKIP:
            continue
        if any(abs(clon - a) < 0.05 and abs(clat - b) < 0.05 for a, b in shown):
            continue
        x, y = P(clon, clat)
        if not (60 * k < x < w - 60 * k and 60 * k < y < h - 60 * k) or mask.getpixel((int(x), int(y))) == 0:
            continue
        r = 6 * k
        tw = f_ctx.getlength(nm) + 10 * k
        lab = next((c for c in ((x + 14 * k, y - 16 * k), (x - 14 * k - tw, y - 16 * k), (x - tw / 2, y + 12 * k))
                    if boxes.free((c[0], c[1], c[0] + tw, c[1] + 32 * k)) and boxes.free((x - r, y - r, x + r, y + r), pad=2)),
                   None)
        if not lab:
            continue
        d.ellipse([x - r, y - r, x + r, y + r], fill=CTX_INK, outline=PAPER, width=max(1, int(2 * k)))
        d.text((lab[0], lab[1]), nm, font=f_ctx, fill=CTX_INK, stroke_width=max(2, int(3 * k)), stroke_fill=PAPER)
        boxes.take((x - r, y - r, x + r, y + r))
        boxes.take((lab[0], lab[1], lab[0] + tw, lab[1] + 32 * k))
        shown.add((clon, clat))
        n_ctx += 1
    river_labels([nm for nm in river_runs if _river_key(nm) not in wanted], 3 if km_w < 1500 else 4)
    d = ImageDraw.Draw(img)
    f_sea = _font(34 * k)
    for f in seas["features"]:
        pr = f["properties"]
        nm = _ascii(pr.get("name") or "")
        rank = int(pr.get("scalerank") or (0 if pr.get("featurecla") == "ocean" else 9))
        if not nm or rank > (5 if km_w < 1500 else 3) or pr.get("featurecla") == "river":
            continue
        rings = [r for r in _rings(f["geometry"]) if _hits(r, box)]
        if not rings:
            continue
        pt = _sea_point(box, mask, P, rings, w, h)
        if not pt:
            continue
        words = nm.upper().split()
        lines = [" ".join(words[:len(words) // 2 or 1]), " ".join(words[len(words) // 2 or 1:])] if len(nm) > 14 else [nm.upper()]
        lines = [ln for ln in lines if ln]
        layers = [_text_layer(ln, f_sea, SEA_INK, spacing=int(9 * k)) for ln in lines]
        tw = max(l_.width for l_ in layers)
        th = sum(l_.height for l_ in layers)
        r = (pt[0] - tw / 2, pt[1] - th / 2, pt[0] + tw / 2, pt[1] + th / 2)
        if boxes.free(r) and mask.crop(tuple(int(v) for v in r)).getextrema()[1] == 0:   # wholly on water
            yy = r[1]
            for l_ in layers:
                img.paste(l_, (int(pt[0] - l_.width / 2), int(yy)), l_)
                yy += l_.height
            boxes.take(r)
    f_reg = _font(30 * k)
    for f in sorted(regions["features"], key=lambda f: int(f["properties"].get("SCALERANK") or 9)):
        pr = f["properties"]
        nm = _ascii(pr.get("NAME") or pr.get("name") or "")
        cls = str(pr.get("FEATURECLA") or "")
        rank = int(pr.get("SCALERANK") or 9)
        # no "INDIA" (Pen/cape): it reads as the modern country on a 1565 map
        if not nm or cls in ("Continent", "Island group", "Pen/cape") or rank > (5 if km_w < 1500 else 3):
            continue
        c = _centroid_in_view(_rings(f["geometry"]), box)
        if not c:
            continue
        x, y = P(*c)
        if not (0 <= x < w and 0 <= y < h) or mask.getpixel((int(x), int(y))) == 0:
            continue
        tl = _text_layer(nm.upper(), f_reg, REGION_INK, spacing=int(10 * k))
        r = (x - tl.width / 2, y - tl.height / 2, x + tl.width / 2, y + tl.height / 2)
        if boxes.free(r, pad=14) and mask.crop(tuple(int(v) for v in r)).getextrema()[0] == 255:   # wholly on land
            img.paste(tl, (int(r[0]), int(r[1])), tl)
            boxes.take(r)

    # neat line and a soft printed-edge vignette
    d = ImageDraw.Draw(img)
    m = int(16 * k)
    d.rectangle([m, m, w - m, h - m], outline=INK, width=max(2, int(3 * k)))
    d.rectangle([m + 7 * k, m + 7 * k, w - m - 7 * k, h - m - 7 * k], outline=INK, width=1)
    vmask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(vmask).ellipse([-w * 0.15, -h * 0.22, w * 1.15, h * 1.22], fill=255)
    vmask = vmask.filter(ImageFilter.GaussianBlur(min(w, h) // 6))
    img = Image.composite(img, ImageEnhance.Brightness(img).enhance(0.82), vmask)
    if out:
        img.save(out)
    return img
