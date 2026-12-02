"""Static checks that the network map is wired into packaging, menu, ACL and UI."""

from __future__ import annotations

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "opnsense"


class NetworkMapPackagingTests(unittest.TestCase):
    def test_pkg_plist_lists_new_files(self):
        plist = (ROOT / "pkg-plist").read_text(encoding="utf-8")
        for rel in (
            "scripts/NetDiscover/topology.py",
            "mvc/app/controllers/OPNsense/NetDiscover/Api/TopologyController.php",
            "mvc/app/views/OPNsense/NetDiscover/map.volt",
            "www/js/netdiscover/map.js",
            "www/js/netdiscover/vendor/cytoscape.min.js",
            "www/js/netdiscover/vendor/cytoscape.LICENSE",
        ):
            self.assertIn(f"/usr/local/opnsense/{rel}", plist)
            self.assertTrue((SRC / rel).exists(), rel)
        self.assertIn("@dir /usr/local/opnsense/www/js/netdiscover/vendor", plist)

    def test_menu_and_controller_route(self):
        menu = ET.parse(SRC / "mvc/app/models/OPNsense/NetDiscover/Menu/Menu.xml").getroot()
        urls = [e.get("url") for e in menu.iter() if e.get("url")]
        self.assertIn("/ui/netdiscover/map", urls)
        ctl = (SRC / "mvc/app/controllers/OPNsense/NetDiscover/IndexController.php").read_text(encoding="utf-8")
        self.assertIn("function mapAction", ctl)
        self.assertIn("OPNsense/NetDiscover/map", ctl)

    def test_acl_covers_ui_and_api(self):
        acl = (SRC / "mvc/app/models/OPNsense/NetDiscover/ACL/ACL.xml").read_text(encoding="utf-8")
        ET.fromstring(acl)
        self.assertIn("ui/netdiscover/*", acl)
        self.assertIn("api/netdiscover/*", acl)

    def test_view_uses_only_local_assets(self):
        volt = (SRC / "mvc/app/views/OPNsense/NetDiscover/map.volt").read_text(encoding="utf-8")
        self.assertIn("/ui/js/netdiscover/vendor/cytoscape.min.js", volt)
        self.assertIn("/ui/js/netdiscover/map.js", volt)
        self.assertNotRegex(volt + (SRC / "www/js/netdiscover/map.js").read_text(encoding="utf-8"),
                            r"https?://(?!www\.w3\.org/2000/svg)")

    def test_api_actions_present_and_ipv4_validated(self):
        php = (SRC / "mvc/app/controllers/OPNsense/NetDiscover/Api/TopologyController.php").read_text(encoding="utf-8")
        for action in ("graphAction", "traceAction", "refreshAction"):
            self.assertIn(f"function {action}", php)
        self.assertIn("FILTER_FLAG_IPV4", php)
        self.assertIn("escapeshellarg", php)

    def test_schema_has_trace_table(self):
        sql = (SRC / "scripts/NetDiscover/db_schema.sql").read_text(encoding="utf-8")
        self.assertRegex(sql, r"CREATE TABLE IF NOT EXISTS topology_traces")

    def test_daemon_hooks_topology(self):
        daemon = (SRC / "scripts/NetDiscover/netdiscoverd.py").read_text(encoding="utf-8")
        self.assertIn("from topology import run_cycle_async", daemon)
        self.assertIn("topology_cycle_async(DB_FILE)", daemon)

    def test_topology_script_is_executable_in_git_tree(self):
        self.assertTrue((SRC / "scripts/NetDiscover/topology.py").read_text(encoding="utf-8").startswith("#!"))

    def test_map_version_badge_matches_makefile(self):
        version = re.search(r"^PLUGIN_VERSION=\s*(\S+)", (ROOT / "Makefile").read_text(encoding="utf-8"), re.M).group(1)
        volt = (SRC / "mvc/app/views/OPNsense/NetDiscover/map.volt").read_text(encoding="utf-8")
        self.assertIn(f">v{version}<", volt)


if __name__ == "__main__":
    unittest.main()
