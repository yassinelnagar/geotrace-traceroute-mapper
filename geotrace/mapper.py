"""Draw routes on an interactive Folium map.

* numbered marker per located hop, coloured by latency, outline by confidence
* hops whose Geo-IP location is physically impossible get a grey "!" marker
  and are left out of the route line
* gaps are honest: stretches with hidden hops are grey dotted lines
  ("3 hidden hops") instead of a solid line that pretends to know the path
* optional colouring by network operator, to show hand-offs between ISPs
* submarine cable layer (TeleGeography)
* RTT-per-hop chart, where big jumps usually mean an ocean crossing
"""
from __future__ import annotations

import html
from collections import OrderedDict
from typing import Dict, List, Optional

import folium
from folium.plugins import AntPath, Fullscreen

from .plausibility import haversine_km
from .tracer import Hop

# Validated categorical palette, fixed order (never cycled)
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
OTHER = "#8a8a8a"
HIDDEN = "#9a9a9a"
LAT_GOOD, LAT_MID, LAT_BAD, LAT_NONE = "#1f9d3a", "#e08a00", "#d33a2c", "#8a8a8a"

ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/{}/MapServer/tile/{{z}}/{{y}}/{{x}}"


def _esc(x) -> str:
    return html.escape(str(x)) if x is not None else ""


def _latency_colour(rtt):
    if rtt is None:
        return LAT_NONE
    return LAT_GOOD if rtt < 50 else LAT_MID if rtt < 150 else LAT_BAD


def network_name(h: Hop) -> Optional[str]:
    asn = (h.geo or {}).get("asn") or (h.geo or {}).get("isp")
    if not asn:
        return None
    parts = str(asn).split(" ", 1)
    name = parts[1] if len(parts) == 2 and parts[0].upper().startswith("AS") else asn
    return name[:28]


def _hop_html(h: Hop, source: Optional[dict]) -> str:
    g = h.geo or {}
    place = ", ".join(x for x in (g.get("city"), g.get("country") or g.get("country_code")) if x) or "unknown"
    rows = [f"<b>Hop {h.ttl}</b> &nbsp;{_esc(h.ip or '*')}",
            _esc(place),
            f"<small>{_esc(g.get('asn') or g.get('isp') or '')}</small>",
            f"RTT: {h.rtt_ms:.1f} ms" if h.rtt_ms is not None else "RTT: -"]
    if h.hostname:
        rows.append(f"<small><code>{_esc(h.hostname)}</code></small>")
    if h.confidence:
        rows.append(f"Confidence: <b>{_esc(h.confidence)}</b>")
    if h.loc_source == "hostname" and h.hint:
        rows.append(f"<small>Location from router name code <b>{_esc(h.hint['code'])}</b></small>")
    # what each provider said
    if h.geo_by_provider:
        provs = "; ".join(f"{_esc(p)}: {_esc(v.get('city') or '?')}" for p, v in h.geo_by_provider.items())
        rows.append(f"<small>Geo-IP: {provs}</small>")
    if h.plausible is False and source and g.get("lat") is not None:
        d = haversine_km(source["lat"], source["lon"], g["lat"], g["lon"])
        rows.append(f"<span style='color:{LAT_BAD}'><b>&#9888; Impossible location</b></span><br>"
                    f"<small>{d:,.0f} km away, but an RTT of {h.rtt_ms or 0:.0f} ms allows at most "
                    f"{h.max_km or 0:,.0f} km at the speed of light in fibre.</small>")
    if h.alternatives:
        rows.append(f"<small>Unstable: other runs reached {_esc(', '.join(h.alternatives))}"
                    f" (seen in {int((h.stability or 0) * 100)}% of runs)</small>")
    return "<br>".join(r for r in rows if r)


def _icon(label: str, fill: str, border: str = "#fff", dashed=False, ring=None) -> folium.DivIcon:
    style = "dashed" if dashed else "solid"
    shadow = f"0 0 0 2px {ring}," if ring else ""
    return folium.DivIcon(
        icon_size=(28, 28), icon_anchor=(14, 14),
        html=(f'<div style="background:{fill};color:#fff;border:2px {style} {border};'
              f'border-radius:50%;width:28px;height:28px;line-height:24px;text-align:center;'
              f'font:bold 10px sans-serif;box-shadow:{shadow}0 0 4px rgba(0,0,0,.45)">{label}</div>'))


