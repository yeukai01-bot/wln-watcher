"""The Well-Led Network Expert Sessions artwork, built on Yeukai's own template (24 Dec 2026, standing rule:
"use it all the time"). ONE design for the podcast episode cover and for every promotional graphic.

Gold top: WELL-LED NETWORK / EXPERT SESSIONS, guest photo left (GUEST tag, name, title), Yeukai right.
Navy bottom: headline + subtitle + EPISODE number (episode_cover), or three takeaways (takeaways_cover).

The fixed artwork is assets/expert/episode-template.png; only the guest panel and the navy area are redrawn.
Use the guest's REAL photo only. With no photo, their initials are shown and the caller is told.
"""
from __future__ import annotations

import io
import pathlib

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = pathlib.Path(__file__).resolve().parent / "assets"
BASE = 1254          # the template's own size; all coordinates below are in this space
S = 2                # drawn at twice the size so the lettering stays sharp
NAVY, INK, GOLD, WHITE = (6, 24, 57), (4, 17, 45), (241, 177, 35), (255, 255, 255)
FRAME = (114, 217, 640, 749)
_fonts: dict = {}


def _font(size: float, weight: int = 900, italic: bool = False):
    key = (round(size * S), weight, italic)
    if key not in _fonts:
        f = ImageFont.truetype(str(HERE / "fonts" / ("SourceSans3-Italic.ttf" if italic else "SourceSans3.ttf")), key[0])
        f.set_variation_by_axes([weight])
        _fonts[key] = f
    return _fonts[key]


def _box(b):
    return [round(v * S) for v in b]


def _splits(words: list[str], n: int):
    if n == 1:
        yield [" ".join(words)]
        return
    for i in range(1, len(words) - n + 2):
        for rest in _splits(words[i:], n - 1):
            yield [" ".join(words[:i])] + rest


def _fit(d, text: str, width: float, height: float, biggest: int, smallest: int, max_lines: int, weight=900,
         italic=False, leading=1.0):
    """Largest size at which the text fits, with the most even line breaks."""
    words = text.split() or [""]
    for size in range(biggest, smallest - 1, -1):
        f = _font(size, weight, italic)
        for n in range(1, min(max_lines, len(words)) + 1):
            if n * size * leading > height:
                break
            best = min(_splits(words, n), key=lambda ls: max(d.textlength(x, font=f) for x in ls))
            if max(d.textlength(x, font=f) for x in best) <= width * S:
                return size, f, best
    f = _font(smallest, weight, italic)    # very long text: cut it cleanly rather than run off the card
    while len(words) > 1:
        words = words[:-1]
        for n in range(1, max_lines + 1):
            if n > len(words):
                break
            best = min(_splits(words, n), key=lambda ls: max(d.textlength(x, font=f) for x in ls))
            if max(d.textlength(x, font=f) for x in best) <= width * S:
                return smallest, f, best
    return smallest, f, [" ".join(words)]


def crop_photo(photo: bytes, face: tuple | None = None):
    """Square head-and-shoulders crop. face = (left, top, right, bottom) as fractions of the photo, if known."""
    raw = Image.open(io.BytesIO(photo))
    raw.draft("RGB", (1100, 1100))          # huge phone photos: decode smaller, Render has little memory
    im = ImageOps.exif_transpose(raw).convert("RGB")
    w, h = im.size
    if face:
        l, t, r, b = face
        fh = (b - t) * h
        side = round(min(max(fh * 2.15, 200), w, h))
        cx = (l + r) / 2 * w
        x = round(min(max(cx - side / 2, 0), w - side))
        y = round(min(max(t * h - side * 0.12, 0), h - side))
        return im.crop((x, y, x + side, y + side))
    side = min(w, h)
    x = (w - side) // 2
    y = 0 if h > w else (h - side) // 2     # portraits: keep the top, so heads are never cut off
    return im.crop((x, y, x + side, y + side))


