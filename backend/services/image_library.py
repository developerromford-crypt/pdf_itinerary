"""Image Database: country lists per region folder, picture processing, and downloading pasted links.

Staff add pictures to a country inside a region folder (Europe, Asia, ...). Pictures are normalised to JPEG and stored
in the database, so they are available on every server instance. When a PDF is made with "Manually", only the pictures
staff selected are used.
"""
import base64
import hashlib
import io
import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx
from PIL import Image, ImageOps

# --- Countries per region folder ------------------------------------------------------------------------------------
# Kept in step with the destination folders used by the Itinerary Library (Turkey and Cyprus sit in Europe;
# Georgia, Armenia and Azerbaijan in Central Asia).
REGION_COUNTRIES: Dict[str, List[str]] = {
    "EUROPE": [
        "Albania", "Andorra", "Austria", "Belarus", "Belgium", "Bosnia and Herzegovina", "Bulgaria", "Croatia",
        "Cyprus", "Czech Republic", "Denmark", "Estonia", "Finland", "France", "Germany", "Greece", "Hungary",
        "Iceland", "Ireland", "Italy", "Kosovo", "Latvia", "Liechtenstein", "Lithuania", "Luxembourg", "Malta",
        "Moldova", "Monaco", "Montenegro", "Netherlands", "North Macedonia", "Norway", "Poland", "Portugal",
        "Romania", "Russia", "San Marino", "Serbia", "Slovakia", "Slovenia", "Spain", "Sweden", "Switzerland",
        "Turkey", "Ukraine", "United Kingdom", "Vatican City",
    ],
    "ASIA": [
        "Afghanistan", "Bahrain", "Bangladesh", "Bhutan", "India", "Iran", "Iraq", "Israel", "Jordan", "Kuwait",
        "Lebanon", "Maldives", "Nepal", "Oman", "Pakistan", "Palestine", "Qatar", "Saudi Arabia", "Sri Lanka",
        "Syria", "United Arab Emirates", "Yemen",
    ],
    "CENTRAL ASIA": [
        "Armenia", "Azerbaijan", "Georgia", "Kazakhstan", "Kyrgyzstan", "Tajikistan", "Turkmenistan", "Uzbekistan",
    ],
    "FAR EAST": [
        "Brunei", "Cambodia", "China", "Hong Kong", "Indonesia", "Japan", "Laos", "Macau", "Malaysia", "Mongolia",
        "Myanmar", "North Korea", "Philippines", "Singapore", "South Korea", "Taiwan", "Thailand", "Timor-Leste",
        "Vietnam",
    ],
    "AFRICA": [
        "Algeria", "Angola", "Benin", "Botswana", "Burkina Faso", "Burundi", "Cabo Verde", "Cameroon",
        "Central African Republic", "Chad", "Comoros", "Congo", "DR Congo", "Djibouti", "Egypt", "Equatorial Guinea",
        "Eritrea", "Eswatini", "Ethiopia", "Gabon", "Gambia", "Ghana", "Guinea", "Guinea-Bissau", "Ivory Coast",
        "Kenya", "Lesotho", "Liberia", "Libya", "Madagascar", "Malawi", "Mali", "Mauritania", "Mauritius", "Morocco",
        "Mozambique", "Namibia", "Niger", "Nigeria", "Rwanda", "Sao Tome and Principe", "Senegal", "Seychelles",
        "Sierra Leone", "Somalia", "South Africa", "South Sudan", "Sudan", "Tanzania", "Togo", "Tunisia", "Uganda",
        "Zambia", "Zimbabwe",
    ],
    "OTHER": [
        "Antarctica", "Argentina", "Australia", "Bahamas", "Barbados", "Belize", "Bolivia", "Brazil", "Canada",
        "Chile", "Colombia", "Costa Rica", "Cuba", "Dominican Republic", "Ecuador", "Fiji", "French Polynesia",
        "Greenland", "Guatemala", "Jamaica", "Mexico", "New Zealand", "Panama", "Papua New Guinea", "Paraguay",
        "Peru", "Samoa", "Tonga", "United States", "Uruguay", "Vanuatu", "Venezuela",
    ],
}

