import sqlite3

from aircraft_watch import db, stats


def make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    return conn


def _mk(hex_, t, flags, max_alt=30000):
    return {
        "hex": hex_, "r": hex_, "t": t, "desc": None, "flight": None,
        "db_flags": flags, "first_seen_at": 0, "last_seen_at": 60,
        "min_alt_baro": max_alt, "max_alt_baro": max_alt, "max_gs": 300,
        "ping_count": 3,
    }


def test_ladd_is_logged_but_does_not_notify():
    conn = make_conn()
    for _ in range(50):
        conn.execute(
            "INSERT INTO type_stats (t, first_seen_at, last_seen_at, session_count) "
            "VALUES ('E55P', 0, 0, 1) ON CONFLICT(t) DO UPDATE SET session_count = session_count + 1"
        )
    conn.commit()
    s = _mk("ladd02", "E55P", 8)
    db.close_session(conn, s)
    v = stats.evaluate_session(conn, s)
    assert v.alert is True
    assert v.notify is False


def test_interesting_and_low_unidentified_notify_military_does_not():
    conn = make_conn()
    si = _mk("int01", "A320", 2)
    assert stats.evaluate_session(conn, si).notify is True
    sm = _mk("mil02", "C17", 1)
    vm = stats.evaluate_session(conn, sm)
    assert vm.alert is True and vm.notify is False
    sb = _mk("blimp", None, 0, max_alt=900)
    assert stats.evaluate_session(conn, sb).notify is True
