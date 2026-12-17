# Member Recommendations Map: demo

This is a Streamlit demo for the board. Members recommend businesses they trust, and the map shows only businesses members have recommended. Partner businesses get a ★ and can show a member deal.

## What's in the demo

| Page | What it does |
|---|---|
| **Search** | A search bar, an English-speaking toggle, and a separate **Browse by category** section, with the map and a list side by side. The search shows only businesses members have recommended. Members can tap **👍 I recommend this** and answer "Do they speak English? Yes / Some / No". Each business also has **More details** and **Open in Google Maps** (for directions). |
| **Add** | Search by name or type, for example "dentist" or "idraulico Trastevere". Only results inside your area appear. Tap **This is the one**, confirm the categories (Google suggests them) and the English rating, then submit. If the business is already on the map, your recommendation is added to its count. |
| **Manage database** (Admin view only) | An editable table with a label, category checkboxes, partner ★, member deal, partner website, hidden and delete. It also has a CSV download and a preview of any business. In Admin view, the Add page has extra options: partner, deal, label, and adding a business without counting it as your own recommendation. |

The **View as: Member / Admin** switch in the sidebar replaces the WordPress login for the demo. Each member can recommend a business once and can change their English rating or undo the recommendation.

## Setup (about 10 minutes)

1. **Install** (Python 3.10 or newer):
   ```
   pip install -r requirements.txt
   ```
2. **Google Cloud → APIs & Services → Library.** Enable these three:
   - Maps JavaScript API
   - Places API (New)
   - Places UI Kit
3. **Keys.** Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste in your key(s).
   - Browser key: restrict it by website to `http://localhost:8501/*` and add your real domain later.
   - Server key: used for search from Python. For a local demo you can use one unrestricted key for both and leave the server key out.
4. **Your area.** Open `config.py` and set `AREA` to the north, south, east and west edges of your region. It's set to Rome as an example. Also set `GROUP_NAME`.
5. **Run:**
   ```
   streamlit run app.py
   ```
   Then open http://localhost:8501.

The database is a single file, `endorse_map.db`, created automatically. Delete it to start over.

## Google rules (EU terms) and how the demo follows them

Your billing account is in the EU, so Google's EEA terms apply. Under those terms, Google business data from the Places API may not be shown with any map, and only the place ID can be stored permanently.

- **Stored in our database:** the place ID, the pin position (latitude/longitude, refreshed automatically when older than 30 days), and our own data: categories, recommendations, English ratings, partner status, deal, and the admin's label.
- **Never stored:** Google's name, phone number, website or hours. Google's own **Places UI Kit** cards show these live, and those cards are allowed next to a map.
- **Directions, reviews and photos:** handled by the "Open in Google Maps" link, which is free.

## Expected Google cost

| What | Tier | Free per month |
|---|---|---|
| Search (place IDs only) | Text Search Essentials (IDs Only) | unlimited |
| Pin position and type when recommending | Place Details Essentials | 10,000 |
| Map shown | Dynamic Maps | 10,000 |
| Business cards in list / "More details" | Places UI Kit Query | 10,000 (then about $1 per 1,000) |

Cards load only when they scroll into view. They aren't reloaded when counts change. For a group of about 200 members, usage should stay inside the free amounts. Set a budget alert in Google Cloud anyway.

## Known limits of this demo

- **Login is simulated.** The real version would use the members' WordPress accounts, and the WordPress user ID would replace `DEMO_MEMBER_ID`.
- **Streamlit is for showing the idea.** For the real site, a WordPress plugin or a small standalone page is better on phones.
- **The Google card markup wasn't tested with a real key.** The app's flow (search, pick, recommend, list, admin) was tested with Google replaced by a mock. If the business cards come up empty with a real key, check that the Places UI Kit API is enabled on the browser key.

## Files

```
app.py                    pages and logic
db.py                     SQLite tables: businesses, recommendations (one per member per business)
places_api.py             server-side search + category suggestions from Google place types
config.py                 your area, group name, keys
components/gmap/index.html  the map + list (Google Maps JS + Places UI Kit)
.streamlit/config.toml    colours
```
