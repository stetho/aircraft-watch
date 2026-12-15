import sqlite3
import time

from aircraft_watch import config, db, ingest, stats


def make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    return conn


def test_continuous_pass_becomes_one_session():
    """An aircraft visible on 5 consecutive polls should close as ONE
    session, not five. This is the whole point of session-dedup."""
    open_sessions: dict = {}
    hex_ = "abc123"

    for i, t in enumerate([0, 30, 60, 90, 120]):
        ac = {"hex": hex_, "r": "G-TEST", "t": "A320", "alt_baro": 20000 + i * 100, "gs": 400}
        open_sessions, closed = ingest.track_open_sessions(open_sessions, [ac], now=t, gap_seconds=180)
        assert closed == []

    # Aircraft disappears; after the gap it should close as one session.
    open_sessions, closed = ingest.track_open_sessions(open_sessions, [], now=120 + 200, gap_seconds=180)

    assert len(closed) == 1
    assert closed[0]["hex"] == hex_
    assert closed[0]["ping_count"] == 5
    assert closed[0]["min_alt_baro"] == 20000
    assert closed[0]["max_alt_baro"] == 20400


def test_gap_within_tolerance_does_not_split_session():
    """A missed poll or two (still under SESSION_GAP_SECONDS) shouldn't
    fragment one real pass into two sessions."""
    open_sessions: dict = {}
    hex_ = "def456"

    ac = {"hex": hex_, "t": "B738", "alt_baro": 30000, "gs": 450}
    open_sessions, _ = ingest.track_open_sessions(open_sessions, [ac], now=0, gap_seconds=180)
    open_sessions, closed = ingest.track_open_sessions(open_sessions, [ac], now=60, gap_seconds=180)

    assert closed == []
    assert open_sessions[hex_]["ping_count"] == 2


def test_blimp_flags_as_low_and_unidentified():
    conn = make_conn()
    session = {
        "hex": "aabbcc", "r": "BLMP", "t": None, "desc": "AIRSHIP",
        "flight": None, "db_flags": 0,
        "first_seen_at": 0, "last_seen_at": 300,
        "min_alt_baro": 800, "max_alt_baro": 1200, "max_gs": 40,
        "ping_count": 10,
    }
    db.close_session(conn, session)

    verdict = stats.evaluate_session(conn, session)
    assert verdict.alert is True
    assert any("low altitude" in r for r in verdict.reasons)


def test_military_dbflag_alerts_regardless_of_type_frequency():
    conn = make_conn()
    # Make C17 look common. dbFlags should alert anyway.
    for _ in range(50):
        conn.execute(
            "INSERT INTO type_stats (t, first_seen_at, last_seen_at, session_count) "
            "VALUES ('C17', 0, 0, 1) ON CONFLICT(t) DO UPDATE SET session_count = session_count + 1"
        )
    conn.commit()

    session = {
        "hex": "ae07fe", "r": "98-0052", "t": "C17", "desc": "Boeing C-17A Globemaster III",
        "flight": "RCH433", "db_flags": 1,
        "first_seen_at": 0, "last_seen_at": 60,
        "min_alt_baro": 32000, "max_alt_baro": 32000, "max_gs": 456,
        "ping_count": 3,
    }
    db.close_session(conn, session)

    verdict = stats.evaluate_session(conn, session)
    assert verdict.alert is True
    assert any("military" in r for r in verdict.reasons)


def test_common_airliner_type_does_not_alert():
    conn = make_conn()
    for _ in range(50):
        conn.execute(
            "INSERT INTO type_stats (t, first_seen_at, last_seen_at, session_count) "
            "VALUES ('A320', 0, 0, 1) ON CONFLICT(t) DO UPDATE SET session_count = session_count + 1"
        )
    conn.commit()

    session = {
        "hex": "406d92", "r": "G-EZOM", "t": "A320", "desc": "AIRBUS A-320",
        "flight": "EZY95DH", "db_flags": 0,
        "first_seen_at": 0, "last_seen_at": 300,
        "min_alt_baro": 27000, "max_alt_baro": 28000, "max_gs": 465,
        "ping_count": 20,
    }
    db.close_session(conn, session)

    verdict = stats.evaluate_session(conn, session)
    assert verdict.alert is False


