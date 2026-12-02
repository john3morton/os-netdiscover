# Network Map (v2.2.0)

Services > NetDiscover > **Network Map** (`/ui/netdiscover/map`) shows a topology graph built from what NetDiscover already knows (devices, MACs, vendors, device types, tags, connection state, Wi-Fi AP associations) plus traceroute hop chains. The firewall sits at the center.

## What you see

| Node | Meaning |
|------|---------|
| Gateway | This OPNsense firewall (center) |
| Internet / upstream | Default-route next hop (if one exists) |
| Interface / VLAN | One group per local interface that has hosts, with its subnet |
| Router hop | A router found by traceroute (a discovered device keeps its own node and is marked as a router) |
| `?` hop | A hop that did not answer; scoped to its parent so unrelated stars never merge |
| Device | Any inventory device; icon by category, color by type or by first tag |

Edges: **segment** (interface attachment), **L3** (traceroute hop chain, arrow toward the host), **Wi-Fi** (AP to client, from existing AP association data), **uplink**.

UI: pan/zoom, click a node for IP/MAC/vendor/type/tags/path-to-gateway/traceroute hops, search, category/tag/state filters, color by type or tag, name/IP labels, radial/tree/force layouts, **Collect traces** and per-device **Trace now**. Auto-refreshes every 60 s. Cytoscape.js is vendored under `www/js/netdiscover/vendor/` (MIT); nothing loads from a CDN.

## How data is collected

- `topology.py` (stdlib only) runs `traceroute -n -q 1 -w 1 -m N -I <ip>` and stores hops in SQLite table `topology_traces` (`ip`, `mac`, `hops` JSON, `reached`, `method`, `collected_at`, `error`).
- Hosts inside a directly connected subnet are one hop by definition, so scheduled collection skips them. It traces **online hosts outside every local subnet** (DHCP-relay clients, hosts behind static routes or downstream routers). **Trace now** works for any known host.
- The daemon starts a background collection after each scan write and rebuilds `/var/db/netdiscover/topology_graph.json`, which the API serves.
- Traces are re-run after `interval_hours` and capped per cycle; entries older than 30 days are pruned.

Optional `/var/db/netdiscover/topology.json` (all keys optional):

```json
{"enabled": true, "interval_hours": 6, "max_per_cycle": 8, "max_hops": 10, "method": "icmp", "wait_s": 1}
```

Set `"enabled": false` to stop scheduled traceroutes (the map still draws from the inventory; on-demand traces still work). `method` is `icmp` or `udp`.

## API

- `GET /api/netdiscover/topology/graph` returns `{nodes, edges, stats, limits, generated_at, gateway_id}`.
- `POST /api/netdiscover/topology/trace` with `{"ip": "10.0.0.5"}` traces one inventory device now.
- `POST /api/netdiscover/topology/refresh` runs a collection cycle and rebuilds the graph.

CLI (on the firewall): `python3 /usr/local/opnsense/scripts/NetDiscover/topology.py graph|collect [--force]|trace <ip>`.

## Limits

- Traceroute reveals **L3 hops only**. Unmanaged/managed switches do not appear, wired hosts attach to their interface rather than a switch port, and there is no LLDP/CDP/FDB data. Wi-Fi links appear only when AP association data exists (SNMP/syslog, see [AP_SYSLOG_SETUP.md](AP_SYSLOG_SETUP.md)).
- A flat "gateway > VLAN > hosts" network yields mostly one-hop paths; deeper chains appear with routed subnets.
- Routers that do not answer TTL-exceeded show as `?`. ECMP and asymmetric paths are shown as the one path that was traced.
- Collecting runs `traceroute` as the same user as the daemon/web UI (raw sockets need root), like the existing port-scan and OUI actions.
