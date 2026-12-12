#!/usr/bin/env python3
"""Turn matches2.json into sources.json (resolver input) and REVIEW.md (what to check by hand).

usage: build_sources.py matches2.json
"""
import json, re, sys

# Packages whose source repo is known even though the file differs from aldostools' copy.
OVERRIDES = {
    # "File Manager by mohasi" only shares a file name with Cruyfford's app
    "mgr012": {"repo": None, "confidence": "none"},
    "emu002": {"repo": "Calyps0man/ppsspp", "asset": r"HEN-experimental\.pkg$", "prerelease": True,
               "confidence": "known", "note": "aldostools repackages the HEN build under a fixed name"},
}


def asset_pattern(name):
    """pkgi-ps3_v1.3.0.pkg -> ^pkgi-ps3_v[0-9.]+\\.pkg$ ; keeps the name, frees the version."""
    p = re.escape(name)
    p = re.sub(r"\d+(?:\\\.\d+)+", r"[0-9.]+", p)       # 1.3.0 -> [0-9.]+
    p = re.sub(r"(?<=[_\-])\d{2,}(?=\\\.pkg|_|-)", r"[0-9]+", p)  # build numbers
    p = re.sub(r"(?<=[_\-])[0-9a-f]{7,40}(?=\\\.pkg|_|\\-)", r"[0-9a-f]+", p)  # commit hashes
    p = re.sub(r"(?<=[_\-])[Vv]\d+(?=\\\-|_|\\\.pkg)", r"[Vv][0-9]+", p)  # V4
    return "^" + p + "$"


data = json.load(open(sys.argv[1]))
sources, review = [], {"exact": [], "name": [], "known": [], "guess": [], "none": [], "own": []}
for e in data:
    e = {**e, **OVERRIDES.get(e["key"], {})}
    conf = e["confidence"]
    src = {"id": e["key"], "name": e["name"], "author": e.get("credited_author"), "confidence": conf,
           "webman_url": e["webman_url"], "content_id": e.get("content_id")}
    if conf == "own":
        # aldostools' own mods, launchers, web apps: he is the source, pin the file
        src.update(repo=e["webman_repo"], tag=e["webman_tag"], asset="^" + re.escape(e["file"]) + "$")
    elif conf in ("exact", "name"):
        src.update(repo=e["repo"], asset=asset_pattern(e["match_asset"]), prerelease=bool(e.get("prerelease")),
                   matched_tag=e["match_tag"])
    elif conf == "known":
        src.update(repo=e["repo"], asset=e["asset"], prerelease=e["prerelease"], note=e["note"])
    elif conf == "guess":
        # repo likely right but no asset proved it: keep serving the known-good copy until checked
        src.update(repo=e["repo"], asset=None, fallback_url=e["webman_url"], needs_review=True)
    else:
        e["confidence"] = "none"
        src.update(repo=None, asset=None, fallback_url=e["webman_url"], needs_review=True)
    sources.append(src)
    review[conf].append(src)

json.dump(sources, open("sources.json", "w"), indent=1, ensure_ascii=False)

lines = ["# Seed review", "",
         f"{len(sources)} packages from webMAN MOD's wm_apps.xml. "
         "`exact` = an author release asset has the same byte size as aldostools' copy; "
         "`name` = same file name; `known` = set by hand; `guess` = repo found, no asset proved it; "
         "`none` = no GitHub source found; `own` = aldostools' own work (mods, launchers, web apps).", ""]
for conf in ("exact", "name", "known", "guess", "none", "own"):
    rows = review[conf]
    lines += [f"## {conf} ({len(rows)})", ""]
    if conf == "own":
        tags = {}
        for s in rows:
            tags.setdefault(s["tag"], []).append(s["name"])
        lines += [f"- `{t}`: {len(n)} packages ({', '.join(n[:6])}{', …' if len(n) > 6 else ''})" for t, n in sorted(tags.items(), key=lambda kv: str(kv[0]))]
    else:
        lines += ["| ID | App | Author repo | Asset / note |", "| --- | --- | --- | --- |"]
        for s in rows:
            repo = f"[{s['repo']}](https://github.com/{s['repo']})" if s.get("repo") else "—"
            what = s.get("asset") or s.get("note") or f"fallback: {s['fallback_url'].rsplit('/', 1)[-1]}"
            lines.append(f"| {s['id']} | {s['name']} | {repo} | `{what}` |")
    lines.append("")
open("REVIEW.md", "w").write("\n".join(lines))
print({k: len(v) for k, v in review.items()})
