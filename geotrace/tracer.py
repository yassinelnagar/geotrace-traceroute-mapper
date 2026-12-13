"""Perform a traceroute and record the IP of every hop.

Two back-ends are provided:

* ``scapy_traceroute``  - builds the probe packets ourselves (needs root /
  Administrator + Npcap on Windows). Supports ICMP, UDP and TCP-SYN probes.
* ``system_traceroute`` - falls back to the operating system's
  ``traceroute`` (Linux/macOS) or ``tracert`` (Windows) and parses its output.

``traceroute()`` tries Scapy first and falls back automatically.
"""
from __future__ import annotations

import ipaddress
import platform
import re
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, asdict, field
from collections import Counter, defaultdict
from typing import List, Optional


@dataclass
class Hop:
    ttl: int
    ip: Optional[str]            # None when the router did not answer ("*")
    rtt_ms: Optional[float] = None
    hostname: Optional[str] = None
    reached: bool = False        # True for the final destination
    # filled in by the analysis pipeline
    geo: dict = field(default_factory=dict)          # final chosen location
    geo_by_provider: dict = field(default_factory=dict)
    hint: Optional[dict] = None                      # location parsed from router name
    loc_source: Optional[str] = None                 # "geoip:<provider>" | "hostname"
    confidence: Optional[str] = None                 # high | medium | low
    plausible: Optional[bool] = None                 # passes speed-of-light check
    max_km: Optional[float] = None                   # max distance allowed by RTT
    alternatives: List[str] = field(default_factory=list)   # other IPs seen at this TTL
    stability: Optional[float] = None                # share of runs that saw `ip`

    @property
    def is_private(self) -> bool:
        if not self.ip:
            return False
        ip = ipaddress.ip_address(self.ip)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved

    def to_dict(self) -> dict:
        d = asdict(self)
        d["is_private"] = self.is_private
        return d


class TracerouteError(RuntimeError):
    pass


def resolve(target: str) -> str:
    """Hostname -> IPv4 address."""
    try:
        return socket.gethostbyname(target)
    except socket.gaierror as e:
        raise TracerouteError(f"Could not resolve {target!r}: {e}") from e


def reverse_dns(ip: str, timeout: float = 1.0) -> Optional[str]:
    old = socket.getdefaulttimeout()
    socket.setdefaulttimeout(timeout)
    try:
        return socket.gethostbyaddr(ip)[0]
    except (socket.herror, socket.gaierror, OSError):
        return None
    finally:
        socket.setdefaulttimeout(old)


# --------------------------------------------------------------------------- #
# Scapy back-end
# --------------------------------------------------------------------------- #
def scapy_traceroute(target: str, max_hops: int = 30, timeout: float = 2.0,
                     protocol: str = "icmp", dport: int = 80,
                     stop_after_silent: int = 5) -> List[Hop]:
    """Custom traceroute: send one probe per TTL and read the ICMP reply.

    ICMP type 11 (Time Exceeded) -> an intermediate router
    ICMP type 0 (Echo Reply) / type 3 (Dest. Unreachable) / TCP SYN-ACK|RST
        -> we reached the destination
    """
    try:
        from scapy.all import IP, ICMP, UDP, TCP, sr1, conf  # noqa
    except ImportError as e:
        raise TracerouteError("Scapy is not installed") from e
    conf.verb = 0

    dst_ip = resolve(target)
    hops: List[Hop] = []
    silent = 0
    for ttl in range(1, max_hops + 1):
        ip_layer = IP(dst=dst_ip, ttl=ttl)
        if protocol == "icmp":
            pkt = ip_layer / ICMP(id=0x4754, seq=ttl)
        elif protocol == "udp":
            pkt = ip_layer / UDP(dport=33434 + ttl)
        elif protocol == "tcp":
            pkt = ip_layer / TCP(dport=dport, flags="S")
        else:
            raise ValueError("protocol must be icmp, udp or tcp")

        start = time.perf_counter()
        try:
            reply = sr1(pkt, timeout=timeout)
        except PermissionError as e:
            raise TracerouteError("Scapy needs root/Administrator privileges") from e
        except OSError as e:
            raise TracerouteError(f"Scapy raw socket error: {e}") from e
        rtt = (time.perf_counter() - start) * 1000

        if reply is None:
            hops.append(Hop(ttl=ttl, ip=None))
            silent += 1
            if silent >= stop_after_silent:
                break
            continue
        silent = 0

        reached = False
        if reply.haslayer(ICMP):
            t = reply[ICMP].type
            reached = t in (0, 3)          # echo-reply or port-unreachable
        elif reply.haslayer(TCP):
            reached = True                 # SYN-ACK or RST from the target
        if reply.src == dst_ip:
            reached = True

        hops.append(Hop(ttl=ttl, ip=reply.src, rtt_ms=round(rtt, 2), reached=reached))
        if reached:
            break
    return hops


# --------------------------------------------------------------------------- #
# OS-command back-end
# --------------------------------------------------------------------------- #
_IP_RE = r"(\d{1,3}(?:\.\d{1,3}){3})"


