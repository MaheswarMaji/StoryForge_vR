"""On-screen text for Ages of India episodes (plan section 8): transparent 16:9 overlays drawn on the CPU and laid
over a scene for a few seconds during assembly.

  name_card(name, role, dates)     lower third, the first time a person appears: "Krishnadevaraya · Emperor of
                                   Vijayanagara · r. 1509-1529"
  stamp(place, year)               top-left place/date stamp at every jump in time or place: "HAMPI · 1520"
  title_card(title, subtitle)      centred title after the cold open (over a darkened picture)
  timeline(events, highlight)      a strip of dated ticks across the bottom (where we are in the story)
  credit(text)                     a small photo credit, bottom right ("Photo: … / Wikimedia Commons, CC BY-SA 4.0")

Style: Marcellus (classical inscription capitals) for names and titles, Mukta for small text; warm ivory on a soft
shadow, a thin saffron rule — legible on any painting at phone size."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
W, H = 1920, 1080
IVORY = (246, 238, 222, 255)
SAFFRON = (232, 150, 48, 255)
MUTED = (222, 210, 190, 235)


def _font(name: str, size: int):
    return ImageFont.truetype(str(FONTS / name), size)


def _scrim(w: int, h: int, frac: float = 0.34, alpha: int = 150, top: bool = False) -> Image.Image:
    """A soft dark gradient over the bottom (or top) `frac` of the frame: cards stay legible on light paintings."""
    band = int(h * frac)
    grad = Image.new("L", (1, band))
    for y in range(band):
        v = y / max(1, band - 1)
        grad.putpixel((0, y), int(alpha * ((1 - v) if top else v) ** 1.5))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    img.paste(Image.new("RGBA", (w, band), (8, 6, 4, 255)), (0, 0 if top else h - band), grad.resize((w, band)))
    return img


def _shadowed(layer: Image.Image, radius: int = 6, alpha: int = 235) -> Image.Image:
    """The text layer over a soft dark halo of itself (reads on light and dark paintings alike)."""
    a = layer.split()[3]
    halo = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    halo.putalpha(a.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(alpha, v * 3)))
    return Image.alpha_composite(halo, layer)


def _canvas(w: int = W, h: int = H) -> tuple:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def name_card(name: str, role: str = "", dates: str = "", out: Path = None, w: int = W, h: int = H) -> Image.Image:
    k = h / 1080
    img, d = _canvas(w, h)
    f_name, f_role = _font("Marcellus-Regular.ttf", int(64 * k)), _font("Mukta-Medium.ttf", int(34 * k))
    x, y = int(110 * k), int(h * 0.55)   # above the burned-in captions (bottom ~25 %)
    d.text((x, y), name, font=f_name, fill=IVORY)
    ny = y + int(82 * k)
    nw = int(d.textlength(name, font=f_name))
    d.line([(x, ny), (x + max(nw, int(260 * k)), ny)], fill=SAFFRON, width=max(2, int(3 * k)))
    line2 = "  ·  ".join(t for t in (role, dates) if t)
    if line2:
        d.text((x, ny + int(14 * k)), line2, font=f_role, fill=MUTED)
    img = Image.alpha_composite(_scrim(w, h, 0.55, 140), _shadowed(img, int(7 * k)))
    if out:
        img.save(out)
    return img


def stamp(place: str, year: str = "", out: Path = None, w: int = W, h: int = H) -> Image.Image:
    k = h / 1080
    img, d = _canvas(w, h)
    f = _font("Marcellus-Regular.ttf", int(46 * k))
    text = "  ·  ".join(t for t in (place.upper(), str(year)) if t)
    x, y = int(90 * k), int(80 * k)
    d.line([(x, y + int(58 * k)), (x + int(90 * k), y + int(58 * k))], fill=SAFFRON, width=max(2, int(3 * k)))
    d.text((x, y), text, font=f, fill=IVORY)
    img = _shadowed(img, int(6 * k))
    if out:
        img.save(out)
    return img


def title_card(title: str, subtitle: str = "", out: Path = None, w: int = W, h: int = H) -> Image.Image:
    k = h / 1080
    img, d = _canvas(w, h)
    d.rectangle([0, 0, w, h], fill=(10, 8, 6, 120))  # darkens the picture behind
    size = int(96 * k)
    f = _font("Marcellus-Regular.ttf", size)
    while d.textlength(title, font=f) > w * 0.86 and size > 40:
        size -= 4
        f = _font("Marcellus-Regular.ttf", size)
    cy = h // 2 - int(30 * k)
    d.text((w // 2, cy), title, font=f, fill=IVORY, anchor="ms")
    d.line([(w // 2 - int(140 * k), cy + int(30 * k)), (w // 2 + int(140 * k), cy + int(30 * k))], fill=SAFFRON,
           width=max(2, int(3 * k)))
    if subtitle:
        d.text((w // 2, cy + int(90 * k)), subtitle, font=_font("Mukta-Medium.ttf", int(38 * k)), fill=MUTED, anchor="ms")
    img = _shadowed(img, int(8 * k), 160)
    if out:
        img.save(out)
    return img


def timeline(events: list, highlight: int, out: Path = None, w: int = W, h: int = H) -> Image.Image:
    """events = [(year, label)] in order; highlight = index of the current one."""
    k = h / 1080
    img, d = _canvas(w, h)
    y = int(150 * k)                     # top of the frame: the bottom carries the captions
    x0, x1 = int(160 * k), int(w - 160 * k)
    d.line([(x0, y), (x1, y)], fill=MUTED, width=max(2, int(3 * k)))
    years = [int(str(e[0])[:4]) for e in events]
    lo, hi = min(years), max(years)
    f_y, f_l = _font("Marcellus-Regular.ttf", int(30 * k)), _font("Mukta-Medium.ttf", int(26 * k))
    for n, ((yr, label), v) in enumerate(zip(events, years)):
        x = x0 + (x1 - x0) * ((v - lo) / max(1, hi - lo))
        on = n == highlight
        r = int((12 if on else 7) * k)
        d.ellipse([x - r, y - r, x + r, y + r], fill=SAFFRON if on else IVORY)
        d.text((x, y - int(24 * k)), str(yr), font=f_y, fill=IVORY if on else MUTED, anchor="ms")
        if on and label:
            d.text((x, y + int(52 * k)), label, font=f_l, fill=IVORY, anchor="ms")
    img = Image.alpha_composite(_scrim(w, h, 0.3, 140, top=True), _shadowed(img, int(6 * k)))
    if out:
        img.save(out)
    return img


def credit(text: str, out: Path = None, w: int = W, h: int = H) -> Image.Image:
    k = h / 1080
    img, d = _canvas(w, h)
    # right side, above the captions: the bottom belongs to the burned-in captions, the top to stamps and timelines
    d.text((w - int(40 * k), int(h * 0.72)), text, font=_font("Mukta-Medium.ttf", int(22 * k)), fill=MUTED, anchor="rs")
    img = _shadowed(img, int(4 * k))
    if out:
        img.save(out)
    return img
