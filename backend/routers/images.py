"""Image Database: region folders -> countries -> pictures that staff add (uploads or pasted links)."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, defer

from backend.database import get_db
from backend.models import ImageAsset
from backend.services import image_library as lib
from backend.services.destinations import REGION_FOLDERS

router = APIRouter(prefix="/api/images", tags=["Image Database"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_CACHE = {"Cache-Control": "private, max-age=31536000, immutable"}  # a picture never changes once stored


class LinkRequest(BaseModel):
    url: str
    country: str
    place: str = ""


class ImageUpdate(BaseModel):
    place: Optional[str] = None
    country: Optional[str] = None


def _meta(row: ImageAsset) -> Dict[str, Any]:
    return {
        "id": row.id, "region": row.region, "country": row.country, "place": row.place or "",
        "width": row.width, "height": row.height, "size_bytes": row.size_bytes,
        "source_url": row.source_url if row.source_url and row.source_url.startswith("http") else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "thumb_url": f"/api/images/{row.id}/thumb", "file_url": f"/api/images/{row.id}/file",
    }


def _country_or_400(name: str):
    found = lib.canonical_country(name)
    if not found:
        raise HTTPException(status_code=400, detail="Choose a country from the list first.")
    return found


def _store(db: Session, raw: bytes, country: str, place: str, source_url: Optional[str], original_name: Optional[str]) -> Dict[str, Any]:
    region, country = _country_or_400(country)
    try:
        processed = lib.process_image(raw)
    except lib.ImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    same = (db.query(ImageAsset).options(defer(ImageAsset.content), defer(ImageAsset.thumb))
            .filter(ImageAsset.country == country, ImageAsset.content_hash == processed.content_hash).first())
    if same:
        return {"image": _meta(same), "duplicate": True, "low_resolution": False}
    row = ImageAsset(
        region=region, country=country, place=(place or "").strip()[:160], source_url=(source_url or None),
        original_name=(original_name or None), content_hash=processed.content_hash, content=processed.content,
        thumb=processed.thumb, width=processed.width, height=processed.height, size_bytes=len(processed.content),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"image": _meta(row), "duplicate": False,
            "low_resolution": max(processed.width, processed.height) < lib.LOW_RESOLUTION_BELOW}


@router.get("/folders")
def list_folders(db: Session = Depends(get_db)):
    """Every region folder with every country in it (even those with no pictures yet) and the picture counts."""
    counts = {(r, c): n for r, c, n in db.query(ImageAsset.region, ImageAsset.country, func.count(ImageAsset.id))
              .group_by(ImageAsset.region, ImageAsset.country).all()}
    folders = []
    for region in REGION_FOLDERS:
        countries = [{"country": c, "count": counts.get((region, c), 0)} for c in sorted(lib.REGION_COUNTRIES.get(region, []))]
        folders.append({"region": region, "count": sum(c["count"] for c in countries), "countries": countries})
    return {"folders": folders}


@router.get("/match")
def match_destination(text: str = Query("", max_length=500)):
    """Which database countries a destination text names, e.g. 'Austria & Germany' -> Austria, Germany."""
    return {"countries": [{"region": r, "country": c} for r, c in lib.match_countries(text)]}


@router.get("")
def list_images(
    region: Optional[str] = None,
    country: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(ImageAsset).options(defer(ImageAsset.content), defer(ImageAsset.thumb))
    if country:
        query = query.filter(ImageAsset.country == _country_or_400(country)[1])
    elif region:
        query = query.filter(ImageAsset.region == region.strip().upper())
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(func.lower(ImageAsset.place).like(like) | func.lower(ImageAsset.country).like(like))
    total = query.count()
    rows = query.order_by(ImageAsset.created_at.desc(), ImageAsset.id.desc()).offset(offset).limit(limit).all()
    return {"items": [_meta(r) for r in rows], "total": total}


@router.post("/upload")
async def upload_image(
    file: UploadFile = File(...),
    country: str = Form(...),
    place: str = Form(""),
    db: Session = Depends(get_db),
):
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="That picture is larger than 25 MB.")
    return _store(db, raw, country, place, None, file.filename)


@router.post("/from-link")
def add_from_link(payload: LinkRequest, db: Session = Depends(get_db)):
    """Download the picture behind a pasted link (a direct image address, a Google Images link, a Drive file...) and save it."""
    _country_or_400(payload.country)
    db.rollback()  # nothing to keep open while the download runs (Neon closes idle connections)
    try:
        raw, source = lib.download_picture(payload.url)
    except lib.ImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _store(db, raw, payload.country, payload.place, source, None)


@router.patch("/{image_id}")
def update_image(image_id: int, payload: ImageUpdate, db: Session = Depends(get_db)):
    row = db.get(ImageAsset, image_id)
    if not row:
        raise HTTPException(status_code=404, detail="Picture not found")
    if payload.place is not None:
        row.place = payload.place.strip()[:160]
    if payload.country is not None:
        row.region, row.country = _country_or_400(payload.country)
    db.commit()
    return {"image": _meta(row)}


@router.delete("/{image_id}")
def delete_image(image_id: int, db: Session = Depends(get_db)):
    row = db.get(ImageAsset, image_id)
    if not row:
        raise HTTPException(status_code=404, detail="Picture not found")
    db.delete(row)
    db.commit()
    return {"deleted": image_id}


def _picture(image_id: int, db: Session, column) -> Response:
    data = db.query(column).filter(ImageAsset.id == image_id).scalar()
    if data is None:
        raise HTTPException(status_code=404, detail="Picture not found")
    return Response(content=data, media_type="image/jpeg", headers=_CACHE)


@router.get("/{image_id}/thumb")
def picture_thumbnail(image_id: int, db: Session = Depends(get_db)):
    return _picture(image_id, db, ImageAsset.thumb)


@router.get("/{image_id}/file")
def picture_file(image_id: int, db: Session = Depends(get_db)):
    return _picture(image_id, db, ImageAsset.content)
