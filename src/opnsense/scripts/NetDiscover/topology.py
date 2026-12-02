#!/usr/local/bin/python3
"""
Network map / topology for NetDiscover (v2.2.0).

- Collects traceroute hop chains for discovered hosts (stored in SQLite).
- Derives a node/edge graph (gateway -> interfaces -> hops -> hosts) from the
  device inventory plus stored traces and writes it to a JSON file the UI reads.

Traceroute only reveals L3 hops. Hosts inside a directly connected subnet are
one hop by definition, so scheduled collection skips them; use an on-demand
trace to probe any host.

Optional config /var/db/netdiscover/topology.json:
{"enabled": true, "interval_hours": 6, "max_per_cycle": 8,
 "max_hops": 10, "method": "icmp", "wait_s": 1}

CLI:
  topology.py graph               rebuild the graph file from stored data
  topology.py collect [--force]   run one collection cycle (and rebuild graph)
  topology.py trace <ip>          trace one known device now (prints JSON)
"""

import argparse
import ipaddress
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

DB_DIR = "/var/db/netdiscover"
DB_FILE = os.path.join(DB_DIR, "netdiscover.db")
GRAPH_FILE = os.path.join(DB_DIR, "topology_graph.json")
CONFIG_PATH = os.path.join(DB_DIR, "topology.json")

DEFAULT_CONFIG = {
    "enabled": True,
    "interval_hours": 6,
    "max_per_cycle": 8,
    "max_hops": 10,
    "method": "icmp",
    "wait_s": 1,
}
FORCE_MAX_HOSTS = 64
TRACE_RETENTION_SECONDS = 30 * 86400
SKIP_IFACE_PREFIXES = ("lo", "pflog", "pfsync", "enc")

GATEWAY_ID = "gateway"
INTERNET_ID = "internet"
UPSTREAM_ID = "upstream"
ROUTED_ID = "seg:routed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS topology_traces (
    ip TEXT PRIMARY KEY,
    mac TEXT,
    hops TEXT,
    reached INTEGER DEFAULT 0,
    method TEXT,
    collected_at INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_topology_traces_time ON topology_traces(collected_at);
