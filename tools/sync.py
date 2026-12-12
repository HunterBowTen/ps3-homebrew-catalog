#!/usr/bin/env python3
"""Sync catalog/sources.json with upstream package lists.

Upstreams:
  webman     webMAN MOD's wm_apps.xml on GitHub. New packages are added as active (webMAN already ships them);
             a changed download URL is followed; packages webMAN dropped are marked, never deleted.
  topics     GitHub repositories tagged ps3-homebrew (and the other --topic values) whose releases carry a
             .pkg. New ones are added with status "review".
  brewology  Pages of store.brewology.com that you saved from your browser into inbox/brewology/
             (list pages such as /ps3/apps/?page=2, or app pages). Brewology blocks scripted requests with a
             Cloudflare check, so this tool never fetches it. Apps are matched to their GitHub repos and new
             ones are added with status "review".

Nothing with status "review" is published: set it to "active" in sources.json after a look.
A summary of every change is written to catalog/sync-report.md.

usage: sync.py [--only webman,topics,brewology] [--dry-run]
"""
import argparse
import datetime
import glob
import html
import json
import os
import re
import sys

import pkgfile
from catalog_lib import (BREWOLOGY_CATEGORY, CATALOG, ROOT, SOURCES, WEBMAN_CATEGORY, asset_pattern,
                         find_source, load_sources, norm_name, save_sources, slug, unique_id)

WM_APPS = ("https://raw.githubusercontent.com/aldostools/webMAN-MOD/master/"
           "_Projects_/updater/pkgfiles/USRDIR/xml/wm_apps.xml")
TOPICS = ("ps3-homebrew", "psl1ght", "ps3-hen")
BREWOLOGY_INBOX = os.path.join(ROOT, "inbox", "brewology")
TODAY = datetime.date.today().isoformat()


# ----------------------------------------------------------------------------------------------- webMAN ----
def parse_wm_apps(xml):
    """[{key, name, author, url, content_id}] for every downloadable package in wm_apps.xml."""
    titles = {}
    for key, body in re.findall(r'<T key="([^"]+)"[^>]*>(.*?)</T>', xml, re.S):
        t = re.search(r'<P key="title"><>([^<]*)</>', body)
        if t:
            titles[key] = html.unescape(t.group(1).strip())
    out = []
    for key, body in re.findall(r'<V id="([^"]+)_link">(.*?)</V>', xml, re.S):
        src = re.search(r'<P key="pkg_src"><>([^<]*)</>', body)
        if not src:
            continue
        url = re.sub(r"^(https?://)?gh-proxy\.com/", "", src.group(1).strip())
        if not url.startswith("http"):
            url = "https://" + url
        cid = re.search(r'<P key="content_id"><>([^<]*)</>', body)
        title = titles.get(key, key)
        by = re.search(r"\s+by\s+(.+)$", title)
        out.append({"key": key, "name": title, "author": by.group(1).strip() if by else None, "url": url,
                    "content_id": cid.group(1).strip() if cid else None})
    return out


def same_app(source, item):
    """True when webMAN's new URL for a key is a new version of the source's file, not another app."""
    if not source.get("url"):
        return False
    if source.get("content_id") and source["content_id"] == item.get("content_id"):
        return True
    old, new = source["url"].rsplit("/", 1)[-1], item["url"].rsplit("/", 1)[-1]
    return bool(re.search(asset_pattern(old), new))


