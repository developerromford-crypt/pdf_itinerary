# Romford brochure PDF: reference pattern

Every itinerary PDF follows the pattern of the two reference brochures supplied by Romford Holidays:
**"Euro Drive – Adriatic Bays & Heritage"** (4N/5D, Montenegro & Albania; the master design) and
**"Euro Drive – Bosnian Bridges & Emerald Waters"** (4N/5D, Bosnia & Herzegovina).
Keep this order, wording style and look when changing `backend/pdf/generator.py`.

Fonts: **Anton** (all headings, labels, stepper, stats) and **Poppins** (text), in `backend/pdf/assets/fonts`
(SIL Open Font Licence, licence files alongside). Colours: navy `#1C2655`, brand red `#C94D3C`, white,
beige boxes `#F1F0EC`, grey glance rows `#F3F3F4`. A4, 10 mm side margins.

## Page order

| # | Page | Content (in this order) |
|---|------|-------------------------|
| 1 | Cover | Full-bleed photo under a navy overlay; red bars top and bottom; white logo centred · `EUROPEAN SELF-DRIVE COLLECTION` · `EURO DRIVE` (white) · trip name in red, broken before "&" · `4 NIGHTS / 5 DAYS` · tagline · country pills (only for 2+ countries) · three stats: `2 / COUNTRIES` or `1 COUNTRY / BOSNIA & HERZEGOVINA`, `4 N / 5 D / NIGHTS / DAYS` or `SEPTEMBER JOURNEY`, `PODGORICA / ROUND TRIP` · 1–2 sentence summary · `DESIGNED BY ROMFORD HOLIDAYS` · route line `PODGORICA - SHKODER - … - AIRPORT` (optional stops marked `*`) |
| 2 | Tour highlights | Headline (`TWO COUNTRIES, CASTLES & ADRIATIC BAYS`) · intro line · wide photo · `TOUR HIGHLIGHTS` (red) · 4 rows: icon in a pale red circle, theme (Anton), places (red bold caps), one sentence; thin rules between rows |
| 3… | One page per day | Photo banner with red `DAY 01` tag and navy title band · route stepper (every stop; stops reached so far in red) · navy bar `ROUTE` / `APPROX. DISTANCE` / `DRIVING TIME` · `YOUR DAY 1 ACTIVITIES` (red, centred) · 4–6 one-sentence bullets in pairs, place names in bold · beige box `OVERNIGHT` / `MEALS` · `Travel note: …` (when useful) · two captioned photos at the foot: the day's second photo and `Coming next: …` (last day: `Journey memories: …`) |
| n-2 | Your journey at a glance | `4 NIGHTS / 5 DAYS / 2 COUNTRIES` (or `/ SARAJEVO ROUND TRIP`) · grey row per day: `DAY 1`, route, overnight (`Departure` on the last day) · 3 red-headed notes: `HOTELS & MEALS`, `YOUR SELF-DRIVE JOURNEY`, `OPTIONAL EXPERIENCES` (or a seasonal planning note) · small footnote on driving figures and photographs |
| n-1 | Best locations for photography | Intro line · two photos with captions · 4 spots (Anton title + one sentence), thin rules |
| n | Package inclusions & exclusions | `Proposed arrangements - subject to the final quotation and booking confirmation.` · wide photo · two columns `PROPOSED INCLUSIONS` ("Package basis for your quotation") and `EXCLUSIONS` ("Unless expressly included in the quotation") with red bullets · beige `BOOKING TERMS` box at the foot · photography sources |

Interior pages: dark logo top left, `EURO DRIVE / ADRIATIC BAYS & HERITAGE` header (Anton, navy), navy footer bar
with website, phone, email, office line and page number (cover is page 1).

## Wording style (what the AI writes)

Short, factual British English; no hype words, no exclamation marks. Activity bullets are one sentence each, start
with a verb and put real places in bold (`Visit **Rozafa Castle** for views over the surrounding rivers.`).
Conditional wording where things may change: "subject to access", "where accessible", "if operating", "optional".
Distances and times as ranges: `Approx. 120-140 km`, `Allow 2.5-3.5 hr`. Overnight as `City, Country`; the last day
`Departure - no overnight stay`. The AI instructions with all fields are in `backend/ai/itinerary_ai.py`
(`brochure` object plus per-day `activity_points`, `distance`, `driving_time`, `overnight`, `travel_note`,
`photo_query_2`, `photo_captions`). Itineraries without these fields are filled from their own data
(`build_brochure` in the generator), so every PDF prints in the same pattern.

`tests/fixtures_adriatic.py` holds the Adriatic Bays brochure as itinerary data; `tests/test_pdf_reference_pattern.py`
checks the sections and order against it.

## Photos: places only

Every photo shows a place the trip actually visits: the day's landmark (`photo_query`), its city, or a stop on that
day's own route. No animals, food, people, interiors, vehicles, aircraft, airports, signs, satellite images or
camera-numbered files (`backend/pdf/images.py`, `_UNWANTED_FILE` / `_CAMERA_NAME`). A day with no photo of its own
places keeps a plain navy banner rather than borrowing another day's picture. "Journey memories" appears only on the last day.
