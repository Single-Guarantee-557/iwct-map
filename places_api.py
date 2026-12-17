"""Server-side Google Places API (New) calls.

Only two kinds of calls are made from Python, both in cheap tiers:

  * Text Search, field mask `places.id`
      -> "Text Search Essentials (IDs Only)" SKU: unlimited, no charge.
  * Place Details, fields `location,types`
      -> "Place Details Essentials" SKU: 10,000 free per month.

Names, phone numbers, hours etc. are never requested here. They are shown
in the browser by Google's Places UI Kit cards (billed per card as
"Places UI Kit Query", 10,000 free per month).
"""

import requests

BASE = "https://places.googleapis.com/v1"
TIMEOUT = 10


class PlacesError(RuntimeError):
    pass


def _check(resp: requests.Response):
    if resp.status_code != 200:
        try:
            msg = resp.json().get("error", {}).get("message", resp.text)
        except ValueError:
            msg = resp.text
        raise PlacesError(f"Google Places API error ({resp.status_code}): {msg}")
    return resp.json()


def search_ids(api_key: str, query: str, area: dict, max_results: int = 5) -> list[str]:
    """Return place IDs matching `query`, restricted to the configured area."""
    resp = requests.post(
        f"{BASE}/places:searchText",
        headers={
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "places.id",
            "Content-Type": "application/json",
        },
        json={
            "textQuery": query,
            "pageSize": max_results,
            "languageCode": "en",
            "regionCode": "IT",
            "locationRestriction": {
                "rectangle": {
                    "low": {"latitude": area["south"], "longitude": area["west"]},
                    "high": {"latitude": area["north"], "longitude": area["east"]},
                }
            },
        },
        timeout=TIMEOUT,
    )
    data = _check(resp)
    return [p["id"] for p in data.get("places", [])]


def search_ids_many(api_key: str, query: str, area: dict, max_results: int = 60,
                    language: str = "en") -> list[str]:
    """Up to 60 place IDs (3 pages of 20). Still the free, unlimited IDs-only search."""
    ids, token = [], None
    while len(ids) < max_results:
        body = {
            "textQuery": query,
            "pageSize": 20,
            "languageCode": language,
            "regionCode": "IT",
            "locationRestriction": {
                "rectangle": {
                    "low": {"latitude": area["south"], "longitude": area["west"]},
                    "high": {"latitude": area["north"], "longitude": area["east"]},
                }
            },
        }
        if token:
            body["pageToken"] = token
        resp = requests.post(
            f"{BASE}/places:searchText",
            headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": "places.id,nextPageToken",
                     "Content-Type": "application/json"},
            json=body, timeout=TIMEOUT,
        )
        data = _check(resp)
        ids += [p["id"] for p in data.get("places", [])]
        token = data.get("nextPageToken")
        if not token:
            break
    return ids[:max_results]


def location_and_types(api_key: str, place_id: str) -> dict:
    """Return {'lat', 'lng', 'types'} for one place (Essentials tier)."""
    resp = requests.get(
        f"{BASE}/places/{place_id}",
        headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": "location,types"},
        timeout=TIMEOUT,
    )
    data = _check(resp)
    loc = data.get("location", {})
    return {
        "lat": loc.get("latitude"),
        "lng": loc.get("longitude"),
        "types": data.get("types", []),
    }


def in_area(lat, lng, area: dict) -> bool:
    if lat is None or lng is None:
        return False
    return area["south"] <= lat <= area["north"] and area["west"] <= lng <= area["east"]


