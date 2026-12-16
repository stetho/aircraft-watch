import sqlite3

from aircraft_watch import db, stats


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    return conn


def _mk(hex_, flight=None, max_alt=1000):
    return {
        "hex": hex_, "r": None, "t": None, "desc": None, "flight": flight,
        "db_flags": 0, "first_seen_at": 0, "last_seen_at": 60,
        "min_alt_baro": max_alt, "max_alt_baro": max_alt, "max_gs": 100,
        "ping_count": 5,
    }


def test_low_altitude_has_per_hex_cooldown():
    conn = make_conn()
    now = 1_000_000.0
    assert stats.evaluate_session(conn, _mk("408452", "GORGC"), now=now).notify
    assert not stats.evaluate_session(conn, _mk("408452", "GORGC"), now=now + 3600).notify
    assert stats.evaluate_session(conn, _mk("408452", "GORGC"), now=now + 25 * 3600).notify


def test_non_icao_hex_is_ignored():
    conn = make_conn()
    assert not stats.evaluate_session(conn, _mk("~704330")).alert


def test_airline_callsign_is_ignored():
    conn = make_conn()
    assert not stats.evaluate_session(conn, _mk("4083d2", "EZY74LA")).alert


def test_blimp_style_session_still_notifies():
    conn = make_conn()
    assert stats.evaluate_session(conn, _mk("400abc", "GOODYR", max_alt=900)).notify
