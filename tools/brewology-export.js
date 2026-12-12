// Brewology PS3 store export for the homebrew catalog.
//
// Brewology answers scripted requests with a Cloudflare check, so this runs in your own browser:
//   1. Open https://store.brewology.com/ps3/ in Chrome.
//   2. Open the DevTools console (Cmd+Option+J), paste this whole file and press Return.
//   3. When it finishes, Chrome saves brewology.json. Put it in inbox/brewology/ and run tools/sync.py.
//
// It reads the category lists, the home page's "New this week" and "Most downloaded this month", and the
// app pages for files, SHA-256 and GitHub links. Icons are embedded so the catalog can serve them itself.
// It is incremental: apps whose list row did not change since the last export (read from the catalog
// repo) are not fetched again. An app's main package, when Brewology hosts it, gets a few small range
// reads for its content ID and ICON0.PNG, only when its file is new. Set FULL = true below to fetch everything again.
(async () => {
  const FULL = false;
  const PREVIOUS = "https://raw.githubusercontent.com/HunterBowTen/ps3-homebrew-catalog/main/inbox/brewology/brewology.json";
  const CATEGORIES = ["apps", "games", "dev", "emulators", "multiman-themes", "multiman-plugins"];
  const GAP_MS = 300;

  if (location.host !== "store.brewology.com") throw new Error("Run this on https://store.brewology.com/ps3/");
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const log = (...a) => console.log("[brewology-export]", ...a);
  const page = async (path) => {
    for (let tries = 0; ; tries++) {
      const r = await fetch(path, { credentials: "include" });
      if (r.ok) return new DOMParser().parseFromString(await r.text(), "text/html");
      if (tries >= 2 || r.status === 404) throw new Error(`${path}: HTTP ${r.status}`);
      await sleep(2000 * (tries + 1));
    }
  };
  const num = (s) => (s ? +s.replace(/[^\d]/g, "") : null);
  const MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ");
  const isoDate = (s) => {
    const m = (s || "").trim().match(/^([A-Za-z]{3})\w*\s+(\d{1,2}),\s*(\d{4})$/);
    if (!m) return "";
    const mon = MONTHS.indexOf(m[1].toLowerCase()) + 1;
    return mon ? `${m[3]}-${String(mon).padStart(2, "0")}-${m[2].padStart(2, "0")}` : "";
  };

  // One list row: <div class="row"> with .t (name, version, author · category, tags) and .m (date, counts).
  const row = (r) => {
    const a = r.querySelector(".t a");
    if (!a) return null;
    const by = r.querySelector(".by");
    const byText = by ? [...by.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim() : "";
    const [author, category] = byText.split(" · ").map((x) => (x || "").trim());
    const m = r.querySelector(".m");
    const parts = m ? [...m.childNodes].map((n) => n.textContent.trim()).filter(Boolean) : [];
    const rest = parts.slice(1).join(" ");
    const month = m && /this month/.test(m.textContent) ? num(m.textContent.match(/([\d,]+)\s*this month/)[1]) : null;
    const img = r.querySelector("img");
    return {
      slug: a.getAttribute("href").split("/")[2],
      name: a.textContent.trim(),
      version: ((r.querySelector(".v") || {}).textContent || "").trim().replace(/^v(?=\d)/i, ""),
      author, category,
      tags: [...r.querySelectorAll(".tag")].map((x) => x.textContent.trim()),
      date: isoDate(parts[0]),
      downloads: num((rest.match(/([\d,]+)\s*downloads/) || [])[1]),
      github_downloads: num((rest.match(/([\d,]+)\s*on GitHub/) || [])[1]),
      month_downloads: month,
      icon: img ? img.getAttribute("src") : "",
    };
  };

  let previous = { apps: {} };
  if (!FULL) {
    try {
      const r = await fetch(PREVIOUS, { cache: "no-store" });
      if (r.ok) previous = await r.json();
      log(`previous export: ${Object.keys(previous.apps || {}).length} apps (${previous.exported || "?"})`);
    } catch (e) {
      log("no previous export; fetching everything");
    }
  }

  // 1. Category lists.
  const apps = {};
  for (const cat of CATEGORIES) {
    for (let p = 1; p < 100; p++) {
      const d = await page(`/ps3/${cat}/` + (p > 1 ? `?page=${p}` : ""));
      const rows = [...d.querySelectorAll("main .row")].map(row).filter(Boolean);
      rows.forEach((x) => { if (!apps[x.slug]) apps[x.slug] = x; });
      const next = [...d.querySelectorAll("a")].some((a) => (a.getAttribute("href") || "").endsWith(`page=${p + 1}`));
      log(`${cat} page ${p}: ${rows.length}`);
      if (!rows.length || !next) break;
      await sleep(GAP_MS);
    }
  }
  const count = Object.keys(apps).length;
  if (count < 100) throw new Error(`only ${count} apps in the lists; the layout may have changed`);

  // 2. Home page sections and the 30-day list.
  const home = await page("/ps3/");
  const sections = {};
  home.querySelectorAll("main h2, main h3").forEach((h) => {
    const rows = [];
    for (let n = h.nextElementSibling; n && !/^H[23]$/.test(n.tagName); n = n.nextElementSibling)
      (n.matches(".row") ? [n] : [...n.querySelectorAll(".row")]).forEach((r) => { const x = row(r); if (x) rows.push(x); });
    if (rows.length) sections[h.textContent.trim().toLowerCase()] = rows;
  });
  const pick = (re) => Object.entries(sections).find(([k]) => re.test(k));
  const newWeek = (pick(/new this week/) || [, []])[1].map((x) => x.slug);
  const monthTop = (pick(/most downloaded/) || [, []])[1].map((x) => ({ slug: x.slug, downloads: x.month_downloads }));
  await sleep(GAP_MS);
  const new30 = [...(await page("/ps3/new/")).querySelectorAll("main .row")].map(row).filter(Boolean).map((x) => x.slug);

  // 3. App pages: files, SHA-256, GitHub repo. Unchanged rows reuse the previous export.
  const toBase64 = async (blob) => {
    const buf = new Uint8Array(await blob.arrayBuffer());
    let s = "";
    for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    return btoa(s);
  };
  // Cloudflare may answer an icon .png with WebP; PKG Manager reads PNG, so anything else is redrawn as PNG.
  const asPng = async (blob) => {
    const head = new Uint8Array(await blob.slice(0, 8).arrayBuffer());
    if (head[0] === 0x89 && head[1] === 0x50 && head[2] === 0x4e && head[3] === 0x47) return blob;
    const bitmap = await createImageBitmap(blob);
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    canvas.getContext("2d").drawImage(bitmap, 0, 0);
    return canvas.convertToBlob({ type: "image/png" });
  };
  // ICON0.PNG of a debug-signed package (homebrew is almost always debug-signed: no keys needed).
  // header = the package's first 128 bytes. Reads the file table, the names and the icon by range.
  const rangeRead = async (path, start, length) => {
    const r = await fetch(path, { headers: { Range: `bytes=${start}-${start + length - 1}` } });
    if (r.status !== 206) throw new Error(`range: HTTP ${r.status}`);
    const b = new Uint8Array(await r.arrayBuffer());
    if (b.length !== length) throw new Error("short range");
    return b;
  };
  const packageIcon = async (path, header) => {
    if (header[4] & 0x80) return null;                    // retail-signed: needs the PS3 keys
    const h = new DataView(header.buffer);
    const count = h.getUint32(0x14);
    const dataOffset = Number(h.getBigUint64(0x20));
    const digest = header.slice(0x60, 0x70);
    if (!count || count > 4096) return null;
    const crypt = async (offset, data) => {
      const out = new Uint8Array(data);
      let block = Math.floor(offset / 16), skip = offset % 16;
      for (let done = 0; done < out.length; block++, skip = 0) {
        const seed = new Uint8Array(64);
        seed.set(digest.slice(0, 8), 0); seed.set(digest.slice(0, 8), 8);
        seed.set(digest.slice(8, 16), 16); seed.set(digest.slice(8, 16), 24);
        new DataView(seed.buffer).setBigUint64(56, BigInt(block));
        const stream = new Uint8Array(await crypto.subtle.digest("SHA-1", seed));
        const n = Math.min(16 - skip, out.length - done);
        for (let i = 0; i < n; i++) out[done + i] ^= stream[skip + i];
        done += n;
      }
      return out;
    };
    const table = await crypt(0, await rangeRead(path, dataOffset, count * 32));
    const t = new DataView(table.buffer);
    for (let i = 0; i < count; i++) {
      const nameOffset = t.getUint32(i * 32), nameSize = t.getUint32(i * 32 + 4);
      const offset = Number(t.getBigUint64(i * 32 + 8)), size = Number(t.getBigUint64(i * 32 + 16));
      if (nameSize < 9 || nameSize > 16 || size === 0 || size > (2 << 20)) continue;
      const name = new TextDecoder().decode(await crypt(nameOffset, await rangeRead(path, dataOffset + nameOffset, nameSize)))
        .replace(/\0.*$/s, "");
      if (name !== "ICON0.PNG") continue;
      const png = await crypt(offset, await rangeRead(path, dataOffset + offset, size));
      return png[0] === 0x89 && png[1] === 0x50 && png[2] === 0x4e && png[3] === 0x47 ? png : null;
    }
    return null;
  };
  let fetched = 0, reused = 0, headers = 0, icons = 0;
  const failed = [];
  const slugs = Object.keys(apps);
  for (let i = 0; i < slugs.length; i++) {
    const app = apps[slugs[i]];
    const old = (previous.apps || {})[app.slug];
    if (old && old.version === app.version && old.date === app.date && old.files) {
      Object.assign(app, { repo: old.repo, files: old.files });
      if (old.icon_from) app.icon_from = old.icon_from;
      reused++;
    } else {
      try {
        const d = await page(`/ps3/${app.slug}/`);
        // the "Source code" link next to the download counts names the app's repo; others are mentions
        const links = [...d.querySelectorAll('main a[href^="https://github.com/"]')];
        const source = links.find((a) => /source code/i.test(a.textContent)) || null;
        const parts = source ? source.getAttribute("href").split("/").slice(3, 5) : [];
        app.repo = parts.length === 2 && parts[1] && !/^(orgs|topics|sponsors)$/.test(parts[0])
          ? parts.join("/").replace(/\.git$/, "") : null;
        app.files = [...d.querySelectorAll("table.files tr")].filter((tr) => tr.querySelector('a[href^="/dl/"]')).map((tr) => {
          const td = tr.querySelectorAll("td");
          const hash = tr.querySelector(".hash");
          const p3 = tr.querySelector("a.p3s");
          return {
            file: td[0].childNodes[0].textContent.trim(),
            version: ((tr.querySelector(".meta") || {}).textContent || "").trim().replace(/^v(?=\d)/i, ""),
            sha256: hash ? (hash.getAttribute("title") || "").replace(/^SHA-256\s*/, "").toLowerCase() : "",
            size: td[1] ? td[1].textContent.trim() : "",
            url: new URL(tr.querySelector('a[href^="/dl/"]').getAttribute("href"), location.origin).href,
            console_url: p3 ? p3.getAttribute("data-u") : "",
          };
        });
        fetched++;
      } catch (e) {
        failed.push(`${app.slug}: ${e.message}`);
        if (old) Object.assign(app, { repo: old.repo, files: old.files || [] });
        else app.files = [];
      }
      await sleep(GAP_MS);
    }
    // Content ID of Brewology-hosted packages (a file that redirects elsewhere is a GitHub mirror: skipped),
    // and the main package's ICON0.PNG at full size when it is debug-signed.
    // Only the main package (the first .pkg; the catalog installs that one): add-ons are not read.
    for (const f of (app.files || []).filter((x) => /\.pkg$/i.test(x.file)).slice(0, 1)) {
      const first = true;
      const was = ((old && old.files) || []).find((o) => o.sha256 && o.sha256 === f.sha256);
      if (was && "content_id" in was) { f.content_id = was.content_id; f.hosted = was.hosted; continue; }
      try {
        const path = new URL(f.url).pathname;
        const r = await fetch(path, { headers: { Range: "bytes=0-127" }, redirect: "manual" });
        f.hosted = r.type !== "opaqueredirect";
        f.content_id = "";
        if (r.status === 206 || r.status === 200) {
          const b = new Uint8Array((await r.arrayBuffer()).slice(0, 128));
          if (b[0] === 0x7f && b[1] === 0x50 && b[2] === 0x4b && b[3] === 0x47) {
            f.content_id = new TextDecoder().decode(b.slice(0x30, 0x60)).replace(/\0.*$/s, "");
            if (first && r.status === 206) {
              const png = await packageIcon(path, b).catch(() => null);
              if (png) { app.icon_png = await toBase64(new Blob([png])); app.icon_from = "package"; icons++; }
            }
          }
          headers++;
        }
      } catch (e) {
        failed.push(`${app.slug} ${f.file}: ${e.message}`);
      }
      await sleep(GAP_MS);
    }
    // Brewology's icon (144x80): embedded when there is no package icon and it changed since the last export
    // (its file name carries a hash).
    if (app.icon && !app.icon_from && !(old && old.icon === app.icon && !FULL)) {
      try {
        const r = await fetch(app.icon, { headers: { Accept: "image/png,image/*;q=0.8" } });
        if (r.ok) { app.icon_png = await toBase64(await asPng(await r.blob())); icons++; }
      } catch (e) {
        failed.push(`${app.slug} icon: ${e.message}`);
      }
    }
    if (i % 25 === 0) log(`${i + 1}/${slugs.length}: ${fetched} fetched, ${reused} unchanged, ${icons} icons`);
  }

  const out = {
    schema: 1, exported: new Date().toISOString(), store: "https://store.brewology.com/ps3/",
    new_week: newWeek, month_top: monthTop, new_30d: new30,
    apps: Object.fromEntries(Object.entries(apps).sort(([a], [b]) => a.localeCompare(b))),
    failed,
  };
  const blob = new Blob([JSON.stringify(out, null, 1)], { type: "application/json" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: "brewology.json" });
  document.body.appendChild(a);
  a.click();
  a.remove();
  log(`done: ${count} apps (${fetched} pages read, ${reused} unchanged), ${headers} package headers, ` +
      `${icons} icons, ${failed.length} problems`, failed);
})();
