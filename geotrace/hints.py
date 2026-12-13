"""Router-name location hints.

Network operators usually put a location code in their router names, e.g.

    ae1-0.mrs20.sparkle.net        -> "mrs"  = Marseille
    lhr25s10-in-f14.1e100.net      -> "lhr"  = London (Google uses airport codes)
    be3.fra-ix.core1.telia.net     -> "fra"  = Frankfurt
    xe-0.milano1.mil.seabone.net   -> "milano" = Milan

The operator chose that name, so it is often more trustworthy than a Geo-IP
database (which records where the address block is *registered*). Codes are
ambiguous, so a hint is only accepted if it also passes the speed-of-light
check (see plausibility.py).
"""
from __future__ import annotations

import re
from typing import Optional

# code -> (city, lat, lon). IATA airport / metro codes and common spellings
# that operators use in router names.
LOCATIONS = {
    # Middle East & Africa
    "cai": ("Cairo", 30.04, 31.24), "cairo": ("Cairo", 30.04, 31.24),
    "alx": ("Alexandria", 31.20, 29.92), "hbe": ("Alexandria", 31.20, 29.92),
    "jed": ("Jeddah", 21.49, 39.19), "ruh": ("Riyadh", 24.71, 46.68),
    "dxb": ("Dubai", 25.20, 55.27), "dubai": ("Dubai", 25.20, 55.27),
    "fjr": ("Fujairah", 25.13, 56.33), "doh": ("Doha", 25.29, 51.53),
    "bah": ("Manama", 26.23, 50.59), "kwi": ("Kuwait City", 29.38, 47.99),
    "mct": ("Muscat", 23.59, 58.41), "amm": ("Amman", 31.95, 35.93),
    "tlv": ("Tel Aviv", 32.09, 34.78), "bey": ("Beirut", 33.89, 35.50),
    "jnb": ("Johannesburg", -26.20, 28.05), "cpt": ("Cape Town", -33.92, 18.42),
    "nbo": ("Nairobi", -1.29, 36.82), "mba": ("Mombasa", -4.04, 39.67),
    "los": ("Lagos", 6.52, 3.38), "acc": ("Accra", 5.60, -0.19),
    "dji": ("Djibouti", 11.59, 43.15), "cmn": ("Casablanca", 33.57, -7.59),
    "tun": ("Tunis", 36.81, 10.18), "alg": ("Algiers", 36.75, 3.06),
    # Europe
    "lon": ("London", 51.51, -0.13), "lhr": ("London", 51.51, -0.13),
    "london": ("London", 51.51, -0.13), "ldn": ("London", 51.51, -0.13),
    "lcy": ("London", 51.51, -0.13), "lgw": ("London", 51.51, -0.13),
    "man": ("Manchester", 53.48, -2.24), "dub": ("Dublin", 53.35, -6.26),
    "par": ("Paris", 48.86, 2.35), "paris": ("Paris", 48.86, 2.35),
    "cdg": ("Paris", 48.86, 2.35), "th2": ("Paris", 48.86, 2.35),
    "mrs": ("Marseille", 43.30, 5.37), "marseille": ("Marseille", 43.30, 5.37),
    "fra": ("Frankfurt", 50.11, 8.68), "frankfurt": ("Frankfurt", 50.11, 8.68),
    "ffm": ("Frankfurt", 50.11, 8.68), "muc": ("Munich", 48.14, 11.58),
    "ber": ("Berlin", 52.52, 13.40), "txl": ("Berlin", 52.52, 13.40),
    "ham": ("Hamburg", 53.55, 9.99), "dus": ("Düsseldorf", 51.23, 6.78),
    "str": ("Stuttgart", 48.78, 9.18),
    "ams": ("Amsterdam", 52.37, 4.90), "amsterdam": ("Amsterdam", 52.37, 4.90),
    "bru": ("Brussels", 50.85, 4.35), "zrh": ("Zurich", 47.38, 8.54),
    "gva": ("Geneva", 46.20, 6.14), "vie": ("Vienna", 48.21, 16.37),
    "mil": ("Milan", 45.46, 9.19), "mxp": ("Milan", 45.46, 9.19),
    "milano": ("Milan", 45.46, 9.19), "milan": ("Milan", 45.46, 9.19),
    "lin": ("Milan", 45.46, 9.19), "rom": ("Rome", 41.90, 12.50),
    "fco": ("Rome", 41.90, 12.50), "pmo": ("Palermo", 38.12, 13.36),
    "palermo": ("Palermo", 38.12, 13.36), "cta": ("Catania", 37.50, 15.09),
    "bari": ("Bari", 41.12, 16.87),
    "mad": ("Madrid", 40.42, -3.70), "madrid": ("Madrid", 40.42, -3.70),
    "bcn": ("Barcelona", 41.39, 2.17), "lis": ("Lisbon", 38.72, -9.14),
    "ath": ("Athens", 37.98, 23.73), "athens": ("Athens", 37.98, 23.73),
    "ist": ("Istanbul", 41.01, 28.98), "istanbul": ("Istanbul", 41.01, 28.98),
    "sof": ("Sofia", 42.70, 23.32), "otp": ("Bucharest", 44.43, 26.10),
    "buh": ("Bucharest", 44.43, 26.10), "bud": ("Budapest", 47.50, 19.04),
    "prg": ("Prague", 50.08, 14.44), "waw": ("Warsaw", 52.23, 21.01),
    "cph": ("Copenhagen", 55.68, 12.57), "osl": ("Oslo", 59.91, 10.75),
    "sto": ("Stockholm", 59.33, 18.07), "arn": ("Stockholm", 59.33, 18.07),
    "stockholm": ("Stockholm", 59.33, 18.07), "hel": ("Helsinki", 60.17, 24.94),
    "kbp": ("Kyiv", 50.45, 30.52), "iev": ("Kyiv", 50.45, 30.52),
    "mow": ("Moscow", 55.76, 37.62), "svo": ("Moscow", 55.76, 37.62),
    "moscow": ("Moscow", 55.76, 37.62),
    # Asia & Oceania
    "bom": ("Mumbai", 19.08, 72.88), "mumbai": ("Mumbai", 19.08, 72.88),
    "del": ("Delhi", 28.61, 77.21), "maa": ("Chennai", 13.08, 80.27),
    "chennai": ("Chennai", 13.08, 80.27), "blr": ("Bangalore", 12.97, 77.59),
    "khi": ("Karachi", 24.86, 67.01), "cmb": ("Colombo", 6.93, 79.86),
    "sin": ("Singapore", 1.35, 103.82), "sg": ("Singapore", 1.35, 103.82),
    "singapore": ("Singapore", 1.35, 103.82),
    "hkg": ("Hong Kong", 22.32, 114.17), "hk": ("Hong Kong", 22.32, 114.17),
    "hongkong": ("Hong Kong", 22.32, 114.17),
    "tyo": ("Tokyo", 35.68, 139.69), "nrt": ("Tokyo", 35.68, 139.69),
    "hnd": ("Tokyo", 35.68, 139.69), "tokyo": ("Tokyo", 35.68, 139.69),
    "osa": ("Osaka", 34.69, 135.50), "kix": ("Osaka", 34.69, 135.50),
    "osaka": ("Osaka", 34.69, 135.50),
    "icn": ("Seoul", 37.57, 126.98), "sel": ("Seoul", 37.57, 126.98),
    "tpe": ("Taipei", 25.03, 121.57), "pvg": ("Shanghai", 31.23, 121.47),
    "sha": ("Shanghai", 31.23, 121.47), "pek": ("Beijing", 39.90, 116.41),
    "bjs": ("Beijing", 39.90, 116.41), "can": ("Guangzhou", 23.13, 113.26),
    "szx": ("Shenzhen", 22.54, 114.06),
    "bkk": ("Bangkok", 13.76, 100.50), "kul": ("Kuala Lumpur", 3.14, 101.69),
    "cgk": ("Jakarta", -6.21, 106.85), "jkt": ("Jakarta", -6.21, 106.85),
    "mnl": ("Manila", 14.60, 120.98), "sgn": ("Ho Chi Minh City", 10.82, 106.63),
    "syd": ("Sydney", -33.87, 151.21), "sydney": ("Sydney", -33.87, 151.21),
    "mel": ("Melbourne", -37.81, 144.96), "per": ("Perth", -31.95, 115.86),
    "bne": ("Brisbane", -27.47, 153.03), "akl": ("Auckland", -36.85, 174.76),
    # Americas
    "nyc": ("New York", 40.71, -74.01), "jfk": ("New York", 40.71, -74.01),
    "lga": ("New York", 40.71, -74.01), "ewr": ("Newark", 40.74, -74.17),
    "newyork": ("New York", 40.71, -74.01),
    "iad": ("Ashburn", 39.04, -77.49), "ash": ("Ashburn", 39.04, -77.49),
    "was": ("Washington", 38.91, -77.04), "dca": ("Washington", 38.91, -77.04),
    "ashburn": ("Ashburn", 39.04, -77.49),
    "bos": ("Boston", 42.36, -71.06), "phl": ("Philadelphia", 39.95, -75.17),
    "atl": ("Atlanta", 33.75, -84.39), "mia": ("Miami", 25.76, -80.19),
    "chi": ("Chicago", 41.88, -87.63), "ord": ("Chicago", 41.88, -87.63),
    "chicago": ("Chicago", 41.88, -87.63), "dfw": ("Dallas", 32.78, -96.80),
    "dal": ("Dallas", 32.78, -96.80), "hou": ("Houston", 29.76, -95.37),
    "iah": ("Houston", 29.76, -95.37), "den": ("Denver", 39.74, -104.99),
    "phx": ("Phoenix", 33.45, -112.07), "lax": ("Los Angeles", 34.05, -118.24),
    "sjc": ("San Jose", 37.34, -121.89), "sfo": ("San Francisco", 37.77, -122.42),
    "pao": ("Palo Alto", 37.44, -122.14), "sea": ("Seattle", 47.61, -122.33),
    "seattle": ("Seattle", 47.61, -122.33),
    "yyz": ("Toronto", 43.65, -79.38), "tor": ("Toronto", 43.65, -79.38),
    "toronto": ("Toronto", 43.65, -79.38), "yul": ("Montreal", 45.50, -73.57),
    "mtl": ("Montreal", 45.50, -73.57), "yvr": ("Vancouver", 49.28, -123.12),
    "van": ("Vancouver", 49.28, -123.12),
    "mex": ("Mexico City", 19.43, -99.13), "qro": ("Querétaro", 20.59, -100.39),
    "gru": ("São Paulo", -23.55, -46.63), "sao": ("São Paulo", -23.55, -46.63),
    "spo": ("São Paulo", -23.55, -46.63), "saopaulo": ("São Paulo", -23.55, -46.63),
    "gig": ("Rio de Janeiro", -22.91, -43.17), "rio": ("Rio de Janeiro", -22.91, -43.17),
    "for": ("Fortaleza", -3.73, -38.53), "fortaleza": ("Fortaleza", -3.73, -38.53),
    "eze": ("Buenos Aires", -34.60, -58.38), "bue": ("Buenos Aires", -34.60, -58.38),
    "scl": ("Santiago", -33.45, -70.67), "bog": ("Bogotá", 4.71, -74.07),
    "lim": ("Lima", -12.05, -77.04),
}

