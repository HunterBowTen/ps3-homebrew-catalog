#!/usr/bin/env python3
"""Resolve catalog/sources.json to the newest files and write the lists PKG Manager reads.

For each active source:
  github  -> the newest release of the author's repo (or a pinned/rolling tag) and the asset matching its pattern
  url     -> a fixed file (aldostools' copies, other hosts); also the fallback when the github lookup fails
Each package header is read with two small range requests for the content ID, PARAM.SFO and icon; results are
cached in catalog/cache.json by file, so unchanged files are not read again.

Writes:
  catalog/HOMEBREW.json  PKG Manager JSON list ({"DATA": {url: entry}})
  catalog/index.json     full detail per app: source, version, size, sha256, release notes, problems

usage: resolve.py [--only TEXT] [--icons DIR --icon-base-url URL] [--strict]
Set GITHUB_TOKEN (or GH_TOKEN): unauthenticated GitHub calls are limited to 60 an hour.
"""
import argparse
import datetime
import json
import os
import re
import sys

import pkgfile
from catalog_lib import CATALOG, CATEGORIES, SOURCES, console_only, load_sources

GH_DOWNLOAD = re.compile(r"^https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/([^/?#]+)$")
CACHE = os.path.join(CATALOG, "cache.json")


class Resolver:
    def __init__(self, cache):
        self.cache = cache
        self.releases = {}
        self.repos = {}

    # --- GitHub -------------------------------------------------------------------------------------------
    def repo_info(self, repo):
        if repo not in self.repos:
            self.repos[repo] = pkgfile.github(f"/repos/{repo}") or {}
        return self.repos[repo]

    def release_list(self, repo, mode):
        key = (repo.lower(), mode)
        if key not in self.releases:
            if mode == "latest":
                r = pkgfile.github(f"/repos/{repo}/releases/latest")
                self.releases[key] = [r] if r else []
            elif mode == "all":
                self.releases[key] = [r for r in (pkgfile.github(f"/repos/{repo}/releases?per_page=50") or [])
                                      if not r.get("draft")]
            else:
                r = pkgfile.github(f"/repos/{repo}/releases/tags/{mode[4:]}")
                self.releases[key] = [r] if r else []
        return self.releases[key]

    def pick(self, gh):
        """(release, asset) for a github source, newest first; raises ValueError with the reason."""
        repo, pattern = gh["repo"], gh.get("asset")
        if gh.get("tag"):
            candidates = self.release_list(repo, "tag:" + gh["tag"])
        else:
            candidates = self.release_list(repo, "latest")
            if gh.get("prerelease") or not candidates or not self._match(candidates[0], pattern):
                # latest skips pre-releases, and some authors attach the .pkg to an older release only
                allowed = self.release_list(repo, "all")
                if not gh.get("prerelease"):
                    allowed = [r for r in allowed if not r.get("prerelease")]
                candidates = allowed
        if not candidates:
            raise ValueError(f"{repo}: no published release" + (f" tagged {gh['tag']}" if gh.get("tag") else ""))
        for release in candidates:
            assets = self._match(release, pattern)
            if len(assets) == 1:
                return release, assets[0]
            if len(assets) > 1:
                names = ", ".join(a["name"] for a in assets)
                raise ValueError(f"{repo} {release['tag_name']}: {len(assets)} assets match ({names}); "
                                 "narrow the asset pattern")
        names = ", ".join(a["name"] for a in candidates[0].get("assets", [])) or "none"
        raise ValueError(f"{repo} {candidates[0]['tag_name']}: no .pkg asset matches {pattern!r} (assets: {names})")

    @staticmethod
    def _match(release, pattern):
        pkgs = [a for a in release.get("assets", []) if a["name"].lower().endswith(".pkg")]
        return [a for a in pkgs if re.search(pattern, a["name"])] if pattern else pkgs

    # --- package header ------------------------------------------------------------------------------------
    def package_meta(self, url, size, stamp, want_icon):
        key = f"{url}|{size}|{stamp}"
        hit = self.cache.get(key)
        if hit and (hit.get("icon") is not None or not want_icon):
            return hit, None
        reader = pkgfile.RangeReader(url, size)
        pkg = pkgfile.Package(reader)
        sfo = pkgfile.sfo_values(pkg.read_entry("PARAM.SFO", 64 * 1024))
        icon = pkg.read_entry("ICON0.PNG", 2 << 20) if want_icon else None
        if icon and icon[:8] != b"\x89PNG\r\n\x1a\n":
            icon = None
        meta = {"content_id": pkg.content_id, "debug": pkg.debug, "sfo_title": sfo.get("TITLE", ""),
                "app_ver": sfo.get("APP_VER", ""), "min_fw": min_firmware(sfo),
                "icon": bool(icon) if want_icon else hit.get("icon") if hit else None}
        self.cache[key] = meta
        return meta, icon

    def url_size(self, url):
        status, headers, _ = pkgfile.http_get(url, {"Range": "bytes=0-0"}, max_bytes=1)
        m = re.search(r"/(\d+)$", headers.get("Content-Range", "") if headers else "")
        if status != 206 or not m:
            raise ValueError(f"{url}: HTTP {status}, no Content-Range")
        return int(m.group(1)), headers.get("Last-Modified", "")


