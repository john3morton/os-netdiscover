"""Build a realistic sample topology graph for UI previews (no firewall needed)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "opnsense" / "scripts" / "NetDiscover"))
import topology  # noqa: E402

INTERFACES = [
    {"name": "igb1", "ip": "192.168.1.1", "prefix": 24, "subnet": "192.168.1.0/24"},
    {"name": "igb2", "ip": "192.168.20.1", "prefix": 24, "subnet": "192.168.20.0/24"},
    {"name": "igb3", "ip": "192.168.30.1", "prefix": 24, "subnet": "192.168.30.0/24"},
]


def _dev(i, ip, host, vendor, dtype, cat, tags=(), state="online", **kw):
    return {
        "mac": "aa:bb:cc:00:%02x:%02x" % (i // 256, i % 256), "ip": ip, "hostname": host, "vendor": vendor,
        "device_type": dtype, "device_category": cat, "tags": list(tags), "connection_state": state,
        "last_seen": 1764600000 + i * 7, **kw,
    }


def sample_devices():
    d = [
        _dev(1, "192.168.1.2", "core-switch", "Ubiquiti", "Switch", "Network", ["infra"]),
        _dev(2, "192.168.1.3", "ap-living", "Ubiquiti", "Access Point", "Network", ["infra"]),
        _dev(3, "192.168.1.4", "ap-garage", "Ubiquiti", "Access Point", "Network", ["infra"]),
        _dev(4, "192.168.1.10", "johns-desktop", "Dell", "Desktop", "Computer", ["work"]),
        _dev(5, "192.168.1.11", "nas01", "Synology", "NAS", "Storage", ["infra"]),
        _dev(6, "192.168.1.12", "printer-office", "HP", "Printer", "Printer"),
        _dev(7, "192.168.1.13", "johns-macbook", "Apple", "Laptop", "Computer", ["work"], connected_to_ap="192.168.1.3", ap_name="ap-living"),
        _dev(8, "192.168.1.14", "iphone-john", "Apple", "iPhone", "Mobile", ["family"], connected_to_ap="192.168.1.3", ap_name="ap-living"),
        _dev(9, "192.168.1.15", "ipad-kids", "Apple", "iPad", "Mobile", ["family"], connected_to_ap="192.168.1.3", ap_name="ap-living"),
        _dev(10, "192.168.1.16", "pixel-jane", "Google", "Android Phone", "Mobile", ["family"], connected_to_ap="192.168.1.4", ap_name="ap-garage"),
        _dev(11, "192.168.1.17", "tv-livingroom", "Samsung", "Smart TV", "Media", ["media"], connected_to_ap="192.168.1.3", ap_name="ap-living"),
        _dev(12, "192.168.1.18", "old-laptop", "Lenovo", "Laptop", "Computer", [], state="offline"),
        _dev(13, "192.168.1.19", "retired-pi", "Raspberry Pi", "Computer", "Computer", [], state="gone"),
    ]
    iot = [("cam-front", "Hikvision", "IP Camera", "Camera"), ("cam-back", "Hikvision", "IP Camera", "Camera"),
           ("thermostat", "Ecobee", "Thermostat", "IoT"), ("plug-1", "TP-Link", "Smart Plug", "IoT"),
           ("plug-2", "TP-Link", "Smart Plug", "IoT"), ("bulb-hall", "Philips", "Smart Bulb", "IoT"),
           ("doorbell", "Ring", "Doorbell", "Camera"), ("speaker-kitchen", "Sonos", "Speaker", "Media"),
           ("shelly-1", "Shelly", "Relay", "IoT"), ("tasmota-fan", "Espressif", "Smart Switch", "IoT")]
    for n, (host, vendor, dtype, cat) in enumerate(iot):
        d.append(_dev(20 + n, f"192.168.20.{10 + n}", host, vendor, dtype, cat, ["iot"]))
    d += [
        _dev(40, "192.168.30.5", "guest-phone", "Samsung", "Android Phone", "Mobile", ["guest"]),
        _dev(41, "192.168.30.6", "guest-laptop", "HP", "Laptop", "Computer", ["guest"]),
        _dev(60, "10.50.0.20", "lab-server", "Supermicro", "Server", "Computer", ["lab"]),
        _dev(61, "10.50.0.21", "lab-nas", "QNAP", "NAS", "Storage", ["lab"]),
        _dev(62, "10.50.1.30", "remote-cam", "Axis", "IP Camera", "Camera", ["lab"]),
    ]
    return d


def sample_traces():
    def hops(*chain):
        return [{"ttl": i + 1, "ip": ip, "rtt_ms": None if ip is None else round(0.4 + i * 0.7, 3)} for i, ip in enumerate(chain)]

    return {
        "10.50.0.20": {"hops": hops("192.168.1.2", "10.50.0.1", "10.50.0.20"), "reached": True, "method": "icmp", "collected_at": 1764600100},
        "10.50.0.21": {"hops": hops("192.168.1.2", "10.50.0.1", "10.50.0.21"), "reached": True, "method": "icmp", "collected_at": 1764600100},
        "10.50.1.30": {"hops": hops("192.168.1.2", "10.50.0.1", None, "10.50.1.30"), "reached": True, "method": "icmp", "collected_at": 1764600100},
    }


def sample_graph():
    return topology.build_graph(
        sample_devices(), sample_traces(), INTERFACES,
        upstream={"gateway": "203.0.113.1", "iface": "igb0"}, hostname="opnsense", now=1764600200,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(sample_graph(), indent=2))
