Photo library for the branded itinerary PDF (JPG, JPEG or PNG).

library.json lists every photo here:
  file      file name in this folder
  role      cover | hero | day
  keywords  words that must appear in the itinerary for the photo to be used
            (cover/hero: anywhere in the trip; day: in that day's title, city or activities)
  caption   short caption printed under the photo
  credit    photo credit printed on the package page (required for CC BY / CC BY-SA photos)

Example: a day titled "Coral Island by speedboat" gets thailand_day2.png because its keywords
include "coral island". A Phuket trip will NOT get the Pattaya cover, because "pattaya" is not in it.

When no library photo matches, the PDF looks up a photo on Wikimedia Commons whose title names
that day's place or activity (only licences that allow commercial use), and prints its credit.
Set PDF_ONLINE_IMAGES=false in .env to switch the online lookup off.

Photos already here came from the Thailand and Montenegro/Albania sample brochures.
The Montenegro sample gave no photo credits: confirm you have the rights to use those photos,
add their credits to library.json, or replace them with your own.

Legacy names still work for files NOT listed in library.json:
  <destination>_cover.jpg, <destination>_hero.jpg, <destination>_day1.jpg ...
