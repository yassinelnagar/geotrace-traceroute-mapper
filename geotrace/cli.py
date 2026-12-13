"""Command-line tool.

    geotrace google.com bbc.co.uk baidu.com -o routes.html --json routes.json --open
"""
from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from .analysis import run
from .cables import load_cables
from .mapper import build_map


def save_outputs(routes, source, output, json_path=None, color_by="route",
                 animate=True, cables=True, log=print):
    cable_data = load_cables(log) if cables else None
    m = build_map(routes, source, animate=animate, color_by=color_by, cables=cable_data)
    m.save(str(output))
    log(f"\n[+] Map saved to {Path(output).resolve()}")
    if json_path:
        Path(json_path).write_text(json.dumps(
            {"source": source, "routes": {t: [h.to_dict() for h in hs] for t, hs in routes.items()}},
            indent=2, ensure_ascii=False), encoding="utf-8")
        log(f"[+] Hop data saved to {json_path}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="geotrace", description="Traceroute + Geo-IP world map")
    p.add_argument("targets", nargs="+", help="hostnames or IPs to trace")
    p.add_argument("-o", "--output", default="geotrace_map.html", help="HTML map file")
    p.add_argument("--json", help="also save raw hop data as JSON")
    p.add_argument("-m", "--max-hops", type=int, default=30)
    p.add_argument("-t", "--timeout", type=float, default=2.0, help="seconds per probe")
    p.add_argument("--method", choices=["auto", "scapy", "system"], default="auto")
    p.add_argument("--protocol", choices=["icmp", "udp", "tcp"], default="icmp",
                   help="probe type for the Scapy back-end")
    p.add_argument("--runs", type=int, default=1,
                   help="trace each target N times to detect unstable (load-balanced) hops")
    p.add_argument("--providers", default="ip-api,ipinfo",
                   help="comma-separated Geo-IP providers to compare (first is primary): "
                        "ip-api, ipapi, ipinfo")
    p.add_argument("--api-key", help="API key for the primary provider (or set GEOIP_API_KEY)")
    p.add_argument("--color-by", choices=["route", "network"], default="route",
                   help="colour lines per target, or per network operator")
    p.add_argument("--no-cables", action="store_true", help="skip the submarine cable layer")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--no-rdns", action="store_true",
                   help="skip reverse DNS (disables router-name location hints)")
    p.add_argument("--no-source", action="store_true",
                   help="don't locate yourself (disables the speed-of-light check)")
    p.add_argument("--static-lines", action="store_true", help="plain lines, no animation")
    p.add_argument("--open", action="store_true", help="open the map in a browser")
    a = p.parse_args(argv)

    routes, source = run(a.targets, method=a.method, max_hops=a.max_hops, timeout=a.timeout,
                         protocol=a.protocol, runs=a.runs,
                         providers=[x.strip() for x in a.providers.split(",") if x.strip()],
                         api_key=a.api_key, use_cache=not a.no_cache, rdns=not a.no_rdns,
                         with_source=not a.no_source)
    if not routes:
        print("[!] No routes traced.")
        return 1
    save_outputs(routes, source, a.output, a.json, a.color_by, not a.static_lines, not a.no_cables)
    if a.open:
        webbrowser.open(Path(a.output).resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