def min_firmware(sfo):
    v = str(sfo.get("PS3_SYSTEM_VER") or "")
    m = re.match(r"^(\d+)\.(\d{2})", v)
    return f"{int(m.group(1))}.{m.group(2)}" if m and int(m.group(1)) > 0 else ""


def mmddyyyy(iso):
    return f"{iso[5:7]}-{iso[8:10]}-{iso[0:4]}" if len(iso) >= 10 else ""


def tag_version(tag):
    """v1.3.0 -> 1.3.0; ppsspp_for_ps3_0.2_313 -> 0.2_313; a tag with no version in it -> ''."""
    if re.fullmatch(r"[vV]?\d[\w.\-]*", tag):
        return tag[1:] if tag[:1] in "vV" else tag
    m = re.search(r"\d+(?:\.\d+)+(?:[_\-]\d+)?|\d{2,}", tag)
    return m.group(0) if m else ""


def pinned_kind(src):
    """'mirror' = someone else's copy of a third-party app; 'pinned' = a fixed file from its own author."""
    return "mirror" if src.get("confidence") in ("none", "guess") else "pinned"


def resolve_one(r, src, icons_dir):
    """-> (url, file facts) for one source; follows github, then falls back to the fixed url."""
    gh, problem = src.get("github"), None
    if gh:
        try:
            release, asset = r.pick(gh)
            return {"via": "author", "repo": gh["repo"], "tag": release["tag_name"], "file": asset["name"],
                    "url": asset["browser_download_url"], "size": int(asset["size"]),
                    "stamp": asset.get("updated_at", ""),
                    # a rolling tag (aldostools' Addons, MODS…) keeps its old date while files are replaced
                    "published": (asset.get("updated_at") if gh.get("tag") else release.get("published_at")) or "",
                    "rolling": bool(gh.get("tag")),
                    "sha256": (asset.get("digest") or "")[7:] if (asset.get("digest") or "").startswith("sha256:")
                    else "", "notes_url": release.get("html_url", ""),
                    "prerelease": bool(release.get("prerelease"))}, None
        except pkgfile.RateLimited:
            raise
        except Exception as e:
            problem = str(e)
            if not src.get("url"):
                raise
    url = src["url"]
    m = GH_DOWNLOAD.match(url)
    if m:   # a GitHub release file: ask the API, which gives size, date and digest without downloading
        repo, tag, name = m.groups()
        exact = "^" + re.escape(name) + "$"
        try:
            facts, _ = resolve_one(r, {"github": {"repo": repo, "tag": tag, "asset": exact}}, icons_dir)
        except ValueError:
            # the file left that release; aldostools moves files between his rolling releases
            moved = next((rel for rel in r.release_list(repo, "all") if r._match(rel, exact)), None)
            if not moved:
                raise ValueError(f"{name} is gone from {repo} {tag} and its other releases")
            facts, _ = resolve_one(r, {"github": {"repo": repo, "tag": moved["tag_name"], "asset": exact}},
                                   icons_dir)
            problem = (problem + "; " if problem else "") + f"moved from {tag} to {moved['tag_name']}"
        facts["via"] = "fallback" if problem and src.get("github") else pinned_kind(src)
        return facts, problem
    size, modified = r.url_size(url)
    return {"via": "fallback" if problem else pinned_kind(src), "file": url.rsplit("/", 1)[-1], "url": url, "size": size,
            "stamp": modified, "published": "", "sha256": "", "notes_url": ""}, problem


