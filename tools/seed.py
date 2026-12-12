#!/usr/bin/env python3
"""One-time build of catalog/sources.json from the two existing lists.

  * PKG Manager's curated list (pkg-manager-ps3/tools/homebrew-sources.json): names, categories, descriptions.
  * The webMAN seed (ps3-resources-seed/matches2.json + sources.json): 157 packages mapped back to authors.

Where both describe the same package (same repo, same asset or same app name) they become one entry that
keeps the curated text and records both origins. After this, edit catalog/sources.json by hand and let
tools/sync.py add new packages.

usage: seed.py [--pkg-manager PATH] [--seed DIR] [-o catalog/sources.json]
"""
import argparse
import json
import os
import re

from catalog_lib import (ROOT, SOURCES, WEBMAN_CATEGORY, asset_pattern, norm_name, save_sources, slug,
                         unique_id)


# Hand corrections applied on top of both lists (by id).
OVERRIDES = {
    # the author's newest builds are the "nightly" pre-release (1.42); 1.41 is from 2022
    "managunz": {"github": {"repo": "Zarh/ManaGunZ", "asset": r"^ManaGunZ_v[0-9.]+(_nightly_[0-9a-f]+)?\.pkg$",
                            "prerelease": True}},
    "managunz-file-manager": {"github": {"repo": "Zarh/ManaGunZ",
                                         "asset": r"^FileManager_v[0-9.]+(_nightly_[0-9a-f]+)?\.pkg$",
                                         "prerelease": True}},
}


def curated_entries(path):
    out = []
    for p in json.load(open(path, encoding="utf-8"))["projects"]:
        gh = {"repo": p["repo"]}
        if p.get("asset"):
            gh["asset"] = p["asset"]
        if p.get("prerelease"):
            gh["prerelease"] = True
        e = {"id": slug(p["name"]), "name": p["name"], "category": p.get("category", "Other"), "status": "active",
             "confidence": "curated", "description": p.get("description", ""), "github": gh,
             "origins": ["pkg-manager"]}
        if p.get("version"):
            e["version_from"] = p["version"]
        if p.get("developer"):
            e["developer"] = p["developer"]
        out.append(e)
    return out


def seed_entries(seed_dir):
    matches = {m["key"]: m for m in json.load(open(os.path.join(seed_dir, "matches2.json"), encoding="utf-8"))}
    out = []
    for s in json.load(open(os.path.join(seed_dir, "sources.json"), encoding="utf-8")):
        m = matches.get(s["id"], {})
        prefix = re.match(r"[a-z]+", s["id"]).group(0)
        e = {"id": slug(re.sub(r"\s+by\s+.+$", "", s["name"])), "name": s["name"],
             "category": WEBMAN_CATEGORY.get(prefix, "Other"), "status": "active", "confidence": s["confidence"],
             "origins": [f"webman:{s['id']}"], "content_id": s.get("content_id")}
        if s.get("author"):
            e["developer"] = s["author"]
        conf = s["confidence"]
        if conf in ("exact", "name", "known"):
            e["github"] = {"repo": s["repo"], "asset": s["asset"]}
            if s.get("prerelease"):
                e["github"]["prerelease"] = True
            e["url"] = s["webman_url"]          # served if the author's release ever stops resolving
            e["_match_asset"] = m.get("match_asset")
        elif conf == "own":
            repo, tag = s.get("repo"), s.get("tag")
            if repo == "aldostools/Resources":
                pass    # rolling releases used as folders: the url is the source, and sync.py follows moves
            elif repo:
                # versioned releases (webMAN-MOD 1.47.50, IRISMAN 4.91): follow the latest one
                e["github"] = {"repo": repo, "asset": asset_pattern(s["webman_url"].rsplit("/", 1)[-1])}
            e["url"] = s["webman_url"]
            e["developer"] = e.get("developer") or "aldostools"
        else:   # guess / none: serve webMAN's known-good copy until an author repo is confirmed
            e["url"] = s["webman_url"]
            if s.get("repo"):
                e["candidate_repo"] = s["repo"]
            e["note"] = "No author release confirmed; serving the copy webMAN MOD ships."
        if s.get("note"):
            e["note"] = s["note"]
        out.append({k: v for k, v in e.items() if v not in (None, "")})
    return out


def same_package(curated, seeded):
    a, b = curated.get("github", {}), seeded.get("github", {})
    if not a or not b or a["repo"].lower() != b["repo"].lower():
        return False
    asset = seeded.get("_match_asset")
    if asset and a.get("asset") and re.search(a["asset"], asset):
        return True
    x, y = norm_name(curated["name"]), norm_name(seeded["name"])
    return bool(x and y and (x in y or y in x))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pkg-manager", default=os.path.join(ROOT, "..", "pkg-manager-ps3", "tools",
                                                          "homebrew-sources.json"))
    ap.add_argument("--seed", default=os.path.join(ROOT, "ps3-resources-seed"))
    ap.add_argument("-o", "--output", default=SOURCES)
    args = ap.parse_args()

    curated, seeded = curated_entries(args.pkg_manager), seed_entries(args.seed)
    merged, used = list(curated), set()
    for s in seeded:
        twin = next((c for c in curated if same_package(c, s)), None)
        if twin:
            twin["origins"] += s["origins"]
            for key in ("content_id", "url", "developer"):
                if s.get(key) and not twin.get(key):
                    twin[key] = s[key]
            twin["confidence"] = s["confidence"]
            used.add(id(s))
        else:
            merged.append(s)
    taken = set()
    for e in merged:
        e.update(OVERRIDES.get(e["id"], {}))
        e.pop("_match_asset", None)
        e["id"] = unique_id(e["id"], taken)
        taken.add(e["id"])
    doc = {"schema": 1, "sources": merged}
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    save_sources(doc, args.output)
    print(f"{len(curated)} curated + {len(seeded)} webMAN = {len(merged)} sources "
          f"({len(used)} webMAN packages merged into curated ones) -> {args.output}")


if __name__ == "__main__":
    main()
