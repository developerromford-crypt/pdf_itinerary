"""
Destination photo lookup for itinerary PDFs.

Searches Wikimedia Commons (free media library) for each itinerary query, keeps only files whose
licence allows commercial use with attribution (CC BY, CC BY-SA, CC0, public domain), downloads a
1280px version into a local cache and records the credit line that the PDF prints.

Results are cached per query, so a repeat PDF does not hit the network again.
Any network failure returns no photos and the PDF still renders (navy panels instead).
"""

import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from backend.config import STORAGE_DIR

logger = logging.getLogger(__name__)

CACHE_DIR = STORAGE_DIR / "pdf_images"
FILES_DIR = CACHE_DIR / "files"
INDEX_FILE = CACHE_DIR / "query_index.json"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
MIN_SATURATION = 20  # 0-255; black-and-white ~0, grey stone close-ups ~13, colour travel photos 45+
PARALLEL_LOOKUPS = 3  # small, so the image servers do not throttle us
# Generic client identification only; no customer or staff details are sent.
USER_AGENT = "RomfordHolidaysItineraryPDF/1.0 (itinerary photo lookup)"
TIMEOUT = 15
# Commons only serves a fixed set of thumbnail widths without throttling; 1280 is one of them.
THUMB_WIDTH = 1280
MIN_WIDTH = 1000  # px; smaller images look soft on an A4 page
RETRIES_ON_429 = 3
PAUSE_BETWEEN_DOWNLOADS = 0  # spacing is handled per host by _wait_turn
API_GAP = 0.25  # seconds between API calls (all threads together)
DOWNLOAD_GAP = 0.6  # seconds between image downloads (all threads together)
# Maps, flags, logos, photo collages and wildlife close-ups (e.g. a snake "in the Rhone valley")
# make poor holiday pictures.
_UNWANTED_FILE = re.compile(
    r"\b(map|locator|flag|coat of arms|logo|montage|collage|composite|diagram|plan|seal"
    r"|snake|vipera|viper|lizard|podarcis|insect|beetle|spider|moth|butterfly|caterpillar|frog|toad|wasp|bee"
    r"|specimen|herbarium|fungus|mushroom|larva"
    r"|bird|gull|duck|swan|goose|geese|eagle|owl|pigeon|heron|stork|cormorant|parrot|fish|cow|cows|cattle|sheep|goat"
    r"|horse|donkey|dog|cat|deer|fox|bear|wolf|squirrel|flower|flowers|blossom|orchid|plant|leaf"
    r"|barn|shed|hut|farm|farmhouse|garage|parking|supermarket|petrol"
    r"|portrait|selfie|people|crowd|wedding|concert|festival|protest|demonstration|uniform|cosplay"
    r"|interior|inside|room|lobby|menu|food|dish|meal|cake|bread|coffee|bottle|label"
    r"|sign|signpost|plaque|inscription|tombstone|grave|poster|stamp|coin|banknote|ticket"
    r"|bus|truck|lorry|tram|locomotive|aircraft|airplane|plane|bicycle|motorcycle|scooter|car|cars"
    r"|satellite|sentinel|landsat|copernicus|from space|iss0|astronaut"
    r"|airport|terminal|aeroport|flughafen|airbus|boeing|airliner|jet|jets|helicopter|runway|apron|cockpit|airline|swiss air lines|a3[0-9]{2}|b7[0-9]{2}"
    r"|close-up|closeup|macro)\b",
    re.IGNORECASE,
)

# Camera-style names ("Geneve 2024 (96)", "At Geneva 2024 355", "IMG_1234", "DSC01234") say nothing about what the picture shows.
_CAMERA_NAME = re.compile(
    r"(?:^|[ _])(?:img|dsc|dscf|dscn|pxl|dji|gopr)[ _-]?\d+|\(\d+\)|\b(?:19|20)\d{2}[ _-]+\(?\d+\)?",
    re.IGNORECASE,
)

