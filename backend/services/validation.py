from typing import Any, Dict, List
from backend.config import settings


def validate_itinerary_data(
    num_days: int,
    num_nights: int,
    destination_country: str,
    destination_cities: str | None,
    days: List[Dict[str, Any]],
    accommodations: List[Dict[str, Any]],
    transportations: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    """
    Validate itinerary consistency and return structured warnings:
    [{"severity": "warning"|"error", "code": "...", "message": "..."}]
    """
    warnings: List[Dict[str, str]] = []

    # 1. Days vs Nights consistency
    if num_days < 1:
        warnings.append({
            "severity": "error",
            "code": "INVALID_DAYS",
            "message": "Number of days must be at least 1.",
        })
    elif num_nights != max(0, num_days - 1):
        warnings.append({
            "severity": "warning",
            "code": "DAYS_NIGHTS_MISMATCH",
            "message": f"Duration has {num_days} days and {num_nights} nights (typically nights = days - 1).",
        })

    if len(days) != num_days:
        warnings.append({
            "severity": "warning",
            "code": "DAY_COUNT_MISMATCH",
            "message": f"Itinerary has {len(days)} day entries but trip duration is {num_days} days.",
        })

    # 2. Arrival and departure day logic
    if days:
        first_title = (days[0].get("title") or "").lower()
        first_summary = (days[0].get("summary") or "").lower()
        if "arrival" not in first_title and "arrive" not in first_title and "arrival" not in first_summary:
            warnings.append({
                "severity": "warning",
                "code": "ARRIVAL_DAY_CHECK",
                "message": "Day 1 does not explicitly mention arrival.",
            })
        if len(days) > 1:
            last_title = (days[-1].get("title") or "").lower()
            last_summary = (days[-1].get("summary") or "").lower()
            if "depart" not in last_title and "departure" not in last_summary and "return" not in last_title:
                warnings.append({
                    "severity": "warning",
                    "code": "DEPARTURE_DAY_CHECK",
                    "message": f"Day {days[-1].get('day_number', len(days))} does not explicitly mention departure.",
                })

    # 3. Driving duration & route consistency
    is_self_drive = any(
        "self" in (t.get("mode") or "").lower() or "rental" in (t.get("mode") or "").lower()
        for t in transportations
    )
    max_hours = settings.MAX_SELF_DRIVE_HOURS_PER_DAY
    seen_activities: Dict[str, int] = {}

    prev_dest = None
    for idx, day in enumerate(days):
        dnum = day.get("day_number", idx + 1)
        drive_hrs = day.get("driving_hours")
        if is_self_drive and drive_hrs is not None and float(drive_hrs) > max_hours:
            warnings.append({
                "severity": "warning",
                "code": "EXCESSIVE_DRIVING_DURATION",
                "message": f"Day {dnum} driving duration ({drive_hrs}h) exceeds configured limit ({max_hours}h).",
            })

        origin = (day.get("origin_city") or "").strip().lower()
        dest = (day.get("destination_city") or "").strip().lower()
        if prev_dest and origin and prev_dest != origin:
            warnings.append({
                "severity": "warning",
                "code": "ROUTE_DISCONTINUITY",
                "message": f"Day {dnum} starts in '{day.get('origin_city')}' but previous day ended in '{days[idx-1].get('destination_city')}'.",
            })
        if dest:
            prev_dest = dest

        # Duplicate activities check
        for act in day.get("activities", []):
            title_key = (act.get("title") or "").strip().lower()
            if title_key and len(title_key) > 4:
                if title_key in seen_activities and seen_activities[title_key] != dnum:
                    warnings.append({
                        "severity": "warning",
                        "code": "DUPLICATE_ACTIVITY",
                        "message": f"Activity '{act.get('title')}' appears on both Day {seen_activities[title_key]} and Day {dnum}.",
                    })
                else:
                    seen_activities[title_key] = dnum

    # 4. Hotel-night consistency
    if accommodations and num_nights > 0:
        total_hotel_nights = sum(int(a.get("nights") or 0) for a in accommodations)
        if total_hotel_nights != num_nights:
            warnings.append({
                "severity": "warning",
                "code": "HOTEL_NIGHTS_MISMATCH",
                "message": f"Accommodation nights total ({total_hotel_nights}) does not match trip nights ({num_nights}).",
            })

    # 5. Cross-border rental permissions
    multi_country = (
        ("," in (destination_country or ""))
        or ("/" in (destination_country or ""))
        or (destination_cities and "," in destination_cities and len(destination_cities.split(",")) >= 3)
    )
    if is_self_drive and multi_country:
        has_cross_border_note = any(
            bool((t.get("cross_border_notes") or "").strip()) for t in transportations
        )
        if not has_cross_border_note:
            warnings.append({
                "severity": "warning",
                "code": "CROSS_BORDER_RENTAL_CHECK",
                "message": "Multi-city/multi-country self-drive detected: confirm cross-border rental car permissions with supplier.",
            })

    # 6. Missing hotel info check
    if not accommodations and num_nights > 0:
        warnings.append({
            "severity": "warning",
            "code": "MISSING_ACCOMMODATION",
            "message": "No accommodation records specified; hotel details marked 'To be confirmed.'",
        })

    return warnings
