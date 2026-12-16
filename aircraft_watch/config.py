"""Tunables for aircraft-watch.

Every setting can be overridden with an environment variable of the same
name (see docker-compose.yml), so changing one doesn't need a rebuild.
"""

import os
from pathlib import Path


def _env(name, default, cast=str):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return cast(raw)


# Tar1090 / readsb aircraft.json endpoint (the flights Pi).
TAR1090_URL = _env("TAR1090_URL", "http://192.168.1.7:8080/data/aircraft.json")

# How often to poll the feed.
POLL_INTERVAL_SECONDS = _env("POLL_INTERVAL_SECONDS", 30, int)

# Gap after which an aircraft that's dropped off the list is considered a
# closed session rather than still overhead (accounts for missed pings,
# not just genuine departure).
SESSION_GAP_SECONDS = _env("SESSION_GAP_SECONDS", 180, int)

# Below this altitude (ft), an aircraft with no recognised type is worth a
# look (glider, balloon, airship).
LOW_ALTITUDE_THRESHOLD_FT = _env("LOW_ALTITUDE_THRESHOLD_FT", 5000, int)

# dbFlags bitmask (readsb): military=1, interesting=2, PIA=4, LADD=8.
# These bypass the type-frequency baseline entirely (see WARMUP_DAYS
# below), so they are never "suppressed for lack of data". But they're not
# all equally interesting: LADD (business/private jets, e.g. Biggin Hill
# traffic) is the primary signal; military/interesting/PIA are secondary
# and repeat often enough (the same transiting C-17 several times a day)
# to be worth throttling. Cooldown of 0 means "always alert, no
# throttling"; anything above 0 is hours before the same hex can alert
# again in that category.
LADD_ALERT_COOLDOWN_HOURS = _env("LADD_ALERT_COOLDOWN_HOURS", 0, float)
OTHER_DBFLAGS_ALERT_COOLDOWN_HOURS = _env("OTHER_DBFLAGS_ALERT_COOLDOWN_HOURS", 24, float)

# Low-and-unidentified alerts repeat for the same aircraft (circuits,
# helicopters, signal drop-outs splitting one flight into sessions).
LOW_ALTITUDE_ALERT_COOLDOWN_HOURS = _env("LOW_ALTITUDE_ALERT_COOLDOWN_HOURS", 24, float)

# Which rule categories are worth a notification. Everything else still
# fires and is logged, it just doesn't notify. Categories: military,
# interesting, pia, ladd, rare_type, low_altitude. LADD is excluded by
# default: with Biggin Hill 6 miles away it is mostly business jets.
NOTIFY_CATEGORIES = set(
    c.strip() for c in _env("NOTIFY_CATEGORIES", "interesting,rare_type,low_altitude").split(",") if c.strip()
)

# Baseline-dependent rules (currently: rare-type-by-session-count) are
# suppressed for this many days after the watch first starts collecting
# data, since with an empty database EVERYTHING looks rare. dbFlags-based
# alerts are NOT baseline-dependent and fire from day one.
WARMUP_DAYS = _env("WARMUP_DAYS", 14, int)

# In the container this is bind-mounted (see docker-compose.yml) so the
# watch-started-at timestamp and accumulated baseline survive restarts
# and redeploys. DB_PATH always derives from DATA_DIR so a redeploy
# doesn't accidentally point at a fresh, empty database.
DATA_DIR = Path(_env("DATA_DIR", str(Path(__file__).resolve().parent.parent / "data")))
DB_PATH = DATA_DIR / "aircraft_watch.db"
