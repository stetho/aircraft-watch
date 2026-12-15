"""Polling loop and session-dedup logic.

A raw poll every 30s would count an 8-minute overhead pass as ~16 separate
sightings. Instead we keep a dict of currently-open sessions keyed by
`hex`, update them on every poll the aircraft is still present, and close
(persist) them once the aircraft has been missing for longer than
SESSION_GAP_SECONDS. Everything downstream (rarity stats) counts
sessions, not raw pings.

`track_open_sessions` is the pure, testable core: it takes the current
open-sessions dict and one snapshot's aircraft list and returns the
updated dict plus any sessions that just closed. No I/O, so it's
exercised directly in tests against synthetic snapshot sequences.
"""

import time

from aircraft_watch import config, db, poller, stats


def _new_session(ac: dict, now: float) -> dict:
    alt = ac.get("alt_baro")
    alt = alt if isinstance(alt, (int, float)) else None
    return {
        "hex": ac["hex"],
        "r": ac.get("r"),
        "t": ac.get("t"),
        "desc": ac.get("desc"),
        "flight": (ac.get("flight") or "").strip() or None,
        "db_flags": ac.get("dbFlags", 0) or 0,
        "first_seen_at": now,
        "last_seen_at": now,
        "min_alt_baro": alt,
        "max_alt_baro": alt,
        "max_gs": ac.get("gs"),
        "ping_count": 1,
    }


def _update_session(session: dict, ac: dict, now: float) -> None:
    session["last_seen_at"] = now
    session["ping_count"] += 1
    # Fill in fields that might have been missing on the opening ping.
    session["r"] = session["r"] or ac.get("r")
    session["t"] = session["t"] or ac.get("t")
    session["desc"] = session["desc"] or ac.get("desc")
    session["flight"] = session["flight"] or (ac.get("flight") or "").strip() or None
    session["db_flags"] = session["db_flags"] or ac.get("dbFlags", 0) or 0

    alt = ac.get("alt_baro")
    if isinstance(alt, (int, float)):
        session["min_alt_baro"] = min(session["min_alt_baro"], alt) if session["min_alt_baro"] is not None else alt
        session["max_alt_baro"] = max(session["max_alt_baro"], alt) if session["max_alt_baro"] is not None else alt

    gs = ac.get("gs")
    if isinstance(gs, (int, float)):
        session["max_gs"] = max(session["max_gs"], gs) if session["max_gs"] is not None else gs


def track_open_sessions(
    open_sessions: dict,
    aircraft_list: list[dict],
    now: float,
    gap_seconds: int = config.SESSION_GAP_SECONDS,
) -> tuple[dict, list[dict]]:
    """One poll cycle's worth of bookkeeping.

    Returns (updated_open_sessions, newly_closed_sessions).
    """
    seen_hexes = set()

    for ac in aircraft_list:
        hex_ = ac.get("hex")
        if not hex_:
            continue
        seen_hexes.add(hex_)

        if hex_ in open_sessions:
            _update_session(open_sessions[hex_], ac, now)
        else:
            open_sessions[hex_] = _new_session(ac, now)

    closed = []
    for hex_ in list(open_sessions.keys()):
        session = open_sessions[hex_]
        if hex_ not in seen_hexes and (now - session["last_seen_at"]) > gap_seconds:
            closed.append(session)
            del open_sessions[hex_]

    return open_sessions, closed


def run_for_duration(duration_seconds: float = None) -> dict:  # pragma: no cover - live loop
    """Poll the feed, close sessions, evaluate and print alerts.

    duration_seconds=None runs until stopped (Ctrl-C, or the container
    stopping). Pass a number for a bounded smoke test.
    """
    conn = db.connect(config.DB_PATH)
    open_sessions: dict = {}
    cycles = 0
    failures = 0
    total_closed = 0
    start = time.time()

    if duration_seconds is None:
        print(f"[aircraft-watch] polling {config.TAR1090_URL} every {config.POLL_INTERVAL_SECONDS}s until stopped")
    else:
        print(f"[aircraft-watch] polling {config.TAR1090_URL} every {config.POLL_INTERVAL_SECONDS}s for {duration_seconds}s")

    try:
        while True:
            now = time.time()
            if duration_seconds is not None and (now - start) >= duration_seconds:
                break

            try:
                aircraft_list = poller.fetch_aircraft(config.TAR1090_URL)
            except Exception as exc:
                failures += 1
                print(f"[aircraft-watch] poll failed, skipping cycle: {exc}")
                time.sleep(config.POLL_INTERVAL_SECONDS)
                continue

            open_sessions, closed = track_open_sessions(open_sessions, aircraft_list, now)

            for session in closed:
                db.close_session(conn, session)
                verdict = stats.evaluate_session(conn, session, now=now)
                if verdict.notify:
                    flag = f" <-- NOTIFY: {'; '.join(verdict.notify_reasons)}"
                elif verdict.alert:
                    flag = f" (logged only: {'; '.join(verdict.reasons)})"
                elif verdict.suppressed:
                    flag = f" (warmup, suppressed: {'; '.join(verdict.suppressed)})"
                else:
                    flag = ""
                label = session["r"] or session["hex"]
                print(f"  closed session: {label:>10} {session['t'] or '-':>5} ({session['ping_count']} pings){flag}")

            total_closed += len(closed)
            cycles += 1
            print(f"[cycle {cycles}] {len(aircraft_list)} aircraft in snapshot, "
                  f"{len(open_sessions)} open sessions, {total_closed} closed so far")

            time.sleep(config.POLL_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("\n[aircraft-watch] stopped by user")

    elapsed = time.time() - start
    print(f"\n[aircraft-watch] summary: {cycles} poll cycles over {elapsed:.0f}s, "
          f"{failures} failed polls, {total_closed} sessions closed, "
          f"{len(open_sessions)} still open at exit")
    return open_sessions


if __name__ == "__main__":  # pragma: no cover
    import sys

    duration = float(sys.argv[1]) if len(sys.argv) > 1 else None
    run_for_duration(duration)