CITY_COUNTRY = {
    "Cairo": "EG", "Alexandria": "EG", "Jeddah": "SA", "Riyadh": "SA", "Dubai": "AE",
    "Fujairah": "AE", "Doha": "QA", "Manama": "BH", "Kuwait City": "KW", "Muscat": "OM",
    "Amman": "JO", "Tel Aviv": "IL", "Beirut": "LB", "Johannesburg": "ZA", "Cape Town": "ZA",
    "Nairobi": "KE", "Mombasa": "KE", "Lagos": "NG", "Accra": "GH", "Djibouti": "DJ",
    "Casablanca": "MA", "Tunis": "TN", "Algiers": "DZ", "London": "GB", "Manchester": "GB",
    "Dublin": "IE", "Paris": "FR", "Marseille": "FR", "Frankfurt": "DE", "Munich": "DE",
    "Berlin": "DE", "Hamburg": "DE", "Düsseldorf": "DE", "Stuttgart": "DE", "Amsterdam": "NL",
    "Brussels": "BE", "Zurich": "CH", "Geneva": "CH", "Vienna": "AT", "Milan": "IT",
    "Rome": "IT", "Palermo": "IT", "Catania": "IT", "Bari": "IT", "Madrid": "ES",
    "Barcelona": "ES", "Lisbon": "PT", "Athens": "GR", "Istanbul": "TR", "Sofia": "BG",
    "Bucharest": "RO", "Budapest": "HU", "Prague": "CZ", "Warsaw": "PL", "Copenhagen": "DK",
    "Oslo": "NO", "Stockholm": "SE", "Helsinki": "FI", "Kyiv": "UA", "Moscow": "RU",
    "Mumbai": "IN", "Delhi": "IN", "Chennai": "IN", "Bangalore": "IN", "Karachi": "PK",
    "Colombo": "LK", "Singapore": "SG", "Hong Kong": "HK", "Tokyo": "JP", "Osaka": "JP",
    "Seoul": "KR", "Taipei": "TW", "Shanghai": "CN", "Beijing": "CN", "Guangzhou": "CN",
    "Shenzhen": "CN", "Bangkok": "TH", "Kuala Lumpur": "MY", "Jakarta": "ID", "Manila": "PH",
    "Ho Chi Minh City": "VN", "Sydney": "AU", "Melbourne": "AU", "Perth": "AU",
    "Brisbane": "AU", "Auckland": "NZ", "Toronto": "CA", "Montreal": "CA", "Vancouver": "CA",
    "Mexico City": "MX", "Querétaro": "MX", "São Paulo": "BR", "Rio de Janeiro": "BR",
    "Fortaleza": "BR", "Buenos Aires": "AR", "Santiago": "CL", "Bogotá": "CO", "Lima": "PE",
}

