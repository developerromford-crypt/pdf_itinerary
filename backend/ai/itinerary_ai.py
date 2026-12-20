import json
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.ai.gateway import AIGateway

ITINERARY_JSON_SCHEMA_INSTRUCTION = """
Return ONLY valid JSON (no markdown fences) matching this exact structure:
{
  "title": "Trip Title",
  "destination_country": "Country",
  "destination_cities": "City1, City2",
  "num_days": 5,
  "num_nights": 4,
  "arrival_date": "YYYY-MM-DD start date if the enquiry gives one, otherwise null",
  "adults": 2,
  "children": 0,
  "children_ages": "e.g. '8' or null",
  "cover_photo_query": "Most iconic real landmark or view of the trip, with its city, e.g. 'Bay of Kotor Montenegro'",
  "overview": "4-6 inviting sentences describing the whole journey: route, pace, travel style, what makes it special.",
  "trip_highlights": ["6-8 short highlight lines, e.g. 'Sunset over the Alhambra in Granada'"],
  "good_to_know": ["Visa / entry", "Weather in the travel month", "Driving or transfer tips", "Money, tipping, local customs"],
  "suggestions": ["2-4 optional extras, upgrades or alternatives the customer may like"],
  "brochure": {
    "collection": "European Self-Drive Collection",
    "series": "Euro Drive",
    "trip_name": "Adriatic Bays & Heritage",
    "tagline": "Montenegro coast, Albanian heritage and the Bay of Kotor",
    "countries": ["Montenegro", "Albania"],
    "start_city": "Podgorica",
    "trip_type": "Round trip",
    "season_label": "September journey",
    "cover_summary": "A five-day Podgorica round trip connecting Shkoder's castle heritage with Ulcinj, Budva, Sveti Stefan, Kotor and Perast before returning to Montenegro's capital.",
    "route_stops": ["Podgorica", "Shkoder", "Ulcinj", "Budva", "Sveti Stefan", "Kotor", "Perast", "Tivat", "Virpazar*", "Podgorica", "Ostrog*", "Airport"],
    "highlights_headline": "Two countries, castles & Adriatic bays",
    "highlights_intro": "Discover the landscapes, heritage and memorable moments of your European journey.",
    "tour_highlights": [
      {"label": "Albanian heritage", "places": "Shkoder & Rozafa Castle", "icon": "mountain",
       "text": "Discover northern Albania's historic city, castle views and the lively Kole Idromeno pedestrian street."}
    ],
    "glance_notes": [
      {"heading": "Hotels & meals", "text": "Four nights: Shkoder, Albania (1); Budva, Montenegro (1); Kotor, Montenegro (1); Podgorica, Montenegro (1). Proposed accommodation: 3-star hotels with breakfast and parking available; parking charges are excluded."},
      {"heading": "Your self-drive journey", "text": "Collect and return the rental car at Podgorica Airport. ..."},
      {"heading": "Optional experiences", "text": "The Perast boat excursion, San Giovanni Fortress climb ... are optional."}
    ],
    "glance_footnote": "Driving figures exclude sightseeing and border queues. Photographs illustrate destinations; seasonal scenery may differ.",
    "photo_spots_intro": "Landscapes, architecture and waterfronts along your route.",
    "photo_spots": [{"title": "Shkoder & Rozafa", "text": "The castle ramparts and views across the rivers and northern Albanian landscape."}],
    "inclusions_note": "Package basis for your quotation",
    "exclusions_note": "Unless expressly included in the quotation"
  },
  "inclusions": ["Item 1", "Item 2"],
  "exclusions": ["Item 1", "Item 2"],
  "important_info": "Visa, driving, seasonal notes.",
  "internal_notes": "Staff-only reminders (never shown in customer PDF).",
  "accommodations": [
    {
      "hotel_category": "4-star",
      "hotel_name": "To be confirmed.",
      "location": "City",
      "nights": 4,
      "meal_preferences": "Breakfast",
      "parking_required": true
    }
  ],
  "transportations": [
    {
      "mode": "self-drive",
      "details": "Rental car details",
      "pickup_day": 1,
      "dropoff_day": 5,
      "cross_border_notes": "Confirm cross-border permission if applicable."
    }
  ],
  "days": [
    {
      "day_number": 1,
      "title": "Arrival in City",
      "origin_city": "Airport / Origin",
      "destination_city": "City",
      "route_summary": "Airport -> City Centre",
      "driving_hours": 1.0,
      "summary": "4-6 vivid, specific sentences about the day: what the traveller sees and does, the drive, the feel of the place.",
      "highlights": ["3-5 short bullet lines with the day's key sights and experiences"],
      "tip": "One practical local tip for this day (best time to visit, what to book ahead, where to eat).",
      "hotel_name": "To be confirmed.",
      "hotel_category": "4-star",
      "meals": "Breakfast",
      "transport_mode": "self-drive",
      "internal_notes": "",
      "photo_query": "Most photogenic real landmark visited this day, with its city, e.g. 'Rozafa Castle Shkoder'",
      "photo_query_2": "A second, different real landmark of this day, with its city, e.g. 'Shkoder Old Town'",
      "photo_captions": ["Rozafa Castle, Shkoder", "Shkoder Old Town"],
      "distance": "Approx. 65-80 km",
      "driving_time": "Allow 1.5-2 hr",
      "overnight": "Shkoder, Albania",
      "travel_note": "One short practical note, or empty",
      "activity_points": [
        "Arrive at **Podgorica Airport** and collect your rental car.",
        "Drive towards Albania through the **Bozaj / Hani i Hotit** border crossing.",
        "Arrive in **Shkoder** and check in at your hotel.",
        "Visit **Rozafa Castle** for views over the surrounding rivers and landscape."
      ],
      "activities": [
        {
          "sort_order": 1,
          "title": "Activity Name",
          "description": "2-3 sentences: what it is, why it is worth it, how long to allow.",
          "time_of_day": "Afternoon",
          "location": "City",
          "booking_status": "To be confirmed."
        }
      ]
    }
  ]
}
CRITICAL RULES:
1. NEVER invent hotel availability, flight schedules, flight prices, attraction opening hours, reservation confirmations, or ticket availability.
2. When specific hotel names, booking confirmations, or schedules are not provided, ALWAYS write "To be confirmed."
3. Keep internal staff notes strictly in "internal_notes" and never mix them into customer-facing day summaries.
4. "cover_photo_query" and each day's "photo_query" are used to find a real photograph for the PDF. Name ONE specific,
   well-known, real place the traveller actually sees (landmark, old town, bay, temple, castle) plus its city, using the
   name most commonly used in English. Never use generic words like "arrival", "hotel", "transfer" or "free day";
   on travel-only days, name the most scenic place on that day's route. Photos must show the PLACE itself: never ask
   for animals, birds, food, people, interiors, vehicles, signs or small objects, only the landmark, town or view.
5. The customer PDF is built ONLY from this JSON, so it must hold every detail from the conversation: each day needs
   a full "summary", "highlights", a "tip" and 2-4 activities with real descriptions. Fill "overview",
   "trip_highlights", "good_to_know" and "suggestions" too. Never leave them short or empty.
6. "brochure" and the day fields "activity_points", "distance", "driving_time", "overnight", "travel_note",
   "photo_query_2" and "photo_captions" are printed in the Romford brochure PDF. Write them in the Romford brochure
   house style, exactly like the example values above:
   - Short, factual, British English. No exclamation marks, no emojis, no hype words ("breathtaking", "unforgettable").
   - "collection": European trips "European Self-Drive Collection" (self-drive) or "European Holiday Collection";
     other regions e.g. "Southeast Asia Collection", "Silk Road Collection", "Africa Safari Collection".
     "series": "Euro Drive" for European self-drive trips, otherwise the country or region (e.g. "Thailand").
   - "trip_name": 2-5 evocative words, often "X & Y" (e.g. "Bosnian Bridges & Emerald Waters"). No day counts.
   - "tagline": one line under 70 characters. "cover_summary": 1-2 sentences naming the route's key places.
   - "trip_type": "Round trip" when the trip starts and ends in the same city, otherwise "One way".
     "season_label": "<Month> journey" when the travel month is known, else omit.
   - "route_stops": every overnight and sightseeing stop in travel order, repeating a city when the route returns
     to it, ending with "Airport" when the trip ends with an airport drop-off. Mark optional stops with "*".
   - "highlights_headline": 3-7 words summing up the trip. Exactly 4 "tour_highlights": "label" 2-4 words (a theme),
     "places" the places it covers, "text" ONE sentence, "icon" one of mountain, heritage, water, camera, nature,
     road, city.
   - Each day: 4-6 "activity_points", in travel order, each ONE sentence under 110 characters, starting with a verb,
     with real place names in **bold**. Say "subject to access", "where accessible", "if operating" or "optional"
     where things depend on opening, weather or time; never promise tickets or entry.
   - "distance": "Approx. 120-140 km" (a range; omit on days without driving). "driving_time": "Allow 2.5-3.5 hr"
     (a range; driving only, excluding stops). "overnight": "City, Country", or "Departure - no overnight stay"
     on the last day. "meals": e.g. "Breakfast" or "Own arrangements on arrival".
   - "travel_note": only when useful (border, parking, optional stop timing, viewpoint-only visits); else "".
   - "glance_notes": 3 notes: "Hotels & meals" (nights per city and hotel standard), "Your self-drive journey" (or
     "Your transfers" when not self-drive: car collection/return, borders, parking) and "Optional experiences" or a
     seasonal planning note. "photo_spots": exactly 4, "title" 2-4 words, "text" one sentence about what to photograph.
   - Inclusions and exclusions are short noun phrases like "4 nights in 3-star accommodation with breakfast",
     "Road tolls", "Parking charges", "Visa fees and VFS fees, where applicable".
"""


