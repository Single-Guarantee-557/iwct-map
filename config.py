"""Settings you are likely to change."""

import os

import streamlit as st


def _secret(name: str, default: str = "") -> str:
    try:
        value = st.secrets.get(name, os.environ.get(name, default))
    except Exception:  # no secrets.toml at all
        value = os.environ.get(name, default)
    value = str(value or "").strip()
    if value.lower().startswith("paste-"):   # placeholder left from the example file
        return default
    return value


# Browser key: used by the map in the page. Restrict it by website address
# (HTTP referrer) in Google Cloud. Needs: Maps JavaScript API, Places UI Kit.
BROWSER_KEY = _secret("GOOGLE_MAPS_BROWSER_KEY")

# Server key: used by Python for search. Restrict it by IP address.
# Needs: Places API (New). Falls back to the browser key for quick demos
# (only works if that key has no website restriction).
SERVER_KEY = _secret("GOOGLE_MAPS_SERVER_KEY") or BROWSER_KEY
SERVER_KEY_SOURCE = "GOOGLE_MAPS_SERVER_KEY" if _secret("GOOGLE_MAPS_SERVER_KEY") else "GOOGLE_MAPS_BROWSER_KEY"

# One key for everything is fine for the demo, whichever name it was saved under.
BROWSER_KEY = BROWSER_KEY or SERVER_KEY

# A Map ID is required for the modern map pins. "DEMO_MAP_ID" works for testing;
# create your own in Google Cloud → Map Management for production.
MAP_ID = _secret("GOOGLE_MAPS_MAP_ID", "DEMO_MAP_ID")

# The group's area. Searches are restricted to this rectangle and anything
# outside it is refused. It covers Turin plus the nearby towns (Moncalieri,
# Collegno, Grugliasco, Rivoli, Settimo Torinese). Widen it if needed:
# right-click in Google Maps to read a point's coordinates.
AREA = {
    "name": "Turin area",
    "north": 45.17,
    "south": 44.97,
    "west": 7.50,
    "east": 7.80,
}

GROUP_NAME = "IWCT Members' Map"
