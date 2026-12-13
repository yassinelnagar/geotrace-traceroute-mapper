"""Speed-of-light sanity check for Geo-IP results.

Light in optical fibre travels at about 2/3 of c, i.e. ~200 km per millisecond.
A reply that comes back after RTT ms has travelled out *and* back, so the router
can be at most  RTT/2 * 200 = RTT * 100 km  away from us (straight line).
Real cables never run straight and routers add processing delay, so this is a
generous upper bound: if Geo-IP puts a hop further away than that, the Geo-IP
location is physically impossible.
"""
from __future__ import annotations

import math
from typing import Optional

KM_PER_MS_RTT = 100.0      # (200 km/ms in fibre) / 2 for the round trip
SLACK_KM = 300.0           # Geo-IP is city-level at best; also covers our own location error


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def max_distance_km(rtt_ms: Optional[float]) -> Optional[float]:
    if rtt_ms is None:
        return None
    return max(rtt_ms, 1.0) * KM_PER_MS_RTT + SLACK_KM


def check(source: Optional[dict], loc: Optional[dict], rtt_ms: Optional[float]):
    """Return (plausible, distance_km, max_km). plausible is None when unknown."""
    if not source or not loc or source.get("lat") is None or loc.get("lat") is None:
        return None, None, None
    dist = haversine_km(source["lat"], source["lon"], loc["lat"], loc["lon"])
    limit = max_distance_km(rtt_ms)
    if limit is None:
        return None, dist, None
    return dist <= limit, dist, limit
