# PS3 homebrew catalog

A homebrew app list for [PKG Manager](https://github.com/HunterBowTen/ps3-pkg-manager) that follows each app's newest release on its author's GitHub. The list is rebuilt every 6 hours.

PKG Manager 1.3.0 and later use it as the Homebrew tab's built-in list (`kHomebrewCatalog` in the app's `source/store/endpoints.h`), so this repository is meant to live at `HunterBowTen/ps3-homebrew-catalog`. The list address:

```
https://raw.githubusercontent.com/HunterBowTen/ps3-homebrew-catalog/main/catalog/HOMEBREW.json
```

PKG Manager reads three fields of each entry beyond the usual ones: `sha256` (a finished download that does not match is deleted), `app_ver` (PARAM.SFO's `APP_VER`, compared with the installed copy to show **Update available**) and `release_date` (marks the entry as already resolved, so the console makes no GitHub API calls for it).

## How it works

| Step | File | What happens |
| --- | --- | --- |
| 1. Sources | `catalog/sources.json` | One entry per app: the author's repo and an asset pattern, or a fixed file URL. Edited by hand and by the sync. |
| 2. Sync | `tools/sync.py` | Reads the upstream lists and adds new apps, follows moved files, and marks apps an upstream dropped. |
| 3. Resolve | `tools/resolve.py` | Finds each app's newest release and matching `.pkg`, reads the package header (content ID, PARAM.SFO, firmware), and writes the list. |
| 4. Publish | `.github/workflows/catalog.yml` | Runs steps 2 and 3 every 6 hours and commits `catalog/`. |

Outputs:

* `catalog/HOMEBREW.json`: the list PKG Manager reads (`{"DATA": {url: entry}}`, with `homebrew_category`, `sha256`, `min_fw` and the rest).
* `catalog/index.json`: one record per app: where the file came from (`author`, `pinned`, `mirror`, `fallback`), tag, file, size, SHA-256, release notes link, and every failure.
* `catalog/sync-report.md`: what the last sync changed.
* `catalog/cache.json`: package header facts by file, so unchanged files are not read again.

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
| `version_from: "sfo"` | Take the version from PARAM.SFO's `APP_VER` instead of the release tag. |
| `candidate_repo` | A repo that probably holds the app but is not confirmed. Confirm it, then move it into `github`. |
| `confidence` | How the source was found: `curated`, `exact` (same file size as webMAN's copy), `name`, `known`, `guess`, `none`, `own` (aldostools' own work), `discovered`. |
| `origins` | The upstream lists that carry the app: `pkg-manager`, `webman:<key>`, `topic:<topic>`, `brewology:<slug>`. |

## Upstream lists

| Upstream | How it is read | New apps |
| --- | --- | --- |
| webMAN MOD `wm_apps.xml` | Downloaded from GitHub | `active`, serving webMAN's copy until an author repo is confirmed |
| GitHub topics `ps3-homebrew`, `psl1ght`, `ps3-hen` | GitHub search API; only repos whose releases carry a `.pkg` | `review` |
| Brewology | Pages you save from your browser into `inbox/brewology/` | `review`, matched to the author's GitHub repo when one exists |

Brewology answers every scripted request with a Cloudflare bot check, so the tools never fetch it. To bring its list in, open `https://store.brewology.com/ps3/apps/` (and its other pages, `/ps3/emulators/`, `/ps3/games/`) in your browser, save each page as HTML into `inbox/brewology/`, and run the sync. List pages give names, versions and authors. An app's own page also gives its GitHub repo. For a feed you can fetch automatically, ask Brewology for access: <https://www.brewology.com/store/request-access.php>.

## Run it locally

```bash
export GITHUB_TOKEN=$(gh auth token)       # 5,000 GitHub calls an hour instead of 60
python3 tools/sync.py                      # or --only webman,topics,brewology, --dry-run
python3 tools/resolve.py                   # or --only pkgi, --strict
python3 -m unittest discover -s tests
```

`tools/seed.py` built the first `sources.json` from PKG Manager's curated list and the webMAN seed in `ps3-resources-seed/`. Running it again overwrites hand edits and sync additions. Its `OVERRIDES` holds hand corrections, such as following ManaGunZ's nightly builds.

`tools/pkgfile.py` is copied from `pkg-manager-ps3/tools/homebrew-catalog.py`. With the PS3 keys in `~/.config/pkg-manager/keys.txt` (or `PKGM_KEYS_FILE`), the resolver can also read PARAM.SFO and the icon from retail-signed packages. Add `--icons DIR --icon-base-url URL` to export icons as cover pictures.

## Reference

`ps3-resources-seed/` holds the scripts that mapped webMAN MOD's 157 packages back to their authors (`REVIEW.md` lists every match). The webMAN catalog itself is [wm_apps.xml](https://github.com/aldostools/webMAN-MOD/blob/master/_Projects_/updater/pkgfiles/USRDIR/xml/wm_apps.xml), and aldostools' file storage is [aldostools/Resources](https://github.com/aldostools/Resources).
