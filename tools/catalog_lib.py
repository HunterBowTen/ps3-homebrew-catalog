"""Shared pieces of the catalog tools: the sources file, asset patterns, categories."""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG = os.path.join(ROOT, "catalog")
SOURCES = os.path.join(CATALOG, "sources.json")
BREWOLOGY_EXPORT = os.path.join(ROOT, "inbox", "brewology", "brewology.json")
BREWOLOGY_ICONS = "brewology"      # catalog/icons/brewology/<slug>.png

# PKG Manager's Homebrew tab groups (source/store/catalog.cpp kHomebrewGroups).
CATEGORIES = ("Utilities", "Media", "Emulators", "Games", "Other")
STATUSES = ("active", "review", "disabled")

# webMAN wm_apps.xml key prefix -> category
WEBMAN_CATEGORY = {"app": "Other", "tool": "Utilities", "mgr": "Utilities", "player": "Media",
                   "emu": "Emulators", "mod": "Other", "web": "Other", "xmb": "Other"}

# Brewology section / JSON-LD applicationCategory -> category
BREWOLOGY_CATEGORY = {"apps": "Utilities", "utilitiesapplication": "Utilities", "emulators": "Emulators",
                      "games": "Games", "gameapplication": "Games", "multimediaapplication": "Media",
                      "dev": "Utilities", "multiman-plugins": "Other", "multiman-themes": "Other"}


CONSOLE_ONLY_ORIGIN = re.compile(r"^webman:(mod|xmb)\d")
CONSOLE_ONLY_NAME = re.compile(r"(?i)req_dev_blind|(^|[/_\-])install_|\bcfw\b|evilnat|rebug|plugins?\b|\bxmb\b")


def console_only(source):
    """True for packages that need a real PS3 (firmware mods, plugins, XMB tweaks): RPCS3 cannot run them.
    An explicit "console_only" in the source wins over the rule, so false marks a rule hit that does work."""
    if "console_only" in source:
        return bool(source["console_only"])
    if any(CONSOLE_ONLY_ORIGIN.match(o) for o in source.get("origins", [])):
        return True
    text = " ".join([source.get("name", ""), (source.get("url") or "").rsplit("/", 1)[-1],
                     (source.get("github") or {}).get("asset", "")])
    return bool(CONSOLE_ONLY_NAME.search(text))


def load_brewology(path=BREWOLOGY_EXPORT):
    """The export tools/brewology-export.js saves, or None when there is none."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc.get("apps"), dict) else None


def brewology_slug(source):
    """The Brewology store slug of a source, from its brewology field or its origins."""
    if (source.get("brewology") or {}).get("slug"):
        return source["brewology"]["slug"]
    return next((o[10:] for o in source.get("origins", []) if o.startswith("brewology:")), None)


def load_sources(path=SOURCES):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_sources(doc, path=SOURCES):
    doc["sources"].sort(key=lambda s: (s.get("category", "Other"), s["name"].lower(), s["id"]))
    with open(path, "w", encoding="utf-8") as f:
        f.write("{\n")
        for key in [k for k in doc if k != "sources"]:
            f.write(f"  {json.dumps(key)}: {json.dumps(doc[key], ensure_ascii=False)},\n")
        f.write('  "sources": [\n')
        f.write(",\n".join("    " + json.dumps(s, ensure_ascii=False) for s in doc["sources"]))
        f.write("\n  ]\n}\n")


def asset_pattern(name):
    """pkgi-ps3_v1.3.0.pkg -> ^pkgi\\-ps3_v[0-9.]+\\.pkg$: keeps the name, frees version, build and hash."""
    p = re.escape(name)
    p = re.sub(r"\d+(?:\\\.\d+)+", r"[0-9.]+", p)                                  # 1.3.0
    p = re.sub(r"(?<=[_\-])\d{2,}(?=\\\.pkg|_|\\-)", r"[0-9]+", p)                  # build numbers
    p = re.sub(r"(?<=[_\-])[0-9a-f]{7,40}(?=\\\.pkg|_|\\-)", r"[0-9a-f]+", p)       # commit hashes
    p = re.sub(r"(?<=[_\-])[Vv]\d+(?=\\\-|_|\\\.pkg)", r"[Vv][0-9]+", p)            # V4
    return "^" + p + "$"


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "app"


def unique_id(base, taken):
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def norm_name(text):
    """Loose key for matching names across lists: 'PS3 ezRemote Client v1.2' -> 'ezremoteclient'."""
    t = text.lower()
    t = re.sub(r"\bv?\d+(\.\d+)+\b", "", t)
    t = re.sub(r"\b(ps3|for|the|by .*$)\b", "", t)
    return re.sub(r"[^a-z0-9]", "", t)


def find_source(sources, *, repo=None, asset=None, url=None, origin=None):
    """The source an upstream entry already maps to, or None."""
    for s in sources:
        if origin and origin in s.get("origins", []):
            return s
    for s in sources:
        gh = s.get("github") or {}
        if url and (s.get("url") == url or url in s.get("seen_urls", [])):
            return s
        if repo and gh.get("repo", "").lower() == repo.lower():
            if asset is None or not gh.get("asset") or re.search(gh["asset"], asset):
                return s
    return None
