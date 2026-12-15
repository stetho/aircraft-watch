"""Fetches and parses aircraft.json from a Tar1090/readsb endpoint."""

import requests


def fetch_aircraft(url: str, timeout: float = 10.0) -> list[dict]:
    """Returns the `aircraft` array from a Tar1090 aircraft.json response.

    Raises requests.RequestException on network failure. Callers should
    catch this and just skip the poll cycle rather than crash the loop.
    """
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    return payload.get("aircraft", [])