_ALLOWED_LICENCE = re.compile(r"^(CC BY(-SA)?(\s\d\.\d)?|CC0|Public domain|PD)\b", re.IGNORECASE)


@dataclass
class Photo:
    path: str
    title: str
    artist: str
    licence: str
    query: str

    @property
    def credit(self) -> str:
        who = f": {self.artist}" if self.artist else ""
        lic = f" ({self.licence})" if self.licence else ""
        return f"{self.title}{who}{lic}"


def normalize(text: str) -> str:
    """Lowercase and strip accents so 'Kolë' matches 'kole' and 'Shkodër' matches 'shkoder'."""
    folded = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()


def mentions(terms: Sequence[str], text: str) -> bool:
    """True when any term appears in the text as a whole word or phrase (accent-insensitive)."""
    haystack = normalize(text)
    return any(
        re.search(r"\b" + re.escape(normalize(t).strip()) + r"\b", haystack)
        for t in terms
        if t and t.strip()
    )


def _is_allowed_licence(licence: str) -> bool:
    lic = (licence or "").strip()
    if not lic or re.search(r"\b(NC|ND)\b", lic, re.IGNORECASE):
        return False  # non-commercial or no-derivatives licences are not usable in a sold itinerary
    return bool(_ALLOWED_LICENCE.match(lic))


def _strip_html(value: str) -> str:
    text = re.sub(r"<[^>]+>", "", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:80]