"""

_cycle_lock = threading.Lock()


def load_config(path: str = CONFIG_PATH) -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
    except Exception:
        pass
    try:
        cfg["max_hops"] = max(1, min(30, int(cfg["max_hops"])))
        cfg["max_per_cycle"] = max(0, min(FORCE_MAX_HOSTS, int(cfg["max_per_cycle"])))
        cfg["interval_hours"] = max(0.1, float(cfg["interval_hours"]))
        cfg["wait_s"] = max(1, min(5, int(cfg["wait_s"])))
    except (TypeError, ValueError):
        cfg = dict(DEFAULT_CONFIG)
    cfg["method"] = "udp" if str(cfg.get("method")).lower() == "udp" else "icmp"
    cfg["enabled"] = bool(cfg.get("enabled"))
    return cfg


def valid_ipv4(ip: str) -> bool:
    try:
        return isinstance(ipaddress.ip_address(str(ip).strip()), ipaddress.IPv4Address)
    except ValueError:
        return False


def display_mac(mac: str) -> str:
    return "" if not mac or str(mac).startswith("ip:") else str(mac)


# --------------------------------------------------------------------------
# Traceroute parsing / execution
# --------------------------------------------------------------------------

_HOP_RE = re.compile(r"^\s*(\d+)\s+(.*)$")
_IP_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
_RTT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*ms")


def parse_traceroute(output: str, target: str) -> Dict[str, Any]:
    """Parse FreeBSD/Linux `traceroute -n` output into a hop list."""
    hops: List[Dict[str, Any]] = []
    seen_ttl = set()
    reached = False
    for line in (output or "").splitlines():
        m = _HOP_RE.match(line)
        if not m:
            continue
        ttl = int(m.group(1))
        if ttl in seen_ttl or ttl < 1:
            continue
        seen_ttl.add(ttl)
        rest = m.group(2)
        ipm = _IP_RE.search(rest)
        ip = ipm.group(1) if ipm and valid_ipv4(ipm.group(1)) else None
        rttm = _RTT_RE.search(rest)
        rtt = float(rttm.group(1)) if rttm else None
        hops.append({"ttl": ttl, "ip": ip, "rtt_ms": rtt})
        if ip == target:
            reached = True
            break
    return {"hops": hops, "reached": reached}


def find_traceroute() -> Optional[str]:
    found = shutil.which("traceroute")
    if found:
        return found
    for cand in ("/usr/sbin/traceroute", "/usr/local/sbin/traceroute"):
        if os.path.exists(cand):
            return cand
    return None


def run_traceroute(ip: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    if not valid_ipv4(ip):
        return {"hops": [], "reached": False, "error": "invalid IPv4 address"}
    binary = find_traceroute()
    if not binary:
        return {"hops": [], "reached": False, "error": "traceroute not installed"}
    cmd = [binary, "-n", "-q", "1", "-w", str(cfg["wait_s"]), "-m", str(cfg["max_hops"])]
    if cfg["method"] == "icmp":
        cmd.append("-I")
    cmd.append(ip)
    timeout = cfg["max_hops"] * (cfg["wait_s"] + 1) + 5
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return {"hops": [], "reached": False, "error": "traceroute timed out"}
    except OSError as e:
        return {"hops": [], "reached": False, "error": str(e)}
    result = parse_traceroute(proc.stdout, ip)
    if not result["hops"] and proc.returncode != 0:
        result["error"] = (proc.stderr or "traceroute failed").strip()[:200]
    return result


# --------------------------------------------------------------------------
# Local network facts
# --------------------------------------------------------------------------

def parse_ifconfig(text: str) -> List[Dict[str, Any]]:
    """Return IPv4 interfaces: [{name, ip, prefix, subnet}] (skips virtual ifs and /31+)."""
    iface = None
    res: List[Dict[str, Any]] = []
    for line in (text or "").splitlines():
        m = re.match(r"^([a-zA-Z0-9_.:-]+): flags=", line)
        if m:
            iface = m.group(1)
            continue
        if iface is None or iface.startswith(SKIP_IFACE_PREFIXES):
            continue
        m = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+(0x[0-9a-fA-F]+|\d+\.\d+\.\d+\.\d+)", line)
        if not m:
            continue
        ip, mask = m.group(1), m.group(2)
        try:
            if mask.startswith("0x"):
                prefix = bin(int(mask, 16)).count("1")
            else:
                prefix = ipaddress.ip_network(f"0.0.0.0/{mask}").prefixlen
            net = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
        except ValueError:
            continue
        if net.prefixlen >= 31:
            continue
        res.append({"name": iface, "ip": ip, "prefix": prefix, "subnet": str(net)})
    return res


def parse_default_route(text: str) -> Optional[Dict[str, str]]:
    """Parse `netstat -rn -f inet` for the default IPv4 gateway."""
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "default" and valid_ipv4(parts[1]):
            return {"gateway": parts[1], "iface": parts[-1] if len(parts) >= 4 else ""}
    return None


def _run_text(cmd: List[str], timeout: int = 10) -> str:
    try:
        return subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=timeout
        ).stdout
    except Exception:
        return ""


def local_interfaces() -> List[Dict[str, Any]]:
    return parse_ifconfig(_run_text(["ifconfig", "-a"]))


def default_route() -> Optional[Dict[str, str]]:
    return parse_default_route(_run_text(["netstat", "-rn", "-f", "inet"]))


# --------------------------------------------------------------------------
# SQLite storage
# --------------------------------------------------------------------------

def connect(db_path: str = DB_FILE) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def store_trace(conn: sqlite3.Connection, ip: str, mac: str, result: Dict[str, Any], now: int) -> None:
    conn.execute(
        """INSERT INTO topology_traces (ip, mac, hops, reached, method, collected_at, error)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(ip) DO UPDATE SET mac=excluded.mac, hops=excluded.hops,
             reached=excluded.reached, method=excluded.method,
             collected_at=excluded.collected_at, error=excluded.error""",
        (
            ip,
            mac or "",
            json.dumps(result.get("hops") or []),
            1 if result.get("reached") else 0,
            result.get("method") or "",
            now,
            result.get("error") or "",
        ),
    )
    conn.commit()


def load_traces(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    traces: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute("SELECT * FROM topology_traces"):
        r = dict(row)
        try:
            r["hops"] = json.loads(r.get("hops") or "[]")
        except ValueError:
            r["hops"] = []
        r["reached"] = bool(r.get("reached"))
        traces[r["ip"]] = r
    return traces


def prune_traces(conn: sqlite3.Connection, now: int) -> None:
    conn.execute("DELETE FROM topology_traces WHERE collected_at < ?", (now - TRACE_RETENTION_SECONDS,))
    conn.commit()


def _json_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str) and value:
        try:
            data = json.loads(value)
            if isinstance(data, list):
                return [str(v) for v in data]
        except ValueError:
            pass
    return []


def load_devices(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    try:
        rows = conn.execute(
            """SELECT d.*, o.hostname AS o_hostname, o.device_type AS o_device_type,
                      o.tags AS o_tags
               FROM devices d LEFT JOIN device_overrides o ON o.mac = d.mac"""
        ).fetchall()
    except sqlite3.OperationalError:
        try:
            rows = conn.execute("SELECT * FROM devices").fetchall()
        except sqlite3.OperationalError:
            return []
    devices = []
    for row in rows:
        d = dict(row)
        if d.get("o_hostname"):
            d["hostname"] = d["o_hostname"]
        if d.get("o_device_type"):
            d["device_type"] = d["o_device_type"]
        d["tags"] = _json_list(d.get("o_tags")) or _json_list(d.get("tags"))
        devices.append(d)
    return devices


# --------------------------------------------------------------------------
# Graph derivation (pure)
# --------------------------------------------------------------------------

def _iface_networks(interfaces: List[Dict[str, Any]]):
    nets = []
    for i in interfaces:
        try:
            nets.append((i["name"], ipaddress.ip_network(i["subnet"])))
        except (KeyError, ValueError):
            continue
    return nets


def iface_for_ip(ip: str, nets) -> Optional[str]:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    for name, net in nets:
        if addr in net:
            return name
    return None


def select_targets(
    devices: List[Dict[str, Any]],
    traces: Dict[str, Dict[str, Any]],
    interfaces: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    now: int,
    force: bool = False,
) -> List[Dict[str, Any]]:
    """Pick hosts to trace this cycle (oldest/never traced first)."""
    nets = _iface_networks(interfaces)
    local_ips = {i["ip"] for i in interfaces}
    max_age = cfg["interval_hours"] * 3600
    picked = []
    for d in devices:
        ip = (d.get("ip") or "").strip()
        if not valid_ipv4(ip) or ip in local_ips:
            continue
        if (d.get("connection_state") or "online") != "online":
            continue
        if iface_for_ip(ip, nets) is not None and not force:
            continue
        tr = traces.get(ip)
        age = now - int(tr["collected_at"]) if tr and tr.get("collected_at") else None
        if not force and age is not None and age < max_age:
            continue
        picked.append((age if age is not None else 10 ** 12, d))
    picked.sort(key=lambda x: x[0], reverse=True)
    limit = FORCE_MAX_HOSTS if force else cfg["max_per_cycle"]
    return [d for _, d in picked[:limit]]


def _device_role(dev: Dict[str, Any]) -> str:
    dt = (dev.get("device_type") or "").lower()
    if "access point" in dt or re.search(r"\bap\b", dt) or "wifi ap" in dt:
        return "ap"
    if "switch" in dt:
        return "switch"
    if "router" in dt or "gateway" in dt:
        return "router"
    return "device"


def _intermediate_hops(trace: Optional[Dict[str, Any]], dest_ip: str, local_ips) -> Tuple[List[Dict[str, Any]], Optional[float]]:
    """Hops strictly between the firewall and dest. Returns (hops, rtt of final hop)."""
    if not trace:
        return [], None
    hops = sorted(trace.get("hops") or [], key=lambda h: h.get("ttl", 0))
    inter: List[Dict[str, Any]] = []
    rtt = None
    saw_dest = False
    for h in hops:
        if h.get("ip") == dest_ip:
            saw_dest = True
            rtt = h.get("rtt_ms")
            break
        if h.get("ip") in local_ips:
            continue
        inter.append(h)
    if not saw_dest:
        while inter and inter[-1].get("ip") is None:
            inter.pop()
    return inter, rtt


def build_graph(
    devices: List[Dict[str, Any]],
    traces: Dict[str, Dict[str, Any]],
    interfaces: List[Dict[str, Any]],
    upstream: Optional[Dict[str, str]] = None,
    hostname: str = "OPNsense",
    now: Optional[int] = None,
) -> Dict[str, Any]:
    now = int(now or time.time())
    nets = _iface_networks(interfaces)
    local_ips = {i["ip"] for i in interfaces}
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def add_node(nid: str, **attrs) -> Dict[str, Any]:
        node = nodes.setdefault(nid, {"id": nid})
        node.update(attrs)
        return node

    def add_edge(src: str, dst: str, kind: str, **attrs) -> None:
        if src == dst or (src, dst) in edges or (dst, src) in edges:
            return
        edges[(src, dst)] = {"source": src, "target": dst, "kind": kind, **attrs}

    add_node(
        GATEWAY_ID, label=hostname or "OPNsense", kind="gateway", role="gateway",
        ip=", ".join(sorted(local_ips)), tags=[], depth=0,
    )
    if upstream and upstream.get("gateway"):
        add_node(INTERNET_ID, label="Internet", kind="internet", role="internet", tags=[])
        add_node(
            UPSTREAM_ID, label=upstream["gateway"], kind="hop", role="upstream",
            ip=upstream["gateway"], interface=upstream.get("iface", ""), tags=[],
        )
        add_edge(INTERNET_ID, UPSTREAM_ID, "uplink")
        add_edge(UPSTREAM_ID, GATEWAY_ID, "uplink")

    iface_hosts: Dict[str, int] = {}

    def iface_node(name: Optional[str]) -> str:
        if not name:
            add_node(ROUTED_ID, label="Routed / unknown", kind="interface", role="interface", tags=[])
            add_edge(GATEWAY_ID, ROUTED_ID, "segment")
            return ROUTED_ID
        nid = f"if:{name}"
        subnet = next((str(n) for i, n in nets if i == name), "")
        add_node(nid, label=f"{name} {subnet}".strip(), kind="interface", role="interface",
                 interface=name, subnet=subnet, tags=[])
        add_edge(GATEWAY_ID, nid, "segment")
        return nid

    # Device nodes first so hop IPs can resolve to them.
    ip_to_id: Dict[str, str] = {}
    mac_to_id: Dict[str, str] = {}
    live_devices: List[Dict[str, Any]] = []
    for src in devices:
        d = dict(src)
        ip = (d.get("ip") or "").strip()
        key = (d.get("mac") or "").strip().lower() or (f"ip:{ip}" if ip else "")
        if not key or (ip and ip in local_ips):
            continue
        nid = f"dev:{key}"
        label = d.get("hostname") or ip or display_mac(key) or key
        trace = traces.get(ip) if ip else None
        add_node(
            nid, label=label, kind="device", role=_device_role(d), ip=ip,
            mac=display_mac(key), hostname=d.get("hostname") or "",
            vendor=d.get("vendor") or d.get("manufacturer") or "",
            model=d.get("model") or "",
            device_type=d.get("device_type") or "",
            category=d.get("device_category") or "",
            tags=list(d.get("tags") or []),
            connection_state=d.get("connection_state") or "online",
            interface=d.get("interface") or "", subnet=d.get("subnet") or "",
            last_seen=d.get("last_seen") or 0,
            ap_name=d.get("ap_name") or "",
            trace=(
                {
                    "collected_at": trace.get("collected_at"),
                    "reached": bool(trace.get("reached")),
                    "method": trace.get("method") or "",
                    "hops": trace.get("hops") or [],
                    "error": trace.get("error") or "",
                }
                if trace else None
            ),
        )
        if ip:
            ip_to_id[ip] = nid
        if key and not key.startswith("ip:"):
            mac_to_id[key] = nid
        d["_nid"] = nid
        d["_ip"] = ip
        live_devices.append(d)

    def place_iface(dev: Dict[str, Any]) -> str:
        ip = dev["_ip"]
        name = iface_for_ip(ip, nets) if ip else None
        if name is None and dev.get("interface") and any(i == dev["interface"] for i, _ in nets):
            name = dev["interface"]
        nid = iface_node(name)
        iface_hosts[nid] = iface_hosts.get(nid, 0) + 1
        return nid

    router_ids = set()
    ap_ids = set()

    for dev in sorted(live_devices, key=lambda x: (x["_ip"] or "", x["_nid"])):
        nid, ip = dev["_nid"], dev["_ip"]

        ap_ref = (dev.get("connected_to_ap") or "").strip()
        ap_nid = ip_to_id.get(ap_ref) or mac_to_id.get(ap_ref.lower())
        if ap_nid and ap_nid != nid:
            add_edge(ap_nid, nid, "wifi")
            ap_ids.add(ap_nid)
            continue

        inter, final_rtt = _intermediate_hops(traces.get(ip) if ip else None, ip, local_ips)
        if not inter:
            parent = place_iface(dev)
            add_edge(parent, nid, "segment")
            continue

        first_ip = next((h["ip"] for h in inter if h.get("ip")), None)
        first_iface = iface_for_ip(first_ip, nets) if first_ip else None
        if first_iface is None:
            first_iface = iface_for_ip(ip, nets) if ip else None
        parent = iface_node(first_iface)
        iface_hosts[parent] = iface_hosts.get(parent, 0) + 1
        path = {GATEWAY_ID, parent}
        for h in inter:
            hip = h.get("ip")
            if hip:
                hid = ip_to_id.get(hip)
                if hid is None:
                    hid = f"hop:{hip}"
                    add_node(hid, label=hip, kind="hop", role="router", ip=hip, tags=[],
                             connection_state="online")
            else:
                hid = f"hopx:{parent}:{h.get('ttl')}"
                add_node(hid, label="?", kind="hop_unknown", role="router", tags=[],
                         ip="", connection_state="unknown")
            if hid in path or hid == nid:
                continue
            path.add(hid)
            router_ids.add(hid)
            add_edge(parent, hid, "l3", ttl=h.get("ttl"), rtt_ms=h.get("rtt_ms"))
            parent = hid
        add_edge(parent, nid, "l3", rtt_ms=final_rtt)

    for rid in router_ids:
        if nodes[rid].get("kind") == "device" and nodes[rid].get("role") == "device":
            nodes[rid]["role"] = "router"
    for aid in ap_ids:
        nodes[aid]["role"] = "ap"

    for nid, count in iface_hosts.items():
        nodes[nid]["host_count"] = count

    adjacency: Dict[str, List[str]] = {n: [] for n in nodes}
    for e in edges.values():
        adjacency[e["source"]].append(e["target"])
        adjacency[e["target"]].append(e["source"])
    depth = {GATEWAY_ID: 0}
    queue = [GATEWAY_ID]
    while queue:
        cur = queue.pop(0)
        for nxt in adjacency[cur]:
            if nxt not in depth:
                depth[nxt] = depth[cur] + 1
                queue.append(nxt)
    for nid, node in nodes.items():
        node["depth"] = depth.get(nid, 1)

    roles: Dict[str, int] = {}
    for n in nodes.values():
        roles[n["role"]] = roles.get(n["role"], 0) + 1
    device_nodes = [n for n in nodes.values() if n["kind"] == "device"]
    stats = {
        "nodes": len(nodes),
        "edges": len(edges),
        "devices": len(device_nodes),
        "traced_devices": sum(1 for n in device_nodes if n.get("trace")),
        "routed_hops": len(router_ids),
        "max_depth": max((n["depth"] for n in nodes.values()), default=0),
        "roles": roles,
    }
    return {
        "generated_at": now,
        "gateway_id": GATEWAY_ID,
        "nodes": sorted(nodes.values(), key=lambda n: (n["depth"], n["id"])),
        "edges": list(edges.values()),
        "stats": stats,
        "limits": [
            "Traceroute reveals L3 hops only; unmanaged switches are not shown.",
            "Wired hosts attach to their interface, not a switch port.",
            "Wi-Fi links require AP association data (SNMP/syslog).",
        ],
    }


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------

def write_graph(graph: Dict[str, Any], path: str = GRAPH_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(graph, f)
    os.replace(tmp, path)


def rebuild_graph(conn: sqlite3.Connection, path: str = GRAPH_FILE, now: Optional[int] = None) -> Dict[str, Any]:
    import socket

    graph = build_graph(
        load_devices(conn),
        load_traces(conn),
        local_interfaces(),
        upstream=default_route(),
        hostname=socket.gethostname().split(".")[0],
        now=now,
    )
    write_graph(graph, path)
    return graph


def run_cycle(db_path: str = DB_FILE, graph_path: str = GRAPH_FILE, force: bool = False) -> Dict[str, Any]:
    cfg = load_config()
    now = int(time.time())
    conn = connect(db_path)
    try:
        traced = 0
        if cfg["enabled"] or force:
            interfaces = local_interfaces()
            targets = select_targets(load_devices(conn), load_traces(conn), interfaces, cfg, now, force)
            for d in targets:
                result = run_traceroute(d["ip"], cfg)
                result["method"] = cfg["method"]
                store_trace(conn, d["ip"], d.get("mac") or "", result, int(time.time()))
                traced += 1
            prune_traces(conn, now)
        graph = rebuild_graph(conn, graph_path)
        return {"status": "success", "traced": traced, "stats": graph["stats"]}
    finally:
        conn.close()


def run_cycle_async(db_path: str = DB_FILE) -> bool:
    """Start a cycle in a background thread unless one is already running."""
    if not _cycle_lock.acquire(blocking=False):
        return False

    def _worker():
        try:
            run_cycle(db_path)
        except Exception as e:
            try:
                with open("/var/log/netdiscover_error.log", "a") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} topology cycle error: {e}\n")
            except OSError:
                pass
        finally:
            _cycle_lock.release()

    threading.Thread(target=_worker, daemon=True).start()
    return True


def trace_one(ip: str, db_path: str = DB_FILE, graph_path: str = GRAPH_FILE) -> Dict[str, Any]:
    ip = (ip or "").strip()
    if not valid_ipv4(ip):
        return {"status": "error", "message": "Invalid IPv4 address"}
    cfg = load_config()
    conn = connect(db_path)
    try:
        dev = next((d for d in load_devices(conn) if (d.get("ip") or "") == ip), None)
        if dev is None:
            return {"status": "error", "message": "Unknown device: not in inventory"}
        result = run_traceroute(ip, cfg)
        result["method"] = cfg["method"]
        store_trace(conn, ip, dev.get("mac") or "", result, int(time.time()))
        rebuild_graph(conn, graph_path)
        return {
            "status": "error" if result.get("error") and not result["hops"] else "success",
            "message": result.get("error") or "",
            "ip": ip,
            "hops": result["hops"],
            "reached": result["reached"],
        }
    finally:
        conn.close()


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="NetDiscover network map")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("graph")
    c = sub.add_parser("collect")
    c.add_argument("--force", action="store_true")
    t = sub.add_parser("trace")
    t.add_argument("ip")
    args = p.parse_args(argv)

    if args.cmd == "graph":
        conn = connect()
        try:
            out = {"status": "success", "stats": rebuild_graph(conn)["stats"]}
        finally:
            conn.close()
    elif args.cmd == "collect":
        out = run_cycle(force=args.force)
    else:
        out = trace_one(args.ip)
    print(json.dumps(out))
    return 0 if out.get("status") == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
