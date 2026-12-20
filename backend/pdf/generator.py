"""
Romford Holidays branded itinerary PDF generator.

Every PDF follows the Romford brochure pattern taken from the reference brochures
"Adriatic Bays & Heritage" and "Bosnian Bridges & Emerald Waters" (see docs/pdf_reference_pattern.md):

  1. Cover            full-bleed photo, collection line, series + trip name, nights/days, tagline,
                      country pills, three stats, summary, "Designed by Romford Holidays", route line
  2. Tour highlights  headline, intro, wide photo, four icon highlights (label, places, one sentence)
  3. One page a day   photo banner with DAY tag and title, route stepper, navy ROUTE / DISTANCE / DRIVING TIME bar,
                      "YOUR DAY n ACTIVITIES" bullets, OVERNIGHT / MEALS box, travel note, two captioned photos
  4. Journey at a glance   day / route / overnight rows, then short notes (hotels & meals, the journey, options)
  5. Best locations for photography   two photos and four photo spots
  6. Package inclusions & exclusions  wide photo, two columns, booking terms, photo sources

The AI writes the brochure wording (itinerary JSON "brochure" plus per-day fields); anything it did not
write is filled from the itinerary itself, so older itineraries print in the same pattern.

Photos come from, in priority order:
  1. Your own photos in backend/pdf/assets/photos  (library.json, or <country>_cover/_hero/_day<n> files)
  2. Wikimedia Commons / Wikipedia photos matched to the itinerary's landmarks (licensed for commercial use;
     sources are printed on the last page). See backend/pdf/images.py.
If neither is available, navy brand panels are used.

Internal staff notes (internal_notes, day internal_notes) are never rendered.
"""

import json
import logging
import math
import re
from functools import partial
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from backend.config import PDF_STORAGE_DIR, settings
from backend.pdf import images as photo_lookup

logger = logging.getLogger(__name__)


# --- Brand -----------------------------------------------------------------

# Brand Guidelines (24 Nov 2026): Navy #1C2655, Red #C94D3C, White
NAVY = colors.HexColor("#1C2655")
ORANGE = colors.HexColor("#C94D3C")  # brand red
ORANGE_TINT = colors.HexColor("#F8E7E3")
INK = colors.HexColor("#1F2433")
MUTED = colors.HexColor("#6B7280")
LINE = colors.HexColor("#DCDFE6")
STEP_GREY = colors.HexColor("#CDD1DB")
ROW_GREY = colors.HexColor("#F3F3F4")
BEIGE = colors.HexColor("#F1F0EC")
WHITE = colors.white

# Office numbers differ by collection (taken from the brochure samples).
CONTACTS = {
    "europe": {
        "website": "www.romfordholidays.com",
        "phone": "+91 90722 22451",
        "email": "info@romfordholidays.com",
        "office": "Calicut | Valanchery | Perinthalmanna | London",
    },
    "thailand": {
        "website": "www.romfordholidays.com",
        "phone": "+91 9037885204",
        "email": "info@romfordholidays.com",
        "office": None,
    },
}

# Collection names per PDF template (cover line and /api/pdf/templates listing).
REGIONAL_THEMES: Dict[str, Dict[str, Any]] = {
    "europe": {"label": "European Self-Drive Collection", "tagline": "Curated European Journeys, Scenic Drives & Cultural Heritage"},
    "thailand_malaysia": {"label": "Southeast Asia Collection", "tagline": "Islands, Rainforests & Vibrant Asian Capitals"},
    "africa": {"label": "Africa Safari Collection", "tagline": "Bespoke Safaris, Coastlines & Wildlife Encounters"},
    "central_asia": {"label": "Silk Road Collection", "tagline": "Historic Silk Road Cities, Steppe & Mountain Passes"},
    "other": {"label": "Romford Signature Collection", "tagline": "Tailor-Made International Travel Experiences"},
}

ASSET_DIR = Path(__file__).resolve().parent / "assets"
PHOTO_DIR = ASSET_DIR / "photos"
FONT_DIR = ASSET_DIR / "fonts"
LOGO_DARK = ASSET_DIR / "romford_logo.png"
LOGO_LIGHT = ASSET_DIR / "romford_logo_light.png"
LOGO_RATIO = 332 / 982  # height / width of the logo artwork

W, H = A4
MARGIN = 10 * mm
CONTENT_W = W - 2 * MARGIN
BODY_TOP = 18 * mm      # page top to the first line of content (just under the logo)
BODY_BOTTOM = 14 * mm   # page bottom to the last line of content (just above the footer bar)
BODY_H = H - BODY_TOP - BODY_BOTTOM
FOOTER_H = 11.5 * mm


# --- Fonts (Anton headings, Poppins text, as in the reference brochure) -----

def _register_fonts() -> Dict[str, str]:
    fonts = {"display": "Helvetica-Bold", "text": "Helvetica", "bold": "Helvetica-Bold",
             "semi": "Helvetica-Bold", "italic": "Helvetica-Oblique"}
    files = {"display": "Anton-Regular.ttf", "text": "Poppins-Regular.ttf", "bold": "Poppins-Bold.ttf",
             "semi": "Poppins-SemiBold.ttf", "italic": "Poppins-Italic.ttf"}
    names = {"display": "Anton", "text": "Poppins", "bold": "Poppins-Bold", "semi": "Poppins-SemiBold",
             "italic": "Poppins-Italic"}
    for key, file in files.items():
        path = FONT_DIR / file
        if path.exists():
            try:
                pdfmetrics.registerFont(TTFont(names[key], str(path)))
                fonts[key] = names[key]
            except Exception as exc:  # a damaged font file must not stop PDF generation
                logger.warning("Could not load font %s: %s", path, exc)
    if fonts["text"] == "Poppins":
        pdfmetrics.registerFontFamily("Poppins", normal="Poppins", bold=fonts["bold"],
                                      italic=fonts["italic"], boldItalic=fonts["bold"])
    return fonts


FONTS = _register_fonts()
DISPLAY, TEXT, BOLD, SEMI, ITALIC = (FONTS[k] for k in ("display", "text", "bold", "semi", "italic"))


# --- Generic helpers -------------------------------------------------------

def _e(value: Any) -> str:
    return escape(str(value if value is not None else ""))


def _rich(text: Any) -> str:
    """Escape text and turn **bold** marks into bold (used for place names in activity bullets)."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", _e(text))


def _plain(text: Any) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", str(text or "")).strip()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")


def _truncate(text: str, limit: int) -> str:
    """Shorten at a word boundary, adding an ellipsis only when something was cut."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if s.strip()]


def _find_local_photo(keys: List[str]) -> Optional[Path]:
    for key in keys:
        for ext in (".jpg", ".jpeg", ".png"):
            candidate = PHOTO_DIR / f"{key}{ext}"
            if candidate.exists():
                return candidate
    return None


