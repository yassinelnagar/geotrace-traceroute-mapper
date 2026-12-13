"""GeoTrace web interface.

    python webapp.py          (run from an Administrator terminal for Scapy)
    then open http://127.0.0.1:5000

Type one or more websites, click Trace, watch the live log, and the map appears
when it's done. Traces run in a background thread because they take minutes.
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file

from geotrace.analysis import run
from geotrace.cli import save_outputs

app = Flask(__name__)
MAPS = Path("web_maps")
MAPS.mkdir(exist_ok=True)
JOBS: dict = {}

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>GeoTrace</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
 body{margin:0;font:14px system-ui,sans-serif;display:flex;height:100vh;color:#222}
 #side{width:340px;padding:16px;box-sizing:border-box;border-right:1px solid #ddd;
       display:flex;flex-direction:column;gap:10px;overflow:auto}
 h1{font-size:20px;margin:0} textarea{width:100%;height:90px;box-sizing:border-box;font:13px monospace}
 label{display:flex;justify-content:space-between;align-items:center;gap:8px}
 select,input[type=number]{width:110px}
 button{padding:10px;font-weight:600;background:#257de0;color:#fff;border:0;border-radius:6px;cursor:pointer}
 button:disabled{background:#9dc8f7;cursor:wait}
 #log{flex:1;min-height:150px;background:#111;color:#cfe;font:11px monospace;padding:8px;
      white-space:pre-wrap;overflow:auto;border-radius:6px}
 iframe{flex:1;border:0} small{color:#666}
</style></head><body>
<div id="side">
 <h1>GeoTrace</h1><small>Traceroute + Geo-IP world map</small>
 <label style="display:block">Websites (one per line)
  <textarea id="targets">www.bbc.co.uk
www.u-tokyo.ac.jp</textarea></label>
 <label>Method <select id="method"><option>auto</option><option>scapy</option><option>system</option></select></label>
 <label>Protocol <select id="protocol"><option>icmp</option><option>udp</option><option>tcp</option></select></label>
 <label>Runs per site <input id="runs" type="number" min="1" max="5" value="1"></label>
 <label>Colour lines by <select id="color_by"><option value="route">site</option><option value="network">network</option></select></label>
 <label>Submarine cables <input id="cables" type="checkbox" checked></label>
 <button id="go">Trace</button>
 <div id="log">Ready.</div>
</div>
<iframe id="map" title="map"></iframe>
<script>
const $ = id => document.getElementById(id);
$("go").onclick = async () => {
  $("go").disabled = true; $("log").textContent = "Starting...";
  const body = {targets: $("targets").value.split(/\\s+/).filter(Boolean),
    method: $("method").value, protocol: $("protocol").value, runs: +$("runs").value,
    color_by: $("color_by").value, cables: $("cables").checked};
  const r = await fetch("/trace", {method: "POST", headers: {"Content-Type": "application/json"},
                                   body: JSON.stringify(body)});
  const {job} = await r.json();
  const poll = async () => {
    const s = await (await fetch("/status/" + job)).json();
    $("log").textContent = s.log.join("\\n"); $("log").scrollTop = 1e9;
    if (s.state === "done") { $("map").src = "/map/" + job; $("go").disabled = false; }
    else if (s.state === "error") { $("go").disabled = false; }
    else setTimeout(poll, 1500);
  };
  poll();
};
</script></body></html>"""


def _worker(job_id: str, opts: dict):
    job = JOBS[job_id]
    log = job["log"].append
    try:
        routes, source = run(opts["targets"], method=opts.get("method", "auto"),
                             protocol=opts.get("protocol", "icmp"),
                             runs=max(1, min(5, int(opts.get("runs", 1)))), log=log)
        if not routes:
            log("[!] No routes traced.")
            job["state"] = "error"
            return
        save_outputs(routes, source, MAPS / f"{job_id}.html", MAPS / f"{job_id}.json",
                     color_by=opts.get("color_by", "route"), cables=opts.get("cables", True), log=log)
        job["state"] = "done"
    except Exception as e:                      # show any failure in the page log
        log(f"[!] Error: {e}")
        job["state"] = "error"


@app.get("/")
def index():
    return PAGE


@app.post("/trace")
def start():
    opts = request.get_json(force=True)
    targets = [t.strip() for t in opts.get("targets", []) if t.strip()][:8]
    if not targets:
        abort(400)
    opts["targets"] = targets
    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {"state": "running", "log": []}
    threading.Thread(target=_worker, args=(job_id, opts), daemon=True).start()
    return jsonify(job=job_id)


@app.get("/status/<job_id>")
def status(job_id):
    job = JOBS.get(job_id) or abort(404)
    return jsonify(state=job["state"], log=job["log"])


@app.get("/map/<job_id>")
def get_map(job_id):
    path = MAPS / f"{job_id}.html"
    if job_id not in JOBS or not path.exists():
        abort(404)
    return send_file(path.resolve())


if __name__ == "__main__":
    print("GeoTrace web UI on http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