def test_ladd_alerts_every_time_no_cooldown():
    """LADD is the primary interest: repeats of the same aircraft keep
    alerting, not just the first sighting."""
    conn = make_conn()
    now = time.time()

    for i in range(3):
        session = {
            "hex": "ladd01", "r": "D-ALDG", "t": "FA8X", "desc": "Falcon 8X",
            "flight": None, "db_flags": 8,
            "first_seen_at": now + i * 3600, "last_seen_at": now + i * 3600 + 60,
            "min_alt_baro": 5000, "max_alt_baro": 5000, "max_gs": 300,
            "ping_count": 5,
        }
        db.close_session(conn, session)
        verdict = stats.evaluate_session(conn, session, now=now + i * 3600)
        assert verdict.alert is True
        assert any("ladd" in r for r in verdict.reasons)


def test_military_alert_suppressed_within_cooldown_then_resumes():
    conn = make_conn()
    now = time.time()

    def make_session(t_offset):
        return {
            "hex": "mil01", "r": "07-7172", "t": "C17", "desc": "Boeing C-17A",
            "flight": None, "db_flags": 1,
            "first_seen_at": now + t_offset, "last_seen_at": now + t_offset + 60,
            "min_alt_baro": 30000, "max_alt_baro": 30000, "max_gs": 450,
            "ping_count": 10,
        }

    # First sighting: alerts.
    s1 = make_session(0)
    db.close_session(conn, s1)
    assert stats.evaluate_session(conn, s1, now=now).alert is True

    # 2 hours later, inside the 24h cooldown: quiet.
    s2 = make_session(2 * 3600)
    db.close_session(conn, s2)
    assert stats.evaluate_session(conn, s2, now=now + 2 * 3600).alert is False

    # 25 hours after the first: cooldown has lapsed, alerts again.
    s3 = make_session(25 * 3600)
    db.close_session(conn, s3)
    v3 = stats.evaluate_session(conn, s3, now=now + 25 * 3600)
    assert v3.alert is True
    assert any("military" in r for r in v3.reasons)


def test_rare_type_suppressed_during_warmup():
    conn = make_conn()
    now = time.time()
    db.get_or_set_watch_started_at(conn, now=now)

    session = {
        "hex": "be2001", "r": "LN-BAA", "t": "BE20", "desc": "BEECH 200",
        "flight": None, "db_flags": 0,
        "first_seen_at": now, "last_seen_at": now + 60,
        "min_alt_baro": 20000, "max_alt_baro": 20000, "max_gs": 280,
        "ping_count": 4,
    }
    db.close_session(conn, session)

    verdict = stats.evaluate_session(conn, session, now=now + 3600)
    assert verdict.alert is False
    assert any("rare type" in r for r in verdict.suppressed)


def test_rare_type_alerts_after_warmup_elapsed():
    conn = make_conn()
    db.get_or_set_watch_started_at(conn, now=0)
    later = (config.WARMUP_DAYS + 1) * 86400

    session = {
        "hex": "be2001", "r": "LN-BAA", "t": "BE20", "desc": "BEECH 200",
        "flight": None, "db_flags": 0,
        "first_seen_at": later, "last_seen_at": later + 60,
        "min_alt_baro": 20000, "max_alt_baro": 20000, "max_gs": 280,
        "ping_count": 4,
    }
    db.close_session(conn, session)

    verdict = stats.evaluate_session(conn, session, now=later)
    assert verdict.alert is True
    assert any("rare type" in r for r in verdict.reasons)


def test_watch_started_at_is_set_once():
    conn = make_conn()
    first = db.get_or_set_watch_started_at(conn, now=100)
    second = db.get_or_set_watch_started_at(conn, now=999)
    assert first == 100.0
    assert second == 100.0
