from typing import Any, Dict, List, Optional
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from backend.services.destinations import REGION_FOLDERS, resolve_destination_mapping
from backend.models import (
    Accommodation,
    AuditLog,
    Customer,
    Enquiry,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryVersion,
    GeneratedPDF,
    Transportation,
)
from backend.config import PDF_STORAGE_DIR
from backend.services.validation import validate_itinerary_data


def _photo_queries(version: ItineraryVersion) -> Dict[str, Any]:
    """AI-suggested photo subjects kept in the version snapshot (no DB columns needed)."""
    snap = version.snapshot_json if isinstance(version.snapshot_json, dict) else {}
    days, second = {}, {}
    for d in snap.get("days") or []:
        if not isinstance(d, dict) or d.get("day_number") is None:
            continue
        if d.get("photo_query"):
            days[int(d["day_number"])] = str(d["photo_query"])
        if d.get("photo_query_2"):
            second[int(d["day_number"])] = str(d["photo_query_2"])
    return {"cover": snap.get("cover_photo_query") or None, "days": days, "days2": second}


TRIP_EXTRA_KEYS = ("overview", "trip_highlights", "good_to_know", "suggestions", "cover_photo_query", "brochure")
# Brochure-style day details (see the PDF reference pattern): distance, activity bullets, travel note, photo captions.
DAY_EXTRA_KEYS = ("highlights", "tip", "photo_query", "photo_query_2", "distance", "driving_time",
                  "activity_points", "overnight", "travel_note", "photo_captions")


def _snapshot(version: Optional[ItineraryVersion]) -> Dict[str, Any]:
    return version.snapshot_json if version is not None and isinstance(version.snapshot_json, dict) else {}


