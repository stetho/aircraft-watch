# aircraft-watch

Alerts on uncommon aircraft seen overhead, using a local Tar1090/readsb feed
(`aircraft.json`). Sparked by the Goodyear Blimp (`r: BLMP`) flying over the
house.

> Rebuilt in Dec 2026 from the original build conversation after the
> proliant1 disk was wiped. Behaviour matches the original; the notebook
> and sample snapshot were not restored.

## The core problem

Logging "have I seen this registration before" doesn't work. Most traffic
overhead is one-off tail numbers on scheduled airline routes. Registration
recurrence is not a useful rarity signal for airliners.

Instead this tracks rarity at the **aircraft-type level** (`t`, e.g. `B38M`,
`A320`) and combines it with signals that are free in the data:

- **`dbFlags`**: readsb's own bitmask. `military = 1`, `interesting = 2`,
  `PIA = 4`, `LADD = 8`.
- **Type-frequency baseline**: after a couple of weeks, common airliner
  types have thousands of sessions; a blimp, glider or one-off GA type has
  almost none.
- **Altitude**: low and unidentified is more interesting than cruise traffic.

## How sightings are counted

Raw polling every 30s would massively over-count a single pass. `ingest.py`
collapses continuous appearances of the same `hex` into a **session**
(closed once the aircraft has been missing for `SESSION_GAP_SECONDS`), and
all rarity stats are computed against session counts, not raw pings.

## dbFlags alert throttling

LADD (business and private jets, the primary interest given Biggin Hill)
has **no cooldown**: it alerts every session. Military, interesting and PIA
have a **24h per-hex cooldown** (`OTHER_DBFLAGS_ALERT_COOLDOWN_HOURS`),
tracked in the `alert_log` table. Set either cooldown to `0` for no
throttling.

## Warm-up period

With an empty database every type looks rare. `WARMUP_DAYS` (default 14)
suppresses the rare-type rule for the first N days after the watch starts
collecting data, tracked via `meta.watch_started_at`. Suppressed reasons
are still printed as `(warmup, suppressed: ...)`. dbFlags alerts are not
baseline-dependent and fire from day one.

## Running it (Docker)

```
docker compose build
docker compose up -d
docker compose logs -f
```

**Back up `./data/aircraft_watch.db`.** The warm-up clock and the whole
type baseline live in that one file. Starting against an empty `./data/`
silently begins a fresh warm-up.

All settings in `aircraft_watch/config.py` can be overridden by environment
variables in `docker-compose.yml` without a rebuild.

`.github/workflows/build-and-push.yml` is a template for build, push to
registry.stetho.me, then a deploy webhook. The secret names are guesses.

## Smoke test without Docker

```
python -c "from aircraft_watch import poller, config; print(len(poller.fetch_aircraft(config.TAR1090_URL)), 'aircraft')"
python -m aircraft_watch.ingest 300
```

## Layout

```
aircraft-watch/
├── aircraft_watch/
│   ├── __init__.py
│   ├── config.py       # tunables, all env-overridable
│   ├── db.py           # schema, sessions, warm-up clock, alert cooldowns
│   ├── poller.py       # fetches aircraft.json
│   ├── ingest.py       # session-dedup core and polling loop
│   └── stats.py        # dbFlags decode, rarity and warm-up scoring
├── tests/
│   └── test_ingest.py
├── data/               # gitignored: sqlite db
├── .github/workflows/build-and-push.yml
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── requirements.txt
├── README.md
└── .gitignore
```

## Next steps

- [ ] Wire alerts to ntfy / Pushover / Home Assistant (currently log only)
- [ ] Tune altitude and rarity thresholds against real local traffic
