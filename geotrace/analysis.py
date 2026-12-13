"""The full pipeline: trace -> reverse DNS -> Geo-IP (several providers)
-> router-name hints -> speed-of-light check -> choose a location + confidence.

Shared by the command-line tool (cli.py) and the web interface (webapp.py).
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Tuple

import requests

from . import plausibility
from .geoip import GeoLocator
from .hints import parse_hostname
from .tracer import Hop, TracerouteError, traceroute_multi

AGREE_KM = 150      # sources this close are "the same place"
CLOSE_KM = 800


def my_public_location(locator: GeoLocator) -> Optional[dict]:
    """Geo-locate the machine running the trace (the start of every route)."""
    try:
        ip = requests.get("https://api.ipify.org", timeout=5).text.strip()
    except requests.RequestException:
        return None
    geo = locator.lookup_many([ip]).get(ip)
    if geo:
        geo = dict(geo, ip=ip)
    return geo


def _effective_rtts(hops: List[Hop]) -> List[Optional[float]]:
    """Every later hop is further along the same path, so its RTT is also an
    upper bound for this hop. Using the minimum gives a tighter, still-valid bound
    (and ignores routers that answer slowly because ICMP is low priority)."""
    out, best = [], None
    for h in reversed(hops):
        if h.rtt_ms is not None:
            best = h.rtt_ms if best is None else min(best, h.rtt_ms)
        out.append(best if h.rtt_ms is not None else None)
    return list(reversed(out))


def locate(hops: List[Hop], locators: Sequence[GeoLocator],
           source: Optional[dict]) -> List[Hop]:
    """Fill geo / hint / plausible / confidence for every hop, in place."""
    ips = [h.ip for h in hops if h.ip]
    per_provider = {loc.provider: loc.lookup_many(ips) for loc in locators}
    primary = locators[0].provider
    rtts = _effective_rtts(hops)

    for h, rtt in zip(hops, rtts):
        if not h.ip:
            continue
        h.geo_by_provider = {p: g for p, res in per_provider.items() if (g := res.get(h.ip))}
        h.hint = parse_hostname(h.hostname)
        h.max_km = plausibility.max_distance_km(rtt)

        # candidates in priority order: router name, primary provider, others
        candidates: List[Tuple[str, dict]] = []
        if h.hint:
            candidates.append(("hostname", h.hint))
        if primary in h.geo_by_provider:
            candidates.append((f"geoip:{primary}", h.geo_by_provider[primary]))
        candidates += [(f"geoip:{p}", g) for p, g in h.geo_by_provider.items() if p != primary]
        if not candidates:
            continue                                   # private / unknown

        chosen, ok = None, None
        for src, loc in candidates:
            ok, _, _ = plausibility.check(source, loc, rtt)
            if ok is not False:
                chosen = (src, loc)
                break
        if chosen is None:                             # nothing plausible
            chosen = next(((s, l) for s, l in candidates if s.startswith("geoip")), candidates[0])
            ok = False

        src, loc = chosen
        base = dict(h.geo_by_provider.get(primary) or next(iter(h.geo_by_provider.values()), {}))
        if src == "hostname":                          # keep ISP/ASN, replace the place
            base.update(lat=loc["lat"], lon=loc["lon"], city=loc["city"],
                        country=None, country_code=loc["country_code"])
        else:
            base = dict(loc)
        h.geo, h.loc_source, h.plausible = base, src, ok

        # confidence = how well the other sources agree with the choice
        # (sources the speed-of-light check already disproved don't get a vote)
        others = [l for s, l in candidates
                  if s != src and plausibility.check(source, l, rtt)[0] is not False]
        if ok is False:
            h.confidence = "low"
        elif not others:
            h.confidence = "medium"
        else:
            spread = max(plausibility.haversine_km(base["lat"], base["lon"], l["lat"], l["lon"])
                         for l in others)
            h.confidence = "high" if spread <= AGREE_KM else "medium" if spread <= CLOSE_KM else "low"
    return hops


def run(targets: Sequence[str], *, method="auto", max_hops=30, timeout=2.0,
        protocol="icmp", runs=1, providers=("ip-api", "ipinfo"), api_key=None,
        use_cache=True, rdns=True, with_source=True,
        log: Callable[[str], None] = print) -> Tuple[Dict[str, List[Hop]], Optional[dict]]:
    locators = [GeoLocator(p, api_key if i == 0 else None, use_cache=use_cache)
                for i, p in enumerate(providers)]
    source = my_public_location(locators[0]) if with_source else None
    if source:
        log(f"[*] You are at {source.get('city')}, {source.get('country')} ({source.get('ip')})")
    elif with_source:
        log("[!] Could not find your own location - speed-of-light check disabled")

    routes: Dict[str, List[Hop]] = {}
    for target in targets:
        log(f"[*] Tracing {target}" + (f" ({runs} runs)" if runs > 1 else "") + " ...")
        try:
            hops = traceroute_multi(target, runs=runs, method=method, max_hops=max_hops,
                                    timeout=timeout, protocol=protocol, resolve_names=rdns)
        except TracerouteError as e:
            log(f"[!] {target}: {e}")
            continue
        if not any(h.ip for h in hops):
            log(f"[!] {target}: no router answered. If you're on a VPN it may be dropping "
                "traceroute packets - disconnect it or try --protocol tcp (as admin).")
            continue
        locate(hops, locators, source)
        routes[target] = hops
        log(format_table(target, hops))
    return routes, source


def format_table(target: str, hops: List[Hop]) -> str:
    lines = [f"\nRoute to {target}",
             f"{'TTL':>3}  {'IP':<16} {'RTT':>8}  {'Location':<28} {'Conf':<6} Notes",
             "-" * 92]
    for h in hops:
        g = h.geo
        loc = ", ".join(x for x in (g.get("city"), g.get("country_code")) if x)
        if not loc:
            loc = "(private network)" if h.is_private else ("(no reply)" if not h.ip else "(unknown)")
        notes = []
        if h.loc_source == "hostname":
            notes.append(f"from router name '{h.hint['code']}'")
        if h.plausible is False:
            notes.append("IMPOSSIBLE for RTT")
        if h.alternatives:
            notes.append(f"unstable: also {', '.join(h.alternatives)}")
        rtt = f"{h.rtt_ms:.1f}ms" if h.rtt_ms is not None else "*"
        lines.append(f"{h.ttl:>3}  {h.ip or '*':<16} {rtt:>8}  {loc[:28]:<28} "
                     f"{(h.confidence or '-'):<6} {'; '.join(notes)}")
    return "\n".join(lines)