def _plate(name: str, role: str, photo: bytes | None, face=None):
    img = Image.open(HERE / "expert" / "episode-template.png").convert("RGB")
    img = img.resize((BASE * S, BASE * S), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = FRAME
    # guest photo in the white rounded frame
    d.rounded_rectangle(_box(FRAME), 78 * S, fill=WHITE)
    iw, ih = round((x1 - x0 - 18) * S), round((y1 - y0 - 18) * S)
    if photo:
        pic = ImageOps.fit(crop_photo(photo, face), (iw, ih), Image.LANCZOS, centering=(0.5, 0.0))
    else:
        pic = Image.new("RGB", (iw, ih), NAVY)
        initials = "".join(p[0] for p in name.split()[:2]).upper()
        ImageDraw.Draw(pic).text((iw // 2, round(ih * 0.4)), initials, font=_font(210), fill=GOLD, anchor="mm")
    mask = Image.new("L", (iw, ih), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, iw - 1, ih - 1], 70 * S, fill=255)
    img.paste(pic, (round((x0 + 9) * S), round((y0 + 9) * S)), mask)
    # GUEST tag, name and title
    d.rounded_rectangle(_box((268, 606, 490, 690)), 20 * S, fill=GOLD)
    d.rounded_rectangle(_box((139, 652, 638, 748)), 24 * S, fill=WHITE)
    d.text((379 * S, 632 * S), "GUEST", font=_font(37), fill=INK, anchor="mm")
    size, f, lines = _fit(d, name.upper(), 460, 44, 43, 24, 1)
    d.text((388 * S, 685 * S), lines[0], font=f, fill=INK, anchor="mm")
    size, f, lines = _fit(d, role, 468, 32, 28, 19, 1, weight=600)
    d.text((388 * S, 722 * S), lines[0], font=f, fill=INK, anchor="mm")
    # clean navy area
    d.rectangle(_box((0, 764, BASE, BASE)), fill=NAVY)
    return img, d


def _save(img, size: int, fmt: str) -> bytes:
    img = img.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, fmt, **({"quality": 93} if fmt == "JPEG" else {}))
    return buf.getvalue()


def episode_cover(name: str, role: str, headline: str, subtitle: str = "", episode: int | str | None = None,
                  photo: bytes | None = None, face=None, size: int = 1500, fmt: str = "PNG") -> bytes:
    img, d = _plate(name, role, photo, face)
    cx = BASE * S // 2
    size_h, f, lines = _fit(d, headline.upper(), 1090, 226, 108, 58, 3, leading=0.96)
    step = size_h * 0.96
    mid = 892 if subtitle else 925
    for i, line in enumerate(lines):
        d.text((cx, (mid + (i - (len(lines) - 1) / 2) * step) * S), line, font=f, fill=WHITE, anchor="mm")
    if subtitle:
        _, f, sub = _fit(d, subtitle, 860, 44, 42, 27, 1, weight=600, italic=True)
        half = d.textlength(sub[0], font=f) / 2 / S + 34
        d.text((cx, 1042 * S), sub[0], font=f, fill=WHITE, anchor="mm")
        if half < 500:
            d.rounded_rectangle(_box((80, 1038, 627 - half, 1042)), 2 * S, fill=GOLD)
            d.rounded_rectangle(_box((627 + half, 1038, 1174, 1042)), 2 * S, fill=GOLD)
    d.rounded_rectangle(_box((80, 1145, 1174, 1149)), 2 * S, fill=WHITE)
    d.rounded_rectangle(_box((411, 1101, 846, 1194)), 46 * S, fill=GOLD)
    d.ellipse(_box((434, 1115, 499, 1180)), fill=WHITE)
    d.polygon([(457 * S, 1132 * S), (457 * S, 1163 * S), (483 * S, 1147.5 * S)], fill=INK)
    label = f"EPISODE {episode}" if episode else "LISTEN NOW"
    d.text((668 * S, 1147 * S), label, font=_font(52), fill=INK, anchor="mm")
    return _save(img, size, fmt)


def takeaways_cover(name: str, role: str, takeaways: list[str], photo: bytes | None = None, face=None,
                    size: int = 1500, fmt: str = "PNG") -> bytes:
    img, d = _plate(name, role, photo, face)
    cx = BASE * S // 2
    title, f = "THREE TAKEAWAYS", _font(50)
    half = d.textlength(title, font=f) / 2 / S + 34
    d.text((cx, 812 * S), title, font=f, fill=GOLD, anchor="mm")
    d.rounded_rectangle(_box((80, 810, 627 - half, 814)), 2 * S, fill=WHITE)
    d.rounded_rectangle(_box((627 + half, 810, 1174, 814)), 2 * S, fill=WHITE)
    for i, t in enumerate([t for t in takeaways if t][:3]):
        y = 910 + i * 126
        d.ellipse(_box((84, y - 40, 164, y + 40)), fill=GOLD)
        d.text((124 * S, y * S), str(i + 1), font=_font(50), fill=INK, anchor="mm")
        size_t, f, lines = _fit(d, t, 975, 104, 48, 30, 2, weight=700, leading=1.08)
        for j, line in enumerate(lines):
            d.text((196 * S, (y + (j - (len(lines) - 1) / 2) * size_t * 1.08) * S), line, font=f, fill=WHITE, anchor="lm")
    return _save(img, size, fmt)
