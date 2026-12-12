"""Offline tests for the catalog tools: python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import re  # noqa: E402

from catalog_lib import asset_pattern, console_only, find_source, norm_name  # noqa: E402
from resolve import tag_version  # noqa: E402
from sync import parse_brewology, parse_wm_apps, sync_webman  # noqa: E402

WM_APPS = """<XMBML>
<T key="mgr023"><P key="title"><>PKGi by bucanero</></P><P key="info"><>1.6 MB</></P></T>
<V id="mgr023_link"><A><T key="pkg_link">
  <P key="pkg_src"><>https://gh-proxy.com/github.com/aldostools/Resources/releases/download/Addons/pkgi-ps3.pkg</></P>
  <P key="content_id"><>UP0001-NP00PKGI3_00-0000000000000000</></P></T></A></V>
<T key="emu099"><P key="title"><>New Emu</></P></T>
<V id="emu099_link"><A><T key="pkg_link">
  <P key="pkg_src"><>github.com/aldostools/Resources/releases/download/Addons/NewEmu.pkg</></P>
  <P key="content_id"><>UP0001-NEWEMU001_00-0000000000000000</></P></T></A></V>
</XMBML>"""

BREW_LIST = """<link rel="canonical" href="https://store.brewology.com/ps3/apps/">
<div class="rows"><div class="row row-wide"><a class="ico ico-wide" href="/ps3/hometidy/"><img src="/i.png"></a>
<div class="t"><b><a href="/ps3/hometidy/" dir="auto">HomeTidy</a></b> <span class="v">v1.4.0</span><span class="by">orenatobr · Apps<span class="tag">pkg</span></span></div>
<div class="m"><b>Dec 7, 2026</b><br>753 downloads · 395 on GitHub</div></div>
<div class="row row-wide"><a class="ico ico-wide" href="/ps3/neon-lounge/"><img src="/i.png"></a>
<div class="t"><b><a href="/ps3/neon-lounge/" dir="auto">Neon &amp; Lounge</a></b> <span class="v">v1.20</span><span class="by">richard1222 · Apps</span></div>
<div class="m"><b>Nov 1, 2026</b><br>520 downloads</div></div></div>"""

BREW_DETAIL = """<script type="application/ld+json">{"@context":"https://schema.org","@type":"SoftwareApplication",
"name":"HomeTidy","applicationCategory":"UtilitiesApplication","softwareVersion":"1.4.0",
"author":{"@type":"Person","name":"orenatobr"},"datePublished":"2026-12-07",
"url":"https://store.brewology.com/ps3/hometidy/"}</script>
<div class="meta"><b>753</b> downloads here &middot; <a href="https://github.com/orenatobr/hometidy-ps3" rel="nofollow">Source code</a></div>"""


class AssetPattern(unittest.TestCase):
    def test_frees_versions_builds_and_hashes(self):
        cases = {"pkgi-ps3_v1.3.0.pkg": "pkgi-ps3_v2.0.11.pkg",
                 "ManaGunZ_v1.41_nightly_1a2b3c4.pkg": "ManaGunZ_v1.42_nightly_9b8c7d6.pkg",
                 "TEE-Vanced-PS3-V4-HEN-CFW.pkg": "TEE-Vanced-PS3-V5-HEN-CFW.pkg",
                 "PPSSPP_PS3_build_313.pkg": "PPSSPP_PS3_build_402.pkg"}
        for old, new in cases.items():
            self.assertRegex(new, asset_pattern(old), old)
            self.assertNotRegex("other-" + new, asset_pattern(old))


class TagVersion(unittest.TestCase):
    def test_tags(self):
        self.assertEqual(tag_version("v1.3.0"), "1.3.0")
        self.assertEqual(tag_version("4.91"), "4.91")
        self.assertEqual(tag_version("ppsspp_for_ps3_0.2_313"), "0.2_313")
        self.assertEqual(tag_version("Addons"), "")
        self.assertEqual(tag_version("latest"), "")


class Matching(unittest.TestCase):
    def test_norm_name(self):
        self.assertEqual(norm_name("PS3 ezRemote Client v1.2"), norm_name("ezRemote Client"))

    def test_find_source_by_repo_and_asset(self):
        sources = [{"id": "mgz", "name": "ManaGunZ", "github": {"repo": "Zarh/ManaGunZ", "asset": "^ManaGunZ_"}},
                   {"id": "fm", "name": "File Manager", "github": {"repo": "Zarh/ManaGunZ", "asset": "^FileManager_"}}]
        self.assertEqual(find_source(sources, repo="zarh/managunz", asset="FileManager_v1.pkg")["id"], "fm")
        self.assertIsNone(find_source(sources, repo="Zarh/Other"))


class ConsoleOnly(unittest.TestCase):
    def test_rule_and_overrides(self):
        self.assertTrue(console_only({"name": "VSH fix", "origins": ["webman:mod012"]}))
        self.assertTrue(console_only({"name": "Randomizer", "origins": ["webman:xmb003"]}))
        self.assertTrue(console_only({"name": "Tool", "url": "https://x/install_boot_plugins.txt.pkg"}))
        self.assertTrue(console_only({"name": "Saber Plugins"}))
        self.assertTrue(console_only({"name": "Reload XMB"}))
        self.assertFalse(console_only({"name": "PKGi", "origins": ["webman:mgr023"], "url": "https://x/pkgi-ps3.pkg"}))
        self.assertFalse(console_only({"name": "Doom", "github": {"repo": "a/b", "asset": "^doom-xmb-free\\.pkg$"},
                                       "console_only": False}))
        self.assertTrue(console_only({"name": "IRISMAN", "console_only": True}))


class WebMan(unittest.TestCase):
    def test_parse(self):
        items = parse_wm_apps(WM_APPS)
        self.assertEqual([i["key"] for i in items], ["mgr023", "emu099"])
        self.assertEqual(items[0]["author"], "bucanero")
        self.assertEqual(items[1]["url"], "https://github.com/aldostools/Resources/releases/download/Addons/NewEmu.pkg")

    def test_sync_adds_follows_and_marks_dropped(self):
        xml = WM_APPS + "".join(f'<V id="pad{i:03}_link"><P key="pkg_src"><>https://x/p{i}.pkg</></P></V>'
                                for i in range(20))
        sources = [{"id": "pkgi", "name": "PKGi", "origins": ["webman:mgr023"], "url": "https://old/pkgi.pkg",
                    "content_id": "UP0001-NP00PKGI3_00-0000000000000000"},
                   {"id": "gone", "name": "Gone", "origins": ["webman:app999"], "url": "https://x/gone.pkg"}]
        changes = []
        sync_webman(sources, changes, xml)
        by_id = {s["id"]: s for s in sources}
        self.assertTrue(by_id["pkgi"]["url"].endswith("/Addons/pkgi-ps3.pkg"))
        self.assertEqual(by_id["pkgi"]["seen_urls"], ["https://old/pkgi.pkg"])
        self.assertEqual(by_id["gone"]["upstream_gone"], ["webman"])
        self.assertEqual(by_id["new-emu"]["category"], "Emulators")
        self.assertEqual(by_id["new-emu"]["status"], "active")
        changes.clear()
        sync_webman(sources, changes, xml)      # a second run changes nothing
        self.assertEqual(changes, [])

    def test_renumbered_keys_follow_the_file(self):
        pad = "".join(f'<V id="pad{i:03}_link"><P key="pkg_src"><>https://x/p{i}.pkg</></P></V>' for i in range(20))
        xml = (WM_APPS.replace("mgr023", "mgr024").replace("emu099", "mgr023") + pad)
        pkgi_url = "https://github.com/aldostools/Resources/releases/download/Addons/pkgi-ps3.pkg"
        sources = [{"id": "pkgi", "name": "PKGi", "origins": ["webman:mgr023"], "url": pkgi_url,
                    "content_id": "UP0001-NP00PKGI3_00-0000000000000000"}]
        changes = []
        sync_webman(sources, changes, xml)
        by_id = {s["id"]: s for s in sources}
        self.assertEqual(by_id["pkgi"]["url"], pkgi_url)
        self.assertEqual(by_id["pkgi"]["origins"], ["webman:mgr024"])
        self.assertIn("new-emu", by_id)
        self.assertNotIn("upstream_gone", by_id["pkgi"])

    def test_version_bump_under_same_key(self):
        pad = "".join(f'<V id="pad{i:03}_link"><P key="pkg_src"><>https://x/p{i}.pkg</></P></V>' for i in range(20))
        old = "https://github.com/aldostools/webMAN-MOD/releases/download/1.47.50/prepISO_1.33.pkg"
        xml = ('<V id="app001_link"><P key="pkg_src"><>' + old.replace("1.47.50", "1.47.51").replace("1.33", "1.34")
               + "</></P></V>" + pad)
        sources = [{"id": "prepiso", "name": "prepISO", "origins": ["webman:app001"], "url": old}]
        changes = []
        sync_webman(sources, changes, xml)
        self.assertIn("1.47.51/prepISO_1.34.pkg", sources[0]["url"])
        self.assertEqual(len(sources), 1 + 20)

    def test_refuses_truncated_list(self):
        with self.assertRaises(RuntimeError):
            sync_webman([], [], WM_APPS)


class Brewology(unittest.TestCase):
    def test_list_page(self):
        apps = parse_brewology(BREW_LIST)
        self.assertEqual([a["slug"] for a in apps], ["hometidy", "neon-lounge"])
        self.assertEqual(apps[0]["version"], "1.4.0")
        self.assertEqual(apps[0]["author"], "orenatobr")
        self.assertEqual(apps[0]["category"], "Utilities")
        self.assertTrue(apps[0]["on_github"])
        self.assertEqual(apps[1]["name"], "Neon & Lounge")
        self.assertFalse(apps[1]["on_github"])

    def test_app_page(self):
        (app,) = parse_brewology(BREW_DETAIL)
        self.assertEqual(app["repo"], "orenatobr/hometidy-ps3")
        self.assertEqual(app["slug"], "hometidy")
        self.assertEqual(app["version"], "1.4.0")


if __name__ == "__main__":
    unittest.main()