# Tokens that look like codes but are network jargon in router names
_STOP = {"for", "per", "man", "can", "sea", "rio", "van", "str", "dal",
         "was", "sha", "los", "lin"}
# ...accepted only when followed by digits ("sea1", "per2"), as operators name sites.

_SECOND_LEVEL = {"co", "com", "net", "ac", "edu", "gov", "org", "ne", "or"}


def _candidate_labels(hostname: str):
    labels = hostname.lower().rstrip(".").split(".")
    # drop the registered domain (e.g. "sparkle.net", "bbc.co.uk")
    cut = 2
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL:
        cut = 3
    return labels[:-cut] if len(labels) > cut else []


def parse_hostname(hostname: Optional[str]) -> Optional[dict]:
    """Return {"code", "city", "lat", "lon"} for the first location code found."""
    if not hostname:
        return None
    for label in _candidate_labels(hostname):
        for tok in re.split(r"[-_]", label):
            m = re.match(r"[a-z]+", tok)          # leading letters: "mrs20" -> "mrs"
            if not m:
                continue
            word = m.group(0)
            has_digits = len(word) < len(tok)
            if word not in LOCATIONS:
                continue
            if word in _STOP and not has_digits:  # "for", "per"... only as "per1"
                continue
            if len(word) == 2 and not has_digits:  # "hk"/"sg" only as "hk1"
                continue
            city, lat, lon = LOCATIONS[word]
            return {"code": word, "city": city, "lat": lat, "lon": lon,
                    "country_code": CITY_COUNTRY.get(city, "US")}
    return None
