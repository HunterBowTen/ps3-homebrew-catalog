#!/usr/bin/env python3
"""Sync catalog/sources.json with upstream package lists.

Upstreams:
  webman     webMAN MOD's wm_apps.xml on GitHub. New packages are added as active (webMAN already ships them);
             a changed download URL is followed; packages webMAN dropped are marked, never deleted.
  topics     GitHub repositories tagged ps3-homebrew (and the other --topic values) whose releases carry a
             .pkg. New ones are added with status "review".
  brewology  inbox/brewology/brewology.json, saved by tools/brewology-export.js in your browser (Brewology
             blocks scripted requests with a Cloudflare check, so this tool never fetches it). Apps are matched
             to our sources; new ones follow the author's GitHub release when the store page links one
             (active), otherwise the package Brewology hosts (review). Its icons are saved to catalog/icons/brewology/. Without an export,
             pages saved by hand into inbox/brewology/ are read instead (new apps then wait for review).

Nothing with status "review" is published: set it to "active" in sources.json after a look.
A summary of every change is written to catalog/sync-report.md.

usage: sync.py [--only webman,topics,brewology] [--dry-run]
"""
import argparse
import base64
import datetime
import glob
import html
import json
import os
import re
import sys

import pkgfile
from catalog_lib import (BREWOLOGY_CATEGORY, BREWOLOGY_EXPORT, BREWOLOGY_ICONS, CATALOG, ROOT, SOURCES,
                         WEBMAN_CATEGORY, asset_pattern, brewology_slug, find_source, load_brewology, load_sources,
                         norm_name, save_sources, slug, unique_id)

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


def brewology_package(app):
    """The file to install from a Brewology app: its first .pkg (Brewology lists the main file first)."""
    return next((f for f in app.get("files") or [] if f.get("file", "").lower().endswith(".pkg")), None)


def save_brewology_icons(export, icons_dir, log):
    """Write the icons embedded in the export to icons_dir/<slug>.png; True when any was written."""
    wrote = 0
    for name, app in export["apps"].items():
        data = app.pop("icon_png", None)
        if not data:
            continue
        try:
            png = base64.b64decode(data)
        except ValueError:
            continue
        if png[:8] != b"\x89PNG\r\n\x1a\n":
            log(f"brewology: {name} icon is not a PNG; skipped")
            continue
        os.makedirs(icons_dir, exist_ok=True)
        with open(os.path.join(icons_dir, name + ".png"), "wb") as f:
            f.write(png)
        wrote += 1
    if wrote:
        log(f"brewology: {wrote} icons saved to {icons_dir}")
    return wrote > 0