def parse_unix_output(text: str) -> List[Hop]:
    """Parse ``traceroute -n`` output (Linux / macOS)."""
    hops = []
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s+(.*)$", line)
        if not m:
            continue
        ttl, rest = int(m.group(1)), m.group(2)
        ip_m = re.search(_IP_RE, rest)
        rtt_m = re.search(r"([\d.]+)\s*ms", rest)
        hops.append(Hop(ttl=ttl,
                        ip=ip_m.group(1) if ip_m else None,
                        rtt_ms=float(rtt_m.group(1)) if rtt_m else None))
    return hops


def parse_windows_output(text: str) -> List[Hop]:
    """Parse ``tracert -d`` output (Windows)."""
    hops = []
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s+(.*)$", line)
        if not m or "ms" not in line and "*" not in line:
            continue
        ttl, rest = int(m.group(1)), m.group(2)
        ip_m = re.search(_IP_RE + r"\s*$", rest.strip())
        rtts = [float(x) for x in re.findall(r"<?(\d+)\s*ms", rest)]
        hops.append(Hop(ttl=ttl,
                        ip=ip_m.group(1) if ip_m else None,
                        rtt_ms=min(rtts) if rtts else None))
    return hops


def system_traceroute(target: str, max_hops: int = 30, timeout: float = 2.0) -> List[Hop]:
    dst_ip = resolve(target)
    if platform.system() == "Windows":
        cmd = ["tracert", "-d", "-h", str(max_hops), "-w", str(int(timeout * 1000)), dst_ip]
        parser = parse_windows_output
    else:
        exe = shutil.which("traceroute")
        if not exe:
            raise TracerouteError("'traceroute' not found (try: sudo apt install traceroute)")
        cmd = [exe, "-n", "-q", "1", "-w", str(timeout), "-m", str(max_hops), dst_ip]
        parser = parse_unix_output
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=max_hops * (timeout + 1) + 10).stdout
    except subprocess.TimeoutExpired as e:
        raise TracerouteError("System traceroute timed out") from e
    hops = parser(out)
    if hops and hops[-1].ip == dst_ip:
        hops[-1].reached = True
    return hops


# --------------------------------------------------------------------------- #
def traceroute(target: str, method: str = "auto", max_hops: int = 30,
               timeout: float = 2.0, protocol: str = "icmp",
               resolve_names: bool = False) -> List[Hop]:
    """Run a traceroute and return the list of hops.

    method: "scapy", "system" or "auto" (scapy, falling back to system).
    """
    if method == "scapy":
        hops = scapy_traceroute(target, max_hops, timeout, protocol)
    elif method == "system":
        hops = system_traceroute(target, max_hops, timeout)
    else:
        try:
            hops = scapy_traceroute(target, max_hops, timeout, protocol)
        except TracerouteError as e:
            print(f"[!] Scapy traceroute unavailable ({e}); using system traceroute")
            hops = system_traceroute(target, max_hops, timeout)

    # trim trailing silent hops
    while hops and hops[-1].ip is None:
        hops.pop()
    if resolve_names:
        resolve_hostnames(hops)
    return hops


def traceroute_multi(target: str, runs: int = 1, **kw) -> List[Hop]:
    """Trace `runs` times and merge per TTL to measure route stability.

    Load-balanced (ECMP) networks send probes down different paths, so the same
    TTL can answer from different routers. For each TTL we keep the most common
    IP, record the others in `alternatives`, and store how consistent it was.
    """
    resolve_names = kw.pop("resolve_names", False)
    all_runs = [traceroute(target, resolve_names=False, **kw) for _ in range(max(1, runs))]
    if runs <= 1:
        hops = all_runs[0]
        for h in hops:
            h.stability = 1.0 if h.ip else None
    else:
        by_ttl = defaultdict(list)
        for run in all_runs:
            for h in run:
                by_ttl[h.ttl].append(h)
        hops = []
        for ttl in sorted(by_ttl):
            seen = [h for h in by_ttl[ttl] if h.ip]
            if not seen:
                hops.append(Hop(ttl=ttl, ip=None))
                continue
            counts = Counter(h.ip for h in seen)
            best_ip, n = counts.most_common(1)[0]
            rtts = [h.rtt_ms for h in seen if h.ip == best_ip and h.rtt_ms is not None]
            hops.append(Hop(ttl=ttl, ip=best_ip, rtt_ms=min(rtts) if rtts else None,
                            reached=any(h.reached for h in seen if h.ip == best_ip),
                            alternatives=[ip for ip in counts if ip != best_ip],
                            stability=round(n / len(all_runs), 2)))
        # cut anything after the destination
        for i, h in enumerate(hops):
            if h.reached:
                hops = hops[:i + 1]
                break
    if resolve_names:
        resolve_hostnames(hops)
    return hops


def resolve_hostnames(hops: List[Hop], workers: int = 16) -> None:
    """Reverse-DNS all hops in parallel (router names often contain city codes)."""
    from concurrent.futures import ThreadPoolExecutor
    todo = [h for h in hops if h.ip and not h.hostname]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for h, name in zip(todo, ex.map(lambda h: reverse_dns(h.ip), todo)):
            h.hostname = name
