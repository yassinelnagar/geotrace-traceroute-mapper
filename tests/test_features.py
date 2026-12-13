"""Tests for the accuracy, stability, map and web features (all offline)."""
import sys
from pathlib import Path
from unittest.mock import MagicMock

from geotrace import analysis, tracer
from geotrace.hints import parse_hostname
from geotrace.mapper import build_map
from geotrace.plausibility import check, haversine_km
from geotrace.tracer import Hop

CAIRO = {"lat": 30.04, "lon": 31.24}


def test_haversine_cairo_london():
    assert 3400 < haversine_km(30.04, 31.24, 51.51, -0.13) < 3600


def test_speed_of_light_check():
    vancouver = {"lat": 49.28, "lon": -123.12}
    ok, dist, limit = check(CAIRO, vancouver, 40)       # 40 ms -> at most 4,300 km
    assert ok is False and dist > 10000
    assert check(CAIRO, {"lat": 43.3, "lon": 5.37}, 40)[0] is True  # Marseille is fine
    assert check(None, vancouver, 40)[0] is None


def test_hostname_hints():
    assert parse_hostname("ae1-0.mrs20.sparkle.net")["city"] == "Marseille"
    assert parse_hostname("lhr25s10-in-f14.1e100.net")["city"] == "London"
    assert parse_hostname("host-41-33.tedata.net") is None
    assert parse_hostname("for.example.net") is None          # ambiguous word, no digits
    assert parse_hostname("www.example.co.uk") is None


class FakeLocator:
    def __init__(self, provider, answers):
        self.provider, self.answers = provider, answers

    def lookup_many(self, ips):
        return {ip: self.answers.get(ip) for ip in ips}


def test_locate_prefers_plausible_hint_and_flags_impossible():
    vancouver = {"lat": 49.28, "lon": -123.12, "city": "Vancouver", "country_code": "CA",
                 "asn": "AS1 Example"}
    hops = [Hop(1, "192.168.1.1", 1),
            Hop(2, "1.1.1.2", 35, hostname="ae1.mrs20.sparkle.net"),   # Geo-IP wrong, name right
            Hop(3, "1.1.1.3", 40)]                                       # Geo-IP impossible
    loc = FakeLocator("ip-api", {"1.1.1.2": vancouver, "1.1.1.3": vancouver})
    analysis.locate(hops, [loc], CAIRO)
    assert hops[1].loc_source == "hostname" and hops[1].geo["city"] == "Marseille"
    assert hops[1].plausible is True and hops[1].geo["asn"] == "AS1 Example"
    assert hops[2].plausible is False and hops[2].confidence == "low"
    assert hops[0].geo == {}


def test_locate_confidence_from_provider_agreement():
    a = {"lat": 48.86, "lon": 2.35, "city": "Paris", "country_code": "FR"}
    b = {"lat": 48.80, "lon": 2.30, "city": "Paris", "country_code": "FR"}
    hops = [Hop(1, "8.8.4.4", 60)]
    analysis.locate(hops, [FakeLocator("ip-api", {"8.8.4.4": a}),
                           FakeLocator("ipinfo", {"8.8.4.4": b})], CAIRO)
    assert hops[0].confidence == "high"


def test_route_stability(monkeypatch):
    runs = iter([
        [Hop(1, "10.0.0.1", 1), Hop(2, "2.2.2.2", 10), Hop(3, "3.3.3.3", 20, reached=True)],
        [Hop(1, "10.0.0.1", 1), Hop(2, "2.2.2.9", 12), Hop(3, "3.3.3.3", 21, reached=True)],
        [Hop(1, "10.0.0.1", 1), Hop(2, "2.2.2.2", 11), Hop(3, "3.3.3.3", 19, reached=True)],
    ])
    monkeypatch.setattr(tracer, "traceroute", lambda *a, **k: next(runs))
    hops = tracer.traceroute_multi("x", runs=3)
    assert hops[1].ip == "2.2.2.2" and hops[1].alternatives == ["2.2.2.9"]
    assert hops[1].stability == 0.67 and hops[1].rtt_ms == 10 and hops[2].reached


def _geo(lat, lon, city, cc, asn):
    return {"lat": lat, "lon": lon, "city": city, "country_code": cc, "asn": asn}


def test_map_features(tmp_path):
    hops = [Hop(1, "192.168.1.1", 1.0),
            Hop(2, "41.33.0.1", 10, geo=_geo(30.04, 31.24, "Cairo", "EG", "AS8452 TE Data"), confidence="high"),
            Hop(3, None),
            Hop(4, "80.81.192.1", 45, geo=_geo(43.3, 5.37, "Marseille", "FR", "AS6762 Sparkle"),
                loc_source="hostname", hint={"code": "mrs"}, confidence="medium",
                alternatives=["80.81.192.9"], stability=0.67),
            Hop(5, "9.9.9.9", 50, geo=_geo(49.28, -123.12, "Vancouver", "CA", "AS1 X"),
                plausible=False, max_km=5300, confidence="low"),
            Hop(6, "1.2.3.4", 70, reached=True, geo=_geo(51.5, -0.12, "London", "GB", "AS2818 BBC"))]
    cables = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "TestCable", "color": "#123456"},
         "geometry": {"type": "LineString", "coordinates": [[31, 31], [5, 43]]}}]}
    for mode in ("route", "network"):
        out = tmp_path / f"{mode}.html"
        build_map({"bbc.co.uk": hops}, dict(CAIRO, city="Cairo"), color_by=mode, cables=cables).save(str(out))
        text = out.read_text()
        assert "hidden hop" in text                  # honest gap
        assert "Impossible location" in text and "!5" in text
        assert "router name" in text and "TestCable" in text
        assert "Round-trip time per hop" in text and "Unstable" in text
    assert "Sparkle" in (tmp_path / "network.html").read_text()


def test_webapp(monkeypatch, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    monkeypatch.chdir(tmp_path)
    import webapp
    monkeypatch.setattr(webapp, "MAPS", tmp_path)
    fake_hops = [Hop(1, "1.2.3.4", 10, reached=True, geo=_geo(51.5, -0.12, "London", "GB", "AS1 X"))]
    monkeypatch.setattr(webapp, "run", lambda targets, **k: ({targets[0]: fake_hops}, None))
    monkeypatch.setattr("geotrace.cli.load_cables", lambda log=print: None)
    monkeypatch.setattr(webapp.threading, "Thread",
                        lambda target, args, daemon: MagicMock(start=lambda: target(*args)))
    c = webapp.app.test_client()
    assert b"GeoTrace" in c.get("/").data
    job = c.post("/trace", json={"targets": ["bbc.co.uk"]}).get_json()["job"]
    assert c.get(f"/status/{job}").get_json()["state"] == "done"
    assert c.get(f"/map/{job}").status_code == 200
