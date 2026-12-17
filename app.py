"""Member recommendations map — Streamlit demo for the board.

Run:  streamlit run app.py
"""

import re
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import db
import places_api
import translate
from config import AREA, BROWSER_KEY, GROUP_NAME, MAP_ID, SERVER_KEY, SERVER_KEY_SOURCE

st.set_page_config(page_title=f"{GROUP_NAME} · Recommended businesses",
                   page_icon="🗺️", layout="wide")

# Larger, calmer UI for members who aren't tech-savvy.
st.markdown(
    """
    <style>
      html, body, [data-testid="stAppViewContainer"] { font-size: 18px; }
      .stButton button, .stFormSubmitButton button { font-size: 1.05rem; padding: .55rem 1.2rem; }
      [data-testid="stSidebar"] label p { font-size: 1.05rem; }
      h1 { font-size: 2rem !important; }
      [data-testid="stMainBlockContainer"] { padding-bottom: 1rem; }
      [class*="st-key-bubble_"] { background: #e6f2ee; color: #1f5f4e; border-radius: .5rem;
                                  padding: .75rem 1rem; }
      [class*="st-key-bubble_"] p { margin: 0; font-size: 1rem; line-height: 1.6; }
      [class*="st-key-bubble_"] [data-testid="stMarkdownContainer"] { font-size: 1rem; margin: 0 !important; }
      [class*="st-key-bubble_"] [data-testid="stElementContainer"] { margin: 0 !important; }
      [class*="st-key-bubble_"] button { padding: 0 !important; min-height: 0 !important; height: auto;
                                         font-size: 1rem !important; line-height: 1.6; border: 0; }
      [class*="st-key-bubble_"] button p { font-size: 1rem !important; text-decoration: underline;
                                           color: #2f6f5e; }
    </style>
    """,
    unsafe_allow_html=True,
)

db.init_db()

DEMO_MEMBER_ID = "demo-member"   # real version: the member's WordPress user ID
ENGLISH_LABELS = {"yes": "Yes", "some": "Some", "no": "No"}

# --------------------------------------------------------------- map component
_gmap = components.declare_component(
    "gmap", path=str(Path(__file__).parent / "components" / "gmap"))


def gmap(mode: str, items: list[dict], key: str, height: int = 600, **kwargs):
    return _gmap(api_key=BROWSER_KEY, map_id=MAP_ID, area=AREA, mode=mode,
                 items=items, height=height, key=key, default=None, **kwargs)


def take_event(value, key: str):
    """Return a new event from the map once (component values persist across reruns)."""
    if not value or not isinstance(value, dict):
        return None
    marker = f"_last_event_{key}"
    if st.session_state.get(marker) == value.get("nonce"):
        return None
    st.session_state[marker] = value.get("nonce")
    return value


def to_map_item(b: dict, num: int | None = None) -> dict:
    return {
        "place_id": b["place_id"], "lat": b.get("lat"), "lng": b.get("lng"), "num": num,
        "categories": b.get("categories", []), "rec_count": b.get("rec_count", 0),
        "eng_yes": b.get("eng_yes", 0), "eng_some": b.get("eng_some", 0), "eng_no": b.get("eng_no", 0),
        "is_partner": bool(b.get("is_partner")), "partner_deal": b.get("partner_deal", ""),
        "partner_website": b.get("partner_website", ""), "my_english": b.get("my_english"),
        # partners without a Google profile: our own card instead of Google's
        "manual": bool(b.get("is_manual")), "name": b.get("label") or "",
        "website": b.get("partner_website") or "", "email": b.get("contact_email") or "",
        "phone": b.get("contact_phone") or "",
    }


def refresh_stale_locations(force: bool = False) -> int:
    """Runs automatically: any pin position older than 30 days is refreshed (Google allows
    caching lat/lng for 30 days), so each listing is refreshed about once a month."""
    if st.session_state.get("_locations_checked") and not force:
        return 0
    st.session_state["_locations_checked"] = True
    if not SERVER_KEY:
        return 0
    n = 0
    for pid in db.stale_locations():
        try:
            info = places_api.location_and_types(SERVER_KEY, pid)
            if info["lat"] is not None:
                db.update_location(pid, info["lat"], info["lng"])
                n += 1
        except places_api.PlacesError:
            pass
    return n