def sync_webman(sources, changes, xml=None):
    if xml is None:
        status, _, body = pkgfile.http_get(WM_APPS)
        if status != 200:
            raise RuntimeError(f"wm_apps.xml: HTTP {status}")
        xml = body.decode("utf-8", "replace")
    items = parse_wm_apps(xml)
    if len(items) < 20:     # a broken or truncated download must not mark everything as dropped
        raise RuntimeError(f"wm_apps.xml lists only {len(items)} packages; not syncing")
    seen, taken = set(), {s["id"] for s in sources}
    for it in items:
        origin = f"webman:{it['key']}"
        seen.add(origin)
        # webMAN renumbers its keys when it inserts an app, so the file URL identifies a package first
        s = find_source(sources, url=it["url"])
        if not s:
            s = find_source(sources, origin=origin)
            if s and not same_app(s, it):
                s = None                    # the key now belongs to a different app
            elif s:
                s.setdefault("seen_urls", []).append(s["url"])
                changes.append(("webman", "url", s["id"], f"{s['url']} -> {it['url']}"))
                s["url"] = it["url"]
        if s:
            old = [o for o in s.get("origins", []) if o.startswith("webman:") and o != origin]
            if origin not in s.setdefault("origins", []):
                for o in old:
                    if not any(i["key"] == o[7:] and i["url"] == s.get("url") for i in items):
                        s["origins"].remove(o)
                s["origins"].append(origin)
            if "webman" in s.get("upstream_gone", []):
                s["upstream_gone"].remove("webman")
                if not s["upstream_gone"]:
                    del s["upstream_gone"]
                changes.append(("webman", "back", s["id"], "listed in webMAN again"))
            continue
        twin = next((x for x in sources if norm_name(x["name"]) == norm_name(it["name"])
                     and not any(o.startswith("webman:") for o in x.get("origins", []))), None)
        if twin:    # an app we already carry from another list (usually from the author's own release)
            twin.setdefault("origins", []).append(origin)
            twin.setdefault("url", it["url"])
            changes.append(("webman", "linked", twin["id"], it["name"]))
            continue
        prefix = re.match(r"[a-z]+", it["key"]).group(0)
        name = it["name"]
        new = {"id": unique_id(slug(re.sub(r"\s+by\s+.+$", "", name)), taken), "name": name,
               "category": WEBMAN_CATEGORY.get(prefix, "Other"), "status": "active", "confidence": "none",
               "url": it["url"], "content_id": it["content_id"], "origins": [origin], "added": TODAY,
               "note": "New in webMAN MOD; serving its copy until an author release is confirmed."}
        if it["author"]:
            new["developer"] = it["author"]
        new = {k: v for k, v in new.items() if v}
        taken.add(new["id"])
        sources.append(new)
        changes.append(("webman", "added", new["id"], name))
    for s in sources:
        gone = [o for o in s.get("origins", []) if o.startswith("webman:") and o not in seen]
        if gone and len(gone) == len([o for o in s["origins"] if o.startswith("webman:")]) \
                and "webman" not in s.get("upstream_gone", []):
            s.setdefault("upstream_gone", []).append("webman")
            changes.append(("webman", "dropped", s["id"], "no longer in wm_apps.xml"))


# ----------------------------------------------------------------------------------------------- GitHub ----
def pkg_assets(repo):
    """.pkg asset names of the newest release that has any, and that release's tag; ([], None) if none."""
    for release in pkgfile.github(f"/repos/{repo}/releases?per_page=5") or []:
        if release.get("draft"):
            continue
        names = [a["name"] for a in release.get("assets", []) if a["name"].lower().endswith(".pkg")]
        if names:
            return names, release
    return [], None


def review_entry(repo, info, names, release, taken, origin, name=None, category="Other", extra=None):
    pick = sorted(names, key=lambda n: (("hen" not in n.lower()), len(n)))[0]
    e = {"id": unique_id(slug(name or info.get("name") or repo.split("/")[1]), taken),
         "name": name or info.get("name") or repo.split("/")[1], "category": category, "status": "review",
         "confidence": "discovered", "description": (info.get("description") or "").strip(),
         "github": {"repo": info.get("full_name") or repo, "asset": asset_pattern(pick)},
         "origins": [origin], "added": TODAY}
    if release.get("prerelease"):
        e["github"]["prerelease"] = True
    if len(names) > 1:
        e["note"] = f"Release {release['tag_name']} has {len(names)} packages: {', '.join(names)}. Pick one."
    e.update(extra or {})
    taken.add(e["id"])
    return {k: v for k, v in e.items() if v not in ("", None)}