# Other spellings staff (or an itinerary) may use for the same country
COUNTRY_ALIASES: Dict[str, str] = {
    "czechia": "Czech Republic", "bosnia": "Bosnia and Herzegovina", "bosnia & herzegovina": "Bosnia and Herzegovina",
    "holland": "Netherlands", "the netherlands": "Netherlands", "uk": "United Kingdom", "england": "United Kingdom",
    "scotland": "United Kingdom", "wales": "United Kingdom", "great britain": "United Kingdom",
    "swiss": "Switzerland", "turkiye": "Turkey", "türkiye": "Turkey", "uae": "United Arab Emirates",
    "dubai": "United Arab Emirates", "abu dhabi": "United Arab Emirates", "usa": "United States",
    "united states of america": "United States", "america": "United States", "korea": "South Korea",
    "viet nam": "Vietnam", "burma": "Myanmar", "macedonia": "North Macedonia", "vatican": "Vatican City",
    "drc": "DR Congo", "democratic republic of the congo": "DR Congo", "republic of the congo": "Congo",
    "cape verde": "Cabo Verde", "swaziland": "Eswatini", "east timor": "Timor-Leste", "zanzibar": "Tanzania",
    "bali": "Indonesia", "scandinavia": "Norway",
}

_COUNTRY_TO_REGION: Dict[str, str] = {c.lower(): region for region, names in REGION_COUNTRIES.items() for c in names}
_CANONICAL: Dict[str, str] = {c.lower(): c for names in REGION_COUNTRIES.values() for c in names}


def canonical_country(name: str) -> Optional[Tuple[str, str]]:
    """('EUROPE', 'Austria') for any accepted spelling of a country, or None if it is not on the lists."""
    key = re.sub(r"\s+", " ", (name or "").strip().lower())
    key = COUNTRY_ALIASES.get(key, key).lower()
    if key in _CANONICAL:
        return _COUNTRY_TO_REGION[key], _CANONICAL[key]
    return None


def match_countries(text: str) -> List[Tuple[str, str]]:
    """Countries named in free text (e.g. an itinerary's destination), in the order they appear: [(region, country)]."""
    low = (text or "").lower()
    found: List[Tuple[int, str, str]] = []
    names = list(_CANONICAL) + [a for a in COUNTRY_ALIASES if a not in ("america", "scandinavia")]
    for name in names:
        m = re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", low)
        if m:
            canon = canonical_country(name)
            if canon and all(canon[1] != c for _p, _r, c in found):
                found.append((m.start(), canon[0], canon[1]))
    return [(region, country) for _pos, region, country in sorted(found)]


# --- Pictures -------------------------------------------------------------------------------------------------------
MAX_LONG_SIDE = 1600  # plenty for the A4 PDF (a full-width banner is ~190 mm: 215 dpi)
THUMB_LONG_SIDE = 400
MIN_SIDE = 100
LOW_RESOLUTION_BELOW = 800  # long side; Google's small result thumbnails are ~200-300 px
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 100_000_000


class ImageError(ValueError):
    """A problem staff can fix; the message is shown to them as written."""


@dataclass
class ProcessedImage:
    content: bytes
    thumb: bytes
    width: int
    height: int
    content_hash: str


def _fit(img: Image.Image, long_side: int) -> Image.Image:
    w, h = img.size
    scale = long_side / max(w, h)
    if scale >= 1:
        return img
    return img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)