# --------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown(f"### {GROUP_NAME}")
    role = st.segmented_control("View as", ["Member", "Admin"], default="Member",
                                key="role", help="Demo only. The real site uses your WordPress login.")
    is_admin = role == "Admin"
    pages = ["Search", "Browse", "Add"]
    if is_admin:
        pages.append("Manage Listings")
    n_review = db.count_needs_review() if is_admin else 0
    page = st.radio("Go to", pages, label_visibility="collapsed", key="page",
                    format_func=lambda p: f"{p} :red[**({n_review})**]"
                    if p == "Manage Listings" and n_review else p)
    st.divider()
    st.caption("**Demo version.** Login is simulated.")
    if not BROWSER_KEY:
        st.error("No Google Maps key set. See README → Setup.")

refresh_stale_locations()


# --------------------------------------------------------------- page: find
@st.cache_data(ttl=3600, show_spinner=False)
def _google_ids(query: str) -> list[str]:
    """Up to 60 Google matches in the area, for the words as typed AND in the other language.
    Text Search (IDs only) is free and unlimited; place IDs may be stored."""
    ids = places_api.search_ids_many(SERVER_KEY, query, AREA, max_results=60)
    other = translate.other_language(query)
    if other:
        ids += places_api.search_ids_many(SERVER_KEY, other, AREA, max_results=60, language="it")
    return ids


def search_recommended(query: str, businesses: list[dict]) -> list[dict]:
    """Recommended businesses matching the search.

    We don't store Google's names, so we ask Google which places in our area
    match the words, then keep only the ones members have recommended.
    Also matches category names and the admin label.
    """
    q = query.lower()
    ids = set()
    if SERVER_KEY:
        try:
            ids = set(_google_ids(query))
        except places_api.PlacesError as e:
            st.warning(f"Search is unavailable right now ({e}). Showing matches by category only.")
    terms = [q] + [t for t in [translate.other_language(query)] if t]

    def own_text(b):   # our own data: name, categories, contact details of partners without Google
        return " ".join([b.get("label") or "", " ".join(b["categories"]),
                         b.get("partner_website") or "", b.get("contact_email") or ""]).lower()

    return [b for b in businesses
            if b["place_id"] in ids or any(t in own_text(b) for t in terms)]


def _sort_for_list(businesses: list[dict]) -> list[dict]:
    """Most recommended first, but your own recommendation doesn't push a business up."""
    def key(b):
        others = b["rec_count"] - (1 if b.get("my_english") else 0)
        return (-others, (b.get("label") or "").lower())
    return sorted(businesses, key=key)


def explore_page(mode: str):
    """Search (search bar) and Browse (categories) share the same map + list."""
    if mode == "search":
        st.title("Search Businesses")
        query = st.text_input("Search", key="find_query", label_visibility="collapsed",
                              placeholder="Find a business:")
        chosen = query.strip()
        prompt = "No results yet."
    else:
        st.title("Browse by Category")
        chosen = st.pills("Category", db.categories(), default=None, key="browse_cat",
                          label_visibility="collapsed")
        prompt = "No results yet."
    english_only = st.toggle("Only English-speaking", key=f"eng_{mode}",
                             help="At least one member said they speak some or good English.")

    businesses = []
    if chosen:
        businesses = db.list_businesses(member_id=DEMO_MEMBER_ID)
        if mode == "search":
            businesses = search_recommended(chosen, businesses)
        else:
            businesses = [b for b in businesses if chosen in b["categories"]]
        if english_only:
            businesses = [b for b in businesses if b["eng_yes"] + b["eng_some"] > 0]
        businesses = _sort_for_list(businesses)

    n = len(businesses)
    event = gmap(
        "explore", [to_map_item(b) for b in businesses], key=f"{mode}_map", height=640,
        allow_recommend=True, fill_height=True,
        count_text=f"{n} business{'es' if n != 1 else ''} · most recommended first",
        empty_text=(prompt if not chosen or mode == "browse" else
                    "No recommended businesses found. Know a good one? Use “Add” in the menu."),
    )

    ev = take_event(event, f"{mode}_map")
    if ev:
        if ev["action"] == "recommend":
            db.recommend(DEMO_MEMBER_ID, ev["place_id"], ev["english"])
            st.toast("Thank you! Your recommendation was added.", icon="👍")
        elif ev["action"] == "unrecommend":
            db.unrecommend(DEMO_MEMBER_ID, ev["place_id"])
            st.toast("Your recommendation was removed.")
        st.rerun()


