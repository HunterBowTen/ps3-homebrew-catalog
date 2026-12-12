#!/usr/bin/env python3
"""Extract every downloadable package from webMAN MOD's wm_apps.xml.

usage: parse_wm_apps.py <wm_apps.xml> > catalog.json
"""
import json, re, sys

xml = open(sys.argv[1], encoding="utf-8", errors="replace").read()

# <T key="emu002" ...><P key="title"><>Title</></P><P key="info"><>Info</></P>
titles = {}
for key, body in re.findall(r'<T key="([^"]+)"[^>]*>(.*?)</T>', xml, re.S):
    t = re.search(r'<P key="title"><>([^<]*)</>', body)
    i = re.search(r'<P key="info"><>([^<]*)</>', body)
    if t:
        titles[key] = {"title": t.group(1).strip(), "info": i.group(1).strip() if i else ""}

out = []
for key, body in re.findall(r'<V id="([^"]+)_link">(.*?)</V>', xml, re.S):
    src = re.search(r'<P key="pkg_src"><>([^<]*)</>', body)
    if not src:
        continue
    url = re.sub(r'^https?://gh-proxy\.com/', '', src.group(1).strip())
    if not url.startswith("http"):
        url = "https://" + url
    cid = re.search(r'<P key="content_id"><>([^<]*)</>', body)
    m = re.match(r'https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/(.+)$', url)
    t = titles.get(key, {})
    title = t.get("title", key)
    by = re.search(r'\s+by\s+(.+)$', title)
    out.append({
        "key": key,
        "title": title,
        "name": re.sub(r'\s+by\s+.+$', '', title).strip(),
        "credited_author": by.group(1).strip() if by else None,
        "info": t.get("info", ""),
        "content_id": cid.group(1).strip() if cid else None,
        "webman_url": url,
        "webman_repo": m.group(1) if m else None,
        "webman_tag": m.group(2) if m else None,
        "file": m.group(3) if m else url.rsplit("/", 1)[-1],
    })

json.dump(out, sys.stdout, indent=1, ensure_ascii=False)
print(f"{len(out)} packages", file=sys.stderr)
