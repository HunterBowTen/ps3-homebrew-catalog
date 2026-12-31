"""Offline tests for the catalog tools: python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import re  # noqa: E402

from catalog_lib import asset_pattern, console_only, find_source, norm_name  # noqa: E402
import base64  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402

import pkgfile  # noqa: E402
import resolve  # noqa: E402
import sync  # noqa: E402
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


class Author(unittest.TestCase):
    def test_text(self):
        self.assertEqual(resolve.author_text("bucanero", "Damián Parrino"), "bucanero (Damián Parrino)")
        self.assertEqual(resolve.author_text("theheroGAC", ""), "theheroGAC")
        self.assertEqual(resolve.author_text("Tha14", "Tha_14"), "Tha14")
        self.assertEqual(resolve.author_text("DropSonic0", "DropSonic"), "DropSonic0")
        self.assertEqual(resolve.author_text("gowithme-club", "gowithme.club"), "gowithme-club")
        self.assertEqual(resolve.author_text("MontyMcK", "Monty McKeefry"), "MontyMcK (Monty McKeefry)")

    def test_login(self):
        r = resolve.Resolver({}, owners={"aldostools": "aldostools"})
        self.assertEqual(resolve.author_login(r, {"github": {"repo": "bucanero/pkgi-ps3"}}, "x"), "bucanero")
        self.assertEqual(resolve.author_login(r, {"url": "https://x/y.pkg"}, "AldosTools"), "aldostools")
        self.assertEqual(resolve.author_login(r, {"url": "https://x/y.pkg"}, "Robo Hobo"), "")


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


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
SHA = "ab" * 32


def brew_export():
    apps = {f"pad{i}": {"name": f"Pad {i}", "version": "1", "category": "Games", "files": []} for i in range(100)}
    apps.update({
        "hometidy": {"name": "HomeTidy", "version": "1.4.0", "author": "orenatobr", "category": "Apps",
                     "date": "2026-12-07", "downloads": 753, "repo": None, "icon": "/v2/shots/ps3/1/icon-a.png",
                     "icon_png": base64.b64encode(PNG).decode(),
                     "files": [{"file": "hometidy_ps3_v1.4.0.pkg", "version": "1.4.0", "sha256": SHA,
                                "size": "1.2 MB", "url": "https://store.brewology.com/dl/1/hometidy.pkg",
                                "console_url": "http://store.brewology.com/dl/c/1/hometidy.pkg", "hosted": True,
                                "content_id": "UP0001-HOMETIDY0_00-0000000000000000"}]},
        "pkgi": {"name": "PKGi", "version": "1.3", "category": "Apps", "downloads": 9000, "files": []},
        "mirror": {"name": "Mirror Only", "version": "2", "category": "Emulators",
                   "files": [{"file": "m.pkg", "url": "https://store.brewology.com/dl/2/m.pkg", "console_url": "",
                              "hosted": False, "content_id": ""}]},
    })
    return {"schema": 1, "new_week": ["hometidy"], "month_top": [{"slug": "pkgi", "downloads": 8458}],
            "apps": apps}


class BrewologyExport(unittest.TestCase):
    def setUp(self):
        self._github = pkgfile.github
        pkgfile.github = lambda path: None          # offline: no repo is found
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        pkgfile.github = self._github

    def run_sync(self, sources):
        with open(os.path.join(self.tmp, "brewology.json"), "w") as f:
            json.dump(brew_export(), f)
        changes = []
        sync.sync_brewology(sources, changes, self.tmp, lambda m: None, icons_dir=os.path.join(self.tmp, "icons"))
        return changes

    def test_sync_links_adds_and_saves_icons(self):
        sources = [{"id": "pkgi", "name": "PKGi", "status": "active", "github": {"repo": "bucanero/pkgi-ps3"},
                    "origins": ["webman:mgr023"]}]
        self.run_sync(sources)
        by_id = {s["id"]: s for s in sources}
        self.assertIn("brewology:pkgi", by_id["pkgi"]["origins"])
        self.assertEqual(by_id["hometidy"]["status"], "review")      # only on Brewology
        self.assertEqual(by_id["hometidy"]["brewology"]["slug"], "hometidy")
        self.assertEqual(by_id["hometidy"]["category"], "Utilities")
        self.assertEqual(by_id["mirror-only"]["status"], "review")
        self.assertNotIn("pad1", by_id)                       # no package: not added
        with open(os.path.join(self.tmp, "icons", "hometidy.png"), "rb") as f:
            self.assertEqual(f.read(), PNG)
        with open(os.path.join(self.tmp, "brewology.json")) as f:
            self.assertNotIn("icon_png", f.read())            # icons leave the export once saved
        self.assertEqual(self.run_sync(sources), [])          # a second run changes nothing

    def test_resolve_brewology_copy_with_icon_and_ranks(self):
        export = brew_export()
        r = resolve.Resolver({}, export)
        icons = os.path.join(self.tmp, "icons")
        os.makedirs(os.path.join(icons, "brewology"))
        with open(os.path.join(icons, "brewology", "hometidy.png"), "wb") as f:
            f.write(PNG)
        src = {"id": "hometidy", "name": "HomeTidy", "category": "Utilities",
               "brewology": {"slug": "hometidy", "file": "^hometidy_ps3_v[0-9.]+\\.pkg$"},
               "origins": ["brewology:hometidy"]}
        url, entry, detail = resolve.build(src, r, icons, "https://raw/icons")
        self.assertEqual(url, "http://store.brewology.com/dl/c/1/hometidy.pkg")
        self.assertEqual(entry["title_id"], "HOMETIDY0")
        self.assertEqual(entry["size"], "1.2 MB")
        self.assertEqual(entry["sha256"], SHA)
        self.assertEqual(entry["version"], "1.4.0")
        self.assertEqual(entry["cover_url"], "https://raw/icons/brewology/hometidy.png")
        self.assertEqual(entry["new_rank"], 1)
        self.assertEqual(entry["downloads"], 753)
        self.assertEqual(detail["via"], "brewology")
        self.assertEqual(resolve.brewology_fields(export, "pkgi")["month_rank"], 1)
        self.assertEqual(resolve.brewology_fields(export, "pkgi")["month_downloads"], 8458)

    def test_pinned_app_takes_the_first_month_rank(self):
        data = {"a": {"name": "A", "month_rank": 1}, "b": {"name": "B", "pin": True},
                "c": {"name": "C"}, "d": {"name": "D", "month_rank": 2}}
        resolve.pin_ranks(data)
        self.assertEqual(data["b"], {"name": "B", "month_rank": 1})
        self.assertEqual((data["a"]["month_rank"], data["d"]["month_rank"]), (2, 3))
        self.assertNotIn("month_rank", data["c"])

    def test_resolve_refuses_unhosted_file(self):
        r = resolve.Resolver({}, brew_export())
        with self.assertRaises(ValueError):
            resolve.build({"id": "m", "name": "M", "brewology": {"slug": "mirror"}}, r, None, None)


if __name__ == "__main__":
    unittest.main()


class OneCoverEachTest(unittest.TestCase):
    def test_same_picture_stays_on_the_most_downloaded(self):
        with tempfile.TemporaryDirectory() as d:
            for name, body in (("a.png", b"same"), ("b.png", b"same"), ("c.png", b"other")):
                open(os.path.join(d, name), "wb").write(body)
            base = "https://x/icons"
            data = {"u1": {"name": "Moonlight PS3 (fork)", "cover_url": base + "/a.png", "downloads": 5},
                    "u2": {"name": "Moonlight PS3", "cover_url": base + "/b.png", "downloads": 90},
                    "u3": {"name": "Other", "cover_url": base + "/c.png"}}
            resolve.one_cover_each(data, d, base, lambda m: None)
            self.assertNotIn("cover_url", data["u1"])
            self.assertEqual(data["u2"]["cover_url"], base + "/b.png")
            self.assertEqual(data["u3"]["cover_url"], base + "/c.png")