# --------------------------------------------------------------- page: recommend
def _go_to_map():
    st.session_state["page"] = "Search"


def thanks_bubble(text: str, key: str):
    """Green message with a 'Go to map' link inside the same bubble."""
    with st.container(key=f"bubble_{key}", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(text)
        st.button("Go to map?", type="tertiary", on_click=_go_to_map, key=f"go_map_{key}")


def _clear_search():
    for k in ("search_results", "picked", "search_query"):
        st.session_state.pop(k, None)


def page_recommend():
    st.title("Add Business")

    if not SERVER_KEY:
        st.error("Search needs a Google key. See README → Setup.")
        return

    if msg := st.session_state.pop("_flash", None):
        thanks_bubble(msg, "thanks")

    with st.form("search", border=False):
        c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
        query = c1.text_input("Name or type of business", label_visibility="collapsed",
                              placeholder="e.g. Salvatore Rossi dentist or Piedmont Real Estate",
                              value=st.session_state.get("search_query", ""))
        searched = c2.form_submit_button("Search", type="primary", use_container_width=True)

    if searched and query.strip():
        st.session_state["search_query"] = query.strip()
        st.session_state.pop("picked", None)
        with st.spinner("Searching…"):
            try:
                ids = places_api.search_ids(SERVER_KEY, query.strip(), AREA, max_results=5)
                results = []
                for pid in ids:
                    info = places_api.location_and_types(SERVER_KEY, pid)
                    if places_api.in_area(info["lat"], info["lng"], AREA):
                        results.append({"place_id": pid, **info})
                st.session_state["search_results"] = results
            except places_api.PlacesError as e:
                st.error(f"{e}\n\nSearch used the key saved as **{SERVER_KEY_SOURCE}** "
                         f"(ending in …{SERVER_KEY[-4:]}).")
                st.session_state["search_results"] = []

    results = st.session_state.get("search_results")
    if results is None:
        return
    if not results:
        st.warning(f"Nothing found in the {AREA['name']}. Try different words, "
                   "for example the business name plus the street or neighbourhood.")
        return

    existing = {b["place_id"]: b for b in db.list_businesses(DEMO_MEMBER_ID, include_hidden=True)}
    items = []
    for i, r in enumerate(results, start=1):
        base = existing.get(r["place_id"], {"place_id": r["place_id"]})
        item = to_map_item({**base, "lat": r["lat"], "lng": r["lng"]}, num=i)
        items.append(item)

    event = gmap("pick", items, key="pick_map", height=460,
                 selected_place_id=st.session_state.get("picked"))
    ev = take_event(event, "pick_map")
    if ev and ev["action"] == "pick":
        st.session_state["picked"] = ev["place_id"]
        st.rerun()

    picked = st.session_state.get("picked")
    if picked:
        chosen = next((r for r in results if r["place_id"] == picked), None)
        if chosen:
            confirm_form(chosen)


def confirm_form(chosen: dict):
    pid = chosen["place_id"]
    biz = db.get_business(pid)
    mine = db.get_my_recommendation(DEMO_MEMBER_ID, pid)
    num = next(i for i, r in enumerate(st.session_state["search_results"], 1) if r["place_id"] == pid)

    if mine:
        thanks_bubble("You already recommended this business.", "already")
        return

    with st.container(border=True):
        st.subheader("Add details:")
        if biz:
            n = db.count_recommendations(pid)
            st.info(f"This business is already on the map — {n} member"
                    f"{'s recommend' if n != 1 else ' recommends'} it. Your recommendation will be added.")

        current = db._str_to_cats(biz["categories"]) if biz else []

        with st.form(f"confirm_{pid}", border=False):
            cats = st.pills("Which categories fit? (choose one or more)", db.categories(),
                            selection_mode="multi", default=current)

            english = st.radio("Do they speak English?", ["yes", "some", "no"], horizontal=True,
                               format_func=ENGLISH_LABELS.get,
                               index=None)

            count_as_mine, is_partner, deal = True, False, ""
            label = (biz or {}).get("label", "")
            website = (biz or {}).get("partner_website", "")
            if is_admin:
                with st.expander("Admin options", expanded=False):
                    count_as_mine = st.checkbox("Count this as my own recommendation", value=True,
                                                help="Untick when adding a partner you haven't used yourself.")
                    is_partner = st.checkbox("Partner business ★", value=bool((biz or {}).get("is_partner")))
                    deal = st.text_input("Partner deal for members", value=(biz or {}).get("partner_deal", ""),
                                         placeholder="e.g. 10% off the first visit")

            submitted = st.form_submit_button("👍 Recommend",
                                              type="primary")

        if submitted:
            if not cats:
                st.error("Please choose at least one category.")
                return
            if count_as_mine and not english:
                st.error("Please answer “Do they speak English?”.")
                return
            if not places_api.in_area(chosen["lat"], chosen["lng"], AREA):
                st.error(f"Sorry, this business is outside the {AREA['name']}.")
                return

            created = db.add_business(pid, chosen["lat"], chosen["lng"], cats, DEMO_MEMBER_ID,
                                      is_partner=is_partner, partner_deal=deal,
                                      partner_website=website, label=label,
                                      needs_review=not is_admin)
            if not created:
                db.merge_categories(pid, cats)
                if is_admin:
                    b = db.get_business(pid)
                    db.admin_update(pid, label or b["label"], db._str_to_cats(b["categories"]),
                                    is_partner, deal, website, bool(b["hidden"]))
            if count_as_mine:
                db.recommend(DEMO_MEMBER_ID, pid, english)

            st.session_state["_flash"] = "Thank you!"
            _clear_search()
            st.rerun()


# --------------------------------------------------------------- page: manage listings
PAGE_SIZE = 20
ROW_H = 40   # table row height in pixels (fits the category tags)
NEW_COLS = ["Business name", "Google Maps link", "Categories", "Partner ★", "Partner deal for members"]


def gmaps_link(row) -> str:
    return (f"https://www.google.com/maps/search/?api=1&query={row['lat']},{row['lng']}"
            f"&query_place_id={row['place_id']}")


def _empty_new_row() -> dict:
    return {"Google Maps link": "", "Business name": "", "Categories": [],
            "Partner ★": False, "Partner deal for members": ""}

_EMAIL_RE = re.compile(r"^[^@\s;]+@[^@\s;]+\.[^@\s;]+$")


def parse_manual(text: str):
    """'website; email; phone' for a partner without a Google profile. None if it isn't that format."""
    if ";" not in text:
        return None
    parts = [p.strip() for p in text.split(";")]
    if len(parts) != 3:
        return {"ok": False, "msg": "Enter exactly three parts: website; email; phone (NA where none)"}
    web, email, phone = ["" if p.upper() in ("NA", "N/A", "") else p for p in parts]
    if not (web or email or phone):
        return {"ok": False, "msg": "Enter at least a website, email or phone"}
    if web:
        if " " in web or "@" in web or "." not in web:
            return {"ok": False, "msg": f"“{web}” doesn't look like a website"}
        if not web.lower().startswith(("http://", "https://")):
            web = "https://" + web
    if email and not _EMAIL_RE.match(email):
        return {"ok": False, "msg": f"“{email}” doesn't look like an email address"}
    if phone and (sum(ch.isdigit() for ch in phone) < 6 or not re.fullmatch(r"[\d\s+()./-]+", phone)):
        return {"ok": False, "msg": f"“{phone}” doesn't look like a phone number"}
    return {"ok": True, "manual": True, "website": web, "email": email, "phone": phone}


def check_link(link: str) -> dict:
    """Look a pasted Google Maps link up once; remembered for this session."""
    checks = st.session_state.setdefault("link_checks", {})
    if link in checks:
        return checks[link]
    try:
        pid = places_api.place_id_from_link(SERVER_KEY, link)
        info = places_api.location_and_types(SERVER_KEY, pid)
        if not places_api.in_area(info["lat"], info["lng"], AREA):
            res = {"ok": False, "msg": f"Outside the {AREA['name']}"}
        elif db.get_business(pid):
            res = {"ok": False, "msg": "Already listed"}
        else:
            res = {"ok": True, "place_id": pid, "lat": info["lat"], "lng": info["lng"]}
    except places_api.PlacesError as e:
        res = {"ok": False, "msg": str(e)}
    checks[link] = res
    return res


def _clear_table_state():
    for k in [k for k in st.session_state if str(k).startswith(("admin_table_", "new_rows_"))]:
        del st.session_state[k]


def _row_cats(r) -> list[str]:
    """Categories from a table row, whatever form the table hands them back in."""
    c = r.get("Categories")
    if c is None or isinstance(c, float):        # empty / NaN
        return []
    if isinstance(c, str):
        c = c.strip().strip("[]").replace('"', "").replace("'", "")
        return [x.strip() for x in c.split(",") if x.strip()]
    try:
        return [str(x) for x in list(c)]           # list, tuple, numpy array…
    except TypeError:
        return []


def _new_row_problems(rows: list[dict], tried_save: bool) -> dict[int, str]:
    """Problems per row (0-based). Link problems always; missing fields after a save attempt."""
    problems, seen = {}, set()
    for i, r in enumerate(rows):
        link = (r.get("Google Maps link") or "").strip()
        if not link:
            continue
        res = parse_manual(link) or check_link(link)
        if not res["ok"]:
            problems[i] = res["msg"]
        elif not res.get("manual") and res["place_id"] in seen:
            problems[i] = "Same business as another row"
        else:
            if not res.get("manual"):
                seen.add(res["place_id"])
            if tried_save and not (r.get("Business name") or "").strip():
                problems[i] = "Type the business name"
            elif tried_save and not _row_cats(r):
                problems[i] = "Choose at least one category"
    return problems


def new_rows_section() -> list[dict]:
    """Editable rows for listings being added. Returns the current rows."""
    rows = st.session_state.get("new_rows", [])
    if not rows:
        return []
    ver = st.session_state.setdefault("nr_ver", 0)

    st.markdown("**New listings**")
    st.caption("Paste the business's Google Maps link (Share → Copy link) in each row. "
               "To add a partner without a Google profile, write `website; email; phone` instead. Write `NA` where none is available.")
    df = pd.DataFrame(rows, columns=NEW_COLS)
    df.index = range(1, len(df) + 1)
    edited = st.data_editor(
        df, key=f"new_rows_{ver}", hide_index=False, use_container_width=True, num_rows="fixed",
        row_height=ROW_H, height=len(df) * ROW_H + 42,
        column_config={
            "Google Maps link": st.column_config.TextColumn("Google Maps link", width="medium",
                                                            help="https://maps.app.goo.gl/…  or, for a partner "
                                                                 "without a Google profile: website; email; phone"),
            "Business name": st.column_config.TextColumn("Business name", width="medium"),
            "Categories": st.column_config.MultiselectColumn("Categories", options=db.categories(),
                                                             width="medium"),
            "Partner ★": st.column_config.CheckboxColumn("Partner", width=78, help="Partner business"),
            "Partner deal for members": st.column_config.TextColumn("Deal", width="large",
                                                                    help="Partner deal for members"),
        })
    rows = edited.to_dict("records")
    st.session_state["new_rows"] = rows

    problems = _new_row_problems(rows, st.session_state.get("nr_tried", False))
    for i, msg in problems.items():
        st.markdown(f":orange[**Row {i + 1}:** {msg}]")

    cards = []
    for i, r in enumerate(rows):
        link = (r["Google Maps link"] or "").strip()
        if not link or i in problems:
            continue
        manual = parse_manual(link)
        if manual and manual["ok"]:
            cards.append({"place_id": f"row{i}", "num": i + 1, "manual": True,
                          "name": (r.get("Business name") or "").strip() or "(type the business name)",
                          "website": manual["website"], "email": manual["email"], "phone": manual["phone"]})
            continue
        res = st.session_state.get("link_checks", {}).get(link)
        if res and res["ok"]:
            cards.append({"place_id": res["place_id"], "num": i + 1})
    if cards:
        import hashlib
        sig = hashlib.md5(repr(cards).encode()).hexdigest()[:10]
        gmap("cards", cards, key=f"new_cards_{sig}", height=130 * len(cards))
    return rows


def save_new_rows(rows: list[dict]) -> int:   # names saved go to st.session_state["_added_names"]
    """Save complete new rows; keep incomplete ones. Returns how many were saved."""
    rows = [r for r in rows if (r.get("Google Maps link") or "").strip()]   # drop empty rows
    problems = _new_row_problems(rows, tried_save=True)
    saved, keep, names = 0, [], []
    for i, r in enumerate(rows):
        if i in problems:
            keep.append(r)
            continue
        cats = [c for c in db.categories() if c in _row_cats(r)]
        manual = parse_manual(r["Google Maps link"].strip())
        if manual:
            db.add_manual_business(r["Business name"].strip(), manual["website"], manual["email"],
                                   manual["phone"], cats, DEMO_MEMBER_ID, is_partner=bool(r["Partner ★"]),
                                   partner_deal=(r["Partner deal for members"] or "").strip())
            saved += 1
            names.append(r["Business name"].strip())
            continue
        res = check_link(r["Google Maps link"].strip())
        if db.add_business(res["place_id"], res["lat"], res["lng"], cats, DEMO_MEMBER_ID,
                           is_partner=bool(r["Partner ★"]),
                           partner_deal=(r["Partner deal for members"] or "").strip(),
                           label=r["Business name"].strip()):
            saved += 1
            names.append(r["Business name"].strip())
        st.session_state["link_checks"].pop(r["Google Maps link"].strip(), None)
    st.session_state["new_rows"] = keep
    st.session_state["nr_tried"] = bool(keep)
    st.session_state["_added_names"] = names
    return saved


def _on_link_click(page_ids: list[str]):
    click = st.session_state.get("link_click")
    if click is not None and 0 <= click["row"] < len(page_ids):
        st.session_state["link_dialog_pid"] = page_ids[click["row"]]


@st.dialog("Listing details", width="large")
def link_dialog(pid: str):
    b = db.get_business(pid)
    if not b:
        st.write("This listing no longer exists.")
        return
    st.subheader(b["label"] or "(no name yet)")
    if not b["is_manual"]:
        gmap("card", [{"place_id": pid}], key=f"link_card_{pid}", height=420)
        st.link_button("Open in Google Maps ↗", gmaps_link(b))
        return

    st.caption("Edit listing details:")
    with st.form(f"contact_{pid}", border=False):
        web = st.text_input("Website", value=b["partner_website"] or "", placeholder="englishteacher.com")
        email = st.text_input("Email", value=b["contact_email"] or "", placeholder="info@email.com")
        phone = st.text_input("Phone", value=b["contact_phone"] or "", placeholder="123-456-7890")
        if st.form_submit_button("Save", type="primary"):
            res = parse_manual(f"{web.strip() or 'NA'}; {email.strip() or 'NA'}; {phone.strip() or 'NA'}")
            if not res["ok"]:
                st.error(res["msg"])
            else:
                db.update_contact(pid, res["website"], res["email"], res["phone"])
                st.session_state["_admin_flash"] = f"Updated contact details for “{b['label']}”."
                st.rerun()


def categories_editor():
    with st.expander("Edit categories"):
        st.caption("Categories: " + ", ".join(db.categories()))
        with st.form("add_cat", border=False):
            c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
            new = c1.text_input("New category", placeholder="e.g. Education")
            if c2.form_submit_button("Add category", use_container_width=True):
                if db.add_category(new):
                    st.session_state["_admin_flash"] = f"Added the category “{new.strip()}”."
                    _clear_table_state()
                    st.rerun()
                else:
                    st.error("Type a new category name that isn't already in the list.")
        unused = [c for c in db.categories() if not db.category_in_use(c)]
        if unused:
            c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
            gone = c1.selectbox("Remove a category (only ones no listing uses)", unused, index=None,
                                placeholder="Choose a category")
            if c2.button("Remove", use_container_width=True, disabled=not gone):
                db.remove_category(gone)
                st.session_state["_admin_flash"] = f"Removed the category “{gone}”."
                _clear_table_state()
                st.rerun()


def page_admin():
    st.title("Manage Listings")
    if pid := st.session_state.pop("link_dialog_pid", None):
        link_dialog(pid)
    if msg := st.session_state.pop("_admin_flash", None):
        st.success(msg)

    query = st.text_input("Search listings", key="admin_search", label_visibility="collapsed",
                          placeholder="Search listings by name, category or deal…")
    if query != st.session_state.get("_admin_last_search"):
        st.session_state["_admin_last_search"] = query
        st.session_state["admin_page"] = 0

    rows = db.list_businesses(include_hidden=True)
    by_id = {b["place_id"]: b for b in rows}

    def unnamed(b):
        return not (b["label"] or "").strip()

    if query.strip():
        q = query.strip().lower()
        rows = [b for b in rows if q in (b["label"] or "").lower()
                or any(q in c.lower() for c in b["categories"])
                or q in (b["partner_deal"] or "").lower()]
    rows = sorted(rows, key=lambda b: b["added_at"] or "", reverse=True)   # newest first…
    rows = sorted(rows, key=lambda b: not unnamed(b))                     # …after those needing review

    n_pages = max(1, -(-len(rows) // PAGE_SIZE))
    page = min(st.session_state.get("admin_page", 0), n_pages - 1)
    page_rows = rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    edited, df = None, None
    if not rows:
        st.info("No listings match your search." if query.strip()
                else "No listings yet. Press “Add new listing” below.")
    else:
        data = []
        for b in page_rows:
            data.append({
                "place_id": b["place_id"],
                "Status": "⚠ New" if unnamed(b) else "",
                "Business name": b["label"] or "",
                "Link": "✎" if b["is_manual"] else "↗",
                "Categories": list(b["categories"]),
                "Partner ★": b["is_partner"], "Partner deal for members": b["partner_deal"],
                "Recs": b["rec_count"],
                "English": f"{b['eng_yes']}/{b['eng_some']}/{b['eng_no']}",
                "Hide": b["hidden"], "Delete": False,
            })
        df = pd.DataFrame(data).set_index("place_id")

        def highlight_new(col):   # only the "New" column is yellow
            return ["background-color: #fff3c4" if v else "" for v in col]

        edited = st.data_editor(
            df.style.apply(highlight_new, subset=["Status"]), hide_index=True, use_container_width=True,
            key=f"admin_table_{page}_{query.strip().lower()}",
            row_height=ROW_H, height=len(df) * ROW_H + 42,   # tall enough that it never scrolls inside
            disabled=["Status", "Recs", "English"],
            column_config={
                "Status": st.column_config.TextColumn(" ", width=44,
                                                      help="New from a member: needs a business name"),
                "Business name": st.column_config.TextColumn("Business name", width=140,
                                                             help="Typed by an admin"),
                "Link": st.column_config.ButtonColumn(
                    "Link", width=40, type="tertiary", key="link_click", on_click=_on_link_click,
                    args=([b["place_id"] for b in page_rows],),
                    help="↗ Google Maps profile · ✎ edit website, email and phone"),
                "Categories": st.column_config.MultiselectColumn("Categories", options=db.categories(),
                                                                 width=140),
                "Partner ★": st.column_config.CheckboxColumn("Partner", width=84, help="Partner business"),
                "Partner deal for members": st.column_config.TextColumn("Deal", width=210,   # widest; spare space is shared in proportion
                                                                        help="Partner deal for members"),
                "Recs": st.column_config.NumberColumn("Recs", help="Member recommendations", width=46),
                "English": st.column_config.TextColumn("English", width=62,
                                                       help="Members' answers: yes / some / no"),
                "Hide": st.column_config.CheckboxColumn("Hide", width=62,
                                                        help="Hide from members without deleting"),
                "Delete": st.column_config.CheckboxColumn("Delete", width=72,
                                                          help="Tick, then Save, to delete permanently"),
            })

        # Pager: 20 listings per page.
        if n_pages > 1:
            p1, p2, p3, _ = st.columns([1, 3, 1, 6], vertical_alignment="center")
            if p1.button("‹", disabled=page == 0, key="pg_prev", help="Previous 20"):
                st.session_state["admin_page"] = page - 1
                st.rerun()
            p2.markdown(f"<div style='text-align:center'>{page * PAGE_SIZE + 1}–"
                        f"{page * PAGE_SIZE + len(page_rows)} of {len(rows)}</div>", unsafe_allow_html=True)
            if p3.button("›", disabled=page >= n_pages - 1, key="pg_next", help="Next 20"):
                st.session_state["admin_page"] = page + 1
                st.rerun()
            st.caption("Save your changes before moving to another page.")

    new_rows = new_rows_section()

    def sig(r):
        cats = tuple(_row_cats(r))
        return ((r["Business name"] or "").strip(), cats, bool(r["Partner ★"]),
                (r["Partner deal for members"] or "").strip(), bool(r["Hide"]))

    to_delete = [pid for pid, r in edited.iterrows() if r["Delete"]] if edited is not None else []
    confirm = True
    if to_delete:
        confirm = st.checkbox(f"Yes, permanently delete {len(to_delete)} listing"
                              f"{'s' if len(to_delete) != 1 else ''} and all their recommendations. "
                              "This can't be undone.")

    c1, c2, _ = st.columns([2, 2, 5])
    if c1.button("Add new listing", icon=":material/add:"):
        st.session_state["new_rows"] = new_rows + [_empty_new_row()]
        st.session_state["nr_ver"] = st.session_state.get("nr_ver", 0) + 1
        st.rerun()

    if c2.button("Save changes", type="primary", disabled=bool(to_delete) and not confirm):
        changed = 0
        if edited is not None:
            for pid, r in edited.iterrows():
                if pid in to_delete:
                    continue
                new, old = sig(r), sig(df.loc[pid])
                if new != old:
                    name, cats, partner, deal, hidden = new
                    cats = [c for c in db.categories() if c in cats]
                    db.admin_update(pid, name, cats, partner, deal, by_id[pid]["partner_website"], hidden)
                    changed += 1
            for pid in to_delete:
                db.delete_business(pid)
        added = save_new_rows(new_rows) if new_rows else 0
        left = len(st.session_state.get("new_rows", []))
        _clear_table_state()
        st.session_state["nr_ver"] = st.session_state.get("nr_ver", 0) + 1
        msg = f"Saved: {added} added, {changed} updated, {len(to_delete)} deleted."
        if added:
            msg += " Added to the top of the table: " + ", ".join(st.session_state.pop("_added_names", [])) + "."
        if left:
            probs = _new_row_problems(st.session_state.get("new_rows", []), tried_save=True)
            details = "; ".join(f"Row {i + 1}: {m.lower()}" for i, m in probs.items())
            msg += (f" {left} new row{'s' if left != 1 else ''} not added yet"
                    + (f" ({details})." if details else "."))
        st.session_state["_admin_flash"] = msg
        st.rerun()

    categories_editor()



# --------------------------------------------------------------- router
if page == "Search":
    explore_page("search")
elif page == "Browse":
    explore_page("browse")
elif page == "Add":
    page_recommend()
else:
    page_admin()
