#!/usr/bin/env python3
"""Second matching pass for packages the search pass missed.

usage: match_pass2.py matches.json > matches2.json
Candidates = known repos (HINTS) + every repo of each credited author (and AUTHOR_USERS),
filtered by name similarity, then confirmed by an asset of the same size or file name.
"""
import json, re, subprocess, sys

HINTS = {  # key -> repos worth checking first (still confirmed by assets)
    "mgr002": ["Zarh/ManaGunZ"],
    "mgr013": ["Zarh/ManaGunZ"],
    "mgr022": ["bucanero/ArtemisPS3"],
    "emu002": ["Calyps0man/ppsspp"],
    "emu007": ["scummvm/scummvm"],
    "player004": ["andoma/movian"],
    "emu019": ["trashy12-boop/Puffle3"],
}
AUTHOR_USERS = {  # credited name -> GitHub logins to scan
    "mohasi": ["mohasi"], "theheroGAC": ["theheroGAC"], "Calyps0man": ["Calyps0man"],
    "ZeBobbel": ["ZeBobbel"], "Cpasjuste": ["Cpasjuste"], "zar": ["Zarh"],
    "trashy12-boop": ["trashy12-boop"], "Videogames SCZ": ["Videogamesscz"],
}


def gh(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    try:
        return json.loads(r.stdout) if r.returncode == 0 else None
    except json.JSONDecodeError:
        return None


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def stem(s):
    return norm(re.sub(r"(ps3|mohasi|\.pkg$|_by_.*)", "", s, flags=re.I))


user_repos, assets_cache = {}, {}


def repos_of(login):
    if login not in user_repos:
        user_repos[login] = [r["full_name"] for r in (gh(f"users/{login}/repos?per_page=100") or [])]
    return user_repos[login]


def assets_of(repo):
    if repo not in assets_cache:
        rels = gh(f"repos/{repo}/releases?per_page=50") or []
        assets_cache[repo] = [(r["tag_name"], r.get("prerelease", False), a["name"], a["size"])
                              for r in rels if isinstance(r, dict) for a in r.get("assets", [])]
    return assets_cache[repo]


data = json.load(open(sys.argv[1]))
for e in data:
    if e["kind"] != "third_party" or e["confidence"] in ("exact", "name"):
        continue
    want = stem(e["file"]) or stem(e["name"])
    cands = list(HINTS.get(e["key"], []))
    for who, logins in AUTHOR_USERS.items():
        if who.lower() in (e.get("credited_author") or "").lower() or who.lower() in e["file"].lower():
            for login in logins:
                for repo in repos_of(login):
                    rn = norm(repo.split("/")[1])
                    if want and (want in rn or rn in want or stem(e["name"]) in rn):
                        cands.append(repo)
    if e.get("repo"):
        cands.append(e["repo"])
    best = None
    for repo in dict.fromkeys(cands):
        for tag, pre, aname, asize in assets_of(repo):
            if e.get("webman_size") and asize == e["webman_size"]:
                best = {"repo": repo, "confidence": "exact", "match_tag": tag, "match_asset": aname, "prerelease": pre}
                break
            if not best and (norm(aname) == norm(e["file"]) or (want and stem(aname) == want and aname.endswith(".pkg"))):
                best = {"repo": repo, "confidence": "name", "match_tag": tag, "match_asset": aname, "prerelease": pre}
        if best and best["confidence"] == "exact":
            break
    if not best and cands and e["confidence"] == "none":
        best = {"repo": cands[0], "confidence": "guess", "match_tag": None, "match_asset": None}
    if best:
        e.update(best)
    print(f"{e['confidence']:6} {e['name'][:40]:40} {e.get('repo')}", file=sys.stderr)

json.dump(data, sys.stdout, indent=1, ensure_ascii=False)