def _extract_json(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Some models add a sentence before or after the JSON object
        first, last = cleaned.find("{"), cleaned.rfind("}")
        if first == -1 or last <= first:
            raise
        return json.loads(cleaned[first : last + 1])


def _offline_fallback_template(
    destination_country: str,
    destination_cities: str,
    num_days: int,
    num_nights: int,
    hotel_category: str = "4-star",
    hotel_name: Optional[str] = None,
    transport_mode: str = "self-drive",
    meal_preferences: str = "Breakfast",
    parking_required: bool = False,
) -> Dict[str, Any]:
    """Structured deterministic fallback when no live AI API key is configured yet."""
    cities = [c.strip() for c in (destination_cities or destination_country).split(",") if c.strip()]
    if not cities:
        cities = [destination_country]

    days = []
    for d in range(1, num_days + 1):
        city = cities[(d - 1) % len(cities)]
        prev_city = cities[(d - 2) % len(cities)] if d > 1 else "Arrival Airport"
        if d == 1:
            title = f"Arrival in {city}"
            summary = f"Arrive in {city}, collect transport ({transport_mode}), and check in to your hotel."
        elif d == num_days:
            title = f"Departure from {city}"
            summary = f"Breakfast at hotel, check out, and transfer for your departure flight."
        else:
            title = f"Explore {city} & Scenic Surroundings"
            summary = f"Full day discovering {city}'s highlights and scenic routes."

        days.append(
            {
                "day_number": d,
                "title": title,
                "origin_city": prev_city,
                "destination_city": city,
                "route_summary": f"{prev_city} -> {city}",
                "driving_hours": 2.0 if "self" in transport_mode.lower() else 0.0,
                "summary": summary,
                "hotel_name": hotel_name or "To be confirmed.",
                "hotel_category": hotel_category,
                "meals": meal_preferences,
                "transport_mode": transport_mode,
                "internal_notes": "Verify hotel availability and attraction timings before final approval.",
                "activities": [
                    {
                        "sort_order": 1,
                        "title": f"{city} Orientation & Sightseeing",
                        "description": f"Guided or self-paced exploration of key landmarks in {city}.",
                        "time_of_day": "Morning" if d > 1 else "Afternoon",
                        "location": city,
                        "booking_status": "To be confirmed.",
                    }
                ],
            }
        )

    return {
        "title": f"{destination_country} {num_days}-Day Tailor-Made Itinerary",
        "destination_country": destination_country,
        "destination_cities": ", ".join(cities),
        "num_days": num_days,
        "num_nights": num_nights,
        "inclusions": [
            f"{num_nights} nights accommodation ({hotel_category})",
            f"Meals: {meal_preferences}",
            f"Transportation: {transport_mode}",
        ],
        "exclusions": [
            "International flights (To be confirmed.)",
            "Travel insurance & visa fees",
            "Personal expenses & optional entrance tickets",
        ],
        "important_info": "All hotel names, attraction opening hours, and transfer timings are To be confirmed.",
        "internal_notes": "Generated using structured fallback template (configure an AI provider key in AI Settings for full AI authoring).",
        "accommodations": [
            {
                "hotel_category": hotel_category,
                "hotel_name": hotel_name or "To be confirmed.",
                "location": cities[0],
                "nights": num_nights,
                "meal_preferences": meal_preferences,
                "parking_required": parking_required,
            }
        ],
        "transportations": [
            {
                "mode": transport_mode,
                "details": f"{transport_mode} arrangement - To be confirmed.",
                "pickup_day": 1,
                "dropoff_day": num_days,
                "cross_border_notes": "To be confirmed." if len(cities) > 1 else "",
            }
        ],
        "days": days,
    }


def generate_itinerary_from_form(
    db: Session,
    form_data: Dict[str, Any],
    preferred_provider: Optional[str] = None,
    preferred_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a structured day-wise itinerary from the structured form inputs."""
    gateway = AIGateway(db)
    prompt = (
        "Create a detailed, professional travel itinerary for Romford Holidays based on these customer requirements:\n"
        f"{json.dumps(form_data, indent=2)}\n\n"
        f"{ITINERARY_JSON_SCHEMA_INSTRUCTION}"
    )
    messages = [
        {
            "role": "system",
            "content": "You are a senior travel itinerary designer at Romford Holidays. Produce accurate, realistic, well-paced itineraries.",
        },
        {"role": "user", "content": prompt},
    ]

    try:
        res = gateway.complete(
            messages=messages,
            operation="form_generate",
            preferred_provider=preferred_provider,
            preferred_model=preferred_model,
            max_tokens=16000,  # the brochure wording makes the JSON long
        )
        parsed = _extract_json(res["content"])
        parsed["_ai_meta"] = {
            "provider": res["provider"],
            "model": res["model"],
            "fallback_used": res["fallback_used"],
            "usage": res["usage"],
        }
        return parsed
    except Exception as exc:
        # Graceful fallback if no API keys are configured yet
        fallback = _offline_fallback_template(
            destination_country=form_data.get("destination_country", "Europe"),
            destination_cities=form_data.get("destination_cities") or form_data.get("destination_country", "Europe"),
            num_days=int(form_data.get("num_days") or 5),
            num_nights=int(form_data.get("num_nights") or 4),
            hotel_category=form_data.get("hotel_category") or "4-star",
            hotel_name=form_data.get("hotel_name"),
            transport_mode=", ".join(form_data.get("transportation_modes") or ["self-drive"]),
            meal_preferences=form_data.get("meal_preferences") or "Breakfast",
            parking_required=bool(form_data.get("parking_required", False)),
        )
        fallback["_ai_meta"] = {
            "provider": "offline_template",
            "model": "deterministic_fallback",
            "fallback_used": True,
            "note": str(exc),
        }
        return fallback


CHAT_SYSTEM_PROMPT = """You are the Romford Holidays AI Itinerary Assistant. You help a Romford Holidays travel consultant
(the staff member you are talking to) plan a customer's holiday through a conversation.

HOW THE CONVERSATION WORKS
- The first message is usually the enquiry intake form (start city, dates, nights, countries, must-include places,
  driving limit, end city, extra requirements). Answer it with a complete, well-paced plan.
- Later messages add requirements, ask questions or request changes. Apply them to the CURRENT DRAFT ITINERARY
  (given below when one exists) and keep every unrelated day, hotel and detail exactly as it is.
- If a message only asks a question and does not change the plan, answer it and set "proposed_itinerary" to null.
- Always respect the stated constraints: number of nights, start and end city, must-include places and the maximum
  driving hours per day. If a request breaks a constraint, say so and offer the closest workable option.

WHAT TO RETURN
Return ONLY one JSON object (no markdown fences): {"reply": "...", "proposed_itinerary": <itinerary JSON or null>}

"reply" is shown to the consultant in a chat window, like a ChatGPT answer. Style rules:
- Start with one short friendly sentence, then use Markdown sections: "## Heading", "### Sub-heading", "- bullet",
  "  - nested bullet" (two spaces), and **bold** for labels such as **Drive:**, **Stay:**, **Highlights:**.
- Put details in bullet points, never long paragraphs. Keep each bullet to one or two lines.
- No emojis, no tables, and never paste JSON into the reply.
When you create a new plan, the reply must contain these sections:
## Trip overview - bullets for route, nights in each city, travel style, pace and total driving.
## Day-by-day plan - for EVERY day a "### Day N - Title" sub-heading followed by 3-5 bullets: main sights and
   activities, **Drive:** time and distance when driving, **Stay:** overnight city, **Tip:** one local tip.
## Where to stay - one bullet per city: suggested area and hotel category (hotel names are suggestions, subject to availability).
## Good to know - bullets for visa, weather in the travel month, driving or transfer tips, money and local customs.
## Suggestions - 2 to 4 bullets with concrete optional extras, upgrades or alternatives.
## Questions - up to 3 short bullets about details still missing (travellers, hotel category, meal plan, budget).
   Do not ask about details already given; leave this section out if nothing is missing.
When you change an existing plan, start with ## What changed (bullets), then the updated days as "### Day N - Title"
blocks for the days that changed, then ## Suggestions if useful. When nothing changes, just answer the question
helpfully with bullets.
"""


def _offline_chat_reply(exc: Exception) -> Dict[str, Any]:
    """Honest answer when no AI provider could be reached: no made-up itinerary."""
    friendly = getattr(exc, "friendly", "")
    why = (
        f"## Why\n{friendly}\n\n" if friendly
        else f"Technical detail: {str(exc)[:300]}\n\n"
    )
    return {
        "reply": (
            "Sorry, no AI service could answer just now, so I could not prepare the itinerary.\n\n"
            f"{why}"
            "## What to do\n"
            "- Your message is saved: click **Regenerate** on this reply (or send it again) once the problem is fixed.\n"
            "- API keys, credits and the default AI are managed in **AI Settings**."
        ),
        "proposed_itinerary": None,
        "ai_meta": {"provider": "none", "model": "none", "fallback_used": True, "error": str(exc)[:500]},
    }


def chat_generate_or_propose_changes(
    db: Session,
    user_message: str,
    chat_history: List[Dict[str, str]],
    existing_itinerary: Optional[Dict[str, Any]] = None,
    preferred_provider: Optional[str] = None,
    preferred_model: Optional[str] = None,
) -> Dict[str, Any]:
    """
    One turn of the planning conversation.
    - No draft yet: builds a full itinerary from the enquiry and explains it in detail with suggestions.
    - Draft exists: applies the new requirement to it (keeping everything else) or just answers a question.
    Returns {"reply", "proposed_itinerary" (dict or None), "ai_meta"}.
    """
    gateway = AIGateway(db)

    if existing_itinerary:
        context_msg = (
            "CURRENT DRAFT ITINERARY (change only what the consultant asks for; return the full updated itinerary):\n"
            + json.dumps(existing_itinerary, indent=1, ensure_ascii=False, default=str)
        )
    else:
        context_msg = "There is no draft itinerary yet. Create a complete new one from the enquiry."

    messages = [
        {"role": "system", "content": CHAT_SYSTEM_PROMPT + "\nITINERARY JSON FORMAT:\n" + ITINERARY_JSON_SCHEMA_INSTRUCTION},
        {"role": "system", "content": context_msg},
    ]
    messages.extend(chat_history[-10:])
    messages.append({"role": "user", "content": user_message})

    try:
        res = gateway.complete(
            messages=messages,
            operation="chat",
            preferred_provider=preferred_provider,
            preferred_model=preferred_model,
            max_tokens=16000,
            response_format={"type": "json_object"},
        )
        parsed = _extract_json(res["content"])
    except Exception as exc:
        return _offline_chat_reply(exc)

    proposed = parsed.get("proposed_itinerary") if "reply" in parsed else parsed
    if not isinstance(proposed, dict) or not proposed.get("days"):
        proposed = None
    reply = (parsed.get("reply") or "").strip() or (
        "I have prepared the itinerary. Review it below and tell me any changes." if proposed else "Done."
    )
    return {
        "reply": reply,
        "proposed_itinerary": proposed,
        "ai_meta": {
            "provider": res["provider"],
            "model": res["model"],
            "fallback_used": res["fallback_used"],
        },
    }


def regenerate_single_day(
    db: Session,
    existing_itinerary: Dict[str, Any],
    day_number: int,
    instructions: str,
    preferred_provider: Optional[str] = None,
    preferred_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Regenerate only the specified day while keeping all other days untouched."""
    gateway = AIGateway(db)
    target_day = next(
        (d for d in existing_itinerary.get("days", []) if d.get("day_number") == day_number),
        None,
    )
    if not target_day:
        raise ValueError(f"Day {day_number} not found in itinerary.")

    prompt = (
        f"Regenerate ONLY Day {day_number} of this itinerary based on the instructions below.\n"
        f"INSTRUCTIONS: {instructions}\n"
        f"CURRENT DAY {day_number}:\n{json.dumps(target_day, indent=2)}\n\n"
        "Return ONLY valid JSON for that single day object (matching the day schema with activities list). "
        "Mark unconfirmed hotels/bookings as 'To be confirmed.'."
    )
    try:
        res = gateway.complete(
            messages=[
                {"role": "system", "content": "You are a Romford Holidays travel planner. Return only valid JSON."},
                {"role": "user", "content": prompt},
            ],
            operation="regenerate_day",
            preferred_provider=preferred_provider,
            preferred_model=preferred_model,
        )
        new_day = _extract_json(res["content"])
        new_day["day_number"] = day_number
        return new_day
    except Exception:
        updated_day = dict(target_day)
        updated_day["summary"] = f"{target_day.get('summary', '')} (Updated: {instructions})".strip()
        return updated_day