def _jpeg(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def process_image(data: bytes) -> ProcessedImage:
    """Any common picture format -> a JPEG for the PDF plus a small thumbnail."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Image.DecompressionBombError as exc:
        raise ImageError("That picture is too large to use. Please choose a smaller one.") from exc
    except Exception as exc:
        raise ImageError("That file is not a picture we can read. Please use a JPG, PNG, WEBP or GIF.") from exc
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[3])
        img = flat
    else:
        img = img.convert("RGB")
    if min(img.size) < MIN_SIDE:
        raise ImageError("That picture is too small to use in a PDF.")
    main = _jpeg(_fit(img, MAX_LONG_SIDE), 85)
    width, height = _fit(img, MAX_LONG_SIDE).size
    return ProcessedImage(main, _jpeg(_fit(img, THUMB_LONG_SIDE), 78), width, height, hashlib.sha256(main).hexdigest())


# --- Pasted links (Google image links and others) -------------------------------------------------------------------
_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "image/avif,image/webp,image/apng,image/*,text/html;q=0.8,*/*;q=0.5",
}
_NOT_A_PICTURE = (
    "That link is a web page, not a picture. In Google Images open the picture, right-click it and choose "
    "\"Copy image address\", then paste that link here."
)


def assert_public_url(url: str) -> None:
    """Only fetch web addresses on the public internet (never this computer, the office network or cloud metadata)."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ImageError("That is not a web link. It should start with http:// or https://")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ImageError("Could not find that website. Check the link.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ImageError("That link points to a private address, so it cannot be downloaded.")


def _http_get(url: str, referer: Optional[str] = None) -> Tuple[bytes, str, str]:
    """GET a public URL following redirects (each hop re-checked); returns (body, content type, final url)."""
    headers = dict(_BROWSER_HEADERS)
    if referer:
        headers["Referer"] = referer
    current = url
    with httpx.Client(timeout=httpx.Timeout(25.0, connect=10.0), follow_redirects=False, headers=headers) as client:
        for _hop in range(6):
            assert_public_url(current)
            try:
                with client.stream("GET", current) as res:
                    if res.status_code in (301, 302, 303, 307, 308) and res.headers.get("location"):
                        current = urljoin(current, res.headers["location"])
                        continue
                    if res.status_code >= 400:
                        raise ImageError(
                            f"The website refused the download (error {res.status_code}). "
                            "Download the picture to your computer and upload the file instead."
                        )
                    body = bytearray()
                    for chunk in res.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_DOWNLOAD_BYTES:
                            raise ImageError("That picture is larger than 25 MB, so it was not downloaded.")
                    return bytes(body), res.headers.get("content-type", "").split(";")[0].strip().lower(), current
            except httpx.HTTPError as exc:
                raise ImageError("Could not download that link (the website did not answer). Try again, or upload the file.") from exc
    raise ImageError("That link redirects too many times.")


def normalise_link(link: str) -> str:
    """Unwrap links that only point at a picture: Google Images result links, Google redirect links, Drive files."""
    link = (link or "").strip().strip("<>").strip()
    parts = urlparse(link)
    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query)
    if re.search(r"(^|\.)google\.[a-z.]+$", host):
        if parts.path.rstrip("/") == "/imgres" and query.get("imgurl"):
            return query["imgurl"][0]
        if parts.path.rstrip("/") == "/url":
            target = (query.get("url") or query.get("q") or [""])[0]
            if target.startswith("http"):
                return target
    if host == "drive.google.com":
        m = re.search(r"/file/d/([\w-]+)", parts.path) or re.search(r"[?&]id=([\w-]+)", link)
        if m:
            return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    return link


def _page_picture(html: str, base: str) -> Optional[str]:
    """The main picture of a web page (its social-share image), e.g. a Google Photos or share.google link."""
    for pattern in (
        r'<meta[^>]+(?:property|name)=["\'](?:og:image(?::secure_url)?|twitter:image(?::src)?)["\'][^>]*content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image|twitter:image)["\']',
        r'<link[^>]+rel=["\']image_src["\'][^>]*href=["\']([^"\']+)',
    ):
        m = re.search(pattern, html, re.IGNORECASE)
        if m:
            return urljoin(base, m.group(1).replace("&amp;", "&"))
    return None


def download_picture(link: str) -> Tuple[bytes, str]:
    """Download the picture behind a pasted link. Returns (raw bytes, the address it really came from)."""
    link = (link or "").strip()
    if not link:
        raise ImageError("Paste a link first.")
    if link.lower().startswith("data:image"):
        try:
            header, _, payload = link.partition(",")
            raw = base64.b64decode(unquote(payload)) if ";base64" in header else unquote(payload).encode("latin-1")
        except Exception as exc:
            raise ImageError("That picture link is damaged.") from exc
        return raw, "pasted picture"
    url = normalise_link(link)
    body, ctype, final = _http_get(url)
    if ctype.startswith("image/") or (not ctype.startswith("text/") and ctype != "application/xhtml+xml" and body[:1] != b"<"):
        return body, final
    picture = _page_picture(body.decode("utf-8", "ignore"), final)
    if not picture:
        raise ImageError(_NOT_A_PICTURE)
    body, ctype, final2 = _http_get(picture, referer=final)
    if ctype.startswith("text/"):
        raise ImageError(_NOT_A_PICTURE)
    return body, final2
