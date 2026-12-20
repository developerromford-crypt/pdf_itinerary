from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    contact_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    adults: Mapped[int] = mapped_column(Integer, default=2)
    children: Mapped[int] = mapped_column(Integer, default=0)
    children_ages: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    enquiries = relationship("Enquiry", back_populates="customer", cascade="all, delete-orphan")
    itineraries = relationship("Itinerary", back_populates="customer")


class Enquiry(Base):
    __tablename__ = "enquiries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(50), default="form")  # form | chatbot
    raw_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    structured_payload: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    customer = relationship("Customer", back_populates="enquiries")


class Itinerary(Base):
    __tablename__ = "itineraries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    destination_country: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    destination_cities: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    region: Mapped[str] = mapped_column(String(60), default="OTHER", index=True)
    arrival_date: Mapped[Optional[str]] = mapped_column(String(30), nullable=True, index=True)
    departure_date: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    num_days: Mapped[int] = mapped_column(Integer, default=1)
    num_nights: Mapped[int] = mapped_column(Integer, default=0)
    travel_preferences: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    special_requirements: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)  # draft | reviewed | approved
    current_version_number: Mapped[int] = mapped_column(Integer, default=1)
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    customer = relationship("Customer", back_populates="itineraries")
    versions = relationship("ItineraryVersion", back_populates="itinerary", cascade="all, delete-orphan", order_by="ItineraryVersion.version_number")
    # Deleting an itinerary keeps its chats (they are unlinked, not deleted).
    chat_threads = relationship("ChatThread", back_populates="itinerary")

    __table_args__ = (
        Index("ix_itineraries_country_days", "destination_country", "num_days"),
    )


class ItineraryVersion(Base):
    __tablename__ = "itinerary_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    itinerary_id: Mapped[int] = mapped_column(ForeignKey("itineraries.id"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    change_summary: Mapped[str] = mapped_column(String(255), default="Initial generation")
    created_by: Mapped[str] = mapped_column(String(100), default="system")
    inclusions: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    exclusions: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    important_info: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    validation_warnings: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    snapshot_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    itinerary = relationship("Itinerary", back_populates="versions")
    days = relationship("ItineraryDay", back_populates="version", cascade="all, delete-orphan", order_by="ItineraryDay.day_number")
    accommodations = relationship("Accommodation", back_populates="version", cascade="all, delete-orphan")
    transportations = relationship("Transportation", back_populates="version", cascade="all, delete-orphan")


class ItineraryDay(Base):
    __tablename__ = "itinerary_days"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("itinerary_versions.id"), nullable=False, index=True)
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    date_label: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    origin_city: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    destination_city: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    route_summary: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    driving_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    hotel_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    hotel_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    meals: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    transport_mode: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    version = relationship("ItineraryVersion", back_populates="days")
    activities = relationship("ItineraryActivity", back_populates="day", cascade="all, delete-orphan", order_by="ItineraryActivity.sort_order")


class ItineraryActivity(Base):
    __tablename__ = "itinerary_activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    day_id: Mapped[int] = mapped_column(ForeignKey("itinerary_days.id"), nullable=False, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    time_of_day: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # Morning | Afternoon | Evening
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    booking_status: Mapped[str] = mapped_column(String(80), default="To be confirmed.")

    day = relationship("ItineraryDay", back_populates="activities")


class Accommodation(Base):
    __tablename__ = "accommodation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("itinerary_versions.id"), nullable=False, index=True)
    hotel_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    hotel_name: Mapped[Optional[str]] = mapped_column(String(200), default="To be confirmed.")
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    nights: Mapped[int] = mapped_column(Integer, default=1)
    meal_preferences: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    parking_required: Mapped[bool] = mapped_column(Boolean, default=False)

    version = relationship("ItineraryVersion", back_populates="accommodations")


class Transportation(Base):
    __tablename__ = "transportation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("itinerary_versions.id"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(100), nullable=False)  # self-drive | rental_car | private_transfer | public_transport | train | other
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pickup_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    dropoff_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cross_border_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    version = relationship("ItineraryVersion", back_populates="transportations")


class ChatThread(Base):
    __tablename__ = "chat_threads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    itinerary_id: Mapped[Optional[int]] = mapped_column(ForeignKey("itineraries.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), default="New Itinerary Chat")
    pending_proposal: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    itinerary = relationship("Itinerary", back_populates="chat_threads")
    messages = relationship("ChatMessage", back_populates="thread", cascade="all, delete-orphan", order_by="ChatMessage.created_at")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("chat_threads.id"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(30), nullable=False)  # user | assistant | system
    content: Mapped[str] = mapped_column(Text, nullable=False)
    proposal_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    proposal_status: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # pending | accepted | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    thread = relationship("ChatThread", back_populates="messages")


class AIProviderConfig(Base):
    __tablename__ = "ai_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider_name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)  # openai | anthropic | gemini | omniroute
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    fallback_priority: Mapped[int] = mapped_column(Integer, default=10)
    default_model: Mapped[str] = mapped_column(String(150), nullable=False)
    available_models: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    api_base_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    # Stored encrypted or masked; never returned in plaintext to frontend
    encrypted_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_health_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIUsageLog(Base):
    __tablename__ = "ai_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider_name: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(150), nullable=False)
    operation: Mapped[str] = mapped_column(String(80), nullable=False)  # form_generate | chat | regenerate_day | health_check
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    error_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class DestinationMapping(Base):
    __tablename__ = "destination_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    country_or_keyword: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    region_name: Mapped[str] = mapped_column(String(60), nullable=False)  # EUROPE | AFRICA | ASIA | CENTRAL ASIA | FAR EAST | OTHER
    pdf_template: Mapped[str] = mapped_column(String(60), default="other")  # europe | thailand_malaysia | africa | central_asia | other
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GeneratedPDF(Base):
    """Copy of each generated PDF, so preview/download work on any server instance (e.g. on Vercel)."""

    __tablename__ = "generated_pdfs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    itinerary_id: Mapped[Optional[int]] = mapped_column(ForeignKey("itineraries.id"), nullable=True, index=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    actor: Mapped[str] = mapped_column(String(100), default="staff")
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ImageAsset(Base):
    """A photo in the staff Image Database, filed by region folder and country (stored in the database itself,
    so it is available on every server instance)."""

    __tablename__ = "image_assets"
    __table_args__ = (Index("ix_image_assets_region_country", "region", "country"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    region: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # EUROPE | ASIA | ...
    country: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    place: Mapped[str] = mapped_column(String(160), default="")  # e.g. "Hallstatt" - also the PDF caption
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # where a pasted link came from
    original_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # JPEG, long side <= 1600 px
    thumb: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # JPEG, long side <= 400 px
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
