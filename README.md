# PS3 homebrew catalog

A homebrew app list for [PKG Manager](https://github.com/HunterBowTen/ps3-pkg-manager) that follows each app's newest release on its author's GitHub. The list is rebuilt once a day.

PKG Manager 1.3.0 and later use it as the Homebrew tab's built-in list (`kHomebrewCatalog` in the app's `source/store/endpoints.h`), so this repository is meant to live at `HunterBowTen/ps3-homebrew-catalog`. The list address:

```
https://raw.githubusercontent.com/HunterBowTen/ps3-homebrew-catalog/main/catalog/HOMEBREW.json
```

PKG Manager reads three fields of each entry beyond the usual ones: `sha256` (a finished download that does not match is deleted), `app_ver` (PARAM.SFO's `APP_VER`, compared with the installed copy to show **Update available**) and `release_date` (marks the entry as already resolved, so the console makes no GitHub API calls for it).

`developer` (the **Credits** line on the app's page) names the author: the GitHub login that owns the app's repository, then the name on that GitHub profile when it says more than the login, for example `bucanero (Damián Parrino)`. An app with no repository keeps the author webMAN MOD or Brewology gives, turned into the same form when it is the login of one of the catalog's repository owners (`aldostools (Aldo Vargas)`). `index.json` keeps both parts as `author_login` and `author_name`.

Apps that are also on Brewology carry its store data:

| Field | Meaning |
| --- | --- |
| `new_rank` | Position in Brewology's **New this week** (1 is the newest). |
| `month_rank`, `month_downloads` | Position and count in **Most downloaded this month**. An app with `"pin": true` in `sources.json` takes rank 1 and the others move down by one. |
| `downloads` | Downloads on Brewology, all time. |
| `store_date` | The release date Brewology shows. |
| `store_url` | The app's Brewology page. |

## How it works

| Step | File | What happens |
| --- | --- | --- |
| 1. Sources | `catalog/sources.json` | One entry per app: the author's repo and an asset pattern, or a fixed file URL. Edited by hand and by the sync. |
| 2. Sync | `tools/sync.py` | Reads the upstream lists and adds new apps, follows moved files, and marks apps an upstream dropped. Saves Brewology's icons. |
| 3. Resolve | `tools/resolve.py` | Finds each app's newest release and matching `.pkg`, reads the package header (content ID, PARAM.SFO, firmware), and writes the list. |
| 4. Publish | `.github/workflows/catalog.yml` | Runs steps 2 and 3 once a day and commits `catalog/`. |

Outputs:

* `catalog/HOMEBREW.json`: the list PKG Manager reads (`{"DATA": {url: entry}}`, with `homebrew_category`, `sha256`, `min_fw` and the rest).
* `catalog/index.json`: one record per app: where the file came from (`author`, `pinned`, `mirror`, `fallback`), tag, file, size, SHA-256, release notes link, and every failure.
* `catalog/sync-report.md`: what the last sync changed.
* `catalog/cache.json`: package header facts by file, so unchanged files are not read again.
* `catalog/icons/`: covers. `<source id>.png` is the package's own ICON0.PNG (named by source, since title IDs repeat: multiMAN and the covers packs all use BLES80608), and a full run removes covers no entry uses; `brewology/<slug>.png` comes from the Brewology export (the package's own icon when it could be read, otherwise Brewology's thumbnail) and is used when the GitHub package gave none.

## Sources

Each entry in `catalog/sources.json`:

```json
{"id": "pkgi", "name": "PKGi", "category": "Utilities", "status": "active",
 "github": {"repo": "bucanero/pkgi-ps3", "asset": "^pkgi\\-ps3\\.pkg$"},
 "url": "https://github.com/aldostools/Resources/releases/download/Addons/pkgi-ps3.pkg",
 "origins": ["webman:mgr023"]}
```

| Field | Meaning |
| --- | --- |
| `status` | `active` is published. `review` is waiting for you: new apps from GitHub topics and Brewology land here. `disabled` is kept but not published. |
| `category` | A PKG Manager Homebrew group: `Utilities`, `Media`, `Emulators`, `Games` or `Other`. |
| `github.repo`, `github.asset` | The author's repo and a regex for the `.pkg` file. Patterns leave version numbers, build numbers and commit hashes open, so new releases still match. |
| `github.prerelease` | Also take pre-releases (PPSSPP PS3 and ManaGunZ publish only those). |
| `github.tag` | Pin one tag instead of following the newest release. |
| `url` | A fixed file. Used when there is no `github`, and as the fallback when the author's release cannot be resolved. |
| `package_icon` | `false` when the package's own icon is blank (a black or empty picture): Brewology's icon, `cover_from` or PKG Manager's title cover is shown instead. |
| `cover_from` | Another source's id: its cover is shown when this package has no icon of its own (webMAN MOD's add-on installers use `webman-mod`). |
| `brewology.slug`, `brewology.file` | The package Brewology hosts for the app (its store slug and a regex for the file). Used when there is no `github` and as its fallback. The content ID, SHA-256 and size come from the Brewology export, so nothing is fetched from Brewology; PKG Manager downloads it from Brewology's console address. |
| `version_from: "sfo"` | Take the version from PARAM.SFO's `APP_VER` instead of the release tag. |
| `candidate_repo` | A repo that probably holds the app but is not confirmed. Confirm it, then move it into `github`. |
| `confidence` | How the source was found: `curated`, `exact` (same file size as webMAN's copy), `name`, `known`, `guess`, `none`, `own` (aldostools' own work), `discovered`, `brewology`. |
| `origins` | The upstream lists that carry the app: `pkg-manager`, `webman:<key>`, `topic:<topic>`, `brewology:<slug>`. |

## Upstream lists

| Upstream | How it is read | New apps |
| --- | --- | --- |
| webMAN MOD `wm_apps.xml` | Downloaded from GitHub | `active`, serving webMAN's copy until an author repo is confirmed |
| GitHub topics `ps3-homebrew`, `psl1ght`, `ps3-hen` | GitHub search API; only repos whose releases carry a `.pkg` | `review` |
| Brewology | `inbox/brewology/brewology.json`, exported from your browser | `active` when the store page links the author's GitHub repo and its release has one package. Apps only on Brewology land as `review` with Brewology's package as the source: set them `active` to publish Brewology's copy. |

Brewology answers every scripted request with a Cloudflare bot check and has no public feed, so the tools never fetch it. Its list comes from your browser instead:

1. Open <https://store.brewology.com/ps3/> in Chrome, open the DevTools console (Cmd+Option+J), paste [`tools/brewology-export.js`](tools/brewology-export.js) and press Return.
2. It reads the category lists, the home page's **New this week** and **Most downloaded this month**, and each app page (files, SHA-256, GitHub link), and Chrome saves `brewology.json`. The first run reads every page (about 20 minutes); later runs read only apps whose version or date changed, using the export in this repository as the baseline.
3. Move `brewology.json` into `inbox/brewology/` and run `python3 tools/sync.py --only brewology`. The embedded icons are written to `catalog/icons/brewology/` and removed from the export, which then stays small.
4. Run `tools/resolve.py` (or push, and let the workflow do it), and commit `inbox/brewology/` and `catalog/`.

Themes, plugins and zips are skipped: PKG Manager installs packages only. A package Brewology hosts gets a few small range reads, once per new file: its header for the content ID, and the main package's ICON0.PNG (320x176, debug-signed packages, which homebrew almost always is). Brewology's own icon is only 144x80, so it is the last fallback: package icon from GitHub, then package icon from Brewology, then Brewology's thumbnail. Cloudflare may serve that thumbnail as WebP; the export converts it to PNG. A package that redirects to another host (usually a copy of a GitHub release) is not read; the app then resolves from its GitHub repo. Pages saved by hand into `inbox/brewology/` are still read when there is no export. The store's request-access page is for developers who manage their own listings, not a data feed.

## Run it locally

```bash
export GITHUB_TOKEN=$(gh auth token)       # 5,000 GitHub calls an hour instead of 60
python3 tools/sync.py                      # or --only webman,topics,brewology, --dry-run
python3 tools/resolve.py                   # or --only pkgi, --strict
python3 -m unittest discover -s tests
```

`tools/pkgfile.py` is copied from `pkg-manager-ps3/tools/homebrew-catalog.py`. With the PS3 keys in `~/.config/pkg-manager/keys.txt` (or `PKGM_KEYS_FILE`), the resolver can also read PARAM.SFO and the icon from retail-signed packages. The workflow runs it with `--icons catalog/icons --icon-base-url <raw URL>`: each package's ICON0.PNG is saved as `catalog/icons/<source id>.png` and listed as the entry's `cover_url`, which PKG Manager shows as the thumbnail. The Action has no PS3 keys, so icons of new retail-signed packages appear after a local run with the keys.
