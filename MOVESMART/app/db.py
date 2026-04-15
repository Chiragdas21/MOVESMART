import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DEFAULT_DB_PATH = os.path.join(DATA_DIR, "mobility.db")
SCHEMA_VERSION = 2


def get_db_path() -> str:
    return os.getenv("MOBILITY_DB_PATH", DEFAULT_DB_PATH)


def ensure_data_dir() -> None:
    os.makedirs(os.path.dirname(get_db_path()), exist_ok=True)


@contextmanager
def get_connection():
    ensure_data_dir()
    conn = sqlite3.connect(get_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
    finally:
        conn.close()


def _table_exists(cur: sqlite3.Cursor, table_name: str) -> bool:
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,))
    return cur.fetchone() is not None


def _get_columns(cur: sqlite3.Cursor, table_name: str) -> set[str]:
    cur.execute(f"PRAGMA table_info({table_name})")
    return {row["name"] for row in cur.fetchall()}


def _sanitize_name(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(str(value).strip().split())
    return cleaned or None


def _sanitize_severity(value: Any) -> str:
    text = str(value).strip().lower() if value is not None else "medium"
    return text if text in {"low", "medium", "high"} else "medium"


def _read_legacy_rows(cur: sqlite3.Cursor, table_name: str) -> list[sqlite3.Row]:
    if not _table_exists(cur, table_name):
        return []
    cur.execute(f"SELECT * FROM {table_name}")
    return cur.fetchall()


def _drop_table_if_exists(cur: sqlite3.Cursor, table_name: str) -> None:
    cur.execute(f"DROP TABLE IF EXISTS {table_name}")


def _create_schema(cur: sqlite3.Cursor) -> None:
    cur.execute("""
    CREATE TABLE locations (
        name TEXT PRIMARY KEY COLLATE NOCASE
    )
    """)

    cur.execute("""
    CREATE TABLE segments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start TEXT NOT NULL COLLATE NOCASE,
        end TEXT NOT NULL COLLATE NOCASE,
        distance REAL NOT NULL CHECK(distance > 0),
        congestion REAL NOT NULL CHECK(congestion >= 0.5 AND congestion <= 3.0),
        safety REAL NOT NULL CHECK(safety >= 0.0 AND safety <= 1.0),
        bidirectional INTEGER NOT NULL DEFAULT 1 CHECK(bidirectional IN (0, 1)),
        CHECK(start <> end),
        UNIQUE(start, end),
        FOREIGN KEY(start) REFERENCES locations(name) ON DELETE CASCADE ON UPDATE CASCADE,
        FOREIGN KEY(end) REFERENCES locations(name) ON DELETE CASCADE ON UPDATE CASCADE
    )
    """)

    cur.execute("""
    CREATE TABLE alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        location TEXT NOT NULL COLLATE NOCASE,
        message TEXT NOT NULL,
        severity TEXT NOT NULL DEFAULT 'medium' CHECK(severity IN ('low', 'medium', 'high')),
        UNIQUE(location, message),
        FOREIGN KEY(location) REFERENCES locations(name) ON DELETE CASCADE ON UPDATE CASCADE
    )
    """)

    cur.execute("""
    CREATE TABLE schema_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """)

    cur.execute("CREATE INDEX idx_segments_start ON segments(start)")
    cur.execute("CREATE INDEX idx_segments_end ON segments(end)")
    cur.execute("CREATE INDEX idx_alerts_location ON alerts(location)")
    cur.execute(
        "INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )


def _get_existing_schema_version(cur: sqlite3.Cursor) -> int | None:
    if not _table_exists(cur, "schema_meta"):
        return None
    try:
        cur.execute("SELECT value FROM schema_meta WHERE key='schema_version'")
        row = cur.fetchone()
        return int(row["value"]) if row else None
    except Exception:
        return None


def _schema_matches_current(cur: sqlite3.Cursor) -> bool:
    if _get_existing_schema_version(cur) != SCHEMA_VERSION:
        return False

    required_tables = {"locations", "segments", "alerts", "schema_meta"}
    existing_tables = set()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    for row in cur.fetchall():
        existing_tables.add(row["name"])

    if not required_tables.issubset(existing_tables):
        return False

    segment_cols = _get_columns(cur, "segments")
    if segment_cols != {"id", "start", "end", "distance", "congestion", "safety", "bidirectional"}:
        return False

    alert_cols = _get_columns(cur, "alerts")
    if alert_cols != {"id", "location", "message", "severity"}:
        return False

    return True


def _rebuild_full_schema(cur: sqlite3.Cursor) -> None:
    legacy_locations = _read_legacy_rows(cur, "locations")
    legacy_segments = _read_legacy_rows(cur, "segments")
    legacy_alerts = _read_legacy_rows(cur, "alerts")

    cur.execute("PRAGMA foreign_keys = OFF")

    _drop_table_if_exists(cur, "alerts")
    _drop_table_if_exists(cur, "segments")
    _drop_table_if_exists(cur, "locations")
    _drop_table_if_exists(cur, "schema_meta")

    _create_schema(cur)

    location_values: set[str] = set()

    for row in legacy_locations:
        name = _sanitize_name(row["name"]) if "name" in row.keys() else None
        if name:
            location_values.add(name)

    for row in legacy_segments:
        keys = set(row.keys())
        if not {"start", "end", "distance", "congestion", "safety"}.issubset(keys):
            continue

        start = _sanitize_name(row["start"])
        end = _sanitize_name(row["end"])
        if not start or not end or start.casefold() == end.casefold():
            continue

        try:
            distance = float(row["distance"])
            congestion = float(row["congestion"])
            safety = float(row["safety"])
        except (TypeError, ValueError):
            continue

        if distance <= 0 or not (0.5 <= congestion <= 3.0) or not (0.0 <= safety <= 1.0):
            continue

        bidirectional = row["bidirectional"] if "bidirectional" in keys else 1
        try:
            bidirectional = 1 if int(bidirectional) != 0 else 0
        except (TypeError, ValueError):
            bidirectional = 1

        location_values.add(start)
        location_values.add(end)

        cur.execute("INSERT OR IGNORE INTO locations(name) VALUES (?)", (start,))
        cur.execute("INSERT OR IGNORE INTO locations(name) VALUES (?)", (end,))
        cur.execute("""
            INSERT OR IGNORE INTO segments(start, end, distance, congestion, safety, bidirectional)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (start, end, distance, congestion, safety, bidirectional))

    for name in sorted(location_values):
        cur.execute("INSERT OR IGNORE INTO locations(name) VALUES (?)", (name,))

    for row in legacy_alerts:
        keys = set(row.keys())
        if not {"location", "message"}.issubset(keys):
            continue

        location = _sanitize_name(row["location"])
        message = _sanitize_name(row["message"])
        if not location or not message:
            continue

        severity = _sanitize_severity(row["severity"] if "severity" in keys else "medium")

        cur.execute("INSERT OR IGNORE INTO locations(name) VALUES (?)", (location,))
        cur.execute("""
            INSERT OR IGNORE INTO alerts(location, message, severity)
            VALUES (?, ?, ?)
        """, (location, message, severity))

    _seed_default_data(cur)
    cur.execute("PRAGMA foreign_keys = ON")


def _seed_default_data(cur: sqlite3.Cursor) -> None:
    locations = [
        ("Metro Station",),
        ("Tech Park",),
        ("City Mall",),
        ("River Bridge",),
        ("Airport",),
        ("University",),
        ("Old Town",),
    ]
    cur.executemany("INSERT OR IGNORE INTO locations(name) VALUES (?)", locations)

    segments = [
        ("Metro Station", "Tech Park", 5.0, 1.2, 0.90, 1),
        ("Tech Park", "City Mall", 3.0, 1.5, 0.80, 1),
        ("City Mall", "River Bridge", 4.0, 1.8, 0.60, 1),
        ("River Bridge", "Airport", 6.0, 1.1, 0.70, 1),
        ("Tech Park", "Airport", 7.0, 1.0, 0.90, 1),
        ("Metro Station", "University", 4.5, 1.1, 0.95, 1),
        ("University", "Old Town", 3.5, 1.7, 0.75, 1),
        ("Old Town", "River Bridge", 2.8, 1.4, 0.65, 1),
        ("City Mall", "Airport", 8.0, 1.3, 0.85, 1),
    ]
    cur.executemany("""
        INSERT OR IGNORE INTO segments(start, end, distance, congestion, safety, bidirectional)
        VALUES (?, ?, ?, ?, ?, ?)
    """, segments)

    alerts = [
        ("River Bridge", "Accident reported. Expect delays.", "high"),
        ("City Mall", "Heavy crowd due to public event.", "medium"),
        ("Old Town", "Poor street lighting reported after 9 PM.", "medium"),
        ("University", "Roadwork near north gate.", "low"),
    ]
    cur.executemany("""
        INSERT OR IGNORE INTO alerts(location, message, severity)
        VALUES (?, ?, ?)
    """, alerts)


def init_db() -> None:
    with get_connection() as conn:
        cur = conn.cursor()
        if not _schema_matches_current(cur):
            _rebuild_full_schema(cur)
        else:
            _seed_default_data(cur)
        conn.commit()


def fetch_snapshot() -> dict[str, Any]:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("BEGIN")

        cur.execute("SELECT name FROM locations ORDER BY name ASC")
        locations = [row["name"] for row in cur.fetchall()]

        cur.execute("""
            SELECT start, end, distance, congestion, safety, bidirectional
            FROM segments
            ORDER BY start ASC, end ASC
        """)
        segments = [dict(row) for row in cur.fetchall()]

        payload = {"locations": locations, "segments": segments}
        signature = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        return {
            "locations": locations,
            "segments": segments,
            "graph_signature": signature,
        }


def fetch_alerts_by_location(location: str) -> list[dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT location, message, severity
            FROM alerts
            WHERE location = ?
            ORDER BY
                CASE severity
                    WHEN 'high' THEN 1
                    WHEN 'medium' THEN 2
                    ELSE 3
                END,
                message ASC
        """, (location,))
        return [dict(row) for row in cur.fetchall()]


def fetch_alerts_for_locations(locations: list[str]) -> list[dict[str, Any]]:
    unique_locations: list[str] = []
    seen = set()
    for location in locations:
        if location not in seen:
            seen.add(location)
            unique_locations.append(location)

    if not unique_locations:
        return []

    placeholders = ",".join("?" for _ in unique_locations)
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT location, message, severity
            FROM alerts
            WHERE location IN ({placeholders})
            ORDER BY
                CASE severity
                    WHEN 'high' THEN 1
                    WHEN 'medium' THEN 2
                    ELSE 3
                END,
                location ASC,
                message ASC
        """, unique_locations)
        return [dict(row) for row in cur.fetchall()]


def ping_database() -> tuple[bool, str]:
    try:
        snapshot = fetch_snapshot()
        locations = snapshot["locations"]
        segments = snapshot["segments"]

        if len(locations) < 2:
            return False, "Not enough locations"

        location_set = {loc.casefold() for loc in locations}
        if len(location_set) != len(locations):
            return False, "Ambiguous case-insensitive location names detected"

        if not segments:
            return False, "No segments available"

        for segment in segments:
            if str(segment["start"]).casefold() not in location_set:
                return False, "Orphaned segment start detected"
            if str(segment["end"]).casefold() not in location_set:
                return False, "Orphaned segment end detected"

        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT COUNT(*) AS count
                FROM alerts a
                LEFT JOIN locations l ON l.name = a.location
                WHERE l.name IS NULL
            """)
            if cur.fetchone()["count"] > 0:
                return False, "Orphaned alerts detected"

        return True, "Database healthy"
    except sqlite3.Error as exc:
        return False, f"Database error: {exc}"
    except Exception as exc:
        return False, f"Validation error: {exc}"


def validate_location_dataset(locations: list[str]) -> None:
    seen: dict[str, str] = {}
    for location in locations:
        key = location.casefold()
        if key in seen and seen[key] != location:
            raise ValueError(
                f"Ambiguous locations detected: '{seen[key]}' and '{location}'"
            )
        seen[key] = location