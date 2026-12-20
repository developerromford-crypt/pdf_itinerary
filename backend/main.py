from contextlib import asynccontextmanager
import base64
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from backend.ai.gateway import seed_ai_providers
from backend.config import FRONTEND_DIR, settings
from backend.database import Base, SessionLocal, engine
from backend.routers import ai_settings, chat, images, itineraries, pdf
from backend.services.destinations import seed_destination_mappings


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create any missing tables in the Neon PostgreSQL database (existing tables and data are kept)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_ai_providers(db)
        seed_destination_mappings(db)
    finally:
        db.close()
    yield


# Create FastAPI application
app = FastAPI(
    title=settings.APP_NAME,
    description="AI-powered travel itinerary creation platform for Romford Holidays",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def require_staff_password(request: Request, call_next):
    """Simple shared staff password (HTTP Basic). Off when STAFF_PASSWORD is empty."""
    password = settings.STAFF_PASSWORD
    if not password or request.url.path == "/health":
        return await call_next(request)
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            _, _, given = base64.b64decode(header[6:]).decode("utf-8").partition(":")
        except Exception:
            given = ""
        if secrets.compare_digest(given.encode("utf-8"), password.encode("utf-8")):
            return await call_next(request)
    return Response(
        "Staff password required",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="Romford Holidays staff", charset="UTF-8"'},
    )


# Register API routers
app.include_router(itineraries.router)
app.include_router(chat.router)
app.include_router(ai_settings.router)
app.include_router(pdf.router)
app.include_router(images.router)

# Serve frontend static assets if present
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def home():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {
        "message": "Welcome to Romford Holidays AI Itinerary System",
        "status": "Backend is running successfully",
    }


@app.get("/api/status")
def api_status():
    return {
        "message": "Welcome to Romford Holidays AI Itinerary System",
        "status": "Backend is running successfully",
    }


@app.get("/api/status/database")
def database_status():
    """Is the Neon PostgreSQL database reachable? (never returns the connection string)"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"connected": True, "engine": engine.dialect.name, "host": engine.url.host}
    except Exception as exc:
        return {"connected": False, "engine": engine.dialect.name, "host": engine.url.host, "error": type(exc).__name__}


# Health check endpoint
@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "application": "Romford Itinerary AI",
    }