def _day_extras(snap: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """Per-day AI details (highlights, tip, photo subject) kept in the version snapshot, by day number."""
    out: Dict[int, Dict[str, Any]] = {}
    for d in snap.get("days") or []:
        if isinstance(d, dict) and d.get("day_number") is not None:
            try:
                out[int(d["day_number"])] = {k: d[k] for k in DAY_EXTRA_KEYS if d.get(k)}
            except (TypeError, ValueError):
                continue
    return out


def _as_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _activity_titles(day: Dict[str, Any]) -> List[str]:
    return [str(a.get("title") or "").strip().lower() for a in day.get("activities") or [] if isinstance(a, dict)]


def carry_forward_extras(update_data: Dict[str, Any], previous: Optional[ItineraryVersion]) -> Dict[str, Any]:
    """
    Keep the AI's rich details when a new version is saved without them (e.g. from the editor,
    which does not show overview, highlights or tips). Values in update_data always win.
    """
    snap = _snapshot(previous)
    if not snap:
        return update_data
    merged = dict(update_data)
    for key in TRIP_EXTRA_KEYS:
        if not merged.get(key) and snap.get(key):
            merged[key] = snap[key]
    old_days = _day_extras(snap)
    old_raw = {}
    for od in snap.get("days") or []:
        try:
            old_raw[int(od.get("day_number"))] = od
        except (TypeError, ValueError, AttributeError):
            continue
    new_days = []
    for d in merged.get("days") or []:
        if isinstance(d, dict):
            try:
                number = int(d.get("day_number"))
            except (TypeError, ValueError):
                number = None
            extras = dict(old_days.get(number, {}))
            before = old_raw.get(number) or {}
            # Brochure wording must follow the editor's changes: new activities -> new bullets, new route -> new figures.
            if _activity_titles(d) != _activity_titles(before) and "activities" in d:
                extras.pop("activity_points", None)
            if (d.get("route_summary") or "") != (before.get("route_summary") or "") and "route_summary" in d:
                extras.pop("distance", None)
                extras.pop("driving_time", None)
            d = {**{k: v for k, v in extras.items() if not d.get(k)}, **d}
        new_days.append(d)
    if "days" in merged:
        merged["days"] = new_days
    return merged


def serialize_version(version: ItineraryVersion) -> Dict[str, Any]:
    snap = _snapshot(version)
    day_extras = _day_extras(snap)
    return {
        "photo_queries": _photo_queries(version),
        "overview": snap.get("overview") or "",
        "trip_highlights": _as_list(snap.get("trip_highlights")),
        "good_to_know": _as_list(snap.get("good_to_know")),
        "suggestions": _as_list(snap.get("suggestions")),
        "brochure": snap.get("brochure") if isinstance(snap.get("brochure"), dict) else {},
        "id": version.id,
        "version_number": version.version_number,
        "change_summary": version.change_summary,
        "created_by": version.created_by,
        "is_approved": version.is_approved,
        "inclusions": version.inclusions or [],
        "exclusions": version.exclusions or [],
        "important_info": version.important_info,
        "internal_notes": version.internal_notes,
        "validation_warnings": version.validation_warnings or [],
        "created_at": version.created_at.isoformat() if version.created_at else None,
        "days": [
            {
                "id": d.id,
                "day_number": d.day_number,
                "title": d.title,
                "date_label": d.date_label,
                "origin_city": d.origin_city,
                "destination_city": d.destination_city,
                "route_summary": d.route_summary,
                "driving_hours": d.driving_hours,
                "summary": d.summary,
                "hotel_name": d.hotel_name or "To be confirmed.",
                "hotel_category": d.hotel_category,
                "meals": d.meals,
                "transport_mode": d.transport_mode,
                "internal_notes": d.internal_notes,
                "highlights": _as_list(day_extras.get(d.day_number, {}).get("highlights")),
                "tip": str(day_extras.get(d.day_number, {}).get("tip") or ""),
                **{k: day_extras.get(d.day_number, {}).get(k) for k in
                   ("distance", "driving_time", "overnight", "travel_note", "photo_query_2")},
                "activity_points": _as_list(day_extras.get(d.day_number, {}).get("activity_points")),
                "photo_captions": _as_list(day_extras.get(d.day_number, {}).get("photo_captions")),
                "activities": [
                    {
                        "id": a.id,
                        "sort_order": a.sort_order,
                        "title": a.title,
                        "description": a.description,
                        "time_of_day": a.time_of_day,
                        "location": a.location,
                        "booking_status": a.booking_status or "To be confirmed.",
                    }
                    for a in sorted(d.activities, key=lambda x: x.sort_order)
                ],
            }
            for d in sorted(version.days, key=lambda x: x.day_number)
        ],
        "accommodations": [
            {
                "id": acc.id,
                "hotel_category": acc.hotel_category,
                "hotel_name": acc.hotel_name or "To be confirmed.",
                "location": acc.location,
                "nights": acc.nights,
                "meal_preferences": acc.meal_preferences,
                "parking_required": acc.parking_required,
            }
            for acc in version.accommodations
        ],
        "transportations": [
            {
                "id": tr.id,
                "mode": tr.mode,
                "details": tr.details,
                "pickup_day": tr.pickup_day,
                "dropoff_day": tr.dropoff_day,
                "cross_border_notes": tr.cross_border_notes,
            }
            for tr in version.transportations
        ],
    }


def serialize_itinerary(itinerary: Itinerary, version_number: Optional[int] = None) -> Dict[str, Any]:
    versions = sorted(itinerary.versions, key=lambda v: v.version_number)
    target_num = version_number or itinerary.current_version_number
    active_version = next((v for v in versions if v.version_number == target_num), versions[-1] if versions else None)

    return {
        "id": itinerary.id,
        "title": itinerary.title,
        "destination_country": itinerary.destination_country,
        "destination_cities": itinerary.destination_cities,
        "region": itinerary.region,
        "arrival_date": itinerary.arrival_date,
        "departure_date": itinerary.departure_date,
        "num_days": itinerary.num_days,
        "num_nights": itinerary.num_nights,
        "travel_preferences": itinerary.travel_preferences,
        "special_requirements": itinerary.special_requirements,
        "status": itinerary.status,
        "current_version_number": itinerary.current_version_number,
        "internal_notes": itinerary.internal_notes,
        "created_at": itinerary.created_at.isoformat() if itinerary.created_at else None,
        "updated_at": itinerary.updated_at.isoformat() if itinerary.updated_at else None,
        "customer": {
            "id": itinerary.customer.id,
            "name": itinerary.customer.name,
            "contact_number": itinerary.customer.contact_number,
            "email": itinerary.customer.email,
            "adults": itinerary.customer.adults,
            "children": itinerary.customer.children,
            "children_ages": itinerary.customer.children_ages,
        }
        if itinerary.customer
        else None,
        "versions_summary": [
            {
                "version_number": v.version_number,
                "change_summary": v.change_summary,
                "created_by": v.created_by,
                "is_approved": v.is_approved,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in versions
        ],
        "active_version": serialize_version(active_version) if active_version else None,
    }


def _populate_version_children(
    db: Session,
    version: ItineraryVersion,
    days_data: List[Dict[str, Any]],
    accommodations_data: List[Dict[str, Any]],
    transportations_data: List[Dict[str, Any]],
) -> None:
    for idx, d in enumerate(days_data, start=1):
        day = ItineraryDay(
            version_id=version.id,
            day_number=d.get("day_number") or idx,
            title=d.get("title") or f"Day {idx}",
            date_label=d.get("date_label"),
            origin_city=d.get("origin_city"),
            destination_city=d.get("destination_city"),
            route_summary=d.get("route_summary"),
            driving_hours=d.get("driving_hours"),
            summary=d.get("summary"),
            hotel_name=d.get("hotel_name") or "To be confirmed.",
            hotel_category=d.get("hotel_category"),
            meals=d.get("meals"),
            transport_mode=d.get("transport_mode"),
            internal_notes=d.get("internal_notes"),
        )
        db.add(day)
        db.flush()

        for act_idx, act in enumerate(d.get("activities", []), start=1):
            db.add(
                ItineraryActivity(
                    day_id=day.id,
                    sort_order=act.get("sort_order") or act_idx,
                    title=act.get("title") or "Sightseeing",
                    description=act.get("description"),
                    time_of_day=act.get("time_of_day") or "Morning",
                    location=act.get("location"),
                    booking_status=act.get("booking_status") or "To be confirmed.",
                )
            )

    for acc in accommodations_data:
        db.add(
            Accommodation(
                version_id=version.id,
                hotel_category=acc.get("hotel_category"),
                hotel_name=acc.get("hotel_name") or "To be confirmed.",
                location=acc.get("location"),
                nights=int(acc.get("nights") or 1),
                meal_preferences=acc.get("meal_preferences"),
                parking_required=bool(acc.get("parking_required", False)),
            )
        )

    for tr in transportations_data:
        db.add(
            Transportation(
                version_id=version.id,
                mode=tr.get("mode") or "self-drive",
                details=tr.get("details"),
                pickup_day=tr.get("pickup_day"),
                dropoff_day=tr.get("dropoff_day"),
                cross_border_notes=tr.get("cross_border_notes"),
            )
        )


def create_itinerary_with_initial_version(
    db: Session,
    customer_data: Dict[str, Any],
    itinerary_data: Dict[str, Any],
    generated_payload: Dict[str, Any],
    source: str = "form",
    raw_enquiry_text: Optional[str] = None,
) -> Itinerary:
    """Create Customer, Enquiry, Itinerary, and Version 1 atomically."""
    customer = Customer(
        name=customer_data.get("name") or "Walk-in / Enquiry Client",
        contact_number=customer_data.get("contact_number"),
        email=customer_data.get("email"),
        adults=int(customer_data.get("adults") or 2),
        children=int(customer_data.get("children") or 0),
        children_ages=customer_data.get("children_ages"),
    )
    db.add(customer)
    db.flush()

    enquiry = Enquiry(
        customer_id=customer.id,
        source=source,
        raw_text=raw_enquiry_text,
        structured_payload=itinerary_data,
    )
    db.add(enquiry)

    dest_country = itinerary_data.get("destination_country") or generated_payload.get("destination_country") or "Other"
    mapping = resolve_destination_mapping(
        db, dest_country, itinerary_data.get("destination_cities") or generated_payload.get("destination_cities")
    )

    num_days = int(itinerary_data.get("num_days") or len(generated_payload.get("days", [])) or 1)
    num_nights = int(itinerary_data.get("num_nights") if itinerary_data.get("num_nights") is not None else max(0, num_days - 1))

    itinerary = Itinerary(
        customer_id=customer.id,
        title=generated_payload.get("title") or f"{dest_country} {num_days}-Day Itinerary",
        destination_country=dest_country,
        destination_cities=itinerary_data.get("destination_cities") or generated_payload.get("destination_cities"),
        region=mapping["region_name"],
        arrival_date=itinerary_data.get("arrival_date"),
        departure_date=itinerary_data.get("departure_date"),
        num_days=num_days,
        num_nights=num_nights,
        travel_preferences=itinerary_data.get("travel_preferences"),
        special_requirements=itinerary_data.get("special_requirements"),
        status="draft",
        current_version_number=1,
        internal_notes=generated_payload.get("internal_notes"),
    )
    db.add(itinerary)
    db.flush()

    days = generated_payload.get("days", [])
    accommodations = generated_payload.get("accommodations", [])
    transportations = generated_payload.get("transportations", [])
    warnings = validate_itinerary_data(
        num_days=num_days,
        num_nights=num_nights,
        destination_country=dest_country,
        destination_cities=itinerary.destination_cities,
        days=days,
        accommodations=accommodations,
        transportations=transportations,
    )

    version = ItineraryVersion(
        itinerary_id=itinerary.id,
        version_number=1,
        change_summary="Initial AI generation",
        created_by=source,
        inclusions=generated_payload.get("inclusions", []),
        exclusions=generated_payload.get("exclusions", []),
        important_info=generated_payload.get("important_info"),
        internal_notes=generated_payload.get("internal_notes"),
        validation_warnings=warnings,
        snapshot_json=generated_payload,
    )
    db.add(version)
    db.flush()

    _populate_version_children(db, version, days, accommodations, transportations)

    db.add(
        AuditLog(
            actor=source,
            action="itinerary_created",
            entity_type="itinerary",
            entity_id=str(itinerary.id),
            details={"version": 1, "country": dest_country},
        )
    )
    db.commit()
    return get_itinerary_by_id(db, itinerary.id)


def create_new_version(
    db: Session,
    itinerary_id: int,
    update_data: Dict[str, Any],
) -> Itinerary:
    """Create a new version on an existing itinerary without overwriting previous versions."""
    itinerary = get_itinerary_by_id(db, itinerary_id)
    if not itinerary:
        raise ValueError(f"Itinerary {itinerary_id} not found.")

    previous = next(
        (v for v in itinerary.versions if v.version_number == itinerary.current_version_number),
        itinerary.versions[-1] if itinerary.versions else None,
    )
    update_data = carry_forward_extras(update_data, previous)

    if update_data.get("title"):
        itinerary.title = update_data["title"]
    if update_data.get("destination_country"):
        itinerary.destination_country = update_data["destination_country"]
    if update_data.get("destination_cities") is not None:
        itinerary.destination_cities = update_data["destination_cities"]
    if update_data.get("destination_country") or update_data.get("destination_cities") is not None:
        # Re-file the itinerary in the right library folder
        mapping = resolve_destination_mapping(db, itinerary.destination_country, itinerary.destination_cities)
        itinerary.region = mapping["region_name"]
    if update_data.get("arrival_date") is not None:
        itinerary.arrival_date = update_data["arrival_date"]
    if update_data.get("departure_date") is not None:
        itinerary.departure_date = update_data["departure_date"]
    if update_data.get("num_days") is not None:
        itinerary.num_days = int(update_data["num_days"])
    if update_data.get("num_nights") is not None:
        itinerary.num_nights = int(update_data["num_nights"])
    if update_data.get("status"):
        itinerary.status = update_data["status"]
    if update_data.get("internal_notes") is not None:
        itinerary.internal_notes = update_data["internal_notes"]

    next_ver_num = max((v.version_number for v in itinerary.versions), default=0) + 1
    days = update_data.get("days", [])
    accommodations = update_data.get("accommodations", [])
    transportations = update_data.get("transportations", [])

    warnings = validate_itinerary_data(
        num_days=itinerary.num_days,
        num_nights=itinerary.num_nights,
        destination_country=itinerary.destination_country,
        destination_cities=itinerary.destination_cities,
        days=days,
        accommodations=accommodations,
        transportations=transportations,
    )

    version = ItineraryVersion(
        itinerary_id=itinerary.id,
        version_number=next_ver_num,
        change_summary=update_data.get("change_summary") or f"Version {next_ver_num} update",
        created_by=update_data.get("created_by") or "staff",
        inclusions=update_data.get("inclusions", []),
        exclusions=update_data.get("exclusions", []),
        important_info=update_data.get("important_info"),
        internal_notes=update_data.get("internal_notes"),
        validation_warnings=warnings,
        snapshot_json=update_data,
    )
    db.add(version)
    db.flush()

    _populate_version_children(db, version, days, accommodations, transportations)
    itinerary.current_version_number = next_ver_num

    db.add(
        AuditLog(
            actor=update_data.get("created_by") or "staff",
            action="itinerary_version_created",
            entity_type="itinerary",
            entity_id=str(itinerary.id),
            details={"version": next_ver_num, "summary": version.change_summary},
        )
    )
    db.commit()
    return get_itinerary_by_id(db, itinerary.id)


def approve_itinerary_version(db: Session, itinerary_id: int, version_number: Optional[int] = None) -> Itinerary:
    itinerary = get_itinerary_by_id(db, itinerary_id)
    if not itinerary:
        raise ValueError(f"Itinerary {itinerary_id} not found.")
    target = version_number or itinerary.current_version_number
    ver = next((v for v in itinerary.versions if v.version_number == target), None)
    if not ver:
        raise ValueError(f"Version {target} not found.")
    ver.is_approved = True
    itinerary.status = "approved"
    db.add(
        AuditLog(
            actor="staff",
            action="itinerary_approved",
            entity_type="itinerary",
            entity_id=str(itinerary.id),
            details={"version": target},
        )
    )
    db.commit()
    return get_itinerary_by_id(db, itinerary.id)


def delete_itinerary(db: Session, itinerary_id: int) -> bool:
    """
    Permanently delete an itinerary with all its versions, days and stored PDFs.
    Chats made from it are kept: they are unlinked, and the plan they last saved becomes their open
    draft again, so the consultant can keep chatting or make a new PDF from them.
    Returns False when the itinerary does not exist.
    """
    itinerary = db.query(Itinerary).filter(Itinerary.id == itinerary_id).first()
    if not itinerary:
        return False

    for thread in list(itinerary.chat_threads):
        if not thread.pending_proposal:
            saved = next(
                (m for m in sorted(thread.messages, key=lambda m: (m.created_at, m.id), reverse=True)
                 if m.proposal_status == "accepted" and m.proposal_json),
                None,
            )
            if saved:
                saved.proposal_status = "pending"
                thread.pending_proposal = saved.proposal_json
        thread.itinerary_id = None

    pdfs = db.query(GeneratedPDF).filter(GeneratedPDF.itinerary_id == itinerary_id).all()
    for pdf in pdfs:
        try:
            (PDF_STORAGE_DIR / pdf.filename).unlink(missing_ok=True)
        except OSError:
            pass  # the stored copy is removed below either way
        db.delete(pdf)

    db.add(AuditLog(
        actor="staff",
        action="itinerary_deleted",
        entity_type="itinerary",
        entity_id=str(itinerary_id),
        details={"title": itinerary.title, "versions": len(itinerary.versions)},
    ))
    db.flush()
    db.delete(itinerary)
    db.commit()
    return True


def get_itinerary_by_id(db: Session, itinerary_id: int) -> Optional[Itinerary]:
    return (
        db.query(Itinerary)
        .options(
            joinedload(Itinerary.customer),
            joinedload(Itinerary.versions).joinedload(ItineraryVersion.days).joinedload(ItineraryDay.activities),
            joinedload(Itinerary.versions).joinedload(ItineraryVersion.accommodations),
            joinedload(Itinerary.versions).joinedload(ItineraryVersion.transportations),
        )
        .filter(Itinerary.id == itinerary_id)
        .first()
    )


def search_itineraries(
    db: Session,
    q: Optional[str] = None,
    country: Optional[str] = None,
    city: Optional[str] = None,
    travel_date: Optional[str] = None,
    created_date: Optional[str] = None,
    num_days: Optional[int] = None,
    region: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    query = db.query(Itinerary)

    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Itinerary.title.ilike(like),
                Itinerary.destination_country.ilike(like),
                Itinerary.destination_cities.ilike(like),
            )
        )
    if country:
        query = query.filter(Itinerary.destination_country.ilike(f"%{country.strip()}%"))
    if city:
        query = query.filter(Itinerary.destination_cities.ilike(f"%{city.strip()}%"))
    if travel_date:
        query = query.filter(Itinerary.arrival_date.ilike(f"%{travel_date.strip()}%"))
    if region:
        query = query.filter(Itinerary.region == region.strip().upper())
    if num_days is not None:
        query = query.filter(Itinerary.num_days == num_days)

    rows = query.order_by(Itinerary.updated_at.desc()).limit(limit).all()
    if created_date:
        rows = [r for r in rows if r.created_at and r.created_at.strftime("%Y-%m-%d") == created_date.strip()]

    return [
        {
            "id": r.id,
            "title": r.title,
            "destination_country": r.destination_country,
            "destination_cities": r.destination_cities,
            "region": r.region,
            "arrival_date": r.arrival_date,
            "departure_date": r.departure_date,
            "num_days": r.num_days,
            "num_nights": r.num_nights,
            "status": r.status,
            "current_version_number": r.current_version_number,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


def list_region_folders(db: Session) -> List[Dict[str, Any]]:
    """The library's region folders with how many itineraries each holds and when it last changed.
    Itineraries still in OTHER are checked again first, so ones saved before a country was known get filed."""
    unfiled = db.query(Itinerary).filter(or_(Itinerary.region == "OTHER", Itinerary.region.is_(None))).all()
    moved = False
    for it in unfiled:
        region = resolve_destination_mapping(db, it.destination_country, it.destination_cities)["region_name"]
        if region != "OTHER":
            it.region = region
            moved = True
    if moved:
        db.commit()

    rows = (
        db.query(Itinerary.region, func.count(Itinerary.id), func.max(Itinerary.updated_at))
        .group_by(Itinerary.region)
        .all()
    )
    stats = {(region or "OTHER").upper(): (count, last) for region, count, last in rows}
    folders = []
    for name in REGION_FOLDERS:
        count, last = stats.pop(name, (0, None))
        folders.append({"region": name, "count": count, "updated_at": last.isoformat() if last else None})
    # Any region an admin added that is not one of the standard folders
    for name, (count, last) in sorted(stats.items()):
        folders.append({"region": name, "count": count, "updated_at": last.isoformat() if last else None})
    return folders


def find_similar_itineraries(
    db: Session,
    destination_country: str,
    num_days: Optional[int] = None,
    exclude_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Find previously generated itineraries for similar destinations so staff can reuse verified ideas."""
    query = db.query(Itinerary).filter(
        Itinerary.destination_country.ilike(f"%{destination_country.strip()}%")
    )
    if exclude_id:
        query = query.filter(Itinerary.id != exclude_id)
    if num_days:
        query = query.filter(Itinerary.num_days.between(max(1, num_days - 2), num_days + 2))
    rows = query.order_by(Itinerary.updated_at.desc()).limit(5).all()
    return [
        {
            "id": r.id,
            "title": r.title,
            "destination_country": r.destination_country,
            "num_days": r.num_days,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "note": "Verify hotel/activity validity before reusing older itineraries.",
        }
        for r in rows
    ]
