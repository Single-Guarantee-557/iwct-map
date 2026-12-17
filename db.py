"""SQLite storage for the demo.

What we store (allowed under Google's EEA terms):
  - place_id            (may be stored indefinitely)
  - lat / lng           (may be cached up to 30 days, then refreshed)
  - everything that is OUR OWN data: categories, recommendations,
    English ratings, partner status, partner deal, admin label.

We never store Google's name / phone / website / hours. Those are shown
live by Google's Places UI Kit cards in the browser.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "endorse_map.db"

DEFAULT_CATEGORIES = sorted([  # starting list; admins can add more (stored in the database)
    "Children",
    "Food & Drink",
    "Healthcare",
    "Household Services",
    "Immigration",
    "Pets",
    "Real Estate",
    "Taxes",
    "Wellness",
])
# Old names still found in the database are read as their new name.
_CATEGORY_ALIASES = {"Home": "Household Services"}

ENGLISH_LEVELS = ["yes", "some", "no"]
LOCATION_MAX_AGE = timedelta(days=30)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS businesses (
                place_id            TEXT PRIMARY KEY,
                label               TEXT DEFAULT '',      -- admin-typed, our own text
                lat                 REAL,
                lng                 REAL,
                location_fetched_at TEXT,
                categories          TEXT DEFAULT '',      -- comma separated
                is_partner          INTEGER DEFAULT 0,
                partner_deal        TEXT DEFAULT '',
                partner_website     TEXT DEFAULT '',
                hidden              INTEGER DEFAULT 0,
                needs_review        INTEGER DEFAULT 0,    -- added by a member, admin to check
                is_manual           INTEGER DEFAULT 0,    -- partner without a Google profile
                contact_email       TEXT DEFAULT '',      -- manual listings only
                contact_phone       TEXT DEFAULT '',      -- manual listings only
                added_by            TEXT,
                added_at            TEXT
            );

            CREATE TABLE IF NOT EXISTS categories (
                name TEXT PRIMARY KEY COLLATE NOCASE
            );

            CREATE TABLE IF NOT EXISTS recommendations (
                member_id   TEXT NOT NULL,
                place_id    TEXT NOT NULL
                            REFERENCES businesses(place_id) ON DELETE CASCADE,
                english     TEXT NOT NULL CHECK (english IN ('yes','some','no')),
                created_at  TEXT NOT NULL,
                updated_at  TEXT NOT NULL,
                PRIMARY KEY (member_id, place_id)   -- one per member per business
            );
            """
        )
        if conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            conn.executemany("INSERT INTO categories (name) VALUES (?)", [(c,) for c in DEFAULT_CATEGORIES])
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(businesses)")}
        for col, ddl in [("needs_review", "INTEGER DEFAULT 0"), ("is_manual", "INTEGER DEFAULT 0"),
                         ("contact_email", "TEXT DEFAULT ''"), ("contact_phone", "TEXT DEFAULT ''")]:
            if col not in cols:   # databases created before this column existed
                conn.execute(f"ALTER TABLE businesses ADD COLUMN {col} {ddl}")


# ---------------------------------------------------------------- categories

def categories() -> list[str]:
    """All categories, alphabetical."""
    with connect() as conn:
        rows = conn.execute("SELECT name FROM categories").fetchall()
    return sorted((r["name"] for r in rows), key=str.lower)


def add_category(name: str) -> bool:
    """Add a category. Returns False if it is empty or already exists."""
    name = " ".join((name or "").replace(",", " ").split())   # commas would break storage
    if not name:
        return False
    with connect() as conn:
        cur = conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (name,))
        return cur.rowcount == 1


def category_in_use(name: str) -> int:
    return sum(1 for b in list_businesses(include_hidden=True) if name in b["categories"])


def remove_category(name: str) -> None:
    """Only used for categories no listing uses."""
    with connect() as conn:
        conn.execute("DELETE FROM categories WHERE name = ?", (name,))


# ---------------------------------------------------------------- helpers

def _cats_to_str(cats) -> str:
    return ",".join(c for c in categories() if c in (cats or []))


def _str_to_cats(s: str) -> list[str]:
    found = {_CATEGORY_ALIASES.get(c, c) for c in (s or "").split(",")}
    return [c for c in categories() if c in found]   # alphabetical


# ---------------------------------------------------------------- reads

def get_business(place_id: str):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM businesses WHERE place_id = ?", (place_id,)
        ).fetchone()
    return dict(row) if row else None


def get_my_recommendation(member_id: str, place_id: str):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM recommendations WHERE member_id = ? AND place_id = ?",
            (member_id, place_id),
        ).fetchone()
    return dict(row) if row else None


def count_recommendations(place_id: str) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM recommendations WHERE place_id = ?", (place_id,)
        ).fetchone()[0]


def list_businesses(member_id: str | None = None, include_hidden: bool = False):
    """All businesses with recommendation counts and English tallies."""
    sql = """
        SELECT b.*,
               COUNT(r.member_id)                                   AS rec_count,
               SUM(CASE WHEN r.english = 'yes'  THEN 1 ELSE 0 END)   AS eng_yes,
               SUM(CASE WHEN r.english = 'some' THEN 1 ELSE 0 END)   AS eng_some,
               SUM(CASE WHEN r.english = 'no'   THEN 1 ELSE 0 END)   AS eng_no,
               MAX(CASE WHEN r.member_id = :me THEN r.english END)   AS my_english
        FROM businesses b
        LEFT JOIN recommendations r ON r.place_id = b.place_id
        {where}
        GROUP BY b.place_id
        ORDER BY rec_count DESC, b.added_at DESC
    """.format(where="" if include_hidden else "WHERE b.hidden = 0")
    with connect() as conn:
        rows = conn.execute(sql, {"me": member_id or ""}).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["categories"] = _str_to_cats(d["categories"])
        for k in ("rec_count", "eng_yes", "eng_some", "eng_no"):
            d[k] = int(d[k] or 0)
        d["is_partner"] = bool(d["is_partner"])
        d["hidden"] = bool(d["hidden"])
        d["needs_review"] = bool(d.get("needs_review"))
        d["is_manual"] = bool(d.get("is_manual"))
        out.append(d)
    return out