def _latency_chart(routes: Dict[str, List[Hop]], colours: Dict[str, str]) -> str:
    """Inline SVG: RTT (y) per hop number (x), one line per route."""
    W, H, L, R, T, B = 360, 196, 40, 12, 20, 28
    pts = {t: [(h.ttl, h.rtt_ms) for h in hops if h.rtt_ms is not None] for t, hops in routes.items()}
    all_x = [x for p in pts.values() for x, _ in p]
    all_y = [y for p in pts.values() for _, y in p]
    if not all_x:
        return ""
    xmax = max(all_x)
    step = 50 if max(all_y) <= 300 else 100
    ymax = max(step, ((int(max(all_y)) // step) + 1) * step)
    sx = lambda x: L + (x - 1) / max(1, xmax - 1) * (W - L - R)
    sy = lambda y: T + (1 - y / ymax) * (H - T - B)
    out = [f'<svg width="{W}" height="{H}" role="img" aria-label="Round-trip time per hop" '
           f'style="font:10px sans-serif">']
    for v in range(0, ymax + 1, step):
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{sy(v):.1f}" y2="{sy(v):.1f}" stroke="#e6e6e6"/>'
                   f'<text x="{L - 5}" y="{sy(v) + 3:.1f}" text-anchor="end" fill="#6b6b6b">{v}</text>')
    for x in range(1, xmax + 1, max(1, xmax // 8)):
        out.append(f'<text x="{sx(x):.1f}" y="{H - 12}" text-anchor="middle" fill="#6b6b6b">{x}</text>')
    out.append(f'<text x="{(L + W - R) / 2}" y="{H - 1}" text-anchor="middle" fill="#6b6b6b">hop number</text>'
               f'<text x="{L - 5}" y="9" text-anchor="end" fill="#6b6b6b">ms</text>')
    for t, p in pts.items():
        if not p:
            continue
        c = colours[t]
        d = " ".join(f"{'M' if i == 0 else 'L'}{sx(x):.1f},{sy(y):.1f}" for i, (x, y) in enumerate(p))
        out.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round"/>')
        for x, y in p:
            out.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4" fill="{c}" stroke="#fff" '
                       f'stroke-width="2"><title>{_esc(t)} - hop {x}: {y:.1f} ms</title></circle>')
        # annotate the biggest jump (usually an ocean crossing)
        jumps = [(p[i + 1][1] - p[i][1], p[i + 1]) for i in range(len(p) - 1)]
        if jumps:
            dj, (jx, jy) = max(jumps)
            if dj >= 40:
                out.append(f'<text x="{sx(jx) + 6:.1f}" y="{sy(jy) + 3:.1f}" fill="#333">+{dj:.0f}</text>')
    out.append("</svg>")
    return "".join(out)


def _route_stats(target: str, hops: List[Hop]) -> dict:
    located = [h for h in hops if h.geo.get("lat") is not None and h.plausible is not False]
    impossible = [h for h in hops if h.plausible is False]
    hidden = [h for h in hops if h.geo.get("lat") is None]
    countries = list(OrderedDict.fromkeys(h.geo.get("country_code") for h in located if h.geo.get("country_code")))
    nets = []
    for h in located:
        n = network_name(h)
        if n and (not nets or nets[-1] != n):
            nets.append(n)
    rt = [(h.ttl, h.rtt_ms) for h in hops if h.rtt_ms is not None]
    jump = max(((rt[i + 1][1] - rt[i][1], rt[i][0], rt[i + 1][0]) for i in range(len(rt) - 1)), default=None)
    return dict(located=located, impossible=impossible, hidden=hidden, countries=countries,
                networks=nets, jump=jump, unstable=[h for h in hops if h.alternatives],
                from_names=[h for h in located if h.loc_source == "hostname"])


def build_map(routes: Dict[str, List[Hop]], source_geo: Optional[dict] = None,
              animate: bool = True, color_by: str = "route",
              cables: Optional[dict] = None) -> folium.Map:
    """routes: {target: [Hop, ...]} - one or many traces on one map.
    color_by: "route" (one colour per target) or "network" (one per operator)."""
    m = folium.Map(location=[25, 10], zoom_start=2, tiles=None, world_copy_jump=True)
    folium.TileLayer(ESRI.format("World_Street_Map"), attr="Tiles &copy; Esri", name="Street map").add_to(m)
    folium.TileLayer(ESRI.format("Canvas/World_Light_Gray_Base"), attr="Tiles &copy; Esri",
                     name="Light grey (best with cables)", show=False).add_to(m)
    folium.TileLayer(ESRI.format("World_Imagery"), attr="Tiles &copy; Esri", name="Satellite",
                     show=False).add_to(m)
    Fullscreen().add_to(m)

    if cables and cables.get("features"):
        folium.GeoJson(
            cables, name="Submarine cables",
            style_function=lambda f: {"color": f["properties"].get("color", "#3c78d8"),
                                      "weight": 1.3, "opacity": 0.55},
            highlight_function=lambda f: {"weight": 4, "opacity": 1},
            tooltip=folium.GeoJsonTooltip(fields=["name"], labels=False),
        ).add_to(m)

    route_colour = {t: (PALETTE[i] if i < len(PALETTE) else OTHER) for i, t in enumerate(routes)}
    net_colour: "OrderedDict[str, str]" = OrderedDict()
    if color_by == "network":
        for hops in routes.values():
            for h in hops:
                n = network_name(h)
                if n and n not in net_colour:
                    net_colour[n] = PALETTE[len(net_colour)] if len(net_colour) < len(PALETTE) else OTHER

    all_points, legend_rows = [], []
    src_pt = (source_geo["lat"], source_geo["lon"]) if source_geo and source_geo.get("lat") is not None else None
    if src_pt:
        folium.Marker(src_pt, tooltip=f"You ({_esc(source_geo.get('city'))})",
                      icon=folium.Icon(color="blue", icon="home")).add_to(m)
        all_points.append(src_pt)

    for target, hops in routes.items():
        colour = route_colour[target]
        layer = folium.FeatureGroup(name=f"Route to {target}", show=True)

        # ---- walk the hops: build groups (same place) and honest segments ----
        groups: "OrderedDict[tuple, List[Hop]]" = OrderedDict()
        segments = []                   # (from_pt, to_pt, hidden_count, end_hop)
        last_pt, hidden = src_pt, 0
        for h in hops:
            g = h.geo
            if g.get("lat") is None or h.plausible is False:
                hidden += 1
                continue
            key = (round(g["lat"], 3), round(g["lon"], 3))
            groups.setdefault(key, []).append(h)
            if key != last_pt:
                if last_pt is not None:
                    segments.append((last_pt, key, hidden, h))
                last_pt = key
            hidden = 0
            all_points.append(key)

        for a, b, n_hidden, end_hop in segments:
            if n_hidden:
                folium.PolyLine([a, b], color=HIDDEN, weight=2.5, dash_array="2 7", opacity=0.9,
                                tooltip=f"{n_hidden} hidden hop{'s' if n_hidden > 1 else ''} "
                                        f"(private, silent or impossible location) - real path unknown"
                                ).add_to(layer)
                continue
            c = colour
            tip = f"Route to {target}"
            if color_by == "network":
                n = network_name(end_hop)
                c = net_colour.get(n, OTHER)
                tip = f"{target}: {n or 'unknown network'}"
            if animate:
                AntPath([a, b], color=c, weight=3.5, delay=900, tooltip=tip).add_to(layer)
            else:
                folium.PolyLine([a, b], color=c, weight=3.5, tooltip=tip).add_to(layer)

        # ---- markers ----
        for (lat, lon), group in groups.items():
            last = group[-1]
            label = str(group[0].ttl) if len(group) == 1 else f"{group[0].ttl}-{group[-1].ttl}"
            popup = "<hr style='margin:4px 0'>".join(_hop_html(h, source_geo) for h in group)
            if any(h.reached for h in group):
                popup = f"<b>DESTINATION: {_esc(target)}</b><br>" + popup
                folium.Marker([lat, lon], popup=folium.Popup(popup, max_width=320),
                              tooltip=f"{target} (destination)",
                              icon=folium.Icon(color="black", icon="flag")).add_to(layer)
                continue
            conf = last.confidence
            name_tag = " (from router name)" if last.loc_source == "hostname" else ""
            if last.loc_source == "hostname":
                label += "&#8902;"
            folium.Marker(
                [lat, lon], popup=folium.Popup(popup, max_width=320),
                tooltip=f"Hop {label.replace('&#8902;', '')} - {last.geo.get('city') or last.ip}{name_tag}"
                        f" - confidence {conf or '?'}",
                icon=_icon(label, _latency_colour(last.rtt_ms),
                           border="#fff" if conf != "low" else "#222", dashed=(conf == "low"),
                           ring=colour)).add_to(layer)

        # impossible hops: shown where Geo-IP claims, but clearly marked and not joined
        for h in hops:
            if h.plausible is False and h.geo.get("lat") is not None:
                folium.Marker([h.geo["lat"], h.geo["lon"]],
                              popup=folium.Popup(_hop_html(h, source_geo), max_width=320),
                              tooltip=f"Hop {h.ttl}: Geo-IP says {h.geo.get('city')}, "
                                      f"but that's impossible for {h.rtt_ms or 0:.0f} ms",
                              icon=_icon(f"!{h.ttl}", "#bdbdbd", border="#555", dashed=True)
                              ).add_to(layer)
        layer.add_to(m)

        # ---- legend text ----
        st = _route_stats(target, hops)
        bits = [f"{len(hops)} hops: {len(st['located'])} mapped, {len(st['hidden'])} hidden"]
        if st["countries"]:
            bits.append(" &rarr; ".join(st["countries"]))
        if st["networks"]:
            bits.append("Networks: " + " &rarr; ".join(_esc(n) for n in st["networks"]))
        if st["jump"] and st["jump"][0] >= 40:
            bits.append(f"Biggest jump: hop {st['jump'][1]}&rarr;{st['jump'][2]} +{st['jump'][0]:.0f} ms")
        if st["impossible"]:
            bits.append(f"&#9888; impossible Geo-IP: hop {', '.join(str(h.ttl) for h in st['impossible'])}")
        if st["from_names"]:
            bits.append(f"Placed by router name: hop {', '.join(str(h.ttl) for h in st['from_names'])}")
        if st["unstable"]:
            bits.append(f"Unstable hops: {', '.join(str(h.ttl) for h in st['unstable'])}")
        legend_rows.append(
            f"<div style='margin-bottom:7px'><span style='display:inline-block;width:14px;height:4px;"
            f"background:{colour};vertical-align:middle;border-radius:2px'></span> "
            f"<b>{_esc(target)}</b><br><small>{'<br>'.join(bits)}</small></div>")

    if all_points:
        m.fit_bounds(all_points, padding=(30, 30))
    folium.LayerControl(collapsed=False).add_to(m)

    net_rows = ""
    if color_by == "network" and net_colour:
        net_rows = "<b>Networks</b><br>" + "".join(
            f"<small><span style='display:inline-block;width:12px;height:4px;background:{c};"
            f"vertical-align:middle'></span> {_esc(n)}</small><br>" for n, c in net_colour.items())
    panel_css = ("position:fixed;z-index:9999;background:#fff;border-radius:8px;"
                 "box-shadow:0 0 8px rgba(0,0,0,.3);font:12px sans-serif;color:#222")
    legend = f"""
    <div style="{panel_css};bottom:20px;left:20px;padding:10px 12px;max-width:300px;max-height:55vh;overflow:auto">
      <b style="font-size:14px">GeoTrace</b><br>{''.join(legend_rows)}{net_rows}
      <div style="border-top:1px solid #eee;margin-top:4px;padding-top:4px"><small>
      Marker fill = latency: <span style="color:{LAT_GOOD}">&#9679;</span> &lt;50 ms
      <span style="color:{LAT_MID}">&#9679;</span> 50-150
      <span style="color:{LAT_BAD}">&#9679;</span> &gt;150<br>
      Ring = route colour &middot; dashed outline = low confidence<br>
      &#8902; = placed using the router's name &middot;
      <span style="background:#bdbdbd;border:1px dashed #555;border-radius:8px;padding:0 3px">!</span>
      = Geo-IP location impossible for its RTT<br>
      <span style="color:{HIDDEN}">&middot;&middot;&middot;&middot;</span> grey dotted = hidden hops, real path unknown
      </small></div>
    </div>"""
    chart = _latency_chart(routes, route_colour)
    if chart:
        legend += f"""
    <details open style="{panel_css};bottom:20px;right:20px;padding:8px 10px">
      <summary style="cursor:pointer"><b>Round-trip time per hop</b>
        <small>(big jumps &asymp; ocean crossings)</small></summary>{chart}
    </details>"""
    m.get_root().html.add_child(folium.Element(legend))
    return m
