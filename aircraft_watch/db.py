"""SQLite schema and read/write helpers.

Tables:
  - sessions:       one row per closed session (a single overhead pass)
  - aircraft_stats: one row per hex, aggregated across all its sessions
  - type_stats:     one row per aircraft type, aggregated across all
                     sessions of that type (the rarity baseline)
  - meta:           key/value, holds watch_started_at for the warm-up clock
  - alert_log:      one row per alert fired, for per-hex cooldowns
"""

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hex TEXT NOT NULL,
    r TEXT,
    t TEXT,
    desc TEXT,
    flight TEXT,
    db_flags INTEGER DEFAULT 0,
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    min_alt_baro INTEGER,
    max_alt_baro INTEGER,
    max_gs REAL,
    ping_count INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_hex ON sessions(hex);
CREATE INDEX IF NOT EXISTS idx_sessions_t ON sessions(t);

CREATE TABLE IF NOT EXISTS aircraft_stats (
    hex TEXT PRIMARY KEY,
    r TEXT,
    t TEXT,
    desc TEXT,
    db_flags INTEGER DEFAULT 0,
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    session_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS type_stats (
    t TEXT PRIMARY KEY,
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    session_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alert_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hex TEXT NOT NULL,
    category TEXT NOT NULL,
    alerted_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_alert_log_hex_category ON alert_log(hex, category);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    get_or_set_watch_started_at(conn)
    return conn


def get_or_set_watch_started_at(conn: sqlite3.Connection, now: float = None) -> float:
    """Returns the timestamp the watch first started collecting data,
    setting it on first-ever call. This is deliberately independent of
    when any session actually closes: a slow first pass shouldn't push
    the warm-up clock back."""
    row = conn.execute("SELECT value FROM meta WHERE key = 'watch_started_at'").fetchone()
    if row:
        return float(row["value"])

    started_at = now if now is not None else time.time()
    conn.execute(
        "INSERT INTO meta (key, value) VALUES ('watch_started_at', ?)",
        (str(started_at),),
    )
    conn.commit()
    return started_at


def close_session(conn: sqlite3.Connection, session: dict) -> None:
    """Persist a closed session and roll it into the aggregate tables.

    `session` is the in-memory dict built up by ingest.track_open_sessions,
    with keys: hex, r, t, desc, flight, db_flags, first_seen_at,
    last_seen_at, min_alt_baro, max_alt_baro, max_gs, ping_count.
    """
    conn.execute(
        """
        INSERT INTO sessions
            (hex, r, t, desc, flight, db_flags, first_seen_at, last_seen_at,
             min_alt_baro, max_alt_baro, max_gs, ping_count)
        VALUES (:hex, :r, :t, :desc, :flight, :db_flags, :first_seen_at,
                :last_seen_at, :min_alt_baro, :max_alt_baro, :max_gs,
                :ping_count)
        """,
        session,
    )

    conn.execute(
        """
        INSERT INTO aircraft_stats
            (hex, r, t, desc, db_flags, first_seen_at, last_seen_at,
             session_count)
        VALUES (:hex, :r, :t, :desc, :db_flags, :first_seen_at,
                :last_seen_at, 1)
        ON CONFLICT(hex) DO UPDATE SET
            r = excluded.r,
            t = excluded.t,
            desc = excluded.desc,
            db_flags = excluded.db_flags,
            last_seen_at = excluded.last_seen_at,
            session_count = session_count + 1
        """,
        session,
    )

    if session["t"]:
        conn.execute(
            """
            INSERT INTO type_stats (t, first_seen_at, last_seen_at, session_count)
            VALUES (:t, :first_seen_at, :last_seen_at, 1)
            ON CONFLICT(t) DO UPDATE SET
                last_seen_at = excluded.last_seen_at,
                session_count = session_count + 1
            """,
            session,
        )

    conn.commit()


def get_type_session_count(conn: sqlite3.Connection, t: str) -> int:
    row = conn.execute(
        "SELECT session_count FROM type_stats WHERE t = ?", (t,)
    ).fetchone()
    return row["session_count"] if row else 0


def get_aircraft_stats(conn: sqlite3.Connection, hex_: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM aircraft_stats WHERE hex = ?", (hex_,)
    ).fetchone()


def was_recently_alerted(conn: sqlite3.Connection, hex_: str, category: str, cooldown_hours: float, now: float) -> bool:
    """True if this hex already alerted for this dbFlags category within
    the cooldown window. A cooldown_hours of 0 (or less) means "no
    cooldown": always returns False, i.e. always considered fresh."""
    if not cooldown_hours or cooldown_hours <= 0:
        return False

    cutoff = now - (cooldown_hours * 3600)
    row = conn.execute(
        "SELECT 1 FROM alert_log WHERE hex = ? AND category = ? AND alerted_at > ? LIMIT 1",
        (hex_, category, cutoff),
    ).fetchone()
    return row is not None


def record_alert(conn: sqlite3.Connection, hex_: str, category: str, now: float) -> None:
    conn.execute(
        "INSERT INTO alert_log (hex, category, alerted_at) VALUES (?, ?, ?)",
        (hex_, category, now),
    )
    conn.commit()
