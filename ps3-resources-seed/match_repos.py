#!/usr/bin/env python3
"""Match each third-party package in catalog.json to its author's GitHub repo.

usage: match_repos.py catalog.json > matches.json   (needs `gh` logged in)

For each package mirrored in aldostools/Resources (Addons, RetroArch_CE):
  1. search GitHub repos by the app name (+ credited author),
  2. for the top candidates, scan their releases for an asset with the same
     file name or the same byte size as the aldostools copy,
  3. record confidence: exact (same size), name (same file name), guess (repo found, no asset match), none.
Everything else (MODS, XMB_Randomizers, WebApps, Launchers, webMAN releases) is aldostools' own work.
"""
import json, re, subprocess, sys, time

THIRD_PARTY_TAGS = {"Addons", "RetroArch_CE"}


def gh(*args):
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


catalog = json.load(open(sys.argv[1]))

# sizes of aldostools' copies, one call per release tag
sizes = {}
for tag in sorted({c["webman_tag"] for c in catalog if c["webman_tag"] in THIRD_PARTY_TAGS}):
    rel = gh(f"repos/aldostools/Resources/releases/tags/{tag}") or {}
    for a in rel.get("assets", []):
        sizes[(tag, a["name"])] = (a["size"], a["updated_at"])

release_cache = {}


def assets_of(repo):
    if repo not in release_cache:
        rels = gh(f"repos/{repo}/releases?per_page=30") or []
        release_cache[repo] = [(r["tag_name"], r.get("prerelease", False), a["name"], a["size"])
                               for r in rels if isinstance(r, dict) for a in r.get("assets", [])]
    return release_cache[repo]


SKIP_WORDS = r"\b(ps3|for|the|v?\d+(\.\d+)*[a-z]?|hen|cfw|pkg|beta|mod|edition)\b"

out = []
for c in catalog:
    entry = dict(c)
    if c["webman_tag"] not in THIRD_PARTY_TAGS:
        entry.update(kind="aldostools", repo=c["webman_repo"], confidence="own")
        out.append(entry)
        continue
    size, uploaded = sizes.get((c["webman_tag"], c["file"]), (None, None))
    entry.update(kind="third_party", webman_size=size, webman_uploaded=uploaded)

    name_q = re.sub(SKIP_WORDS, " ", re.sub(r"[\[\]()]", " ", c["name"]), flags=re.I).strip()
    file_q = re.sub(SKIP_WORDS, " ", re.sub(r"[_\-.]", " ", c["file"].rsplit(".", 1)[0]), flags=re.I).strip()
    queries = []
    if c["credited_author"]:
        queries.append(f"{name_q} user:{c['credited_author'].split()[0]}")
    queries += [f"{name_q} ps3", f"{file_q} ps3"]

    candidates = []
    for q in dict.fromkeys(q for q in queries if q.strip()):
        res = gh("-X", "GET", "search/repositories", "-f", f"q={q}", "-f", "per_page=5") or {}
        time.sleep(2.2)  # search API: 30 requests a minute
        for item in res.get("items", []):
            if item["full_name"] != "aldostools/Resources" and item["full_name"] not in candidates:
                candidates.append(item["full_name"])
        if len(candidates) >= 6:
            break

    best = {"repo": None, "confidence": "none", "match_tag": None, "match_asset": None}
    for repo in candidates[:6]:
        for tag, pre, aname, asize in assets_of(repo):
            if size and asize == size:
                best = {"repo": repo, "confidence": "exact", "match_tag": tag, "match_asset": aname, "prerelease": pre}
                break
            if best["confidence"] in ("none", "guess") and norm(aname) == norm(c["file"]):
                best = {"repo": repo, "confidence": "name", "match_tag": tag, "match_asset": aname, "prerelease": pre}
        if best["confidence"] == "exact":
            break
        if best["confidence"] == "none" and any(a[2].lower().endswith(".pkg") for a in assets_of(repo)):
            best = {"repo": repo, "confidence": "guess", "match_tag": None, "match_asset": None}
    entry.update(best, candidates=candidates[:6])
    print(f"{best['confidence']:6} {c['name'][:40]:40} {best['repo']}", file=sys.stderr)
    out.append(entry)

json.dump(out, sys.stdout, indent=1, ensure_ascii=False)
