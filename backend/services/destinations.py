"""Destination -> region and PDF template mapping, plus safe PDF filenames."""
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.models import DestinationMapping

# Library folders, in the order staff see them. Every itinerary is filed in exactly one.
REGION_FOLDERS: List[str] = ["AFRICA", "ASIA", "CENTRAL ASIA", "EUROPE", "FAR EAST", "OTHER"]

# Countries, and well-known cities/areas, per region; with the PDF template each region uses.
_REGION_KEYWORDS: Dict[str, Tuple[str, List[str]]] = {
    "EUROPE": ("europe", [
        "europe", "austria", "switzerland", "swiss", "germany", "italy", "croatia", "bosnia", "bosnia and herzegovina",
        "france", "spain", "portugal", "greece", "norway", "hungary", "romania", "slovakia", "czechia",
        "czech republic", "bulgaria", "montenegro", "albania", "serbia", "slovenia", "north macedonia", "macedonia",
        "kosovo", "poland", "netherlands", "holland", "belgium", "luxembourg", "denmark", "sweden", "finland",
        "iceland", "ireland", "united kingdom", "uk", "england", "scotland", "wales", "estonia", "latvia",
        "lithuania", "malta", "cyprus", "monaco", "liechtenstein", "andorra", "san marino", "vatican", "moldova",
        "ukraine", "belarus", "russia", "turkey", "turkiye", "türkiye", "scandinavia", "balkans",
        "paris", "rome", "london", "zurich", "geneva", "lucerne", "interlaken", "zermatt", "amsterdam", "prague",
        "vienna", "venice", "florence", "milan", "barcelona", "madrid", "lisbon", "athens", "santorini",
        "budapest", "berlin", "munich", "brussels", "istanbul", "cappadocia", "dubrovnik", "edinburgh",
    ]),
    "FAR EAST": ("other", [
        "thailand", "malaysia", "singapore", "indonesia", "bali", "vietnam", "viet nam", "cambodia", "laos",
        "myanmar", "philippines", "brunei", "japan", "south korea", "korea", "china", "hong kong", "macau",
        "taiwan", "mongolia", "bangkok", "phuket", "pattaya", "krabi", "chiang mai", "koh samui", "kuala lumpur",
        "langkawi", "penang", "genting", "tokyo", "kyoto", "osaka", "seoul", "hanoi", "ho chi minh", "da nang",
        "beijing", "shanghai", "jakarta",
    ]),
    "CENTRAL ASIA": ("central_asia", [
        "central asia", "kazakhstan", "uzbekistan", "kyrgyzstan", "tajikistan", "turkmenistan", "azerbaijan",
        "georgia", "armenia", "almaty", "astana", "tashkent", "samarkand", "bukhara", "bishkek", "baku",
        "tbilisi", "yerevan",
    ]),
    "ASIA": ("other", [
        "india", "sri lanka", "maldives", "nepal", "bhutan", "bangladesh", "pakistan", "united arab emirates",
        "uae", "dubai", "abu dhabi", "oman", "qatar", "saudi arabia", "bahrain", "kuwait", "jordan", "israel",
        "lebanon", "iran", "kashmir", "kerala", "goa", "ladakh", "manali", "rajasthan", "andaman", "muscat",
        "doha", "petra",
    ]),
    "AFRICA": ("africa", [
        "africa", "kenya", "tanzania", "zanzibar", "south africa", "morocco", "egypt", "mauritius", "seychelles",
        "madagascar", "uganda", "rwanda", "namibia", "botswana", "zimbabwe", "zambia", "ethiopia", "tunisia",
        "ghana", "nigeria", "nairobi", "masai mara", "maasai mara", "serengeti", "cape town", "marrakech",
        "cairo", "victoria falls",
    ]),
}

# Templates that differ from the region's usual one
_TEMPLATE_OVERRIDES = {"thailand": "thailand_malaysia", "malaysia": "thailand_malaysia"}

DEFAULT_DESTINATION_MAPPINGS: List[Tuple[str, str, str]] = [
    (kw, region, _TEMPLATE_OVERRIDES.get(kw, template))
    for region, (template, keywords) in _REGION_KEYWORDS.items()
    for kw in keywords
]


def seed_destination_mappings(db: Session) -> None:
    """Add any default destination mappings that are missing (existing rows are left as they are)."""
    existing = {m.country_or_keyword.lower() for m in db.query(DestinationMapping).all()}
    added = False
    for keyword, region, template in DEFAULT_DESTINATION_MAPPINGS:
        if keyword not in existing:
            db.add(DestinationMapping(country_or_keyword=keyword, region_name=region, pdf_template=template))
            existing.add(keyword)
            added = True
    if added:
        db.commit()


def _first_mention(rows: List[DestinationMapping], text: str) -> Optional[DestinationMapping]:
    """The mapping whose keyword appears first in the text, as a whole word (so "oman" does not match "romania").
    For a multi-country trip the first country named decides; on a tie the longer keyword wins."""
    best, best_key = None, None
    for row in rows:
        kw = row.country_or_keyword.lower()
        m = re.search(rf"(?<![a-z]){re.escape(kw)}(?![a-z])", text)
        if m:
            key = (m.start(), -len(kw))
            if best_key is None or key < best_key:
                best, best_key = row, key
    return best


def resolve_destination_mapping(db: Session, destination_country: str, destination_cities: Optional[str] = None) -> Dict[str, Any]:
    """Resolve a destination (country, then cities) to its region folder and PDF template."""
    seed_destination_mappings(db)
    key = (destination_country or "").strip().lower()
    mapping = db.query(DestinationMapping).filter(DestinationMapping.country_or_keyword == key).first() if key else None
    if not mapping:
        rows = db.query(DestinationMapping).all()
        # e.g. "Thailand & Malaysia", "Montenegro, Albania", or a country we do not list but a city we do
        mapping = _first_mention(rows, key) or _first_mention(rows, (destination_cities or "").lower())
    if mapping:
        return {"region_name": mapping.region_name, "pdf_template": mapping.pdf_template}
    return {"region_name": "OTHER", "pdf_template": "other"}


def build_itinerary_filename(
    destination_country: str,
    num_days: int,
    travel_date: Optional[str],
    version_number: int,
) -> str:
    """
    Generate consistent filename: Destination_Duration_TravelDate_Version.pdf
    Never includes customer names or phone numbers.
    """
    dest_clean = re.sub(r"[^A-Za-z0-9]+", "", (destination_country or "Trip").title()) or "Trip"
    duration_str = f"{max(1, int(num_days or 1))}Days"

    date_clean = "FlexibleDate"
    if travel_date:
        # Try to format YYYY-MM-DD into MonthYYYY (e.g. June2027), or sanitize
        m = re.match(r"^(\d{4})-(\d{2})(?:-\d{2})?$", travel_date.strip())
        if m:
            months = [
                "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
            ]
            month_idx = int(m.group(2))
            month_name = months[month_idx - 1] if 1 <= month_idx <= 12 else m.group(2)
            date_clean = f"{month_name}{m.group(1)}"
        else:
            date_clean = re.sub(r"[^A-Za-z0-9]+", "", travel_date) or "FlexibleDate"

    return f"{dest_clean}_{duration_str}_{date_clean}_v{version_number}.pdf"
