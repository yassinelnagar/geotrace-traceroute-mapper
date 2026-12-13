# GeoTrace: Traceroute Geo-Mapper

GeoTrace runs a traceroute to one or more websites, finds where each router (hop) on the path is, and draws the routes on an interactive world map. It also checks how far each location can be trusted, because Geo-IP databases are often wrong about routers.

I built it as a course project for **Introduction to Computer Networks**.

![Routes from Cairo to six sites on four continents](docs/images/routes_direct.jpg)

*Routes from a home connection in Cairo to six university and media sites, traced directly (no VPN). This screenshot is from the first version of the tool; see [Results](#results).*

## Features

- **Custom traceroute with Scapy.** Sends ICMP, UDP or TCP probes with increasing TTL and records each hop's IP and round-trip time. If Scapy can't run (no Administrator rights or no Npcap), it falls back to the system `tracert` / `traceroute`.
- **Geo-IP lookup.** Queries ip-api.com (no key needed) and ipinfo.io for every public hop. Private addresses are never sent. Results are batched and cached on disk.
- **Speed-of-light check.** Flags locations that the hop's RTT makes physically impossible.
- **Router-name hints.** Reads city and airport codes from router names via reverse DNS (`mrs20` = Marseille, `lhr25` = London).
- **Confidence rating.** Each hop is rated high, medium or low, depending on how well the independent sources agree.
- **Interactive map (Folium / Leaflet.js):**
  - numbered markers coloured by latency, with honest grey dotted lines where hops are hidden
  - an optional submarine cable layer
  - an RTT-per-hop chart with the biggest jump labelled
  - colouring by network operator
- **Route stability.** `--runs N` traces each site several times and flags hops that answer from different routers (load balancing).
- **Three ways to run it:** a command-line tool, a six-site demo script, and a small Flask web interface.

## How it works

1. **Traceroute.** Every IP packet has a Time To Live (TTL) that each router lowers by 1. The router that brings it to 0 drops the packet and replies with an ICMP *Time Exceeded* message, revealing its address. Sending probes with TTL = 1, 2, 3, … reveals the path hop by hop. The trace ends when the destination replies with an ICMP *Echo Reply*, a *Port Unreachable* or a TCP SYN-ACK/RST.
2. **Reverse DNS.** Each hop's router name is looked up, in parallel.
3. **Geo-IP.** Every public IP is looked up with two providers.
4. **Router-name hints.** Location codes in the router name are matched against a table of 184 codes covering 116 cities.
5. **Speed-of-light check.** Light in fibre covers about 200 km per millisecond. A reply after *RTT* ms went out and back, so the router can be at most

   ```
   max distance ≈ RTT × 100 km  +  300 km (Geo-IP error margin)
   ```

   away from you. Each hop uses the smallest RTT of itself and all later hops, since later hops are further along the same path. Locations further away than this are impossible: they're shown as grey `!` markers and left out of the route line.
6. **Choose a location.** The first source that passes the check is used, in the order router name, ip-api, ipinfo. Confidence is *high* if the other plausible sources agree within 150 km, *medium* within 800 km or with a single source, and *low* otherwise.
7. **Map and JSON output.**

## Installation

Requires Python 3.8+ (developed and tested with Python 3.14 on Windows 11).

```bash
pip install -r requirements.txt
```

**Windows**
- Install [Npcap](https://npcap.com) with "WinPcap API-compatible mode" ticked. Scapy needs it.
- Run commands in an **Administrator** terminal. Without Administrator rights, GeoTrace falls back to `tracert`, which is slower.
- If `python` or `pip` isn't recognised, use the Python launcher instead: `py -m pip install -r requirements.txt`, `py -m geotrace …`.

**Linux / macOS**
- Run with `sudo` for Scapy, or install `traceroute` for the fallback (`sudo apt install traceroute`).

## Usage

```bash
# Trace one site and open the map
python -m geotrace www.bbc.co.uk --open

# Several sites on one map, coloured by network operator
python -m geotrace www.u-tokyo.ac.jp www.baidu.com --color-by network --open

# Trace three times to detect load-balanced hops
python -m geotrace www.bbc.co.uk --runs 3 --open

# Six-site world demo (writes demo_world_routes.html and demo_routes.json)
python demo.py

# Web interface at http://127.0.0.1:5000
python webapp.py
```

| Option | Default | Meaning |
|---|---|---|
| `-o`, `--output` | `geotrace_map.html` | HTML map file |
| `--json FILE` | – | Also save raw hop data as JSON |
| `--open` | off | Open the map in a browser |
| `-m`, `--max-hops` | 30 | Maximum TTL |
| `-t`, `--timeout` | 2 | Seconds to wait per probe |
| `--method` | `auto` | `scapy`, `system` or `auto` (Scapy with fallback) |
| `--protocol` | `icmp` | Scapy probe type: `icmp`, `udp` or `tcp` |
| `--runs` | 1 | Trace each target N times (stability check) |
| `--providers` | `ip-api,ipinfo` | Geo-IP providers to compare; the first is primary (`ip-api`, `ipapi`, `ipinfo`) |
| `--api-key` | – | Key for the primary provider (or set the `GEOIP_API_KEY` environment variable) |
| `--color-by` | `route` | Colour lines per site (`route`) or per operator (`network`) |
| `--no-cables` | off | Skip the submarine cable layer |
| `--no-rdns` | off | Skip reverse DNS (disables router-name hints) |
| `--no-source` | off | Don't locate yourself (disables the speed-of-light check) |
| `--static-lines` | off | Plain lines instead of animated ones |
| `--no-cache` | off | Ignore cached Geo-IP results |

API keys are never stored in the repository. Pass them with `--api-key` or the `GEOIP_API_KEY` environment variable.

An example of the output is in [`examples/simulated_map.html`](examples/simulated_map.html). It was generated from **simulated** hops, not a real trace, to show every map feature at once. Download it and open it in a browser, since GitHub doesn't render HTML files.

## Results

The traces below were run on 25–26 November 2026 from a home connection in Cairo, Egypt, on Windows 11. They were made with the **first version** of the tool, before the speed-of-light check, router-name hints, provider comparison and confidence ratings were added, so the locations are raw Geo-IP answers. The upgraded version was also run on the same setup, but no screenshots or data from those runs were saved.

Each of six sites was traced twice: directly and through a VPN. "Path" lists the countries of the hops that could be located, in order.

| Site | Direct: hops (located) | Direct: path | VPN: hops (located) | VPN: path |
|---|---|---|---|---|
| www.bbc.co.uk | 9 (4) | IT → FR | 5 (5) | CA → IT |
| www.uni-ulm.de | 19 (11) | IT → DE → GB | 11 (11) | CA → IT → SE → DE |
| www.u-tokyo.ac.jp | 13 (6) | FR → US → JP | 12 (8) | CA → IT → SG → HK → JP |
| www.baidu.com | 20 (7) | IT → HK → JP | 14 (7) | CA → IT → HK → JP |
| www.usp.br | 11 (1) | BR | 14 (10) | CA → IT → FR → US → BR |
| www.sydney.edu.au | 10 (2) | US → EG | 8 (4) | CA → IT |

![The same six routes traced through a VPN](docs/images/routes_vpn.jpg)

*The same six sites traced through a VPN (first version of the tool).*

**Findings**

1. **The first hops are invisible.** On every direct trace, hops 1 to about 5 couldn't be located. These are the home router and the ISP's internal routers, which use private addresses or don't reply.
2. **Traffic from Egypt exits to Southern Europe.** The first located hops were in Italy or France, consistent with Egypt's undersea cables landing in Sicily and Marseille.
3. **Two Asian sites, opposite directions.** UTokyo was reached westward via France and the US; Baidu eastward via Italy and Hong Kong.
4. **CDNs keep traffic local.** BBC ended in Europe, and Sydney University's destination was located in Egypt. The content comes from nearby copies, not from the UK or Australia.
5. **Geo-IP is sometimes physically impossible.** On the direct Sydney trace, hop 6 was placed in Vancouver with an RTT under 50 ms. Vancouver is about 10,800 km from Cairo, which needs at least ~108 ms round trip in fibre. Results like this one motivated the speed-of-light check.
6. **A VPN rewrites the picture.** With the VPN on, every route started at the VPN provider's network (located in Toronto, then Milan), hiding the path out of Egypt.
7. **Silent hops limit the map.** On the direct USP trace, 10 of 11 hops couldn't be located, so the first version drew a straight line from Cairo to São Paulo. The current version draws such stretches as grey dotted "hidden hops" lines instead.

## Project structure

```
geotrace-traceroute-mapper/
├── geotrace/
│   ├── tracer.py         # Scapy traceroute, tracert/traceroute fallback, multi-run merge, reverse DNS
│   ├── geoip.py          # ip-api / ipapi / ipinfo lookups, batching, back-off, disk cache
│   ├── hints.py          # location codes in router names
│   ├── plausibility.py   # speed-of-light check
│   ├── analysis.py       # full pipeline and confidence rating
│   ├── cables.py         # submarine cable layer (downloaded and cached at runtime)
│   ├── mapper.py         # Folium map, legend, RTT chart
│   ├── cli.py            # command-line interface
│   └── __main__.py       # enables `python -m geotrace`
├── tests/                # 13 offline tests (no network or admin rights needed)
├── examples/
│   └── simulated_map.html
├── docs/images/          # screenshots used in this README
├── webapp.py             # Flask web interface
├── demo.py               # six-site demo
├── requirements.txt
├── pyproject.toml
└── LICENSE
```

## Testing

```bash
python -m pytest -q
```

The tests mock the network and need no Administrator rights. They cover:
- the `traceroute` and `tracert` output parsers
- provider normalisation, private-IP filtering, batching and caching
- the speed-of-light check, router-name parsing, and location choice and confidence
- merging of multi-run traces
- map generation in both colour modes
- the web interface

## Known limitations

- **Geo-IP accuracy.** Databases record where an address block is *registered*, often the ISP's headquarters, not where the router is. The speed-of-light check only rejects impossible locations; a wrong city that's close enough still passes.
- **Anycast and CDNs.** One address can be served from many places, so the "destination" is often a nearby copy, not the origin server.
- **Silent and private hops.** Many routers ignore or rate-limit ICMP. `--protocol tcp` sometimes gets further.
- **VPNs** hide every router between you and the VPN server, and some drop traceroute probes entirely.
- **Load balancing (ECMP).** Probes can take different paths within one trace. A Paris-traceroute approach with fixed flow identifiers would avoid this; `--runs` only detects it.
- **Router-name codes can be ambiguous.** A hint is only accepted when it passes the speed-of-light check.
- **IPv4 only.**
- **Free API tiers.** ip-api.com's free tier is HTTP-only and limited to 45 requests per minute (15 for batches). The disk cache keeps repeated runs cheap.
- **Speed.** The `tracert` fallback is slow: the six-site demo can take 10–15 minutes without Scapy.

## Acknowledgements

Libraries:
- [Scapy](https://scapy.net/): packet crafting for the custom traceroute
- [Folium](https://python-visualization.github.io/folium/) and [Leaflet.js](https://leafletjs.com/): the interactive map
- [Requests](https://requests.readthedocs.io/): HTTP requests to the Geo-IP services
- [Flask](https://flask.palletsprojects.com/): the web interface
- [pytest](https://pytest.org/): the test suite

Data and services:
- [ip-api.com](https://ip-api.com/), [ipinfo.io](https://ipinfo.io/) and [ipapi.co](https://ipapi.co/): IP geolocation
- [ipify](https://www.ipify.org/): finding your own public IP
- [TeleGeography Submarine Cable Map](https://www.submarinecablemap.com/): undersea cable routes, downloaded at runtime and not redistributed here
- [Esri](https://www.esri.com/): basemap tiles

Please check each service's terms before heavy or commercial use.

## License

[MIT](LICENSE) © 2026 Yassin Waleed Metwaly
