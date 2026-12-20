from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from backend.config import RUNNING_ON_VERCEL, settings


def normalize_database_url(url: str) -> str:
    """Accept the connection string exactly as Neon shows it and use the installed psycopg 3 driver."""
    url = (url or "").strip().strip('"').strip("'")
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _build_engine():
    url = normalize_database_url(settings.database_url_for_app)
    if settings.APP_ENV == "test" and url.startswith("sqlite"):
        # Automated tests only: a throwaway SQLite file, never real data
        return create_engine(url, connect_args={"check_same_thread": False})
    if not url.startswith("postgresql"):
        raise RuntimeError(
            "DATABASE_URL must be your Neon PostgreSQL connection string, e.g. "
            "postgresql://user:password@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require "
            "(copy it from the Neon dashboard > Connect, and put it in the .env file)."
        )
    if RUNNING_ON_VERCEL:
        # Serverless: no pool kept between requests (Neon's pooler does the pooling). Prepared statements
        # are switched off because the pooler hands each transaction to any backend connection.
        return create_engine(url, poolclass=NullPool, connect_args={"prepare_threshold": None})
    # Long-running server: Neon closes idle connections; pre-ping and recycling avoid "connection closed" errors
    return create_engine(url, pool_pre_ping=True, pool_recycle=300, pool_size=5, max_overflow=5)


engine = _build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency yielding a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
