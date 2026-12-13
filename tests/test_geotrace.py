"""Offline tests - no network or root needed.  Run:  pytest -q"""
from unittest.mock import MagicMock

from geotrace.geoip import GeoLocator, _normalise
from geotrace.mapper import build_map
from geotrace.tracer import Hop, parse_unix_output, parse_windows_output

UNIX = """traceroute to 142.250.185.78 (142.250.185.78), 30 hops max, 60 byte packets
 1  192.168.1.1  1.234 ms
 2  *
 3  41.33.0.1  9.80 ms
 4  142.250.185.78  52.1 ms
"""

WIN = """
Tracing route to 142.250.185.78 over a maximum of 30 hops

  1    <1 ms    <1 ms    <1 ms  192.168.1.1
  2     *        *        *     Request timed out.
  3    10 ms     9 ms    11 ms  41.33.0.1
  4    52 ms    51 ms    53 ms  142.250.185.78

Trace complete.
"""


def test_parse_unix():
    hops = parse_unix_output(UNIX)
    assert [h.ip for h in hops] == ["192.168.1.1", None, "41.33.0.1", "142.250.185.78"]
    assert hops[0].rtt_ms == 1.234 and hops[0].is_private


def test_parse_windows():
    hops = parse_windows_output(WIN)
    assert [h.ip for h in hops] == ["192.168.1.1", None, "41.33.0.1", "142.250.185.78"]
    assert hops[2].rtt_ms == 9


def test_normalise_providers():
    a = _normalise("ip-api", {"status": "success", "lat": 30.0, "lon": 31.2, "city": "Cairo",
                              "country": "Egypt", "countryCode": "EG", "as": "AS8452"})
    b = _normalise("ipapi", {"latitude": 30.0, "longitude": 31.2, "city": "Cairo",
                             "country_name": "Egypt", "country_code": "EG", "asn": "AS8452"})
    c = _normalise("ipinfo", {"loc": "30.0,31.2", "city": "Cairo", "country": "EG",
                              "org": "AS8452 TE Data"})
    assert a["lat"] == b["lat"] == c["lat"] == 30.0
    assert _normalise("ip-api", {"status": "fail"}) is None


def test_private_ips_not_sent_and_batch(tmp_path, monkeypatch):
    monkeypatch.setattr("geotrace.geoip.CACHE_FILE", tmp_path / "c.json")
    session = MagicMock()
    session.post.return_value.json.return_value = [
        {"status": "success", "query": "41.33.0.1", "lat": 30.0, "lon": 31.2,
         "city": "Cairo", "country": "Egypt", "countryCode": "EG"}]
    loc = GeoLocator(session=session)
    hops = [Hop(1, "192.168.1.1"), Hop(2, None), Hop(3, "41.33.0.1")]
    loc.locate_hops(hops)
    sent = session.post.call_args.kwargs["json"]
    assert sent == ["41.33.0.1"]                 # private IP never left the machine
    assert hops[2].geo["city"] == "Cairo" and hops[0].geo == {}
    # second call is served from cache (keys are per provider)
    GeoLocator(session=session).lookup_many(["41.33.0.1"])
    assert session.post.call_count == 1


def test_build_map(tmp_path):
    hops = [Hop(1, "192.168.1.1", 1.0),
            Hop(2, "41.33.0.1", 10, geo={"lat": 30.04, "lon": 31.24, "city": "Cairo", "country": "Egypt", "country_code": "EG"}),
            Hop(3, "41.33.0.2", 12, geo={"lat": 30.04, "lon": 31.24, "city": "Cairo", "country": "Egypt", "country_code": "EG"}),
            Hop(4, "80.81.192.1", 60, geo={"lat": 50.11, "lon": 8.68, "city": "Frankfurt", "country": "Germany", "country_code": "DE"}),
            Hop(5, "1.2.3.4", 70, reached=True, geo={"lat": 51.5, "lon": -0.12, "city": "London", "country": "UK", "country_code": "GB"})]
    m = build_map({"example.co.uk": hops}, {"lat": 30.0, "lon": 31.2})
    out = tmp_path / "m.html"
    m.save(str(out))
    text = out.read_text()
    assert "Frankfurt" in text and "DESTINATION" in text and "2-3" in text