def sync_brewology_export(sources, changes, export, log):
    """Link Brewology apps to our sources and add the ones we do not carry."""
    apps = export["apps"]
    taken = {s["id"] for s in sources}
    # content IDs of our sources: the list's, or the one the last resolve read from the package
    by_cid = {s["content_id"]: s for s in sources if s.get("content_id")}
    try:
        with open(os.path.join(CATALOG, "index.json"), encoding="utf-8") as f:
            resolved = {a["id"]: a.get("content_id") for a in json.load(f).get("apps", [])}
    except (OSError, ValueError):
        resolved = {}
    for src in sources:
        if resolved.get(src["id"]):
            by_cid.setdefault(resolved[src["id"]], src)
    # a content ID several sources share (webMAN's add-ons are all UP0001-INSTALLER_00-...) names no one app
    counts = {}
    for src in sources:
        for cid in {src.get("content_id"), resolved.get(src["id"])} - {None, ""}:
            counts[cid] = counts.get(cid, 0) + 1
    by_cid = {cid: src for cid, src in by_cid.items() if counts.get(cid, 0) == 1}
    by_name = {norm_name(s["name"]): s for s in sources}

    def exact(name, app):
        """The source an app is: already linked, same repo and file, or same download."""
        pkg, repo = brewology_package(app), app.get("repo")
        # a repo can hold several apps (aldostools/webMAN-MOD): the repo matches only with the same file
        same_repo = [x for x in sources if repo and (x.get("github") or {}).get("repo", "").lower() == repo.lower()]
        by_repo = find_source(sources, repo=repo, asset=pkg["file"]) if repo and pkg else None
        if by_repo is None and len(same_repo) == 1 and not (same_repo[0]["github"].get("asset") and pkg):
            by_repo = same_repo[0]
        return find_source(sources, origin=f"brewology:{name}") or by_repo \
            or (pkg and find_source(sources, url=pkg["console_url"]))

    # exact matches first, so a looser one (a shared content ID, a similar name) cannot take their source
    strong = {name: exact(name, app) for name, app in apps.items()}
    claimed = {id(src): name for name, src in strong.items() if src}
    for name, app in sorted(apps.items()):
        origin = f"brewology:{name}"
        pkg = brewology_package(app)
        repo = app.get("repo")
        s = strong[name]
        if not s:
            for loose in ((pkg and pkg.get("content_id") and by_cid.get(pkg["content_id"])),
                          by_name.get(norm_name(app["name"]))):
                if loose and claimed.get(id(loose), name) == name and brewology_slug(loose) in (None, name):
                    s = loose
                    break
        if s and brewology_slug(s) not in (None, name):
            s = None                    # already the source of a different Brewology app
        if s:
            claimed[id(s)] = name
        if s:
            if origin not in s.setdefault("origins", []):
                s["origins"].append(origin)
                changes.append(("brewology", "linked", s["id"], app["name"]))
            if "brewology" in s.get("upstream_gone", []):
                s["upstream_gone"].remove("brewology")
                if not s["upstream_gone"]:
                    del s["upstream_gone"]
                changes.append(("brewology", "back", s["id"], "listed on Brewology again"))
            if repo and not s.get("github") and s.get("candidate_repo", "").lower() != repo.lower():
                s["candidate_repo"] = repo
                changes.append(("brewology", "repo", s["id"], f"Brewology links {repo}"))
            continue
        if not pkg:
            continue                    # themes, plugins and zips: PKG Manager installs packages only
        category = BREWOLOGY_CATEGORY.get((app.get("category") or "").lower(), "Other")
        extra = {"developer": app.get("author"), "brewology": {"slug": name, "file": asset_pattern(pkg["file"])}}
        info = pkgfile.github(f"/repos/{repo}") if repo else None
        names, release = pkg_assets(repo) if info else ([], None)
        if names:
            # the author's release comes first; Brewology's copy is the fallback
            e = review_entry(repo, info, names, release, taken, origin, name=app["name"], category=category,
                             extra=extra)
            e["status"], e["confidence"] = "active", "brewology"
            if len(names) > 1:
                e["status"] = "review"
            changes.append(("brewology", "added", e["id"], f"{app['name']} -> {repo}"))
        else:
            # only on Brewology: held for review until its console download is trusted
            e = {"id": unique_id(slug(app["name"]), taken), "name": app["name"], "category": category,
                 "status": "review", "confidence": "brewology", "origins": [origin], "added": TODAY, **extra}
            if not pkg.get("hosted"):
                e["note"] = ("Brewology's file redirects to another host and no GitHub repo is linked. "
                             "Add a github or url source to publish it.")
            elif not pkg.get("content_id"):
                e["note"] = "Brewology's package header could not be read (no content ID)."
            else:
                e["note"] = "Only on Brewology. Set status to active to publish Brewology's copy."
            e = {k: v for k, v in e.items() if v}
            taken.add(e["id"])
            changes.append(("brewology", "added", e["id"], f"{app['name']} (Brewology package)"))
        sources.append(e)
        by_name[norm_name(e["name"])] = e
    for s in sources:
        name = (s.get("brewology") or {}).get("slug")
        if name and name not in apps and "brewology" not in s.get("upstream_gone", []):
            s.setdefault("upstream_gone", []).append("brewology")
            changes.append(("brewology", "dropped", s["id"], "no longer on Brewology"))


def sync_brewology(sources, changes, inbox, log, icons_dir=None, write=True):
    export_path = os.path.join(inbox, os.path.basename(BREWOLOGY_EXPORT))
    export = load_brewology(export_path)
    if export:
        if len(export["apps"]) < 100:   # a broken export must not mark everything as dropped
            raise RuntimeError(f"{export_path} lists only {len(export['apps'])} apps; not syncing")
        log(f"brewology: {len(export['apps'])} apps exported {export.get('exported', '?')}")
        icons_dir = icons_dir or os.path.join(CATALOG, "icons", BREWOLOGY_ICONS)
        if write and save_brewology_icons(export, icons_dir, log):
            with open(export_path, "w", encoding="utf-8") as f:     # the icons now live in catalog/icons
                json.dump(export, f, indent=1, ensure_ascii=False)
                f.write("\n")
        sync_brewology_export(sources, changes, export, log)
        return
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
             "brewology": lambda: sync_brewology(sources, changes, args.brewology_inbox, log,
                                                 write=not args.dry_run)}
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
