"""Look up the latitude/longitude of every hop.

Providers (pick with ``provider=``):

* ``ip-api``  - http://ip-api.com  free, no key, batch endpoint (100 IPs/request,
                 15 batch requests/min). Default.
* ``ipapi``   - https://ipapi.co   free tier ~1000 req/day; optional API key.
* ``ipinfo``  - https://ipinfo.io  free token (50k req/month).

Results are cached on disk (``.geoip_cache.json``) so repeated traces don't
burn your quota. Private / reserved addresses are never sent to the API.
"""
from __future__ import annotations

import ipaddress
import json
import os
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import requests

from .tracer import Hop

CACHE_FILE = Path(os.environ.get("GEOTRACE_CACHE", ".geoip_cache.json"))
FIELDS = "status,message,country,countryCode,regionName,city,lat,lon,isp,org,as,query"


def _is_public(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return not (a.is_private or a.is_loopback or a.is_link_local
                or a.is_reserved or a.is_multicast)


def _normalise(provider: str, raw: dict) -> Optional[dict]:
    """Convert each provider's JSON into one common shape."""
    if provider == "ip-api":
        if raw.get("status") != "success":
            return None
        return {"lat": raw["lat"], "lon": raw["lon"], "city": raw.get("city"),
                "region": raw.get("regionName"), "country": raw.get("country"),
                "country_code": raw.get("countryCode"), "isp": raw.get("isp"),
                "org": raw.get("org"), "asn": raw.get("as")}
    if provider == "ipapi":
        if raw.get("error") or raw.get("latitude") is None:
            return None
        return {"lat": raw["latitude"], "lon": raw["longitude"], "city": raw.get("city"),
                "region": raw.get("region"), "country": raw.get("country_name"),
                "country_code": raw.get("country_code"), "isp": raw.get("org"),
                "org": raw.get("org"), "asn": raw.get("asn")}
    if provider == "ipinfo":
        if "loc" not in raw:
            return None
        lat, lon = map(float, raw["loc"].split(","))
        return {"lat": lat, "lon": lon, "city": raw.get("city"), "region": raw.get("region"),
                "country": raw.get("country"), "country_code": raw.get("country"),
                "isp": raw.get("org"), "org": raw.get("org"), "asn": raw.get("org", "").split(" ")[0]}
    raise ValueError(f"Unknown provider {provider!r}")


class GeoLocator:
    def __init__(self, provider: str = "ip-api", api_key: Optional[str] = None,
                 use_cache: bool = True, session: Optional[requests.Session] = None,
                 timeout: float = 5.0):
        self.provider = provider
        self.api_key = api_key or os.environ.get("GEOIP_API_KEY")
        self.use_cache = use_cache
        self.http = session or requests.Session()
        self.timeout = timeout
        self.cache: Dict[str, dict] = self._load_cache() if use_cache else {}

    # ---------------- cache ----------------
    def _load_cache(self) -> Dict[str, dict]:
        try:
            return json.loads(CACHE_FILE.read_text())
        except (OSError, ValueError):
            return {}

    def _save_cache(self) -> None:
        if self.use_cache:
            try:
                merged = self._load_cache()       # other locators may have written too
                merged.update(self.cache)
                self.cache = merged
                CACHE_FILE.write_text(json.dumps(merged, indent=1))
            except OSError:
                pass

    # ---------------- API calls ----------------
    def _get(self, url: str, params: dict = None) -> dict:
        for attempt in range(3):
            r = self.http.get(url, params=params, timeout=self.timeout)
            if r.status_code == 429:               # rate limited -> back off
                time.sleep(2 ** attempt * 2)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError("Geo-IP API rate limit exceeded")

    def _lookup_single(self, ip: str) -> Optional[dict]:
        if self.provider == "ip-api":
            raw = self._get(f"http://ip-api.com/json/{ip}", {"fields": FIELDS})
        elif self.provider == "ipapi":
            raw = self._get(f"https://ipapi.co/{ip}/json/",
                            {"key": self.api_key} if self.api_key else None)
        elif self.provider == "ipinfo":
            raw = self._get(f"https://ipinfo.io/{ip}/json",
                            {"token": self.api_key} if self.api_key else None)
        else:
            raise ValueError(self.provider)
        return _normalise(self.provider, raw)

    def _lookup_batch_ipapi_com(self, ips: List[str]) -> Dict[str, Optional[dict]]:
        out = {}
        for i in range(0, len(ips), 100):
            chunk = ips[i:i + 100]
            r = self.http.post("http://ip-api.com/batch", params={"fields": FIELDS},
                               json=chunk, timeout=self.timeout)
            r.raise_for_status()
            for raw in r.json():
                out[raw.get("query")] = _normalise("ip-api", raw)
        return out

    def lookup_many(self, ips: Iterable[str]) -> Dict[str, Optional[dict]]:
        """Return {ip: geo-dict or None}. Private IPs map to None."""
        results: Dict[str, Optional[dict]] = {}
        todo = []
        for ip in dict.fromkeys(ips):              # unique, order kept
            if not ip or not _is_public(ip):
                results[ip] = None
            elif f"{self.provider}|{ip}" in self.cache:
                results[ip] = self.cache[f"{self.provider}|{ip}"]
            else:
                todo.append(ip)

        if todo:
            try:
                if self.provider == "ip-api":
                    fetched = self._lookup_batch_ipapi_com(todo)
                else:
                    fetched = {}
                    for ip in todo:
                        fetched[ip] = self._lookup_single(ip)
                        time.sleep(0.2)            # be polite to free tiers
            except (requests.RequestException, RuntimeError) as e:
                print(f"[!] Geo-IP lookup failed: {e}")
                fetched = {ip: None for ip in todo}
            for ip, geo in fetched.items():
                results[ip] = geo
                if geo:
                    self.cache[f"{self.provider}|{ip}"] = geo
            self._save_cache()
        return results

    def locate_hops(self, hops: List[Hop]) -> List[Hop]:
        """Loop through the hops and attach geo data to each one in place."""
        geo = self.lookup_many(h.ip for h in hops if h.ip)
        for h in hops:
            h.geo = (geo.get(h.ip) or {}) if h.ip else {}
        return hops