def _load_index() -> Dict[str, List[dict]]:
    if INDEX_FILE.exists():
        try:
            return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_index(index: Dict[str, List[dict]]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")


_host_lock = threading.Lock()
_next_slot: Dict[str, float] = {}


def _wait_turn(url: str) -> None:
    """Space out requests per host across all lookup threads, so Wikimedia does not throttle us (HTTP 429)."""
    host = urllib.parse.urlparse(url).hostname or ""
    gap = DOWNLOAD_GAP if host.startswith("upload.") else API_GAP
    with _host_lock:
        now = time.monotonic()
        slot = max(now, _next_slot.get(host, 0.0))
        _next_slot[host] = slot + gap
    if slot > now:
        time.sleep(slot - now)


def _get(url: str, params: Optional[dict] = None) -> bytes:
    """GET via urllib: Commons rejects some third-party HTTP client signatures."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(RETRIES_ON_429 + 1):
        if time.monotonic() > _deadline:
            raise TimeoutError("photo lookup time limit reached")
        _wait_turn(url)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == RETRIES_ON_429:
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            wait = int(retry_after) if retry_after and retry_after.isdigit() else 3 * (attempt + 1)
            wait = min(wait, 20)
            if time.monotonic() + wait > _deadline:
                raise  # waiting would pass the time limit; use the photos found so far
            time.sleep(wait)
    raise RuntimeError("unreachable")


# Photo searches for one PDF stop at this moment (set by find_photos); the PDF then uses what was found.
_deadline = float("inf")
LOOKUP_TIME_LIMIT = 75  # seconds per PDF


def _search_commons(query: str, limit: int = 20) -> List[str]:
    data = json.loads(_get(COMMONS_API, {
        "action": "query",
        "list": "search",
        "srnamespace": 6,
        "srsearch": f"{query} filetype:bitmap",
        "srlimit": limit,
        "format": "json",
    }))
    return [item["title"] for item in data.get("query", {}).get("search", [])]


def _file_info(titles: List[str], api: str = COMMONS_API) -> List[dict]:
    """Image URL, size and licence for files; English Wikipedia can answer this for Commons files too."""
    if not titles:
        return []
    data = json.loads(_get(api, {
        "action": "query",
        "titles": "|".join(titles),
        "prop": "imageinfo",
        "iiprop": "url|extmetadata|size|mime",
        "iiurlwidth": THUMB_WIDTH,
        "format": "json",
    }))
    return list(data.get("query", {}).get("pages", {}).values())


def _download(url: str, title: str) -> Optional[Path]:
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    suffix = ".png" if url.lower().endswith(".png") else ".jpg"
    target = FILES_DIR / f"{hashlib.sha1(title.encode('utf-8')).hexdigest()}{suffix}"
    if target.exists():
        return target
    target.write_bytes(_get(url))
    return target


def _title_matches(title: str, subject: Sequence[str], place: Sequence[str]) -> bool:
    """
    Keep a search result only when its title is clearly about the requested thing:
      * the place AND at least one subject word ("View from Rozafa Castle, Shkoder"), or
      * at least two distinct subject words ("Wat Benchamabophit (Marble Temple)").
    With no subject words, the place alone must be mentioned ("Budva, stari grad").
    """
    subject_hits = {term for term in subject if mentions([term], title)}
    place_hit = mentions(place, title) if place else False
    if not subject:
        return place_hit or not place
    return (place_hit and len(subject_hits) >= 1) or len(subject_hits) >= 2


def _resolve_query(query: str, want: int, subject: Sequence[str], place: Sequence[str]) -> List[dict]:
    """Return up to `want` usable photo records for one query (live lookup)."""
    usable: List[dict] = []
    titles = [t for t in _search_commons(query)
              if _title_matches(t.replace("File:", ""), subject, place) and not _UNWANTED_FILE.search(t.replace("_", " ")) and not _CAMERA_NAME.search(t.replace("File:", "").replace("_", " "))]
    for page in _file_info(titles[:10]):
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("mime", "") not in ("image/jpeg", "image/png"):
            continue
        if (info.get("thumbwidth") or 0) < MIN_WIDTH or not info.get("thumburl"):
            continue
        meta = info.get("extmetadata") or {}
        licence = (meta.get("LicenseShortName") or {}).get("value", "")
        if not _is_allowed_licence(licence):
            continue
        title = page.get("title", "").replace("File:", "").rsplit(".", 1)[0].replace("_", " ")
        file_path = _download(info["thumburl"], page["title"])
        if not file_path or not is_colour_photo(file_path):
            continue  # old black-and-white pictures look dull in a holiday brochure
        usable.append(asdict(Photo(
            path=str(file_path),
            title=title[:70],
            artist=_strip_html((meta.get("Artist") or {}).get("value", "")),
            licence=licence,
            query=query,
        )))
        if len(usable) >= want:
            break
    return usable


def is_colour_photo(path: Path) -> bool:
    """False for black-and-white or sepia pictures (low average colour saturation)."""
    try:
        from PIL import Image

        with Image.open(path) as img:
            small = img.convert("RGB").resize((64, 64)).convert("HSV")
            saturation = [px[1] for px in small.getdata()]
        return sum(saturation) / len(saturation) >= MIN_SATURATION
    except Exception:
        return True  # if the check itself fails, keep the photo


def _wikipedia_lead_photo(query: str, place: Sequence[str], subject: Sequence[str] = ()) -> List[dict]:
    """
    Fallback: the main photo of the best-matching English Wikipedia article (e.g. the article for
    "Seville" or "Alhambra"). These are hand-picked, high-quality pictures of the place itself.
    The file's licence is still checked on Commons; non-free or small files are skipped.
    """
    data = json.loads(_get(WIKIPEDIA_API, {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrlimit": 3,
        "prop": "pageimages",
        "piprop": "name",
        "format": "json",
    }))
    pages = sorted((data.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    for page in pages:
        name = page.get("pageimage")
        if not name or _UNWANTED_FILE.search(name.replace("_", " ")) or _CAMERA_NAME.search(name.replace("_", " ")):
            continue
        about = f"{page.get('title', '')} {name.replace('_', ' ')}"
        if (subject or place) and not mentions(list(subject) + list(place), about):
            continue  # e.g. a snake article found for "Rhone valley vineyards": not a picture of the place
        for info_page in _file_info([f"File:{name}"], api=WIKIPEDIA_API):
            info = (info_page.get("imageinfo") or [{}])[0]
            if info.get("mime", "") not in ("image/jpeg", "image/png"):
                continue
            if (info.get("thumbwidth") or 0) < MIN_WIDTH or not info.get("thumburl"):
                continue
            meta = info.get("extmetadata") or {}
            licence = (meta.get("LicenseShortName") or {}).get("value", "")
            if not _is_allowed_licence(licence):
                continue
            file_path = _download(info["thumburl"], info_page.get("title") or name)
            if file_path and is_colour_photo(file_path):
                title = (page.get("title") or name.rsplit(".", 1)[0]).replace("_", " ")
                return [asdict(Photo(
                    path=str(file_path),
                    title=title[:70],
                    artist=_strip_html((meta.get("Artist") or {}).get("value", "")),
                    licence=licence,
                    query=query,
                ))]
    return []


def _lookup(query: str, want: int, subject: Sequence[str], place: Sequence[str]) -> List[dict]:
    """
    The Wikipedia article's main photo first (the classic, recognisable view of a landmark or city),
    then Commons search results for any further photos wanted.
    """
    found: List[dict] = []
    try:
        found = _wikipedia_lead_photo(query, place, subject)
    except Exception as exc:  # fall through to Commons search
        logger.info("Wikipedia photo lookup failed for %r: %s", query, exc)
    if len(found) < want:
        lead_paths = {r["path"] for r in found}
        more = _resolve_query(query, want - len(found) + 1, subject, place)
        found += [r for r in more if r["path"] not in lead_paths][: want - len(found)]
    return found


def _cache_key(query: str, subject: Sequence[str], place: Sequence[str], want: int) -> str:
    return "|".join([
        "v10",  # v10: places only (no animals, objects, interiors, people or aircraft); earlier cached picks are looked up again
        query.strip().lower(),
        ",".join(sorted(normalize(t) for t in subject)),
        ",".join(sorted(normalize(t) for t in place)),
    ] + ([f"x{want}"] if want > 1 else []))


def find_photos(
    requests: Sequence[Tuple[str, Sequence[str], Sequence[str]]],
    want_per_query: int = 1,
    want: Optional[Dict[str, int]] = None,
) -> Dict[str, List[Photo]]:
    """
    Look up photos for (query, subject_words, place_words) requests; map each query to its usable photos.
    `want` can ask for more than one photo for particular queries (e.g. a city visited on several days).
    Cached lookups are served from disk; uncached ones run in parallel. A query that cannot be fetched
    maps to an empty list, so a network problem never stops the PDF.
    """
    want = want or {}
    index = _load_index()
    results: Dict[str, List[Photo]] = {}
    todo: List[Tuple[str, Sequence[str], Sequence[str], int, str]] = []

    for query, subject, place in requests:
        if not query.strip() or query in results:
            continue
        count = max(want_per_query, want.get(query, 1))
        key = _cache_key(query, subject, place, count)
        cached = index.get(key)
        if cached and all(Path(r["path"]).exists() for r in cached):
            results[query] = [Photo(**r) for r in cached]
        else:
            todo.append((query, subject, place, count, key))

    if todo:
        global _deadline
        _deadline = time.monotonic() + LOOKUP_TIME_LIMIT
        # Most important first (cover, hero, then days in order): if time runs out, the late ones miss out.
        with ThreadPoolExecutor(max_workers=PARALLEL_LOOKUPS) as pool:
            futures = {pool.submit(_lookup, q, n, s, p): (q, k) for q, s, p, n, k in todo}
            for future in as_completed(futures):
                query, key = futures[future]
                try:
                    found = future.result()
                except Exception as exc:  # network or API problems must never break PDF generation
                    logger.warning("Photo lookup skipped for %r: %s", query, exc)
                    results[query] = []
                    continue
                if found:  # empty results are not cached, so a temporary failure is retried next time
                    index[key] = found
                results[query] = [Photo(**r) for r in found]
        _save_index(index)
    return results