def _draw_cover_image(c, path: Path, x: float, y: float, w: float, h: float) -> None:
    """Scale an image to fill the box and crop the overflow (object-fit: cover)."""
    reader = ImageReader(str(path))
    iw, ih = reader.getSize()
    scale = max(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    c.saveState()
    clip = c.beginPath()
    clip.rect(x, y, w, h)
    c.clipPath(clip, stroke=0, fill=0)
    c.drawImage(reader, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh, mask="auto")
    c.restoreState()


def _fit_size(text: str, font: str, size: float, max_width: float, min_size: float = 6) -> float:
    while pdfmetrics.stringWidth(text, font, size) > max_width and size > min_size:
        size -= 0.5
    return size


def _wrap_words(text: str, font: str, size: float, max_width: float) -> List[str]:
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if pdfmetrics.stringWidth(candidate, font, size) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _wrap_title(text: str, font: str, size: float, max_width: float) -> List[str]:
    """Title lines for the cover; prefers breaking before '&' as in 'ADRIATIC BAYS / & HERITAGE'."""
    if "&" in text:
        head, tail = text.split("&", 1)
        parts = [head.strip(), "& " + tail.strip()]
        if all(pdfmetrics.stringWidth(p, font, size) <= max_width for p in parts) and head.strip():
            return parts
    return _wrap_words(text, font, size, max_width)


def _draw_footer(c, page_no: int, contact: Dict[str, Any]) -> None:
    c.saveState()
    c.setFillColor(NAVY)
    c.rect(0, 0, W, FOOTER_H, stroke=0, fill=1)
    c.setFillColor(WHITE)
    top = FOOTER_H - 4.6 * mm
    c.setFont(BOLD, 7)
    c.drawString(MARGIN + 0.5 * mm, top, contact["website"])
    c.setFont(TEXT, 6.8)
    c.drawString(MARGIN + 0.5 * mm + 0.338 * CONTENT_W, top, contact["phone"])
    c.drawString(MARGIN + 0.5 * mm + 0.62 * CONTENT_W, top, contact["email"])
    if contact.get("office"):
        c.setFont(TEXT, 5.6)
        c.drawString(MARGIN + 0.5 * mm, 2.4 * mm, contact["office"])
    c.setFont(TEXT, 7)
    c.drawRightString(W - MARGIN - 1 * mm, 3.6 * mm, f"{page_no:02d}")
    c.restoreState()


# --- Flowables -------------------------------------------------------------

class CroppedImage(Flowable):
    """Photo that fills a box and is cropped to it."""

    def __init__(self, path: Optional[Path], width: float, height: float):
        super().__init__()
        self.path, self.width, self.height = path, width, height

    def draw(self):
        if self.path:
            _draw_cover_image(self.canv, self.path, 0, 0, self.width, self.height)
        else:
            self.canv.setFillColor(NAVY)
            self.canv.rect(0, 0, self.width, self.height, stroke=0, fill=1)


class DayBanner(Flowable):
    """Day photo with a red DAY tag (top left) and a translucent navy title band (bottom)."""

    def __init__(self, path: Optional[Path], width: float, height: float, tag: str, title: str):
        super().__init__()
        self.path, self.width, self.height, self.tag, self.title = path, width, height, tag, title

    def draw(self):
        c = self.canv
        w, h = self.width, self.height
        if self.path:
            _draw_cover_image(c, self.path, 0, 0, w, h)
        else:
            c.setFillColor(NAVY)
            c.rect(0, 0, w, h, stroke=0, fill=1)
        band = 19.5 * mm
        c.saveState()
        c.setFillColor(NAVY)
        c.setFillAlpha(0.82)
        c.rect(0, 0, w, band, stroke=0, fill=1)
        c.restoreState()
        size = _fit_size(self.title, DISPLAY, 24, w - 10 * mm, min_size=13)
        c.setFillColor(WHITE)
        c.setFont(DISPLAY, size)
        c.drawString(4.8 * mm, band / 2 - size * 0.36, self.title)
        tag_w, tag_h = 26 * mm, 8.5 * mm
        c.setFillColor(ORANGE)
        c.rect(5.5 * mm, h - 5.8 * mm - tag_h, tag_w, tag_h, stroke=0, fill=1)
        c.setFillColor(WHITE)
        c.setFont(DISPLAY, 9.5)
        c.drawString(5.5 * mm + 3.6 * mm, h - 5.8 * mm - tag_h / 2 - 3.3, self.tag)


class RouteStepper(Flowable):
    """Route line with a dot per stop; stops reached so far (up to today's) are red."""

    def __init__(self, stops: List[str], reached: int, width: float, height: float = 10 * mm):
        super().__init__()
        self.stops, self.reached, self.width, self.height = stops, reached, width, height

    def draw(self):
        c = self.canv
        n = len(self.stops)
        pad = 5 * mm
        y = self.height - 2.2 * mm
        c.setStrokeColor(STEP_GREY)
        c.setLineWidth(0.8)
        c.line(pad, y, self.width - pad, y)
        label_size = 5.6 if n <= 12 else 4.8
        slot = (self.width - 2 * pad) / max(n - 1, 1)
        for i, stop in enumerate(self.stops):
            x = pad + slot * i if n > 1 else self.width / 2
            done = i <= self.reached
            c.setFillColor(ORANGE if done else STEP_GREY)
            c.circle(x, y, 1.25 * mm, stroke=0, fill=1)
            label = stop.upper()
            size = _fit_size(label, DISPLAY, label_size, max(slot - 1.5 * mm, 9 * mm), min_size=4)
            c.setFillColor(NAVY)
            c.setFont(DISPLAY, size)
            c.drawCentredString(x, y - 6.2 * mm, label)


class HighlightIcon(Flowable):
    """Pale red circle with a red line icon, for the tour highlights."""

    def __init__(self, kind: str, size: float = 16 * mm):
        super().__init__()
        self.kind, self.width, self.height = kind, size, size

    def draw(self):
        c = self.canv
        r = self.width / 2
        cx, cy = r, r
        c.setFillColor(ORANGE_TINT)
        c.circle(cx, cy, r, stroke=0, fill=1)
        c.setStrokeColor(ORANGE)
        c.setFillColor(ORANGE)
        c.setLineWidth(1.1)
        c.setLineCap(1)
        c.setLineJoin(1)
        s = r * 0.52
        k = self.kind
        if k == "mountain":
            p = c.beginPath()
            p.moveTo(cx - s * 1.1, cy - s * 0.65)
            p.lineTo(cx - s * 0.45, cy + s * 0.55)
            p.lineTo(cx - s * 0.05, cy - s * 0.1)
            p.lineTo(cx + s * 0.4, cy + s * 0.75)
            p.lineTo(cx + s * 1.1, cy - s * 0.65)
            c.drawPath(p, stroke=1, fill=0)
        elif k == "heritage":
            p = c.beginPath()
            p.moveTo(cx - s, cy + s * 0.35)
            p.lineTo(cx, cy + s * 0.95)
            p.lineTo(cx + s, cy + s * 0.35)
            p.close()
            c.drawPath(p, stroke=1, fill=0)
            for dx in (-0.6, -0.2, 0.2, 0.6):
                c.line(cx + s * dx, cy + s * 0.3, cx + s * dx, cy - s * 0.6)
            c.line(cx - s * 1.05, cy - s * 0.7, cx + s * 1.05, cy - s * 0.7)
            c.line(cx - s * 1.05, cy - s * 0.9, cx + s * 1.05, cy - s * 0.9)
        elif k == "water":
            c.circle(cx, cy + s * 0.65, s * 0.25, stroke=1, fill=0)
            for i, dy in enumerate((0.05, -0.35, -0.75)):
                p = c.beginPath()
                p.moveTo(cx - s, cy + s * dy)
                for j in range(4):
                    x0 = cx - s + j * s * 0.5
                    p.curveTo(x0 + s * 0.12, cy + s * (dy + 0.18), x0 + s * 0.38, cy + s * (dy - 0.18), x0 + s * 0.5, cy + s * dy)
                c.drawPath(p, stroke=1, fill=0)
        elif k == "camera":
            c.roundRect(cx - s, cy - s * 0.6, s * 2, s * 1.25, s * 0.2, stroke=1, fill=0)
            c.line(cx - s * 0.35, cy + s * 0.65, cx - s * 0.2, cy + s * 0.85)
            c.line(cx - s * 0.2, cy + s * 0.85, cx + s * 0.2, cy + s * 0.85)
            c.line(cx + s * 0.2, cy + s * 0.85, cx + s * 0.35, cy + s * 0.65)
            c.circle(cx, cy, s * 0.4, stroke=1, fill=0)
            c.circle(cx + s * 0.7, cy + s * 0.38, s * 0.06, stroke=0, fill=1)
        elif k == "nature":
            p = c.beginPath()
            p.moveTo(cx, cy + s)
            p.lineTo(cx - s * 0.7, cy - s * 0.3)
            p.lineTo(cx + s * 0.7, cy - s * 0.3)
            p.close()
            c.drawPath(p, stroke=1, fill=0)
            c.line(cx, cy - s * 0.3, cx, cy - s * 0.95)
            c.line(cx - s * 1.0, cy - s * 0.95, cx + s * 1.0, cy - s * 0.95)
        elif k == "road":
            c.roundRect(cx - s, cy - s * 0.3, s * 2, s * 0.6, s * 0.18, stroke=1, fill=0)
            p = c.beginPath()
            p.moveTo(cx - s * 0.6, cy + s * 0.3)
            p.lineTo(cx - s * 0.35, cy + s * 0.75)
            p.lineTo(cx + s * 0.4, cy + s * 0.75)
            p.lineTo(cx + s * 0.65, cy + s * 0.3)
            c.drawPath(p, stroke=1, fill=0)
            c.circle(cx - s * 0.55, cy - s * 0.38, s * 0.22, stroke=1, fill=0)
            c.circle(cx + s * 0.55, cy - s * 0.38, s * 0.22, stroke=1, fill=0)
        else:  # city
            for bx, bw, bh in ((-0.95, 0.5, 1.0), (-0.35, 0.65, 1.6), (0.4, 0.55, 1.2)):
                c.rect(cx + s * bx, cy - s * 0.85, s * bw, s * bh, stroke=1, fill=0)
            c.line(cx - s * 1.05, cy - s * 0.85, cx + s * 1.05, cy - s * 0.85)


class PushDown(Flowable):
    """Takes up the free space on the page minus `reserve`, so what follows sits at the bottom of the page."""

    def __init__(self, reserve: float):
        super().__init__()
        self.reserve = reserve
        self.width = 0
        self.height = 0

    def wrap(self, avail_width, avail_height):
        self.height = max(0.0, avail_height - self.reserve - 0.5)
        return 0, self.height

    def split(self, avail_width, avail_height):
        return []

    def draw(self):
        pass


# --- Photos ----------------------------------------------------------------

LIBRARY_FILE = PHOTO_DIR / "library.json"

# Words that say nothing about what a photo shows; they are not required in a photo's title.
_GENERIC_WORDS = {
    "tour", "visit", "the", "and", "with", "from", "day", "trip", "free", "time", "leisure", "explore",
    "exploring", "arrival", "arrive", "departure", "depart", "transfer", "hotel", "check", "city", "town",
    "old", "street", "show", "walk", "walking", "evening", "morning", "afternoon", "optional", "private",
    "shared", "guided", "full", "half", "drive", "scenic", "surroundings", "orientation", "sightseeing",
    "highlights", "local", "lunch", "dinner", "breakfast", "return", "back", "boat", "ride", "stop",
}


def _load_library() -> List[Dict[str, Any]]:
    """Local photo library: backend/pdf/assets/photos/library.json (file, role, keywords, caption, credit)."""
    if not LIBRARY_FILE.exists():
        return []
    try:
        entries = json.loads(LIBRARY_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Ignoring unreadable photo library %s: %s", LIBRARY_FILE, exc)
        return []
    library = []
    for entry in entries if isinstance(entries, list) else []:
        path = PHOTO_DIR / str(entry.get("file") or "")
        if entry.get("file") and path.exists():
            library.append({**entry, "path": path, "keywords": [str(k) for k in entry.get("keywords") or []]})
    return library


def _subject_terms(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", photo_lookup.normalize(text))
    return [w for w in words if len(w) >= 4 and w not in _GENERIC_WORDS]


def _day_text(day: Dict[str, Any]) -> str:
    parts = [day.get("title") or "", day.get("destination_city") or ""]
    parts += [a.get("title") or "" for a in day.get("activities") or []]
    parts += [a.get("location") or "" for a in day.get("activities") or []]
    return " ".join(parts)


def _collect_photos(
    country: str,
    cities: List[str],
    days: List[Dict[str, Any]],
    online: bool,
    title: str = "",
    hints: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Pick a photo for every slot (cover, hero, each day, a second photo per day), in this order:
      1. legacy files named <country>_cover / _hero / _day<n> that are NOT listed in library.json
      2. library.json photos whose keywords appear in that slot's itinerary text
      3. Wikimedia Commons photos whose title mentions the slot's subject:
         the AI's suggested landmark (photo_query) first, then the first activity, then the city
    A photo is used at most once per PDF. Credits for every photo used are returned for printing.
    """
    slug = _slug(country)
    library = _load_library()
    listed = {entry["file"] for entry in library}
    used: set = set()
    credits: List[str] = []
    captions: Dict[str, str] = {}

    hints = hints or {}
    cover_hint = str(hints.get("cover") or "")
    day_hints = {int(k): str(v) for k, v in (hints.get("days") or {}).items() if v}
    day_hints2 = {int(k): str(v) for k, v in (hints.get("days2") or {}).items() if v}

    def hint_request(hint: str, places: List[str]) -> Optional[Tuple[str, List[str], List[str]]]:
        place_words = set(_subject_terms(" ".join(places)))
        subject = [w for w in _subject_terms(hint) if w not in place_words]
        return (hint, subject, places) if hint.strip() else None

    trip_text = " ".join([title, country, cover_hint, " ".join(cities)] + [_day_text(d) for d in days])

    def take(path: Path, caption: str = "", credit: str = "") -> Path:
        used.add(str(path))
        if caption:
            captions[str(path)] = caption
        if credit and credit not in credits:
            credits.append(credit)
        return path

    def legacy(name: str) -> Optional[Path]:
        path = _find_local_photo([name])
        if path and path.name not in listed and str(path) not in used:
            return take(path)
        return None

    def from_library(roles: List[str], text: str) -> Optional[Path]:
        for role in roles:
            for entry in library:
                if entry.get("role") == role and str(entry["path"]) not in used and photo_lookup.mentions(entry["keywords"], text):
                    return take(entry["path"], entry.get("caption", ""), entry.get("credit", ""))
        return None

    numbers = [int(d.get("day_number") or i + 1) for i, d in enumerate(days)]

    # Pass 1: local photos
    cover = legacy(f"{slug}_cover") or from_library(["cover", "hero"], trip_text)
    hero = legacy(f"{slug}_hero") or from_library(["hero", "cover"], trip_text)
    day_main: Dict[int, Optional[Path]] = {}
    day_second: Dict[int, Optional[Path]] = {}
    for number, day in zip(numbers, days):
        text = f"{_day_text(day)} {day_hints.get(number, '')}"
        day_main[number] = legacy(f"{slug}_day{number}") or from_library(["day", "hero", "cover"], text)
    for number, day in zip(numbers, days):
        day_second[number] = from_library(["day"], f"{day_hints2.get(number, '')} {_day_text(day)}")

    # Pass 2: online lookups for the slots still empty
    if online:
        base_city = cities[0] if cities else country
        last_city = cities[-1] if cities else country
        requests: List[Tuple[str, List[str], List[str]]] = []
        slot_requests: Dict[str, List[Tuple[str, List[str], List[str]]]] = {}

        def plan(slot: str, *pairs: Tuple[str, List[str], List[str]]) -> None:
            slot_requests[slot] = list(pairs)
            for pair in pairs:
                if pair not in requests:
                    requests.append(pair)

        if not cover:
            hinted = hint_request(cover_hint, cities + [country]) if cover_hint else None
            plan("cover", *([hinted] if hinted else []), (f"{base_city} {country}", [], [base_city]))
        if not hero:
            plan("hero", (f"{last_city} {country}", [], [last_city]), (f"{base_city} {country}", [], [base_city]))
        for idx, (number, day) in enumerate(zip(numbers, days)):
            city = day.get("destination_city") or (cities[idx % len(cities)] if cities else country)
            acts = [a for a in day.get("activities") or [] if a.get("title")]
            city_pair = (f"{city} {country}", [], [city])
            hinted = hint_request(day_hints[number], [city]) if day_hints.get(number) else None
            if not day_main[number] and hinted:
                plan(f"day{number}", hinted, *([(f"{acts[0]['title']} {city}", _subject_terms(acts[0]["title"]), [city])] if acts and _subject_terms(acts[0]["title"]) else []), city_pair)
            elif not day_main[number]:
                if acts and _subject_terms(acts[0]["title"]):
                    plan(f"day{number}", (f"{acts[0]['title']} {city}", _subject_terms(acts[0]["title"]), [city]), city_pair)
                else:
                    plan(f"day{number}", city_pair)
            second = [hint_request(day_hints2[number], [city])] if day_hints2.get(number) else []
            if not day_second[number] and len(acts) > 1 and _subject_terms(acts[1]["title"]):
                second.append((f"{acts[1]['title']} {city}", _subject_terms(acts[1]["title"]), [city]))
            if not day_second[number] and second and second[0]:
                plan(f"day{number}b", *[s for s in second if s])

        # A city seen on several days needs several different photos of it.
        city_days: Dict[str, int] = {}
        for idx, day in enumerate(days):
            city = day.get("destination_city") or (cities[idx % len(cities)] if cities else country)
            city_days[f"{city} {country}"] = city_days.get(f"{city} {country}", 0) + 1
        want = {query: min(4, n + 1) for query, n in city_days.items()}
        found = photo_lookup.find_photos(requests, want=want) if requests else {}

        def from_online(slot: str) -> Optional[Path]:
            for query, _subject, _place in slot_requests.get(slot, []):
                for photo in found.get(query, []):
                    if photo.path not in used:
                        return take(Path(photo.path), photo.title, photo.credit)
            return None

        cover = cover or from_online("cover")
        hero = hero or from_online("hero")
        for number in numbers:
            day_main[number] = day_main[number] or from_online(f"day{number}")
            day_second[number] = day_second[number] or from_online(f"day{number}b")
        # A day whose landmark search found nothing may use a spare photo of a place on that day's own route
        # (its city or a named stop). Never a photo of another day's place: otherwise a plain navy banner.
        for idx, number in enumerate(numbers):
            if day_main[number]:
                continue
            day = days[idx]
            places = [p for p in [day.get("destination_city"), day.get("origin_city")] if p]
            places += [s.strip() for s in re.split(r"\s*(?:-|->|→|–|/|,)\s*", day.get("route_summary") or "") if len(s.strip()) > 2]
            places = [p for p in places if not re.search(r"airport|hotel|station", p, re.IGNORECASE)]
            spare = next((ph for q in found for ph in found[q] if ph.path not in used
                          and any(photo_lookup.mentions([pl], q) or photo_lookup.mentions([pl], ph.title) for pl in places)), None)
            if spare:
                day_main[number] = take(Path(spare.path), spare.title, spare.credit)
                continue
            # Last resort before a plain banner: a photo of this day's own place already shown elsewhere
            # (cover, overview or another day's small photo), never another day's banner.
            banners = {str(p) for p in day_main.values() if p}
            reuse = next((Path(path) for path in [str(p) for p in [hero, cover] + list(day_second.values()) if p]
                          if path not in banners and any(photo_lookup.mentions([pl], captions.get(path, "")) for pl in places)), None)
            if reuse:
                day_main[number] = reuse
        # Spare photos of the same city become each day's second picture.
        for idx, number in enumerate(numbers):
            city = days[idx].get("destination_city") or ""
            if not day_second[number] and city:
                spare = next((p for q in found if photo_lookup.mentions([city], q)
                              for p in found[q] if p.path not in used), None)
                if spare:
                    day_second[number] = take(Path(spare.path), spare.title, spare.credit)

    # The cover and overview may share the trip's best place photo; days are never padded with other pictures.
    every = [p for p in [cover, hero] + list(day_main.values()) + list(day_second.values()) if p]
    if every:
        cover = cover or hero or every[0]
        hero = hero or next((p for p in every if p != cover), cover)

    days_out: Dict[int, List[Tuple[Path, str]]] = {}
    for number in numbers:
        photos = [p for p in (day_main[number], day_second[number]) if p]
        days_out[number] = [(p, captions.get(str(p), "")) for p in photos]

    return {"cover": cover, "hero": hero, "days": days_out, "credits": credits}


# --- Brochure content (AI wording first, filled from the itinerary when missing) ---

_COUNTRY_SPLIT = re.compile(r"\s*(?:,|&|/|\band\b|\+|;)\s*", re.IGNORECASE)
_ICON_WORDS = [
    ("water", ["bay", "coast", "sea", "beach", "lake", "river", "waterfall", "falls", "island", "riviera", "spring", "cruise"]),
    ("mountain", ["mountain", "alpine", "alps", "peak", "valley", "glacier", "canyon", "pass", "hills"]),
    ("heritage", ["heritage", "castle", "old town", "historic", "palace", "temple", "mosque", "church", "cathedral",
                  "fortress", "museum", "bridge", "bazaar", "ruins", "monastery"]),
    ("camera", ["photo", "view", "viewpoint", "panorama", "capital", "sunset", "landmark"]),
    ("nature", ["park", "forest", "garden", "nature", "safari", "wildlife", "national park", "jungle"]),
    ("road", ["drive", "road", "route", "self-drive", "journey", "pace"]),
]
_ICON_KINDS = {"mountain", "heritage", "water", "camera", "nature", "road", "city"}
_MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
           "NOVEMBER", "DECEMBER"]
_NUMBER_WORDS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
                 "Twelve", "Thirteen", "Fourteen"]


def _icon_for(text: str, used: List[str]) -> str:
    low = (text or "").lower()
    for kind, words in _ICON_WORDS:
        if kind not in used and any(w in low for w in words):
            return kind
    for kind in ("heritage", "water", "mountain", "camera", "city", "nature", "road"):
        if kind not in used:
            return kind
    return "camera"


def _clean_route(text: str) -> str:
    return re.sub(r"\s*(?:->|→|–>|—>|=>)\s*", " - ", (text or "").strip())


def _norm_place(text: str) -> str:
    return photo_lookup.normalize(re.sub(r"\*", "", text or "")).strip()


def _route_stops(days: List[Dict[str, Any]], cities: List[str]) -> List[str]:
    stops: List[str] = []
    first = days[0] if days else {}
    start = (first.get("origin_city") or "").strip()
    if start and not re.search(r"airport|origin", start, re.IGNORECASE):
        stops.append(start)
    for d in days:
        city = (d.get("destination_city") or "").strip()
        if city and (not stops or _norm_place(stops[-1]) != _norm_place(city)):
            stops.append(city)
    return stops or cities[:]


def _reached_stops(stops: List[str], days: List[Dict[str, Any]]) -> List[int]:
    """For each day, the index of the furthest route stop reached. Stops are walked in order from where the previous
    day ended; optional stops (marked *) and up to two unmentioned stops may be passed if a later stop is mentioned.
    Walking in order keeps a round trip's repeated city (or a final 'Airport') from lighting up too early."""
    out, prev = [], 0
    names = [_norm_place(s) for s in stops]
    for d in days:
        text = _norm_place(" ".join([
            d.get("route_summary") or "", d.get("destination_city") or "", d.get("overnight") or "",
            d.get("title") or "",
        ]))

        def hit(i: int) -> bool:
            return bool(names[i]) and photo_lookup.mentions([names[i]], text)

        best, j, seen = prev, prev, set()
        while j < len(stops):
            if hit(j):
                best, j = j, j + 1
                seen.add(names[best])
                continue
            skipped, k, found = 0, j, None
            while k < len(stops) and skipped <= 2:
                if hit(k) and names[k] not in seen:  # never jump ahead to a city already passed today
                    found = k
                    break
                if not stops[k].strip().endswith("*"):
                    skipped += 1
                k += 1
            if found is None or skipped > 2:
                break
            j = found
        out.append(best)
        prev = best
    return out


def _hours_text(hours: Any) -> str:
    try:
        h = float(hours)
    except (TypeError, ValueError):
        return ""
    if h <= 0:
        return ""
    if h < 1:
        return f"Allow {int(round(h * 60))} min"
    return f"Allow {h:g} hr"


def _nights_word(n: int) -> str:
    return _NUMBER_WORDS[n] if 0 <= n < len(_NUMBER_WORDS) else str(n)


def build_brochure(itinerary_dict: Dict[str, Any], template_name: str = "other") -> Dict[str, Any]:
    """Everything the brochure prints, in reference-pattern wording. Exposed for tests."""
    version = itinerary_dict.get("active_version") or {}
    b = version.get("brochure") if isinstance(version.get("brochure"), dict) else {}
    days = [d for d in version.get("days") or [] if isinstance(d, dict)]
    accommodations = version.get("accommodations") or []
    transportations = version.get("transportations") or []

    country = (itinerary_dict.get("destination_country") or "Your Holiday").strip()
    cities = [c.strip() for c in (itinerary_dict.get("destination_cities") or "").split(",") if c.strip()]
    num_days = int(itinerary_dict.get("num_days") or len(days) or 1)
    num_nights = itinerary_dict.get("num_nights")
    num_nights = max(0, num_days - 1) if num_nights is None else int(num_nights)
    title = (itinerary_dict.get("title") or f"{country} Holiday").strip()
    template = (template_name or "other").lower()
    europe = template == "europe"

    modes = " ".join([t.get("mode") or "" for t in transportations] + [d.get("transport_mode") or "" for d in days]).lower()
    self_drive = "self" in modes or "rental" in modes or (europe and not modes.strip())

    countries = [c for c in (b.get("countries") or []) if str(c).strip()] or \
        [c for c in _COUNTRY_SPLIT.split(country) if c.strip()] or [country]
    countries = [str(c).strip() for c in countries]

    stops = [str(s).strip() for s in (b.get("route_stops") or []) if str(s).strip()] or _route_stops(days, cities)
    start = str(b.get("start_city") or (stops[0].rstrip("*") if stops else (cities[0] if cities else country))).strip()
    end = stops[-1].rstrip("*") if stops else start
    round_trip = _norm_place(start) == _norm_place(end) or "airport" in _norm_place(end) and len(stops) > 2 and \
        any(_norm_place(start) == _norm_place(s) for s in stops[1:])
    trip_type = str(b.get("trip_type") or ("ROUND TRIP" if round_trip else f"TO {end.upper()}")).upper()

    trip_name = str(b.get("trip_name") or "").strip()
    if not trip_name:
        trip_name = title.split(":")[0].strip()
        trip_name = re.sub(r"\b\d+\s*-?\s*(day|days|night|nights)\b", "", trip_name, flags=re.IGNORECASE).strip(" -")
    collection = str(b.get("collection") or (
        "European Self-Drive Collection" if europe and self_drive else
        "European Holiday Collection" if europe else
        REGIONAL_THEMES.get(template, REGIONAL_THEMES["other"])["label"])).upper()
    series = str(b.get("series") or ("EURO DRIVE" if europe and self_drive else country)).upper()
    if not b.get("trip_name") and trip_name.upper().startswith(series + " ") and len(trip_name) > len(series) + 3:
        trip_name = trip_name[len(series):].strip(" :-")  # "Thailand Pattaya & Bangkok" under a THAILAND series line

    overview = (version.get("overview") or "").strip()
    said = _sentences(overview)
    tagline = str(b.get("tagline") or "").strip()
    used = 0
    if not tagline:
        if said and len(said[0]) <= 90:
            tagline, used = said[0].rstrip("."), 1
        else:
            tagline = ", ".join(cities[:4]) if cities else country
    cover_summary = str(b.get("cover_summary") or "").strip() or _truncate(" ".join(said[used:used + 2]), 240)

    arrival = str(itinerary_dict.get("arrival_date") or "")
    month = re.match(r"^\d{4}-(\d{2})", arrival)
    season = str(b.get("season_label") or (f"{_MONTHS[int(month.group(1)) - 1]} JOURNEY" if month and 1 <= int(month.group(1)) <= 12 else "NIGHTS / DAYS")).upper()
    if len(countries) > 1:
        stat1 = (str(len(countries)), "COUNTRIES")
    else:
        stat1 = ("1 COUNTRY", countries[0].upper())
    stats = [stat1, (f"{num_nights} N / {num_days} D", season), (start.upper(), trip_type)]

    # Tour highlights page
    region_word = {"europe": "European", "thailand_malaysia": "Asian", "africa": "African",
                   "central_asia": "Silk Road"}.get(template, "")
    highlights_headline = str(b.get("highlights_headline") or trip_name).upper()
    highlights_intro = str(b.get("highlights_intro") or
                           f"Discover the landscapes, heritage and memorable moments of your {region_word + ' ' if region_word else ''}journey.")
    items: List[Dict[str, str]] = []
    used_icons: List[str] = []
    for raw in b.get("tour_highlights") or []:
        if not isinstance(raw, dict):
            continue
        label = str(raw.get("label") or raw.get("title") or "").strip()
        text = str(raw.get("text") or raw.get("description") or "").strip()
        if not label or not text:
            continue
        kind = str(raw.get("icon") or "").lower()
        kind = kind if kind in _ICON_KINDS and kind not in used_icons else _icon_for(f"{label} {raw.get('places', '')} {text}", used_icons)
        used_icons.append(kind)
        items.append({"label": label, "places": str(raw.get("places") or "").strip(), "text": text, "icon": kind})
    if not items:
        picks = days if len(days) <= 4 else [days[round(i * (len(days) - 1) / 3)] for i in range(4)]
        chat_highlights = [str(h).strip() for h in version.get("trip_highlights") or [] if str(h).strip()]
        for n, d in enumerate(picks):
            acts = [a for a in d.get("activities") or [] if a.get("title")]
            text = _truncate(_sentences(d.get("summary") or "")[0] if d.get("summary") else
                             "; ".join(d.get("highlights") or []) or
                             " ".join(f"{a['title']}: {_sentences(a.get('description') or '')[0]}" if a.get("description")
                                      else f"{a['title']}." for a in acts[:2]), 160)
            if not text:
                continue
            label = (d.get("destination_city") or d.get("title") or "").strip()
            places = chat_highlights[n] if n < len(chat_highlights) else                 ", ".join(a.get("title") for a in (d.get("activities") or [])[:2] if a.get("title"))
            kind = _icon_for(f"{d.get('title', '')} {places} {text}", used_icons)
            used_icons.append(kind)
            items.append({"label": label, "places": places or (d.get("title") or ""), "text": text, "icon": kind})
    items = items[:4]

    # Day pages
    reached = _reached_stops(stops, days)
    day_pages = []
    for i, d in enumerate(days):
        number = int(d.get("day_number") or i + 1)
        last = i == len(days) - 1
        points = [p for p in (d.get("activity_points") or []) if str(p).strip()]
        if not points:
            for a in d.get("activities") or []:
                if not a.get("title"):
                    continue
                first = _sentences(a.get("description") or "")
                points.append(f"**{a['title'].strip()}**" + (f": {_truncate(first[0], 120)}" if first else ""))
            if len(points) < 4:
                points += [h for h in d.get("highlights") or [] if str(h).strip()][: 6 - len(points)]
        overnight = str(d.get("overnight") or "").strip()
        if not overnight:
            single_base = accommodations[0].get("location") if len(accommodations) == 1 else None
            overnight = "Departure - no overnight stay" if last and num_days > num_nights else (
                d.get("destination_city") or single_base or "To be confirmed")
        driving = str(d.get("driving_time") or "").strip() or _hours_text(d.get("driving_hours"))
        captions = [str(c).strip() for c in d.get("photo_captions") or [] if str(c).strip()]
        day_pages.append({
            "number": number,
            "title": (d.get("title") or f"Day {number}").upper(),
            "route": _clean_route(d.get("route_summary") or (
                f"{d.get('origin_city')} - {d.get('destination_city')}" if d.get("origin_city") and d.get("destination_city")
                else d.get("destination_city") or "")),
            "distance": str(d.get("distance") or "").strip(),
            "driving": driving or ("Short local transfers" if not self_drive else "No long drive today"),
            "points": [str(p).strip() for p in points[:6]],
            "overnight": overnight,
            "meals": (d.get("meals") or "Own arrangements").strip(),
            "note": str(d.get("travel_note") or d.get("tip") or "").strip(),
            "captions": captions,
            "photo_query": d.get("photo_query") or "",
            "photo_query_2": d.get("photo_query_2") or "",
            "reached": reached[i] if i < len(reached) else 0,
            "glance_overnight": "Departure" if overnight.lower().startswith("departure") else overnight.split(",")[0].strip(),
        })

    # Journey at a glance
    if len(countries) > 1:
        glance_sub = f"{num_nights} NIGHTS / {num_days} DAYS / {len(countries)} COUNTRIES"
    elif trip_type == "ROUND TRIP":
        glance_sub = f"{num_nights} NIGHTS / {num_days} DAYS / {start.upper()} ROUND TRIP"
    else:
        glance_sub = f"{num_nights} NIGHTS / {num_days} DAYS / {countries[0].upper()}"
    notes = [{"heading": str(n.get("heading") or "").upper(), "text": str(n.get("text") or "").strip()}
             for n in b.get("glance_notes") or [] if isinstance(n, dict) and n.get("heading") and n.get("text")]
    if not notes:
        if accommodations:
            parts = [f"{a.get('location') or 'Hotel'} ({a.get('nights') or 1})" for a in accommodations]
            cats = sorted({a.get("hotel_category") for a in accommodations if a.get("hotel_category")})
            meals = sorted({a.get("meal_preferences") for a in accommodations if a.get("meal_preferences")})
            named = [f"{a['hotel_name']} ({a.get('location') or ''})".replace(" ()", "") for a in accommodations
                     if a.get("hotel_name") and "confirm" not in a["hotel_name"].lower()]
            text = f"{_nights_word(num_nights)} nights: {'; '.join(parts)}."
            if cats:
                text += f" Proposed accommodation: {' / '.join(cats)} hotels" + (f" with {' / '.join(m.lower() for m in meals)}" if meals else "") + "."
            if named:
                text += f" Hotels: {'; '.join(named)}."
            notes.append({"heading": "HOTELS & MEALS", "text": text})
        transport = " ".join(filter(None, [t.get("details") for t in transportations] +
                                    [t.get("cross_border_notes") for t in transportations]))
        if transport or version.get("important_info"):
            notes.append({"heading": "YOUR SELF-DRIVE JOURNEY" if self_drive else "YOUR TRANSPORT",
                          "text": _truncate(" ".join(filter(None, [transport, version.get("important_info")])), 420)})
        extras = [s for s in version.get("suggestions") or [] if str(s).strip()]
        if extras:
            notes.append({"heading": "OPTIONAL EXPERIENCES", "text": _truncate(" ".join(
                s if s.rstrip().endswith(".") else s.rstrip() + "." for s in extras), 420)})
        good = [s for s in version.get("good_to_know") or [] if str(s).strip()]
        if good and len(notes) < 4:
            notes.append({"heading": "GOOD TO KNOW", "text": _truncate(" ".join(
                s if s.rstrip().endswith(".") else s.rstrip() + "." for s in good), 420)})
    footnote = str(b.get("glance_footnote") or (
        "Driving figures exclude sightseeing and border queues. Photographs illustrate destinations; seasonal scenery may differ."
        if self_drive else "Timings are estimates and exclude sightseeing. Photographs illustrate destinations; seasonal scenery may differ."))

    # Best locations for photography
    spots = [{"title": str(s.get("title") or "").upper(), "text": str(s.get("text") or "").strip()}
             for s in b.get("photo_spots") or [] if isinstance(s, dict) and s.get("title") and s.get("text")]
    if not spots:
        for d in day_pages:
            subject = d["photo_query"] or (d["captions"][0] if d["captions"] else "")
            highlight = next((h for h in (days[day_pages.index(d)].get("highlights") or []) if str(h).strip()), "")
            if subject or highlight:
                spots.append({"title": _truncate(_plain(subject) or d["title"], 40).upper(),
                              "text": _truncate(highlight or f"Photo stop on Day {d['number']}: {d['title'].title()}.", 140)})
        if len(spots) > 4:
            spots = [spots[round(i * (len(spots) - 1) / 3)] for i in range(4)]
    spots = spots[:4]

    return {
        "country": country, "countries": countries, "cities": cities, "title": title,
        "num_days": num_days, "num_nights": num_nights, "self_drive": self_drive, "europe": europe,
        "collection": collection, "series": series, "trip_name": trip_name.upper(),
        "duration": f"{num_nights} NIGHTS / {num_days} DAYS", "tagline": tagline, "cover_summary": cover_summary,
        "stats": stats, "stops": stops, "route_line": "  -  ".join(s.upper() for s in stops),
        "header": f"{series} / {trip_name.upper()}",
        "highlights_headline": highlights_headline, "highlights_intro": highlights_intro, "highlights": items,
        "days": day_pages,
        "glance_sub": glance_sub, "glance_notes": notes[:4], "glance_footnote": footnote,
        "photo_intro": str(b.get("photo_spots_intro") or "Landscapes, architecture and viewpoints along your route."),
        "photo_spots": spots,
        "inclusions": [str(i) for i in version.get("inclusions") or [] if str(i).strip()],
        "exclusions": [str(i) for i in version.get("exclusions") or [] if str(i).strip()],
        "inclusions_note": str(b.get("inclusions_note") or "Package basis for your quotation"),
        "exclusions_note": str(b.get("exclusions_note") or "Unless expressly included in the quotation"),
    }


# --- Styles ----------------------------------------------------------------

def _styles() -> Dict[str, ParagraphStyle]:
    return {
        "page_title": ParagraphStyle("PageTitle", fontName=DISPLAY, fontSize=29, leading=34, textColor=NAVY, spaceAfter=3 * mm),
        "intro": ParagraphStyle("Intro", fontName=TEXT, fontSize=9.4, leading=13.5, textColor=INK),
        "sub_bold": ParagraphStyle("SubBold", fontName=BOLD, fontSize=9.6, leading=13, textColor=NAVY),
        "red_head": ParagraphStyle("RedHead", fontName=DISPLAY, fontSize=16.5, leading=20, textColor=ORANGE),
        "day_head": ParagraphStyle("DayHead", fontName=DISPLAY, fontSize=12.5, leading=15, textColor=ORANGE, alignment=TA_CENTER),
        "hl_title": ParagraphStyle("HlTitle", fontName=DISPLAY, fontSize=14.5, leading=18, textColor=NAVY),
        "hl_places": ParagraphStyle("HlPlaces", fontName=BOLD, fontSize=8.2, leading=11, textColor=ORANGE, spaceBefore=2.6 * mm),
        "hl_text": ParagraphStyle("HlText", fontName=TEXT, fontSize=9.2, leading=13, textColor=INK, spaceBefore=1.6 * mm),
        "body": ParagraphStyle("Body", fontName=TEXT, fontSize=9.6, leading=14.6, textColor=INK),
        "bullet": ParagraphStyle("Bullet", fontName=TEXT, fontSize=9.2, leading=13.4, textColor=INK, leftIndent=4.6 * mm,
                                 bulletIndent=0, bulletFontName=BOLD, bulletColor=ORANGE, bulletFontSize=9),
        "label_white": ParagraphStyle("LabelWhite", fontName=DISPLAY, fontSize=7.4, leading=9, textColor=WHITE),
        "value_white": ParagraphStyle("ValueWhite", fontName=TEXT, fontSize=8.4, leading=11, textColor=WHITE),
        "box_label": ParagraphStyle("BoxLabel", fontName=DISPLAY, fontSize=8.6, leading=11, textColor=NAVY),
        "box_value": ParagraphStyle("BoxValue", fontName=TEXT, fontSize=9.2, leading=12, textColor=INK),
        "note": ParagraphStyle("Note", fontName=TEXT, fontSize=7.4, leading=10, textColor=INK),
        "caption": ParagraphStyle("Caption", fontName=TEXT, fontSize=6.8, leading=8.5, textColor=MUTED),
        "glance_day": ParagraphStyle("GlanceDay", fontName=BOLD, fontSize=9.6, leading=12, textColor=NAVY),
        "glance_text": ParagraphStyle("GlanceText", fontName=TEXT, fontSize=8.6, leading=11.5, textColor=INK),
        "spot_title": ParagraphStyle("SpotTitle", fontName=DISPLAY, fontSize=12, leading=15, textColor=NAVY),
        "col_head": ParagraphStyle("ColHead", fontName=DISPLAY, fontSize=18.5, leading=22, textColor=NAVY),
        "col_note": ParagraphStyle("ColNote", fontName=TEXT, fontSize=8.2, leading=11, textColor=INK, spaceBefore=1.5 * mm, spaceAfter=3.5 * mm),
        "inc": ParagraphStyle("Inc", fontName=TEXT, fontSize=8.8, leading=12.6, textColor=INK, leftIndent=4.2 * mm,
                              bulletIndent=0, bulletFontName=BOLD, bulletColor=ORANGE, bulletFontSize=8, spaceAfter=3.4 * mm),
        "terms_head": ParagraphStyle("TermsHead", fontName=DISPLAY, fontSize=10, leading=13, textColor=NAVY, spaceAfter=2 * mm),
        "terms": ParagraphStyle("Terms", fontName=TEXT, fontSize=7.9, leading=11.2, textColor=INK),
        "credit": ParagraphStyle("Credit", fontName=TEXT, fontSize=6.2, leading=8.2, textColor=MUTED),
    }


def _tbl(rows, widths, style) -> Table:
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle(style))
    return t


_NO_PAD = [("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]


def _height(flowables: List[Flowable]) -> float:
    total = 0.0
    for f in flowables:
        _w, h = f.wrap(CONTENT_W, BODY_H)
        total += h + getattr(f, "getSpaceBefore", lambda: 0)() + getattr(f, "getSpaceAfter", lambda: 0)()
    return total


def _photo_row(photos: List[Tuple[Path, str]], st, height: float = 21 * mm) -> Optional[Table]:
    photos = [p for p in photos if p and p[0]][:2]
    if not photos:
        return None
    gap = 4.4 * mm
    cell = (CONTENT_W - gap) / 2
    imgs = [CroppedImage(p, cell, height) for p, _c in photos]
    caps = [Paragraph(_e(c), st["caption"]) if c else Spacer(1, 1) for _p, c in photos]
    while len(imgs) < 2:
        imgs.append(Spacer(1, 1))
        caps.append(Spacer(1, 1))
    return _tbl([imgs, caps], [cell + gap, cell], _NO_PAD + [("TOPPADDING", (0, 1), (-1, 1), 1.8 * mm), ("VALIGN", (0, 0), (-1, -1), "TOP")])


# --- Pages -----------------------------------------------------------------

def _draw_cover(c, doc, data: Dict[str, Any]) -> None:
    br = data["brochure"]
    c.saveState()
    photo = data["cover_photo"]
    if photo:
        _draw_cover_image(c, photo, 0, 0, W, H)
        c.setFillColor(NAVY)
        c.setFillAlpha(0.6)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setFillAlpha(1)
    else:
        c.setFillColor(NAVY)
        c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setFillColor(ORANGE)
    c.rect(0, H - 3.4 * mm, W, 3.4 * mm, stroke=0, fill=1)
    c.rect(0, 0, W, 3.4 * mm, stroke=0, fill=1)

    logo_w = 45 * mm
    c.drawImage(str(LOGO_LIGHT), (W - logo_w) / 2, H - 35.5 * mm, width=logo_w, height=logo_w * LOGO_RATIO, mask="auto")

    left = 15.5 * mm
    text_w = W - 2 * left
    c.setFillColor(WHITE)
    c.setFont(DISPLAY, 9.5)
    c.drawString(left, H - 59 * mm, br["collection"])

    y = H - 78 * mm
    c.setFont(DISPLAY, 44)
    c.drawString(left, y, _truncate(br["series"], 28))
    size = 44
    lines = _wrap_title(br["trip_name"], DISPLAY, size, text_w)
    while len(lines) > 3 and size > 28:
        size -= 3
        lines = _wrap_title(br["trip_name"], DISPLAY, size, text_w)
    c.setFillColor(ORANGE)
    y -= size * 0.47 * mm
    for line in lines[:3]:
        c.setFont(DISPLAY, _fit_size(line, DISPLAY, size, text_w, min_size=20))
        c.drawString(left, y, line)
        y -= size * 0.45 * mm
    y -= 4 * mm
    c.setFillColor(WHITE)
    c.setFont(BOLD, 12)
    c.drawString(left, y, br["duration"])
    y -= 9.5 * mm
    c.setFont(TEXT, 10.5)
    for line in _wrap_words(br["tagline"], TEXT, 10.5, text_w)[:2]:
        c.drawString(left, y, line)
        y -= 5.2 * mm

    # Country pills, as in the two-country reference (one country is shown in the stats instead)
    if len(br["countries"]) > 1:
        y -= 7 * mm
        x = left
        c.setStrokeColor(WHITE)
        c.setLineWidth(0.8)
        for name in br["countries"][:4]:
            label = name.upper()
            pw = max(21 * mm, pdfmetrics.stringWidth(label, DISPLAY, 7.2) + 10 * mm)
            c.roundRect(x, y - 3.6 * mm, pw, 10 * mm, 5 * mm, stroke=1, fill=0)
            c.setFont(DISPLAY, 7.2)
            c.drawCentredString(x + pw / 2, y - 0.3 * mm, label)
            x += pw + 2.5 * mm

    stat_y = H * 0.378
    for x, (value, label) in zip((left, left + 67 * mm, left + 137.5 * mm), br["stats"]):
        c.setFont(DISPLAY, _fit_size(value, DISPLAY, 27, 52 * mm, min_size=14))
        c.drawString(x, stat_y, value)
        c.setFont(DISPLAY, 7)
        c.drawString(x, stat_y - 12.5 * mm, _truncate(label, 34))

    y = H * 0.255
    c.setFont(TEXT, 10.5)
    for line in _wrap_words(br["cover_summary"], TEXT, 10.5, W - left - 16 * mm)[:4]:
        c.drawString(left, y, line)
        y -= 5.3 * mm

    c.setFont(DISPLAY, 8.5)
    c.drawString(left, 41.5 * mm, "DESIGNED BY ROMFORD HOLIDAYS")
    c.setFont(TEXT, _fit_size(br["route_line"], TEXT, 6.4, text_w, min_size=4.5))
    c.drawString(left, 27.5 * mm, br["route_line"])
    c.restoreState()


def _draw_interior(c, doc, data: Dict[str, Any]) -> None:
    c.saveState()
    logo_w = 36 * mm
    c.drawImage(str(LOGO_DARK), MARGIN, H - 16.4 * mm, width=logo_w, height=logo_w * LOGO_RATIO, mask="auto")
    c.setFillColor(NAVY)
    header = data["header"]
    c.setFont(DISPLAY, _fit_size(header, DISPLAY, 7.4, 85 * mm, min_size=5))
    c.drawRightString(W - 43 * mm, H - 8.6 * mm, header)
    c.restoreState()
    _draw_footer(c, doc.page, data["contact"])


def _highlights_page(br, ctx, st) -> List[Flowable]:
    out: List[Flowable] = [Spacer(1, 6 * mm), Paragraph(_e(br["highlights_headline"]), st["page_title"]),
                           Paragraph(_e(br["highlights_intro"]), st["intro"]), Spacer(1, 6 * mm)]
    if ctx["hero"]:
        out += [CroppedImage(ctx["hero"], CONTENT_W, 74 * mm), Spacer(1, 7 * mm)]
    if not br["highlights"]:
        return out
    out += [Paragraph("TOUR HIGHLIGHTS", st["red_head"]), Spacer(1, 4 * mm)]
    rows = []
    for item in br["highlights"]:
        text = [Paragraph(_e(item["label"].upper()), st["hl_title"])]
        if item["places"]:
            text.append(Paragraph(_e(item["places"].upper()), st["hl_places"]))
        text.append(Paragraph(_e(_truncate(item["text"], 190)), st["hl_text"]))
        rows.append([HighlightIcon(item["icon"]), text])
    style = _NO_PAD + [("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4.5 * mm),
                       ("BOTTOMPADDING", (0, 0), (-1, -1), 5 * mm), ("TOPPADDING", (0, 0), (0, -1), 7.5 * mm)]
    for r in range(len(rows) - 1):
        style.append(("LINEBELOW", (1, r), (1, r), 0.6, LINE))
    out.append(_tbl(rows, [23.6 * mm, CONTENT_W - 23.6 * mm], style))
    return out


def _info_bar(day, st, self_drive: bool) -> Table:
    labels = ["ROUTE"]
    values = [day["route"] or "-"]
    widths = [0.555]
    if day["distance"]:
        labels.append("APPROX. DISTANCE")
        values.append(day["distance"])
        widths.append(0.222)
    labels.append("DRIVING TIME" if self_drive else "TRAVEL TIME")
    values.append(day["driving"])
    widths.append(1 - sum(widths))
    if len(widths) == 2:
        widths = [0.777, 0.223]
    rows = [[Paragraph(lbl, st["label_white"]) for lbl in labels], [Paragraph(_e(v), st["value_white"]) for v in values]]
    return _tbl(rows, [w * CONTENT_W for w in widths], [
        ("BACKGROUND", (0, 0), (-1, -1), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.2 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("TOPPADDING", (0, 0), (-1, 0), 4.2 * mm), ("BOTTOMPADDING", (0, 0), (-1, 0), 1.6 * mm),
        ("TOPPADDING", (0, 1), (-1, 1), 0.5 * mm), ("BOTTOMPADDING", (0, 1), (-1, 1), 5.6 * mm),
    ])


def _activity_list(points: List[str], st) -> Table:
    """Activity bullets in pairs, each pair closed by a thin rule (reference layout)."""
    rows = []
    for i in range(0, len(points), 2):
        rows.append([[Paragraph(_rich(p), st["bullet"], bulletText="•") for p in points[i:i + 2]]])
    style = _NO_PAD + [("TOPPADDING", (0, 0), (-1, -1), 1.8 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2 * mm),
                       ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE)]
    return Table(rows, colWidths=[CONTENT_W - 30 * mm], style=TableStyle(style), hAlign="CENTER")


def _overnight_box(day, st) -> Table:
    rows = [[Paragraph("OVERNIGHT", st["box_label"]), Paragraph(_e(day["overnight"]), st["box_value"])],
            [Paragraph("MEALS", st["box_label"]), Paragraph(_e(day["meals"]), st["box_value"])]]
    return _tbl(rows, [36.5 * mm, CONTENT_W - 36.5 * mm], [
        ("BACKGROUND", (0, 0), (-1, -1), BEIGE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.4 * mm), ("TOPPADDING", (0, 0), (-1, 0), 3.4 * mm),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 3.4 * mm), ("TOPPADDING", (0, 1), (-1, 1), 1.6 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 1.6 * mm),
    ])


def _day_page(day, br, ctx, st) -> List[Flowable]:
    """One day on exactly one page: the banner shrinks (93 mm down to 50 mm) to make room for long days."""
    number = day["number"]
    photos = ctx["day_photos"].get(number, [])
    banner_photo = photos[0][0] if photos else None
    small = list(ctx["small_photos"].get(number, []))
    points = day["points"] or ["Free time to explore at your own pace."]

    def parts(points_now, with_photos):
        top = []
        if len(br["stops"]) > 1:
            top += [Spacer(1, 6 * mm), RouteStepper(br["stops"], day["reached"], CONTENT_W), Spacer(1, 3.5 * mm)]
        else:
            top += [Spacer(1, 6 * mm)]
        top += [_info_bar(day, st, br["self_drive"]), Spacer(1, 8 * mm),
                Paragraph(f"YOUR DAY {number} ACTIVITIES", st["day_head"]), Spacer(1, 3 * mm),
                _activity_list(points_now, st), Spacer(1, 9 * mm), _overnight_box(day, st)]
        if day["note"]:
            note = day["note"] if day["note"].lower().startswith("travel note") else f"Travel note: {day['note']}"
            top += [Spacer(1, 2.6 * mm), Paragraph(_rich(_truncate(note, 260)), st["note"])]
        bottom = []
        row = _photo_row(small, st) if with_photos else None
        if row:
            bottom = [row]
        return top, bottom

    for points_now, with_photos in ((points, True), (points[:4], True), (points[:4], False)):
        top, bottom = parts(points_now, with_photos)
        rest = _height(top) + _height(bottom) + 5 * mm
        if BODY_H - rest >= 50 * mm:
            break
    banner_h = max(50 * mm, min(93 * mm, BODY_H - rest))
    page = [DayBanner(banner_photo, CONTENT_W, banner_h, f"DAY {number:02d}", day["title"])] + top
    if bottom:
        page += [PushDown(_height(bottom))] + bottom
    return page


def _glance_page(br, st) -> List[Flowable]:
    """One page, like the reference: day rows, up to four notes, footnote. Tightens, then drops notes, to fit."""
    def build(pad, gap, notes, flat=False):
        out: List[Flowable] = [Spacer(1, 6 * mm), Paragraph("YOUR JOURNEY AT A GLANCE", st["page_title"]),
                               Paragraph(_e(br["glance_sub"]), st["sub_bold"]), Spacer(1, 9 * mm)]
        for d in br["days"]:
            row = _tbl([[Paragraph(f"DAY {d['number']}", st["glance_day"]), Paragraph(_e(d["route"] or d["title"].title()), st["glance_text"]),
                         Paragraph(_e(d["glance_overnight"]), st["glance_text"])]],
                       [23.6 * mm, CONTENT_W * 0.75 - 23.6 * mm, CONTENT_W * 0.25], [
                ("BACKGROUND", (0, 0), (-1, -1), ROW_GREY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4 * mm), ("TOPPADDING", (0, 0), (-1, -1), pad),
                ("BOTTOMPADDING", (0, 0), (-1, -1), pad)])
            out += [row, Spacer(1, 3 * mm if pad > 3 * mm else 1.6 * mm)]
        for note in notes:
            block = [Spacer(1, gap), Paragraph(_e(note["heading"]), st["red_head"]), Spacer(1, 3.5 * mm),
                     Paragraph(_e(note["text"]), st["body"])]
            out += block if flat else [KeepTogether(block)]
        out += [Spacer(1, gap), Paragraph(_e(br["glance_footnote"]), st["note"])]
        return out

    notes = list(br["glance_notes"][:4])
    while True:
        for pad, gap in ((4.6 * mm, 10 * mm), (3 * mm, 7 * mm), (2 * mm, 5 * mm)):
            if _height(build(pad, gap, notes, flat=True)) <= BODY_H - 2 * mm:
                return build(pad, gap, notes)
        if not notes:
            return build(pad, gap, notes)
        notes.pop()


def _photo_spots_page(br, ctx, st) -> List[Flowable]:
    out: List[Flowable] = [Spacer(1, 6 * mm), Paragraph("BEST LOCATIONS FOR PHOTOGRAPHY", st["page_title"]),
                           Paragraph(_e(br["photo_intro"]), st["intro"]), Spacer(1, 7 * mm)]
    row = _photo_row(ctx["spot_photos"], st, height=68 * mm)
    if row:
        out += [row, Spacer(1, 6 * mm)]
    rows = [[[Paragraph(_e(s["title"]), st["spot_title"]), Spacer(1, 1.8 * mm), Paragraph(_e(s["text"]), st["body"])]]
            for s in br["photo_spots"]]
    if rows:
        style = _NO_PAD + [("TOPPADDING", (0, 0), (-1, -1), 3.4 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.6 * mm),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE)]
        out.append(_tbl(rows, [CONTENT_W], style))
    return out


def _package_page(br, ctx, st) -> List[Flowable]:
    out: List[Flowable] = [Spacer(1, 6 * mm), Paragraph("PACKAGE INCLUSIONS &amp; EXCLUSIONS", st["page_title"]),
                           Paragraph("Proposed arrangements - subject to the final quotation and booking confirmation.", st["intro"]),
                           Spacer(1, 7 * mm)]
    if ctx["package_photo"]:
        out += [CroppedImage(ctx["package_photo"], CONTENT_W, 57 * mm), Spacer(1, 8 * mm)]
    inc = [Paragraph("PROPOSED INCLUSIONS", st["col_head"]), Paragraph(_e(br["inclusions_note"]), st["col_note"])]
    inc += [Paragraph(_e(i), st["inc"], bulletText="•") for i in br["inclusions"] or ["To be confirmed."]]
    exc = [Paragraph("EXCLUSIONS", st["col_head"]), Paragraph(_e(br["exclusions_note"]), st["col_note"])]
    exc += [Paragraph(_e(i), st["inc"], bulletText="•") for i in br["exclusions"] or ["Unless expressly included in the quotation."]]
    half = CONTENT_W / 2
    out.append(_tbl([[inc, exc]], [half, half], _NO_PAD + [("VALIGN", (0, 0), (-1, -1), "TOP"),
                                                            ("RIGHTPADDING", (0, 0), (0, 0), 6 * mm)]))
    terms = (
        "This itinerary does not confirm reservations. Availability and quotation validity are stated in your offer. "
        "Cancellation and refund conditions follow the booked suppliers' terms. Written confirmation and payment are "
        "required to secure services."
    )
    box = _tbl([[[Paragraph("BOOKING TERMS", st["terms_head"]), Paragraph(terms, st["terms"])]]], [CONTENT_W], [
        ("BACKGROUND", (0, 0), (-1, -1), BEIGE), ("LEFTPADDING", (0, 0), (-1, -1), 4.2 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8 * mm), ("TOPPADDING", (0, 0), (-1, -1), 4 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5 * mm)])
    tail: List[Flowable] = [box]
    if ctx["credits"]:
        credits = "; ".join(ctx["credits"][:10])
        tail += [Spacer(1, 2.5 * mm), Paragraph(
            f"<b>PHOTOGRAPHY SOURCES</b>&nbsp;&nbsp;{_e(_truncate(credits, 900))}. Destination photographs are illustrative; "
            "conditions may vary.", st["credit"])]
    out += [Spacer(1, 6 * mm), PushDown(_height(tail))] + tail
    return out


# --- Photo plan for the brochure ---------------------------------------------

def _manual_photos(manual: List[Dict[str, Any]], days: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Photos picked by staff from the Image Database ("Manually"): only these pictures are used, nothing is looked up.

    manual: [{"path": Path, "place": str, "country": str}] in the order staff selected them.
    The first picture is the cover. Each day banner gets the picture whose place is named in that day's text; pictures
    that match no day are handed out in the order selected (so picking Austria first, then Germany, follows the trip).
    """
    numbers = [int(d.get("day_number") or i + 1) for i, d in enumerate(days)]
    items = [dict(m, caption=(m.get("place") or m.get("country") or "").strip()) for m in manual]
    if not items:
        return {"cover": None, "hero": None, "days": {n: [] for n in numbers}, "credits": [], "manual": True}

    def day_text(day: Dict[str, Any]) -> str:
        return " ".join([_day_text(day), day.get("origin_city") or "", day.get("route_summary") or ""])

    def score(item: Dict[str, Any], day: Dict[str, Any]) -> int:
        text, place = day_text(day), item.get("place") or ""
        points = 0
        if place:
            points += 3 if photo_lookup.mentions([place], text) else sum(1 for w in _subject_terms(place) if photo_lookup.mentions([w], text))
        if item.get("country") and photo_lookup.mentions([item["country"]], text):
            points += 1
        return points

    def assign(slot: Dict[int, int], free_days: List[int], free_items: List[int]) -> None:
        """Best place-name matches first, then whatever is left in the order selected."""
        pairs = sorted(((score(items[i], days[d]), -i, -d) for i in free_items for d in free_days), reverse=True)
        taken_items: set = set()
        for pts, neg_i, neg_d in pairs:
            i, d = -neg_i, -neg_d
            if pts > 0 and i not in taken_items and d not in slot:
                slot[d] = i
                taken_items.add(i)
        rest = [i for i in free_items if i not in taken_items]
        for d in free_days:
            if d not in slot and rest:
                slot[d] = rest.pop(0)

    cover_index = 0
    # With more pictures than days the cover keeps its own picture; otherwise it may repeat as a day photo.
    pool = list(range(len(items))) if len(items) <= len(days) else list(range(1, len(items)))
    banner: Dict[int, int] = {}
    assign(banner, list(range(len(days))), pool)
    used = set(banner.values())
    spare = [i for i in range(len(items)) if i not in used and i != cover_index]
    second: Dict[int, int] = {}
    assign(second, list(range(len(days))), spare)
    leftover = [i for i in spare if i not in second.values()]
    hero_index = leftover[0] if leftover else next((i for i in range(len(items)) if i != cover_index), cover_index)

    out_days: Dict[int, List[Tuple[Path, str]]] = {}
    for d, number in enumerate(numbers):
        out_days[number] = [(Path(items[i]["path"]), items[i]["caption"]) for i in (banner.get(d), second.get(d)) if i is not None]
    return {"cover": Path(items[cover_index]["path"]), "hero": Path(items[hero_index]["path"]), "days": out_days,
            "credits": [], "manual": True}


def _plan_photos(br: Dict[str, Any], photos: Dict[str, Any]) -> Dict[str, Any]:
    """Small photos per day (the day's second photo, then 'Coming next' / journey memories), photo-spot and package photos."""
    day_photos = photos["days"]
    numbers = [d["number"] for d in br["days"]]
    by_number = {d["number"]: d for d in br["days"]}

    manual = bool(photos.get("manual"))

    def caption_for(number: int, slot: int, fallback: str) -> str:
        if manual:  # the picture's own place name, not the AI's idea of the photo
            return fallback
        d = by_number.get(number) or {}
        if len(d.get("captions") or []) > slot:
            return d["captions"][slot]
        query = d.get("photo_query_2" if slot else "photo_query") or ""
        return _plain(query) or fallback

    small: Dict[int, List[Tuple[Path, str]]] = {}
    for i, number in enumerate(numbers):
        own = day_photos.get(number, [])
        row: List[Tuple[Path, str]] = []
        if len(own) > 1:
            row.append((own[1][0], caption_for(number, 1, own[1][1])))
        elif own:
            row.append((own[0][0], caption_for(number, 0, own[0][1])))
        if i + 1 < len(numbers) and day_photos.get(numbers[i + 1]):
            nxt = numbers[i + 1]
            row.append((day_photos[nxt][0][0], "Coming next: " + (
                day_photos[nxt][0][1] if manual and day_photos[nxt][0][1] else caption_for(nxt, 0, by_number[nxt]["title"].title()))))
        elif i == len(numbers) - 1:  # journey memories only on the last day, as in the reference brochures
            earlier = next((day_photos[n][0] for n in numbers[: max(i, 1)] if day_photos.get(n)), None) or (
                (photos["cover"], br["trip_name"].title()) if photos.get("cover") else None)
            if earlier:
                row.append((earlier[0], f"Journey memories: {_plain(earlier[1]) or br['trip_name'].title()}"))
        if len(row) == 2 and row[0][0] == row[1][0]:
            row = row[:1]
        small[number] = row

    spot_photos: List[Tuple[Path, str]] = []
    middle = numbers[len(numbers) // 3:] + numbers[: len(numbers) // 3]
    for number in middle:
        for path, cap in day_photos.get(number, [])[:2]:
            if all(path != p for p, _c in spot_photos) and path not in (photos.get("cover"), photos.get("hero")):
                spot_photos.append((path, caption_for(number, 0, cap)))
                break
        if len(spot_photos) == 2:
            break
    package = None
    for candidate in [p for n in reversed(numbers) for p, _c in day_photos.get(n, [])] + [photos.get("hero"), photos.get("cover")]:
        if candidate and all(candidate != p for p, _c in spot_photos) and candidate != photos.get("hero"):
            package = candidate
            break
    return {"small": small, "spots": spot_photos, "package": package or photos.get("hero") or photos.get("cover")}


# --- Public API ------------------------------------------------------------

def style_for_template(template_name: Optional[str]) -> str:
    """Which office contact the PDF shows: Europe office for European trips, Southeast Asia office otherwise."""
    return "europe" if (template_name or "").lower() == "europe" else "thailand"


def generate_itinerary_pdf(
    itinerary_dict: Dict[str, Any],
    filename: str,
    template_name: str = "other",
    online_photos: Optional[bool] = None,
    manual_photos: Optional[List[Dict[str, Any]]] = None,
) -> Path:
    """Generate the branded, customer-facing Romford Holidays itinerary PDF (reference brochure pattern).

    manual_photos: pictures staff picked in the Image Database. When given, only these are used (no photo lookup)."""
    output_path = PDF_STORAGE_DIR / filename
    contact = CONTACTS[style_for_template(template_name)]
    online = settings.PDF_ONLINE_IMAGES if online_photos is None else online_photos

    version = itinerary_dict.get("active_version") or {}
    days = version.get("days", []) or []
    br = build_brochure(itinerary_dict, template_name)

    hints = dict(version.get("photo_queries") or {})
    if manual_photos is not None:
        photos = _manual_photos(manual_photos, days)
    else:
        photos = _collect_photos(br["country"], br["cities"], days, online, br["title"], hints)
    plan = _plan_photos(br, photos)
    ctx = {
        "hero": photos["hero"], "day_photos": photos["days"], "credits": photos["credits"],
        "small_photos": plan["small"], "spot_photos": plan["spots"], "package_photo": plan["package"],
    }

    doc = BaseDocTemplate(
        str(output_path), pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=BODY_TOP, bottomMargin=BODY_BOTTOM,
        title=br["title"], author="Romford Holidays", subject=f"{br['country']} itinerary",
    )
    cover_frame = Frame(0, 0, W, H, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="cover")
    body_frame = Frame(MARGIN, BODY_BOTTOM, CONTENT_W, BODY_H, leftPadding=0, rightPadding=0, topPadding=0,
                       bottomPadding=0, id="body")
    doc.addPageTemplates([
        PageTemplate(id="Cover", frames=[cover_frame], onPage=partial(_draw_cover, data={
            "brochure": br, "cover_photo": photos["cover"]})),
        PageTemplate(id="Interior", frames=[body_frame], onPage=partial(_draw_interior, data={
            "contact": contact, "header": br["header"]})),
    ])

    st = _styles()
    story: List[Flowable] = [NextPageTemplate("Interior"), PageBreak()]
    story += _highlights_page(br, ctx, st)
    for day in br["days"]:
        story.append(PageBreak())
        story += _day_page(day, br, ctx, st)
    story.append(PageBreak())
    story += _glance_page(br, st)
    if len(br["photo_spots"]) >= 2:
        story.append(PageBreak())
        story += _photo_spots_page(br, ctx, st)
    story.append(PageBreak())
    story += _package_page(br, ctx, st)

    doc.build(story)
    return output_path