def build(src, r, icons_dir, icon_base_url):
    facts, problem = resolve_one(r, src, icons_dir)
    meta, icon = {}, None
    try:
        meta, icon = r.package_meta(facts["url"], facts["size"], facts["stamp"], icons_dir is not None)
    except pkgfile.RateLimited:
        raise
    except Exception as e:
        problem = (problem + "; " if problem else "") + f"package header unreadable: {e}"
    content_id = meta.get("content_id") or src.get("content_id") or ""
    if not re.match(r"^[A-Z0-9]{6}-[A-Z0-9_]{9}_\d{2}-[A-Z0-9_]{1,16}$", content_id):
        raise ValueError(f"no usable content ID (header {meta.get('content_id')!r}, list {src.get('content_id')!r})")
    title_id = content_id[7:16]
    if icon and icons_dir:
        os.makedirs(icons_dir, exist_ok=True)
        with open(os.path.join(icons_dir, title_id + ".png"), "wb") as f:
            f.write(icon)

    sfo_ver = re.sub(r"^0(\d)", r"\1", meta.get("app_ver") or "")
    file_ver = re.search(r"[vV_\-]?(\d+(?:\.\d+)+)", facts["file"])
    file_ver = file_ver.group(1) if file_ver else ""
    if facts.get("rolling") or src.get("version_from") == "sfo":
        version = sfo_ver or tag_version(facts.get("tag", ""))
    else:
        version = tag_version(facts.get("tag", "")) or file_ver or sfo_ver

    repo = src.get("github", {}).get("repo") or facts.get("repo")
    info = r.repo_info(repo) if repo and facts["via"] == "author" else {}
    entry = {
        "title_id": title_id, "content_id": content_id, "region": "ALL", "name": src["name"],
        "version": version, "release": mmddyyyy(facts["published"]), "size": facts["size"],
        "homebrew_category": src.get("category", "Other"),
        "description": src.get("description") or (info.get("description") or "").strip(),
        "developer": src.get("developer") or ((info.get("owner") or {}).get("login", "")),
        "metadata_source": info.get("html_url") or (f"https://github.com/{repo}" if repo else ""),
    }
    if meta.get("min_fw"):
        entry["min_fw"] = meta["min_fw"]
    if console_only(src):
        entry["console_only"] = True            # PKG Manager greys it out in RPCS3
    if meta.get("app_ver"):
        entry["app_ver"] = meta["app_ver"]      # PARAM.SFO APP_VER: what PKG Manager compares with the installed copy
    if facts["sha256"]:
        entry["sha256"] = facts["sha256"]
    if facts["published"]:
        entry["release_date"] = facts["published"][:10]
    if icon_base_url and (icon or meta.get("icon")):
        entry["cover_url"] = icon_base_url.rstrip("/") + "/" + title_id + ".png"
    entry = {k: v for k, v in entry.items() if v not in ("", None)}
    detail = {"id": src["id"], "name": src["name"], "category": entry["homebrew_category"], "version": version,
              "via": facts["via"], "repo": repo, "tag": facts.get("tag"), "file": facts["file"],
              "url": facts["url"], "size": facts["size"], "sha256": facts["sha256"] or None,
              "title_id": title_id, "content_id": content_id, "published": facts["published"][:10] or None,
              "notes_url": facts["notes_url"] or None, "prerelease": facts.get("prerelease", False),
              "console_only": console_only(src), "confidence": src.get("confidence"), "origins": src.get("origins", []), "problem": problem}
    return facts["url"], entry, {k: v for k, v in detail.items() if v not in (None, "", [])}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-s", "--sources", default=SOURCES)
    ap.add_argument("-o", "--output-dir", default=CATALOG)
    ap.add_argument("--only", help="only sources whose id, name or repo contains this text")
    ap.add_argument("--icons", help="save each package's ICON0.PNG here as <title id>.png")
    ap.add_argument("--icon-base-url", help="public URL of the --icons folder; entries get cover_url")
    ap.add_argument("--strict", action="store_true", help="exit 1 when any active source fails")
    args = ap.parse_args()
    if args.icon_base_url and not args.icons:
        ap.error("--icon-base-url needs --icons")

    doc = load_sources(args.sources)
    sources = [s for s in doc["sources"] if s.get("status", "active") == "active"]
    for s in sources:
        if s.get("category", "Other") not in CATEGORIES:
            ap.error(f"{s['id']}: unknown category {s['category']!r}")
    if args.only:
        q = args.only.lower()
        sources = [s for s in sources if q in s["id"] or q in s["name"].lower()
                   or q in (s.get("github") or {}).get("repo", "").lower()]
    cache = {}
    if os.path.exists(CACHE):
        cache = json.load(open(CACHE, encoding="utf-8"))
    r = Resolver(cache)
    log = lambda m: print(m, file=sys.stderr)

    data, apps, failed = {}, [], []
    for src in sources:
        try:
            url, entry, detail = build(src, r, args.icons, args.icon_base_url)
        except pkgfile.RateLimited as e:
            log(f"stopped: {e}")
            return 2
        except Exception as e:
            failed.append({"id": src["id"], "name": src["name"], "problem": str(e)})
            log(f"FAIL  {src['id']:<28} {e}")
            continue
        if url in data:
            log(f"note  {src['id']}: same file as {data[url]['name']}; kept the first")
            continue
        data[url] = entry
        apps.append(detail)
        flag = f"  ({detail['problem']})" if detail.get("problem") else ""
        log(f"{detail['via']:<8} {src['id']:<28} {entry.get('version', ''):<16} {entry['size']:>11}{flag}")

    data = dict(sorted(data.items(), key=lambda kv: kv[1]["name"].lower()))
    os.makedirs(args.output_dir, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    with open(os.path.join(args.output_dir, "HOMEBREW.json"), "w", encoding="utf-8") as f:
        json.dump({"DATA": data}, f, indent=2, ensure_ascii=False)
        f.write("\n")
    apps.sort(key=lambda a: a["name"].lower())
    counts = {}
    for a in apps:
        counts[a["via"]] = counts.get(a["via"], 0) + 1
    with open(os.path.join(args.output_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"generated": now, "counts": counts, "failed": failed, "apps": apps}, f, indent=1,
                  ensure_ascii=False)
        f.write("\n")
    if not args.only:   # a partial run must not drop other files' cache entries
        live = {f"{a['url']}|{a['size']}|" for a in apps}
        cache = {k: v for k, v in cache.items() if any(k.startswith(p) for p in live)}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(cache.items())), f, indent=0, ensure_ascii=False)
        f.write("\n")
    log(f"{len(data)} apps written ({', '.join(f'{v} {k}' for k, v in sorted(counts.items()))}); "
        f"{len(failed)} failed")
    return 1 if failed and args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
