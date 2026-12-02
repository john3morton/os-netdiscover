"""Tests for network map traceroute parsing, graph derivation and storage."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
import topology

FREEBSD_TRACE = """traceroute to 10.9.0.50 (10.9.0.50), 10 hops max, 40 byte packets
 1  192.168.1.2  0.612 ms
 2  *
 3  10.9.0.1  1.431 ms
 4  10.9.0.50  2.001 ms
"""

IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> metric 0 mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
igb0: flags=8963<UP,BROADCAST,RUNNING> metric 0 mtu 1500
\tinet 192.168.1.1 netmask 0xffffff00 broadcast 192.168.1.255
igb1: flags=8963<UP,BROADCAST,RUNNING> metric 0 mtu 1500
\tinet 192.168.20.1 netmask 0xffffff00 broadcast 192.168.20.255
pflog0: flags=100<PROMISC> metric 0 mtu 33152
\tinet 10.255.255.1 netmask 0xffffff00
igb2: flags=8963<UP> metric 0 mtu 1500
\tinet 203.0.113.2 netmask 255.255.255.254
igb3: flags=8963<UP> metric 0 mtu 1500
\tinet 172.16.0.1 netmask 255.255.255.0 broadcast 172.16.0.255
"""

NETSTAT = """Routing tables

Internet:
Destination        Gateway            Flags         Netif Expire
default            203.0.113.1        UGS            igb2
127.0.0.1          link#4             UH              lo0
"""

INTERFACES = [
    {"name": "igb0", "ip": "192.168.1.1", "prefix": 24, "subnet": "192.168.1.0/24"},
    {"name": "igb1", "ip": "192.168.20.1", "prefix": 24, "subnet": "192.168.20.0/24"},
]


def dev(mac, ip, **kw):
    d = {"mac": mac, "ip": ip, "hostname": kw.pop("hostname", ""), "connection_state": "online",
         "tags": [], "device_category": "", "device_type": ""}
    d.update(kw)
    return d


