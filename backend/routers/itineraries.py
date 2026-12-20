from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.ai.itinerary_ai import generate_itinerary_from_form, regenerate_single_day
from backend.database import get_db
from backend.schemas import FormItineraryRequest, RegenerateDayRequest, VersionUpdateRequest
from backend.services.itinerary_service import (
    approve_itinerary_version,
    create_itinerary_with_initial_version,
    create_new_version,
    delete_itinerary,
    find_similar_itineraries,
    get_itinerary_by_id,
    list_region_folders,
    search_itineraries,
    serialize_itinerary,
)

router = APIRouter(prefix="/api/itineraries", tags=["Itineraries"])


@router.get("")
def list_and_search_itineraries(
    q: Optional[str] = Query(None),
    country: Optional[str] = Query(None),
    city: Optional[str] = Query(None),
    travel_date: Optional[str] = Query(None),
    created_date: Optional[str] = Query(None),
    num_days: Optional[int] = Query(None),
    region: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    items = search_itineraries(
        db=db,
        q=q,
        country=country,
        city=city,
        travel_date=travel_date,
        created_date=created_date,
        num_days=num_days,
        region=region,
    )
    return {"items": items, "count": len(items)}


@router.get("/folders")
def get_library_folders(db: Session = Depends(get_db)):
    """Region folders for the library (Africa, Asia, Central Asia, Europe, Far East, Other)."""
    return {"folders": list_region_folders(db)}


@router.get("/similar")
def get_similar_itineraries(
    country: str,
    num_days: Optional[int] = None,
    exclude_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    return {"items": find_similar_itineraries(db, country, num_days, exclude_id)}


@router.post("/generate-from-form")
def generate_from_form(payload: FormItineraryRequest, db: Session = Depends(get_db)):
    form_dict = payload.model_dump()
    generated = generate_itinerary_from_form(
        db=db,
        form_data=form_dict,
        preferred_provider=payload.preferred_provider,
        preferred_model=payload.preferred_model,
    )
    customer_data = {
        "name": payload.customer_name,
        "contact_number": payload.contact_number,
        "email": payload.email,
        "adults": payload.adults,
        "children": payload.children,
        "children_ages": payload.children_ages,
    }
    itinerary = create_itinerary_with_initial_version(
        db=db,
        customer_data=customer_data,
        itinerary_data=form_dict,
        generated_payload=generated,
        source="form",
    )
    res = serialize_itinerary(itinerary)
    res["ai_meta"] = generated.get("_ai_meta", {})
    return res


@router.get("/{itinerary_id}")
def get_itinerary(
    itinerary_id: int,
    version: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    itinerary = get_itinerary_by_id(db, itinerary_id)
    if not itinerary:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    return serialize_itinerary(itinerary, version_number=version)


@router.delete("/{itinerary_id}")
def remove_itinerary(itinerary_id: int, db: Session = Depends(get_db)):
    """Delete an itinerary for good (versions and PDFs too). Chats made from it are kept."""
    if not delete_itinerary(db, itinerary_id):
        raise HTTPException(status_code=404, detail="Itinerary not found")
    return {"deleted": True, "itinerary_id": itinerary_id}


@router.post("/{itinerary_id}/versions")
def save_new_itinerary_version(
    itinerary_id: int,
    payload: VersionUpdateRequest,
    db: Session = Depends(get_db),
):
    try:
        updated = create_new_version(db, itinerary_id, payload.model_dump())
        return serialize_itinerary(updated)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{itinerary_id}/approve")
def approve_itinerary(
    itinerary_id: int,
    version_number: Optional[int] = None,
    db: Session = Depends(get_db),
):
    try:
        updated = approve_itinerary_version(db, itinerary_id, version_number)
        return serialize_itinerary(updated)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{itinerary_id}/regenerate-day")
def regenerate_day(
    itinerary_id: int,
    payload: RegenerateDayRequest,
    db: Session = Depends(get_db),
):
    itinerary = get_itinerary_by_id(db, itinerary_id)
    if not itinerary:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    serialized = serialize_itinerary(itinerary)
    active = serialized["active_version"]
    try:
        new_day = regenerate_single_day(
            db=db,
            existing_itinerary=active,
            day_number=payload.day_number,
            instructions=payload.instructions,
            preferred_provider=payload.preferred_provider,
            preferred_model=payload.preferred_model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # Replace only the target day and save as a new version
    updated_days = [
        new_day if d["day_number"] == payload.day_number else d
        for d in active["days"]
    ]
    version_payload = {
        "change_summary": f"Regenerated Day {payload.day_number}: {payload.instructions[:80]}",
        "created_by": "ai_partial_regen",
        "inclusions": active["inclusions"],
        "exclusions": active["exclusions"],
        "important_info": active["important_info"],
        "internal_notes": active["internal_notes"],
        "days": updated_days,
        "accommodations": active["accommodations"],
        "transportations": active["transportations"],
    }
    updated = create_new_version(db, itinerary_id, version_payload)
    return serialize_itinerary(updated)
