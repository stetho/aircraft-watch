"""dbFlags decoding and rarity scoring.

Bit meanings per readsb: military = dbFlags & 1, interesting = dbFlags & 2,
PIA = dbFlags & 4, LADD = dbFlags & 8.
"""

import re
import time
from dataclasses import dataclass, field

from aircraft_watch import config, db


def decode_db_flags(db_flags: int) -> dict:
    return {
        "military": bool(db_flags & 1),
        "interesting": bool(db_flags & 2),
        "pia": bool(db_flags & 4),
        "ladd": bool(db_flags & 8),
    }


@dataclass
class RarityVerdict:
    hex: str
    alert: bool
    reasons: list[str]
    # Reasons that would have fired but were held back (warm-up).
    suppressed: list[str] = field(default_factory=list)
    # Subset of reasons whose category is in config.NOTIFY_CATEGORIES.
    notify_reasons: list[str] = field(default_factory=list)

    @property
    def notify(self) -> bool:
        return bool(self.notify_reasons)


# Airline-style callsign: three letters then a digit (EZY74LA, BAW123).
# Such aircraft are scheduled traffic whose type is just missing from the
# readsb database, so the low-and-unidentified rule ignores them.
_AIRLINE_CALLSIGN = re.compile(r"^[A-Z]{3}\d")


def _cooldown_hours(category: str) -> float:
    if category == "ladd":
        return config.LADD_ALERT_COOLDOWN_HOURS
    return config.OTHER_DBFLAGS_ALERT_COOLDOWN_HOURS


def evaluate_session(conn, session: dict, now: float = None) -> RarityVerdict:
    """Decide whether a just-closed session is worth alerting on.

    Deliberately simple: a few independent tripwires rather than a blended
    score, so a false positive or negative traces back to one rule.
    """
    now = time.time() if now is None else now
    reasons: list[str] = []
    notify_reasons: list[str] = []
    suppressed: list[str] = []

    # 1. dbFlags categories. Not baseline-dependent, never suppressed by
    #    warm-up, but throttled per hex and category by cooldown.
    db_flags = session.get("db_flags", 0) or 0
    for category, active in decode_db_flags(db_flags).items():
        if not active:
            continue
        if db.was_recently_alerted(conn, session["hex"], category, _cooldown_hours(category), now):
            continue
        reasons.append(f"dbFlags set: {category}")
        if category in config.NOTIFY_CATEGORIES:
            notify_reasons.append(reasons[-1])
        db.record_alert(conn, session["hex"], category, now)

    # 2. Rare type by session count. Baseline-dependent, so held back
    #    during the warm-up period.
    t = session.get("t")
    if t:
        type_sessions = db.get_type_session_count(conn, t)
        # First couple of sightings of a type are worth a look; after that
        # it's presumably part of the normal traffic mix.
        if type_sessions <= 2:
            reason = f"rare type '{t}' (seen {type_sessions} session(s) before)"
            started_at = db.get_or_set_watch_started_at(conn, now=now)
            in_warmup = (now - started_at) < config.WARMUP_DAYS * 86400
            if in_warmup:
                suppressed.append(reason)
            else:
                reasons.append(reason)
                if "rare_type" in config.NOTIFY_CATEGORIES:
                    notify_reasons.append(reason)

    # 3. Low and unidentified: more likely a glider, balloon or airship
    #    than a normal approach or departure.
    max_alt = session.get("max_alt_baro")
    if (
        config.LOW_ALTITUDE_THRESHOLD_FT is not None
        and max_alt is not None
        and max_alt < config.LOW_ALTITUDE_THRESHOLD_FT
        and not t
        and not session["hex"].startswith("~")  # non-ICAO (TIS-B/MLAT)
        and not _AIRLINE_CALLSIGN.match(session.get("flight") or "")
        and not db.was_recently_alerted(
            conn, session["hex"], "low_altitude",
            config.LOW_ALTITUDE_ALERT_COOLDOWN_HOURS, now,
        )
    ):
        reasons.append(f"low altitude ({max_alt}ft) with no recognised type")
        if "low_altitude" in config.NOTIFY_CATEGORIES:
            notify_reasons.append(reasons[-1])
        db.record_alert(conn, session["hex"], "low_altitude", now)

    return RarityVerdict(
        hex=session["hex"], alert=bool(reasons), reasons=reasons, suppressed=suppressed,
        notify_reasons=notify_reasons,
    )