def stale_locations(limit: int = 50) -> list[str]:
    cutoff = (datetime.now(timezone.utc) - LOCATION_MAX_AGE).isoformat()
    with connect() as conn:
        rows = conn.execute(
            """SELECT place_id FROM businesses
               WHERE COALESCE(is_manual, 0) = 0
                 AND (location_fetched_at IS NULL OR location_fetched_at < ?)
               LIMIT ?""",
            (cutoff, limit),
        ).fetchall()
    return [r["place_id"] for r in rows]


# ---------------------------------------------------------------- writes

def add_business(place_id, lat, lng, categories, added_by,
                 is_partner=False, partner_deal="", partner_website="", label="",
                 needs_review=False):
    """Insert a business if it is new. Returns True if it was created."""
    with connect() as conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO businesses
               (place_id, label, lat, lng, location_fetched_at, categories,
                is_partner, partner_deal, partner_website, needs_review, added_by, added_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (place_id, label, lat, lng, _now(), _cats_to_str(categories),
             int(is_partner), partner_deal, partner_website, int(needs_review), added_by, _now()),
        )
        return cur.rowcount == 1


def merge_categories(place_id: str, categories) -> None:
    """A later recommender can add categories, never remove them."""
    biz = get_business(place_id)
    if not biz:
        return
    merged = set(_str_to_cats(biz["categories"])) | set(categories or [])
    with connect() as conn:
        conn.execute(
            "UPDATE businesses SET categories = ? WHERE place_id = ?",
            (_cats_to_str(merged), place_id),
        )


def recommend(member_id: str, place_id: str, english: str) -> str:
    """Add or update a member's recommendation. Returns 'added' or 'updated'."""
    assert english in ENGLISH_LEVELS
    with connect() as conn:
        existing = conn.execute(
            "SELECT 1 FROM recommendations WHERE member_id = ? AND place_id = ?",
            (member_id, place_id),
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE recommendations SET english = ?, updated_at = ?
                   WHERE member_id = ? AND place_id = ?""",
                (english, _now(), member_id, place_id),
            )
            return "updated"
        conn.execute(
            """INSERT INTO recommendations
               (member_id, place_id, english, created_at, updated_at)
               VALUES (?,?,?,?,?)""",
            (member_id, place_id, english, _now(), _now()),
        )
        return "added"


def unrecommend(member_id: str, place_id: str) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM recommendations WHERE member_id = ? AND place_id = ?",
            (member_id, place_id),
        )


def update_location(place_id: str, lat: float, lng: float) -> None:
    with connect() as conn:
        conn.execute(
            """UPDATE businesses SET lat = ?, lng = ?, location_fetched_at = ?
               WHERE place_id = ?""",
            (lat, lng, _now(), place_id),
        )


def admin_update(place_id: str, label: str, categories, is_partner: bool,
                 partner_deal: str, partner_website: str, hidden: bool) -> None:
    with connect() as conn:
        conn.execute(
            """UPDATE businesses
               SET label = ?, categories = ?, is_partner = ?, partner_deal = ?,
                   partner_website = ?, hidden = ?
               WHERE place_id = ?""",
            (label or "", _cats_to_str(categories), int(is_partner),
             partner_deal or "", partner_website or "", int(hidden), place_id),
        )


def add_manual_business(name, website, email, phone, categories, added_by,
                       is_partner=False, partner_deal="") -> str:
    """A listing with no Google profile: our own name and contact details, no map pin."""
    import uuid
    pid = "manual-" + uuid.uuid4().hex[:12]
    with connect() as conn:
        conn.execute(
            """INSERT INTO businesses
               (place_id, label, lat, lng, categories, is_partner, partner_deal, partner_website,
                is_manual, contact_email, contact_phone, added_by, added_at)
               VALUES (?,?,NULL,NULL,?,?,?,?,1,?,?,?,?)""",
            (pid, name, _cats_to_str(categories), int(is_partner), partner_deal, website,
             email, phone, added_by, _now()),
        )
    return pid


def update_contact(place_id: str, website: str, email: str, phone: str) -> None:
    """Contact details of a listing without a Google profile."""
    with connect() as conn:
        conn.execute(
            """UPDATE businesses SET partner_website = ?, contact_email = ?, contact_phone = ?
               WHERE place_id = ? AND is_manual = 1""",
            (website, email, phone, place_id),
        )


def count_needs_review() -> int:
    """Listings without a business name yet (added by members) need an admin's review."""
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM businesses WHERE TRIM(COALESCE(label, '')) = ''").fetchone()[0]


def set_reviewed(place_id: str, reviewed: bool = True) -> None:
    with connect() as conn:
        conn.execute("UPDATE businesses SET needs_review = ? WHERE place_id = ?",
                     (0 if reviewed else 1, place_id))


def delete_business(place_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM businesses WHERE place_id = ?", (place_id,))