def sync_topics(sources, changes, topics, log):
    taken = {s["id"] for s in sources}
    known = {(s.get("github") or {}).get("repo", "").lower() for s in sources} | \
            {s.get("candidate_repo", "").lower() for s in sources}
    for topic in topics:
        page = pkgfile.github(f"/search/repositories?q=topic:{topic}+fork:true&sort=updated&per_page=100") or {}
        repos = page.get("items", [])
        log(f"topic {topic}: {len(repos)} repositories")
        for info in repos:
            repo = info["full_name"]
            if repo.lower() in known or info.get("archived"):
                continue
            known.add(repo.lower())
            names, release = pkg_assets(repo)
            if not names:
                continue
            e = review_entry(repo, info, names, release, taken, f"topic:{topic}")
            sources.append(e)
            changes.append(("topics", "added", e["id"], f"{repo} ({release['tag_name']})"))


# -------------------------------------------------------------------------------------------- Brewology ----
def text(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def parse_brewology(page):
    """Apps on one saved Brewology page: a list page gives rows, an app page gives one fuller entry."""
    apps = []
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
    if ld:
        try:
            data = json.loads(ld.group(1))
        except ValueError:
            data = {}
        if data.get("@type") == "SoftwareApplication":
            repo = re.search(r'href="https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?"', page)
            slug_m = re.search(r"store\.brewology\.com/ps3/([^/]+)/", data.get("url", ""))
            apps.append({"slug": slug_m.group(1) if slug_m else slug(data.get("name", "")),
                         "name": data.get("name", ""), "version": data.get("softwareVersion", ""),
                         "author": (data.get("author") or {}).get("name", ""),
                         "category": BREWOLOGY_CATEGORY.get((data.get("applicationCategory") or "").lower(), "Other"),
                         "repo": repo.group(1) if repo else None, "date": data.get("datePublished", ""),
                         "license": data.get("license")})
            return apps
    section = re.search(r'<link rel="canonical" href="https://store\.brewology\.com/ps3/([a-z-]+)/', page)
    for row in page.split('<div class="row row-wide">')[1:]:
        a = re.search(r'<b><a href="/ps3/([^/"]+)/"[^>]*>(.*?)</a></b>', row, re.S)
        if not a:
            continue
        by = re.search(r'<span class="by">(.*?)(?:<span class="tag"|</span>)', row, re.S)
        author, _, cat = text(by.group(1) if by else "").partition(" · ")
        version = re.search(r'<span class="v">(.*?)</span>', row, re.S)
        apps.append({"slug": a.group(1), "name": text(a.group(2)), "version": text(version.group(1) if version else "").lstrip("vV"),
                     "author": author.strip(), "repo": None, "on_github": " on GitHub" in row,
                     "category": BREWOLOGY_CATEGORY.get((cat or (section.group(1) if section else "")).strip().lower(),
                                                        "Other")})
    return apps


def find_repo(app, log):
    """Brewology's author is usually the GitHub login: look for that user's repo with a .pkg release."""
    author = re.sub(r"[^\w.-]", "", app.get("author") or "")
    if not author:
        return None
    q = re.sub(r"[^\w ]", " ", app["name"]).strip()
    found = pkgfile.github(f"/search/repositories?q={'+'.join(q.split()[:4])}+user:{author}+fork:true&per_page=5")
    for info in (found or {}).get("items", []):
        if pkg_assets(info["full_name"])[0]:
            return info["full_name"]
    return None


def sync_brewology(sources, changes, inbox, log):
    files = sorted(glob.glob(os.path.join(inbox, "*.htm*")))
    if not files:
        log(f"brewology: no saved pages in {inbox}")
        return
    apps = {}
    for path in files:
        for app in parse_brewology(open(path, encoding="utf-8", errors="replace").read()):
            prev = apps.get(app["slug"], {})
            apps[app["slug"]] = {**prev, **{k: v for k, v in app.items() if v not in (None, "")}}
    log(f"brewology: {len(apps)} apps in {len(files)} saved pages")
    taken = {s["id"] for s in sources}
    by_name = {norm_name(s["name"]): s for s in sources}
    for app in apps.values():
        origin = f"brewology:{app['slug']}"
        s = find_source(sources, origin=origin) or (app.get("repo") and find_source(sources, repo=app["repo"])) \
            or by_name.get(norm_name(app["name"]))
        if s:
            if origin not in s.setdefault("origins", []):
                s["origins"].append(origin)
                changes.append(("brewology", "linked", s["id"], app["name"]))
            if app.get("repo") and not s.get("github") and s.get("candidate_repo", "").lower() != app["repo"].lower():
                s["candidate_repo"] = app["repo"]
                changes.append(("brewology", "repo", s["id"], f"Brewology links {app['repo']}"))
            continue
        repo = app.get("repo") or (find_repo(app, log) if app.get("on_github", True) else None)
        info = pkgfile.github(f"/repos/{repo}") if repo else None
        names, release = pkg_assets(repo) if info else ([], None)
        if names:
            e = review_entry(repo, info, names, release, taken, origin, name=app["name"],
                             category=app.get("category", "Other"),
                             extra={"developer": app.get("author"), "brewology_version": app.get("version")})
            changes.append(("brewology", "added", e["id"], f"{app['name']} -> {repo}"))
        else:
            e = {"id": unique_id(slug(app["name"]), taken), "name": app["name"],
                 "category": app.get("category", "Other"), "status": "review", "confidence": "none",
                 "developer": app.get("author"), "origins": [origin], "added": TODAY,
                 "brewology_version": app.get("version"),
                 "note": "On Brewology, no GitHub release found. Add a github or url source to publish it."}
            e = {k: v for k, v in e.items() if v}
            taken.add(e["id"])
            changes.append(("brewology", "added", e["id"], f"{app['name']} (no GitHub source)"))
        sources.append(e)
        by_name[norm_name(e["name"])] = e


# ------------------------------------------------------------------------------------------------- main ----
def write_report(changes, path):
    lines = [f"# Sync {TODAY}", ""]
    if not changes:
        lines.append("No changes.")
    for upstream in ("webman", "topics", "brewology"):
        rows = [c for c in changes if c[0] == upstream]
        if rows:
            lines += [f"## {upstream} ({len(rows)})", "", "| Change | Source | Detail |", "| --- | --- | --- |"]
            lines += [f"| {kind} | `{sid}` | {detail} |" for _, kind, sid, detail in rows]
            lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default="webman,topics,brewology", help="comma-separated upstreams to sync")
    ap.add_argument("--topic", action="append", help=f"GitHub topic to scan (default: {', '.join(TOPICS)})")
    ap.add_argument("--brewology-inbox", default=BREWOLOGY_INBOX)
    ap.add_argument("--wm-apps", help="read wm_apps.xml from this file instead of GitHub")
    ap.add_argument("-s", "--sources", default=SOURCES)
    ap.add_argument("--dry-run", action="store_true", help="report changes without writing sources.json")
    args = ap.parse_args()
    log = lambda m: print(m, file=sys.stderr)

    doc = load_sources(args.sources)
    sources, changes, failed = doc["sources"], [], []
    steps = {"webman": lambda: sync_webman(sources, changes, open(args.wm_apps, encoding="utf-8").read()
                                           if args.wm_apps else None),
             "topics": lambda: sync_topics(sources, changes, args.topic or TOPICS, log),
             "brewology": lambda: sync_brewology(sources, changes, args.brewology_inbox, log)}
    for name in args.only.split(","):
        try:
            steps[name.strip()]()
        except pkgfile.RateLimited as e:
            log(f"stopped: {e}")
            failed.append(name)
            break
        except Exception as e:
            log(f"{name}: {e}")
            failed.append(name)
    for upstream, kind, sid, detail in changes:
        log(f"{upstream:<10} {kind:<8} {sid:<28} {detail}")
    log(f"{len(changes)} changes; {sum(1 for s in sources if s.get('status') == 'review')} sources wait for review")
    if not args.dry_run:
        save_sources(doc, args.sources)
        write_report(changes, os.path.join(CATALOG, "sync-report.md"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
