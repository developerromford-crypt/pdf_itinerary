from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ActivityPayload(BaseModel):
    sort_order: int = 1
    title: str
    description: Optional[str] = None
    time_of_day: Optional[str] = "Morning"
    location: Optional[str] = None
    booking_status: str = "To be confirmed."


class DayPayload(BaseModel):
    day_number: int
    title: str
    date_label: Optional[str] = None
    origin_city: Optional[str] = None
    destination_city: Optional[str] = None
    route_summary: Optional[str] = None
    driving_hours: Optional[float] = None
    summary: Optional[str] = None
    hotel_name: Optional[str] = "To be confirmed."
    hotel_category: Optional[str] = None
    meals: Optional[str] = "Breakfast"
    transport_mode: Optional[str] = None
    internal_notes: Optional[str] = None
    activities: List[ActivityPayload] = Field(default_factory=list)


class AccommodationPayload(BaseModel):
    hotel_category: Optional[str] = None
    hotel_name: Optional[str] = "To be confirmed."
    location: Optional[str] = None
    nights: int = 1
    meal_preferences: Optional[str] = None
    parking_required: bool = False


class TransportationPayload(BaseModel):
    mode: str = "self-drive"
    details: Optional[str] = None
    pickup_day: Optional[int] = 1
    dropoff_day: Optional[int] = None
    cross_border_notes: Optional[str] = None


class FormItineraryRequest(BaseModel):
    # Customer Information
    customer_name: Optional[str] = None
    contact_number: Optional[str] = None
    email: Optional[str] = None
    adults: int = 2
    children: int = 0
    children_ages: Optional[str] = None

    # Travel Information
    destination_country: str
    destination_cities: Optional[str] = None
    arrival_date: Optional[str] = None
    departure_date: Optional[str] = None
    num_days: int = 5
    num_nights: int = 4
    travel_preferences: Optional[str] = None
    special_requirements: Optional[str] = None

    # Transportation
    transportation_modes: List[str] = Field(default_factory=lambda: ["self-drive"])
    transportation_notes: Optional[str] = None

    # Accommodation
    hotel_category: Optional[str] = "4-star"
    hotel_name: Optional[str] = None
    hotel_location: Optional[str] = None
    hotel_nights: Optional[int] = None
    meal_preferences: Optional[str] = "Breakfast"
    parking_required: bool = False

    # Activities
    sightseeing: Optional[str] = None
    attractions: Optional[str] = None
    activities: Optional[str] = None
    activity_special_requests: Optional[str] = None

    # Optional AI override
    preferred_provider: Optional[str] = None
    preferred_model: Optional[str] = None


class VersionUpdateRequest(BaseModel):
    change_summary: str = "Manual edit"
    created_by: str = "staff"
    title: Optional[str] = None
    destination_country: Optional[str] = None
    destination_cities: Optional[str] = None
    arrival_date: Optional[str] = None
    departure_date: Optional[str] = None
    num_days: Optional[int] = None
    num_nights: Optional[int] = None
    status: Optional[str] = None
    inclusions: List[str] = Field(default_factory=list)
    exclusions: List[str] = Field(default_factory=list)
    important_info: Optional[str] = None
    internal_notes: Optional[str] = None
    days: List[DayPayload] = Field(default_factory=list)
    accommodations: List[AccommodationPayload] = Field(default_factory=list)
    transportations: List[TransportationPayload] = Field(default_factory=list)


class ChatCreateThreadRequest(BaseModel):
    itinerary_id: Optional[int] = None
    title: Optional[str] = "New Itinerary Chat"


class ChatMessageRequest(BaseModel):
    message: str
    preferred_provider: Optional[str] = None
    preferred_model: Optional[str] = None


class ChatRegenerateRequest(BaseModel):
    preferred_provider: Optional[str] = None
    preferred_model: Optional[str] = None


class ChatRenameRequest(BaseModel):
    title: str


class RegenerateDayRequest(BaseModel):
    day_number: int
    instructions: str
    preferred_provider: Optional[str] = None
    preferred_model: Optional[str] = None


class AIProviderUpdateRequest(BaseModel):
    is_enabled: Optional[bool] = None
    is_default: Optional[bool] = None
    fallback_priority: Optional[int] = None
    default_model: Optional[str] = None
    available_models: Optional[List[str]] = None
    api_base_url: Optional[str] = None
    api_key: Optional[str] = None


class PDFGenerateRequest(BaseModel):
    version_number: Optional[int] = None
    template_override: Optional[str] = None
    # "auto": the app finds photos of the places itself. "manual": only the Image Database pictures in image_ids
    # (in the order staff selected them) are used.
    photo_mode: str = "auto"
    image_ids: List[int] = []