# Google place types -> our categories (a suggestion the member can change).
_TYPE_MAP = {
    "Healthcare": {
        "doctor", "dentist", "dental_clinic", "hospital", "pharmacy", "drugstore",
        "physiotherapist", "chiropractor", "medical_lab", "medical_clinic",
        "medical_center", "general_hospital", "health", "skin_care_clinic",
        "psychologist", "psychiatrist", "optometrist", "optician",
    },
    "Wellness": {
        "wellness_center", "spa", "massage", "massage_spa", "yoga_studio", "gym",
        "fitness_center", "sauna", "beauty_salon", "hair_salon", "nail_salon",
        "barber_shop", "pilates_studio",
    },
    "Pets": {
        "veterinary_care", "pet_store", "pet_care", "pet_boarding_service",
        "pet_groomer", "dog_park", "animal_shelter",
    },
    "Children": {
        "child_care_agency", "preschool", "primary_school", "school",
        "secondary_school", "playground", "toy_store", "children_store",
        "indoor_playground", "tutoring_service",
    },
    "Immigration": {
        "embassy", "consulate", "local_government_office", "city_hall",
        "lawyer", "legal_services", "notary_public", "courthouse",
    },
    "Taxes": {
        "accounting", "tax_preparation_service", "insurance_agency", "bank",
        "financial_consultant",
    },
    "Food & Drink": {
        "restaurant", "cafe", "coffee_shop", "bar", "bakery", "supermarket",
        "grocery_store", "food", "meal_takeaway", "meal_delivery",
        "ice_cream_shop", "wine_bar", "butcher_shop", "food_store", "market",
    },
    "Household Services": {
        "plumber", "electrician", "locksmith", "painter", "roofing_contractor",
        "general_contractor", "moving_company", "home_goods_store",
        "hardware_store", "furniture_store", "laundry",
        "home_improvement_store", "storage", "carpenter", "cleaning_service",
        "hvac_contractor", "appliance_repair_service",
    },
    "Real Estate": {
        "real_estate_agency", "real_estate_agent", "property_management_company",
    },
}


def suggest_categories(types: list[str]) -> list[str]:
    found = []
    for cat, cat_types in _TYPE_MAP.items():
        if any(t in cat_types for t in types):
            found.append(cat)
    if not found and any(t.endswith("_restaurant") for t in types):
        found.append("Food & Drink")
    return found


# ------------------------------------------------------------------ Google Maps links
import re
from urllib.parse import parse_qs, unquote_plus, urlparse

_PLACE_ID_RE = re.compile(r"\b(ChIJ[0-9A-Za-z_-]{20,})")


def _expand_short_link(url: str) -> str:
    """Follow maps.app.goo.gl / goo.gl redirects without landing on a consent page."""
    for _ in range(5):
        host = urlparse(url).netloc
        if "consent.google" in host:
            cont = parse_qs(urlparse(url).query).get("continue", [""])[0]
            return cont or url
        if "/maps/place/" in url or "goo.gl" not in host:
            return url
        resp = requests.get(url, allow_redirects=False, timeout=TIMEOUT,
                            headers={"User-Agent": "Mozilla/5.0"})
        nxt = resp.headers.get("Location")
        if not nxt:
            return url
        url = nxt
    return url


def place_id_from_link(api_key: str, text: str) -> str:
    """Turn a pasted Google Maps link (or a bare place ID) into a place ID."""
    text = (text or "").strip()
    if not text:
        raise PlacesError("Please paste a Google Maps link.")

    m = _PLACE_ID_RE.search(text)
    if m:
        return m.group(1)

    if not text.lower().startswith("http"):
        raise PlacesError("That doesn't look like a Google Maps link.")

    try:
        url = _expand_short_link(text)
    except requests.RequestException:
        raise PlacesError("Couldn't open that link. Try the full link from the browser's address bar.")

    m = _PLACE_ID_RE.search(unquote_plus(url))
    if m:
        return m.group(1)

    # Full links look like .../maps/place/<Name>/@41.9,12.5,17z/data=...!3d41.90!4d12.49...
    name_m = re.search(r"/maps/place/([^/@?]+)", url)
    lat_m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", url) or re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", url)
    if not (name_m and lat_m):
        raise PlacesError("Couldn't read a business from that link. Open the business in Google Maps, "
                          "press Share → Copy link, and paste that.")

    name = unquote_plus(name_m.group(1))
    lat, lng = float(lat_m.group(1)), float(lat_m.group(2))
    d = 0.003  # about 300 m around the pin
    box = {"north": lat + d, "south": lat - d, "east": lng + d, "west": lng - d}
    ids = search_ids(api_key, name, box, max_results=1)
    if not ids:
        raise PlacesError(f"Google couldn't find “{name}” at that spot. Try the Add page search instead.")
    return ids[0]
