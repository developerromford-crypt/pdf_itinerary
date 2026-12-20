import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from backend.config import PDF_STORAGE_DIR
from backend.database import get_db
from backend.models import GeneratedPDF, ImageAsset
from backend.pdf.generator import REGIONAL_THEMES, generate_itinerary_pdf
from backend.schemas import PDFGenerateRequest
from backend.services.destinations import build_itinerary_filename, resolve_destination_mapping
from backend.services.itinerary_service import get_itinerary_by_id, serialize_itinerary

router = APIRouter(prefix="/api", tags=["PDF"])


@router.get("/pdf/templates")
def list_pdf_templates():
    return {
        "templates": [
            {"id": k, "label": v["label"], "tagline": v["tagline"]}
            for k, v in REGIONAL_THEMES.items()
        ]
    }


@router.post("/itineraries/{itinerary_id}/pdf")
def generate_pdf(itinerary_id: int, payload: PDFGenerateRequest, db: Session = Depends(get_db)):
    itinerary = get_itinerary_by_id(db, itinerary_id)
    if not itinerary:
        raise HTTPException(status_code=404, detail="Itinerary not found")

    serialized = serialize_itinerary(itinerary, version_number=payload.version_number)
    active = serialized.get("active_version")
    if not active:
        raise HTTPException(status_code=400, detail="No version available for this itinerary")

    manual_rows: list = []
    if payload.photo_mode == "manual":
        ids = list(dict.fromkeys(payload.image_ids))
        found = {r.id: r for r in db.query(ImageAsset).filter(ImageAsset.id.in_(ids)).all()} if ids else {}
        manual_rows = [(found[i].place, found[i].country, found[i].content) for i in ids if i in found]
        if not manual_rows:
            raise HTTPException(status_code=400, detail="Select at least one picture from the Image Database first.")

    mapping = resolve_destination_mapping(db, itinerary.destination_country, itinerary.destination_cities)
    template_used = payload.template_override or mapping["pdf_template"]
    filename = build_itinerary_filename(
        destination_country=itinerary.destination_country,
        num_days=itinerary.num_days,
        travel_date=itinerary.arrival_date,
        version_number=active["version_number"],
    )
    # Building a PDF with photos can take a minute; don't hold a database connection meanwhile
    # (Neon closes connections left idle inside an open transaction).
    itinerary_db_id = itinerary.id
    db.commit()
    if payload.photo_mode == "manual":
        photo_dir = Path(tempfile.mkdtemp(prefix="manual_photos_"))
        try:
            manual = []
            for n, (place, country, content) in enumerate(manual_rows):
                path = photo_dir / f"{n:03d}.jpg"
                path.write_bytes(content)
                manual.append({"path": path, "place": place, "country": country})
            local_path = generate_itinerary_pdf(itinerary_dict=serialized, filename=filename, template_name=template_used,
                                                manual_photos=manual)
        finally:
            shutil.rmtree(photo_dir, ignore_errors=True)
    else:
        local_path = generate_itinerary_pdf(itinerary_dict=serialized, filename=filename, template_name=template_used)
    _store_pdf_copy(db, filename, itinerary_db_id, Path(local_path).read_bytes())

    return {
        "filename": filename,
        "template_used": template_used,
        "region_name": mapping["region_name"],
        "download_url": f"/api/pdf/download/{filename}",
        "preview_url": f"/api/pdf/preview/{filename}",
    }


def _store_pdf_copy(db: Session, filename: str, itinerary_id: int, content: bytes) -> None:
    row = db.query(GeneratedPDF).filter(GeneratedPDF.filename == filename).first()
    if row:
        row.content, row.size_bytes, row.itinerary_id = content, len(content), itinerary_id
    else:
        db.add(GeneratedPDF(filename=filename, itinerary_id=itinerary_id, content=content, size_bytes=len(content)))
    db.commit()


def _pdf_response(filename: str, db: Session, inline: bool) -> Response:
    safe_name = Path(filename).name
    disposition = f'{"inline" if inline else "attachment"}; filename="{safe_name}"'
    file_path = PDF_STORAGE_DIR / safe_name
    if file_path.exists():
        return FileResponse(path=file_path, media_type="application/pdf", headers={"Content-Disposition": disposition})
    # Not on this server instance (e.g. another Vercel instance built it): serve the copy from the database
    row = db.query(GeneratedPDF).filter(GeneratedPDF.filename == safe_name).first()
    if not row:
        raise HTTPException(status_code=404, detail="PDF file not found")
    return Response(content=row.content, media_type="application/pdf", headers={"Content-Disposition": disposition})


@router.get("/pdf/download/{filename}")
def download_pdf(filename: str, db: Session = Depends(get_db)):
    return _pdf_response(filename, db, inline=False)


@router.get("/pdf/preview/{filename}")
def preview_pdf(filename: str, db: Session = Depends(get_db)):
    return _pdf_response(filename, db, inline=True)