class ParseTests(unittest.TestCase):
    def test_parse_traceroute(self):
        r = topology.parse_traceroute(FREEBSD_TRACE, "10.9.0.50")
        self.assertTrue(r["reached"])
        self.assertEqual([h["ip"] for h in r["hops"]], ["192.168.1.2", None, "10.9.0.1", "10.9.0.50"])
        self.assertEqual(r["hops"][0]["rtt_ms"], 0.612)

    def test_parse_traceroute_unreached_and_garbage(self):
        out = "traceroute to 1.2.3.4\n 1  10.0.0.1  1 ms\n 2  *\n 3  *\nnoise\n"
        r = topology.parse_traceroute(out, "1.2.3.4")
        self.assertFalse(r["reached"])
        self.assertEqual(len(r["hops"]), 3)
        self.assertEqual(topology.parse_traceroute("", "1.2.3.4"), {"hops": [], "reached": False})

    def test_parse_ifconfig_skips_virtual_and_small_nets(self):
        ifs = topology.parse_ifconfig(IFCONFIG)
        self.assertEqual([i["name"] for i in ifs], ["igb0", "igb1", "igb3"])
        self.assertEqual(ifs[2]["subnet"], "172.16.0.0/24")
        self.assertEqual(ifs[1]["subnet"], "192.168.20.0/24")

    def test_parse_default_route(self):
        self.assertEqual(topology.parse_default_route(NETSTAT), {"gateway": "203.0.113.1", "iface": "igb2"})
        self.assertIsNone(topology.parse_default_route("nothing"))

    def test_valid_ipv4(self):
        self.assertTrue(topology.valid_ipv4("10.0.0.1"))
        self.assertFalse(topology.valid_ipv4("::1"))
        self.assertFalse(topology.valid_ipv4("10.0.0.1; rm -rf /"))

    def test_run_traceroute_rejects_bad_ip_without_exec(self):
        with mock.patch.object(topology.subprocess, "run") as run:
            r = topology.run_traceroute("1.2.3.4;ls", dict(topology.DEFAULT_CONFIG))
        run.assert_not_called()
        self.assertIn("error", r)

    def test_run_traceroute_builds_argument_list(self):
        proc = mock.Mock(stdout=FREEBSD_TRACE, stderr="", returncode=0)
        with mock.patch.object(topology, "find_traceroute", return_value="/usr/sbin/traceroute"), \
                mock.patch.object(topology.subprocess, "run", return_value=proc) as run:
            r = topology.run_traceroute("10.9.0.50", dict(topology.DEFAULT_CONFIG))
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[0], "/usr/sbin/traceroute")
        self.assertIn("-I", cmd)
        self.assertEqual(cmd[-1], "10.9.0.50")
        self.assertNotIn("shell", run.call_args[1])
        self.assertTrue(r["reached"])

    def test_config_defaults_and_clamping(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.json"
            self.assertTrue(topology.load_config(str(p))["enabled"])
            p.write_text(json.dumps({"enabled": False, "max_hops": 999, "method": "UDP", "bogus": 1}))
            cfg = topology.load_config(str(p))
            self.assertFalse(cfg["enabled"])
            self.assertEqual(cfg["max_hops"], 30)
            self.assertEqual(cfg["method"], "udp")
            self.assertNotIn("bogus", cfg)
            p.write_text("not json")
            self.assertEqual(topology.load_config(str(p))["max_hops"], 10)


class SelectTargetsTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(topology.DEFAULT_CONFIG)
        self.devices = [
            dev("aa:00:00:00:00:01", "192.168.1.50"),
            dev("aa:00:00:00:00:02", "10.9.0.50"),
            dev("aa:00:00:00:00:03", "10.9.0.51", connection_state="offline"),
            dev("aa:00:00:00:00:04", "10.9.0.52"),
            dev("aa:00:00:00:00:05", "192.168.1.1"),
        ]

    def test_skips_local_offline_and_fresh(self):
        traces = {"10.9.0.52": {"collected_at": 1000, "hops": []}}
        out = topology.select_targets(self.devices, traces, INTERFACES, self.cfg, now=1100)
        self.assertEqual([d["ip"] for d in out], ["10.9.0.50"])

    def test_stale_trace_is_retraced_and_cap_applies(self):
        traces = {"10.9.0.52": {"collected_at": 1, "hops": []}}
        out = topology.select_targets(self.devices, traces, INTERFACES, self.cfg, now=10 ** 6)
        self.assertEqual({d["ip"] for d in out}, {"10.9.0.50", "10.9.0.52"})
        self.cfg["max_per_cycle"] = 1
        out = topology.select_targets(self.devices, traces, INTERFACES, self.cfg, now=10 ** 6)
        self.assertEqual(len(out), 1)

    def test_force_includes_local_hosts(self):
        out = topology.select_targets(self.devices, {}, INTERFACES, self.cfg, now=10, force=True)
        ips = {d["ip"] for d in out}
        self.assertIn("192.168.1.50", ips)
        self.assertNotIn("192.168.1.1", ips)


class BuildGraphTests(unittest.TestCase):
    def graph(self, devices, traces=None, upstream=None):
        return topology.build_graph(devices, traces or {}, INTERFACES, upstream=upstream, hostname="fw", now=123)

    @staticmethod
    def edge_set(g):
        return {(e["source"], e["target"]) for e in g["edges"]}

    @staticmethod
    def node(g, nid):
        return next(n for n in g["nodes"] if n["id"] == nid)

    def test_segment_grouping_by_subnet(self):
        g = self.graph([
            dev("aa:00:00:00:00:01", "192.168.1.50", hostname="pc"),
            dev("aa:00:00:00:00:02", "192.168.20.7", hostname="cam", interface="igb1"),
        ])
        edges = self.edge_set(g)
        self.assertIn(("gateway", "if:igb0"), edges)
        self.assertIn(("gateway", "if:igb1"), edges)
        self.assertIn(("if:igb0", "dev:aa:00:00:00:00:01"), edges)
        self.assertIn(("if:igb1", "dev:aa:00:00:00:00:02"), edges)
        self.assertEqual(self.node(g, "if:igb0")["host_count"], 1)
        self.assertEqual(self.node(g, "gateway")["depth"], 0)
        self.assertEqual(self.node(g, "dev:aa:00:00:00:00:01")["depth"], 2)

    def test_hop_chain_with_unknown_and_known_router(self):
        router = dev("aa:00:00:00:00:09", "192.168.1.2", hostname="core-sw", device_type="Router")
        remote = dev("aa:00:00:00:00:02", "10.9.0.50", hostname="remote")
        traces = {"10.9.0.50": topology.parse_traceroute(FREEBSD_TRACE, "10.9.0.50")}
        traces["10.9.0.50"].update({"collected_at": 100, "method": "icmp"})
        g = self.graph([router, remote], traces)
        edges = self.edge_set(g)
        self.assertIn(("if:igb0", "dev:aa:00:00:00:00:09"), edges)
        self.assertIn(("dev:aa:00:00:00:00:09", "hopx:dev:aa:00:00:00:00:09:2"), edges)
        self.assertIn(("hopx:dev:aa:00:00:00:00:09:2", "hop:10.9.0.1"), edges)
        self.assertIn(("hop:10.9.0.1", "dev:aa:00:00:00:00:02"), edges)
        self.assertEqual(self.node(g, "dev:aa:00:00:00:00:09")["role"], "router")
        self.assertEqual(self.node(g, "hop:10.9.0.1")["role"], "router")
        self.assertEqual(self.node(g, "dev:aa:00:00:00:00:02")["depth"], 5)
        self.assertEqual(g["stats"]["traced_devices"], 1)
        self.assertEqual(self.node(g, "dev:aa:00:00:00:00:02")["trace"]["hops"][2]["ip"], "10.9.0.1")

    def test_direct_trace_stays_on_segment(self):
        traces = {"192.168.1.50": {"hops": [{"ttl": 1, "ip": "192.168.1.50", "rtt_ms": 0.4}], "reached": True}}
        g = self.graph([dev("aa:00:00:00:00:01", "192.168.1.50")], traces)
        self.assertIn(("if:igb0", "dev:aa:00:00:00:00:01"), self.edge_set(g))
        self.assertFalse([e for e in g["edges"] if e["kind"] == "l3"])

    def test_remote_without_trace_goes_to_routed_group(self):
        g = self.graph([dev("aa:00:00:00:00:02", "10.9.0.50")])
        self.assertIn(("seg:routed", "dev:aa:00:00:00:00:02"), self.edge_set(g))

    def test_wifi_client_attaches_to_ap(self):
        ap = dev("aa:00:00:00:00:0a", "192.168.1.3", hostname="ap1", device_type="Access Point")
        client = dev("aa:00:00:00:00:0b", "192.168.1.60", connected_to_ap="192.168.1.3", ap_name="ap1")
        g = self.graph([ap, client])
        edges = self.edge_set(g)
        self.assertIn(("dev:aa:00:00:00:00:0a", "dev:aa:00:00:00:00:0b"), edges)
        self.assertNotIn(("if:igb0", "dev:aa:00:00:00:00:0b"), edges)
        self.assertEqual(self.node(g, "dev:aa:00:00:00:00:0a")["role"], "ap")
        self.assertEqual([e["kind"] for e in g["edges"] if e["target"] == "dev:aa:00:00:00:00:0b"], ["wifi"])

    def test_upstream_and_firewall_ip_dedupe(self):
        fw = dev("aa:00:00:00:00:ff", "192.168.1.1", hostname="self")
        g = self.graph([fw], upstream={"gateway": "203.0.113.1", "iface": "igb2"})
        ids = {n["id"] for n in g["nodes"]}
        self.assertNotIn("dev:aa:00:00:00:00:ff", ids)
        self.assertEqual(self.edge_set(g) & {("internet", "upstream"), ("upstream", "gateway")},
                         {("internet", "upstream"), ("upstream", "gateway")})

    def test_synthetic_ip_key_hides_mac_and_tags_roundtrip(self):
        g = self.graph([dev("ip:192.168.1.77", "192.168.1.77", tags=["iot", "kitchen"], device_category="IoT")])
        n = self.node(g, "dev:ip:192.168.1.77")
        self.assertEqual(n["mac"], "")
        self.assertEqual(n["tags"], ["iot", "kitchen"])
        self.assertEqual(n["category"], "IoT")

    def test_no_cycles_when_hop_is_destination_or_repeats(self):
        trace = {"hops": [{"ttl": 1, "ip": "10.9.0.1"}, {"ttl": 2, "ip": "10.9.0.1"}, {"ttl": 3, "ip": "10.9.0.50"}],
                 "reached": True}
        g = self.graph([dev("aa:00:00:00:00:02", "10.9.0.50")], {"10.9.0.50": trace})
        for e in g["edges"]:
            self.assertNotEqual(e["source"], e["target"])
        self.assertEqual(len(self.edge_set(g)), len(g["edges"]))

    def test_inputs_not_mutated(self):
        d = dev("aa:00:00:00:00:01", "192.168.1.50")
        before = dict(d)
        self.graph([d])
        self.assertEqual(d, before)

    def test_empty_inventory(self):
        g = self.graph([])
        self.assertEqual([n["id"] for n in g["nodes"]], ["gateway"])
        self.assertEqual(g["stats"]["devices"], 0)


class StorageTests(unittest.TestCase):
    def make_db(self, d):
        path = str(Path(d) / "nd.db")
        conn = sqlite3.connect(path)
        conn.executescript(
            """CREATE TABLE devices (mac TEXT PRIMARY KEY, ip TEXT, hostname TEXT, vendor TEXT,
                 device_type TEXT, device_category TEXT, tags TEXT, connection_state TEXT,
                 interface TEXT, subnet TEXT, last_seen INTEGER, connected_to_ap TEXT, ap_name TEXT);
               CREATE TABLE device_overrides (mac TEXT PRIMARY KEY, hostname TEXT, device_type TEXT, tags TEXT);"""
        )
        conn.execute(
            "INSERT INTO devices (mac, ip, hostname, tags, connection_state) VALUES (?,?,?,?,?)",
            ("aa:00:00:00:00:02", "10.9.0.50", "remote", '["a"]', "online"),
        )
        conn.execute(
            "INSERT INTO device_overrides VALUES (?,?,?,?)",
            ("aa:00:00:00:00:02", "renamed", "Printer", '["b","c"]'),
        )
        conn.commit()
        conn.close()
        return path

    def test_trace_roundtrip_and_overrides(self):
        with tempfile.TemporaryDirectory() as d:
            conn = topology.connect(self.make_db(d))
            topology.store_trace(conn, "10.9.0.50", "aa:00:00:00:00:02",
                                 {"hops": [{"ttl": 1, "ip": "10.9.0.1", "rtt_ms": 1.0}], "reached": False, "method": "icmp"}, 500)
            topology.store_trace(conn, "10.9.0.50", "aa:00:00:00:00:02", {"hops": [], "reached": True}, 600)
            traces = topology.load_traces(conn)
            self.assertEqual(len(traces), 1)
            self.assertEqual(traces["10.9.0.50"]["collected_at"], 600)
            self.assertTrue(traces["10.9.0.50"]["reached"])
            devs = topology.load_devices(conn)
            self.assertEqual(devs[0]["hostname"], "renamed")
            self.assertEqual(devs[0]["device_type"], "Printer")
            self.assertEqual(devs[0]["tags"], ["b", "c"])
            topology.prune_traces(conn, 600 + topology.TRACE_RETENTION_SECONDS + 1)
            self.assertEqual(topology.load_traces(conn), {})
            conn.close()

    def test_run_cycle_traces_remote_host_and_writes_graph(self):
        with tempfile.TemporaryDirectory() as d:
            db = self.make_db(d)
            graph_path = str(Path(d) / "graph.json")
            result = {"hops": [{"ttl": 1, "ip": "192.168.1.2", "rtt_ms": 0.5}, {"ttl": 2, "ip": "10.9.0.50", "rtt_ms": 1.0}],
                      "reached": True}
            with mock.patch.object(topology, "local_interfaces", return_value=INTERFACES), \
                    mock.patch.object(topology, "default_route", return_value=None), \
                    mock.patch.object(topology, "load_config", return_value=dict(topology.DEFAULT_CONFIG)), \
                    mock.patch.object(topology, "run_traceroute", return_value=dict(result)) as tr:
                out = topology.run_cycle(db, graph_path)
                self.assertEqual(out["traced"], 1)
                tr.assert_called_once()
                out2 = topology.run_cycle(db, graph_path)
                self.assertEqual(out2["traced"], 0)
            graph = json.loads(Path(graph_path).read_text())
            ids = {n["id"] for n in graph["nodes"]}
            self.assertIn("hop:192.168.1.2", ids)
            self.assertEqual(graph["stats"]["traced_devices"], 1)

    def test_disabled_config_skips_probes_but_builds_graph(self):
        with tempfile.TemporaryDirectory() as d:
            db = self.make_db(d)
            graph_path = str(Path(d) / "graph.json")
            cfg = dict(topology.DEFAULT_CONFIG, enabled=False)
            with mock.patch.object(topology, "local_interfaces", return_value=INTERFACES), \
                    mock.patch.object(topology, "default_route", return_value=None), \
                    mock.patch.object(topology, "load_config", return_value=cfg), \
                    mock.patch.object(topology, "run_traceroute") as tr:
                out = topology.run_cycle(db, graph_path)
            tr.assert_not_called()
            self.assertEqual(out["traced"], 0)
            self.assertTrue(Path(graph_path).exists())

    def test_trace_one_rejects_unknown_and_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            db = self.make_db(d)
            self.assertEqual(topology.trace_one("not-an-ip", db)["status"], "error")
            self.assertEqual(topology.trace_one("10.1.1.1", db, str(Path(d) / "g.json"))["status"], "error")

    def test_trace_one_known_device(self):
        with tempfile.TemporaryDirectory() as d:
            db = self.make_db(d)
            graph_path = str(Path(d) / "g.json")
            result = {"hops": [{"ttl": 1, "ip": "10.9.0.50", "rtt_ms": 1.0}], "reached": True}
            with mock.patch.object(topology, "local_interfaces", return_value=INTERFACES), \
                    mock.patch.object(topology, "default_route", return_value=None), \
                    mock.patch.object(topology, "run_traceroute", return_value=dict(result)):
                out = topology.trace_one("10.9.0.50", db, graph_path)
            self.assertEqual(out["status"], "success")
            self.assertTrue(out["reached"])

    def test_missing_devices_table_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            conn = topology.connect(str(Path(d) / "empty.db"))
            self.assertEqual(topology.load_devices(conn), [])
            conn.close()


if __name__ == "__main__":
    unittest.main()
