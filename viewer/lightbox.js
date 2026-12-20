// In-page viewer, shared by every page (nav.js loads it).
// Clicking any file (photo, video, voice memo, note, document, other) opens it over the page instead of leaving it:
//   photos/videos full size · voice memos with a player and the transcript · notes and text files as text ·
//   Word/PDF/spreadsheets as their first-page preview + extracted text · anything else as a file card.
//   ← / →  previous / next (in page order)     Esc or click outside  close
//   Ctrl/⌘-click or middle-click still opens the original in a new tab.
(function () {
  const IMG = /\.(jpe?g|png|gif|webp|bmp|avif)$/i, HEIC = /\.(heic|heif)$/i, VID = /\.(mp4|webm|mov|m4v)$/i,
        OTHER_VID = /\.(avi|mkv|wmv|3gp|mpg|mpeg)$/i;
  const AUD = /\.(wav|m4a|mp3|ogg|oga|flac|aac|opus|webm)$/i, OTHER_AUD = /\.(amr|3ga|wma|aiff?|caf)$/i,
        TXT = /\.(md|markdown|txt|text|csv|tsv|json|log|org|ya?ml|ini|cfg|tex)$/i;
  // every file opens here except stream records (calendar events etc.: not real files) and folders
  const isMedia = h => { const p = pathOf(h); return !!p && !p.endsWith("/") && !(window.STREAMS && STREAMS.records[p]); };
  function pathOf(href) {
    const i = (href || "").indexOf("sources/");
    return i < 0 ? null : decodeURIComponent(href.slice(i + 8).split(/[?#]/)[0]);
  }
  let INFO = null;   // path -> {date, prec, kind}, from data.js when the page has it
  const info = p => {
    if (!INFO && window.JOURNAL) { INFO = new Map(); for (const r of JOURNAL.rows) INFO.set(r[0], { date: r[2], prec: r[3], kind: JOURNAL.kinds[r[1]], words: r[8], size: r[11], thumb: r[13], tr: r[14], page: r[15], key: r[16] }); }
    return INFO && INFO.get(p);
  };

  const css = `
.lbx { position: fixed; inset: 0; z-index: 10000; background: rgba(10,10,10,.94); display: none; color: #eee;
  font: 13px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; user-select: none; }
.lbx.on { display: flex; flex-direction: column; }
.lbx .stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: 14px 64px 6px; position: relative; }
.lbx .stage img, .lbx .stage video { max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 4px; box-shadow: 0 8px 40px rgba(0,0,0,.6); }
.lbx .stage img.ph { filter: blur(6px); transform: scale(1.0); }
.lbx .msg { position: absolute; bottom: 18px; left: 50%; transform: translateX(-50%); background: rgba(0,0,0,.6); padding: 4px 12px; border-radius: 6px; font-size: 12px; }
.lbx .bar { display: flex; align-items: center; gap: 14px; padding: 8px 18px 12px; }
.lbx .bar .nm { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lbx .bar .dt { color: #aaa; white-space: nowrap; }
.lbx .bar .sp { flex: 1; }
.lbx .bar .ct { color: #aaa; font-variant-numeric: tabular-nums; white-space: nowrap; }
.lbx a.orig { color: #9cc8ff; text-decoration: none; white-space: nowrap; }
.lbx button { position: absolute; background: rgba(255,255,255,.08); color: #fff; border: 0; border-radius: 50%; width: 44px; height: 44px;
  font-size: 22px; cursor: pointer; display: flex; align-items: center; justify-content: center; }
.lbx button:hover { background: rgba(255,255,255,.2); }
.lbx .prev { left: 12px; top: 50%; transform: translateY(-50%); }
.lbx .next { right: 12px; top: 50%; transform: translateY(-50%); }
.lbx .close { right: 12px; top: 12px; font-size: 18px; z-index: 2; }
.lbx button[disabled] { opacity: .2; cursor: default; }
.lbx .doc { width: min(820px, 100%); max-height: 100%; overflow: auto; background: #1b1b1b; border: 1px solid #333; border-radius: 10px;
  padding: 26px 32px; user-select: text; box-shadow: 0 8px 40px rgba(0,0,0,.6); }
.lbx .doc .hd { display: flex; align-items: center; gap: 10px; font-size: 16px; font-weight: 650; margin: 0 0 14px; color: #fff; }
.lbx .doc .hd .k { font-size: 11px; font-weight: 500; text-transform: uppercase; letter-spacing: .05em; color: #aaa; border: 1px solid #444; border-radius: 999px; padding: 1px 8px; }
.lbx .doc .body { white-space: pre-wrap; word-wrap: break-word; font-size: 14.5px; line-height: 1.62; color: #e4e4e4; }
.lbx .doc .body .h { display: block; font-weight: 700; color: #fff; margin: 10px 0 2px; }
.lbx .doc .body .h1 { font-size: 19px; } .lbx .doc .body .h2 { font-size: 16.5px; }
.lbx .doc .body .fm { color: #888; font-size: 12.5px; }
.lbx .doc .pgimg { float: right; width: 200px; margin: 0 0 12px 18px; border-radius: 4px; background: #fff; }
.lbx .doc audio { width: 100%; margin: 0 0 14px; }
.lbx .doc .tr p { margin: 0 0 8px; }
.lbx .doc .ts { display: inline-block; min-width: 44px; color: #9cc8ff; cursor: pointer; font-variant-numeric: tabular-nums; font-size: 12px; }
.lbx .doc .ts:hover { text-decoration: underline; }
.lbx .doc .tr p.cur { background: rgba(156,200,255,.12); border-radius: 4px; }
.lbx .doc .none { color: #999; font-style: italic; }
.lbx .doc .facts { color: #aaa; font-size: 13px; line-height: 1.8; }
.lbx .doc .big { font-size: 56px; text-align: center; margin: 6px 0 14px; }`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  const box = document.createElement("div");
  box.className = "lbx";
  box.innerHTML = `<div class="stage"></div><button class="close" title="Close (Esc)">✕</button>
    <button class="prev" title="Previous (←)">‹</button><button class="next" title="Next (→)">›</button>
    <div class="bar"><span class="nm"></span><span class="dt"></span><span class="sp"></span><span class="ct"></span>
    <a class="orig" target="_blank" rel="noopener">Open original ↗</a></div>`;
  const add = () => document.body.appendChild(box);
  document.body ? add() : addEventListener("DOMContentLoaded", add);
  const stage = box.querySelector(".stage");

  let list = [], idx = 0, lastFocus = null;

  // every visible media link/card on the page, in page order
  function collect() {
    const els = [...document.querySelectorAll('a[href*="sources/"], [data-href*="sources/"]')]
      .filter(el => el.offsetParent !== null && !el.closest(".lbx"));
    const out = [], seen = new Set();
    for (const el of els) {
      const href = el.getAttribute("href") || el.dataset.href;
      if (!isMedia(href) || seen.has(href)) continue;
      seen.add(href);
      out.push({ href, el, thumb: el.querySelector("img")?.getAttribute("src") || null });
    }
    return out;
  }

  function fmt(i) {
    if (!i) return "";
    if (i.prec === "y") return i.date.slice(0, 4);
    if (i.prec === "m") return new Date(i.date.slice(0, 7) + "-15T12:00").toLocaleDateString(undefined, { month: "long", year: "numeric" });
    const d = new Date(i.date.slice(0, 10) + "T12:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
    return i.prec === "t" && i.date.length > 10 ? `${d} · ${i.date.slice(11, 16)}` : d;
  }

  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fmtT = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const kb = n => n == null ? "" : n < 1024 * 1024 ? Math.max(1, Math.round(n / 1024)) + " KB" : (n / 1048576).toFixed(1) + " MB";
  const isVisual = p => IMG.test(p) || HEIC.test(p) || VID.test(p) || OTHER_VID.test(p);
  async function sha16(p) {
    if (!crypto.subtle) return null;
    const b = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(p));
    return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("").slice(0, 16);
  }
  async function getText(url, max = 400000) {
    const r = await fetch(url); if (!r.ok) throw new Error(r.status);
    const t = await r.text(); return t.length > max ? t.slice(0, max) + "\n\n… (cut off here; open the original for the rest)" : t;
  }
  // light markdown: headings bold, front matter dimmed; everything else as written
  function mdish(t) {
    let fm = "";
    const m = t.match(/^---\n[\s\S]*?\n---\n/);
    if (m) { fm = `<span class="fm">${esc(m[0].trim())}</span>\n\n`; t = t.slice(m[0].length); }
    return fm + esc(t).replace(/^(#{1,6}) +(.*)$/gm, (_, h, x) => `<span class="h h${Math.min(h.length, 3)}">${x}</span>`);
  }
  function panel(p, i, kindLabel) {
    const d = document.createElement("div"); d.className = "doc";
    d.innerHTML = `<div class="hd"><span class="k">${esc(kindLabel)}</span><span>${esc((window.JOURNAL && JOURNAL.titles && JOURNAL.titles[p]) || p.split("/").pop())}</span></div><div class="main"><div class="none">Loading…</div></div>`;
    stage.appendChild(d); return d.querySelector(".main");
  }
  async function showOther(it, p) {
    const i = info(p) || {}, kind = i.kind || (AUD.test(p) || OTHER_AUD.test(p) ? "audio" : TXT.test(p) ? "note" : "other");
    const stillHere = () => list[idx] === it;
    if (kind === "audio" || AUD.test(p) || OTHER_AUD.test(p)) {
      const main = panel(p, i, "voice memo");
      const playable = AUD.test(p);
      let h = playable ? `<audio controls autoplay preload="metadata" src="${it.href}"></audio>` : `<div class="none">This audio format can’t play in the browser. Use “Open original”.</div><br>`;
      h += `<div class="tr"><div class="none">${i.tr ? "Loading transcript…" : "Not transcribed yet."}</div></div>`;
      main.innerHTML = h;
      if (i.tr) try {
        const t = await (await fetch("../transcripts/" + i.tr + ".json")).json();
        if (!stillHere()) return;
        main.querySelector(".tr").innerHTML = t.segments.length
          ? t.segments.map(([s, e, x]) => `<p data-s="${s}" data-e="${e}"><span class="ts" data-t="${s}">${fmtT(s)}</span>${esc(x)}</p>`).join("")
          : `<div class="none">No speech detected.</div>`;
        const au = main.querySelector("audio");
        if (au) au.addEventListener("timeupdate", () => {
          main.querySelectorAll("p.cur").forEach(q => q.classList.remove("cur"));
          const c = [...main.querySelectorAll(".tr p")].find(q => au.currentTime >= +q.dataset.s && au.currentTime < +q.dataset.e);
          c?.classList.add("cur");
        });
      } catch { if (stillHere()) main.querySelector(".tr").innerHTML = `<div class="none">Couldn’t load the transcript.</div>`; }
      return;
    }
    if (TXT.test(p)) {
      const main = panel(p, i, kind === "note" ? "note" : kind);
      try { const t = await getText(it.href); if (stillHere()) main.innerHTML = `<div class="body">${/\.(md|markdown)$/i.test(p) ? mdish(t) : esc(t)}</div>`; }
      catch { if (stillHere()) main.innerHTML = `<div class="none">Couldn’t read this file. Is the drive mounted?</div>`; }
      return;
    }
    // Word / PDF / spreadsheets / anything else: first-page preview + text pulled out by build_docs.py, if any
    const main = panel(p, i, kind === "doc" || kind === "note" ? "document" : kind);
    const id = i.page || (i.words ? (i.key || await sha16(p)) : null);   // only files build_docs.py got text from
    let text = null;
    if (id) try { text = await getText("../extracted/" + id + ".txt"); } catch {}
    if (!stillHere()) return;
    const thumb = i.page || i.thumb;
    let h = thumb ? `<img class="pgimg" src="thumbs/${thumb}.jpg" alt="" onerror="this.remove()">` : "";
    if (text && text.trim()) h += `<div class="body">${esc(text.trim())}</div>`;
    else {
      const ext = (p.match(/\.([^.\/]+)$/) || [, "file"])[1].toUpperCase();
      h += (thumb ? "" : `<div class="big">📄</div>`) + `<div class="facts">${esc(ext)} file${i.size ? " · " + kb(i.size) : ""}<br>No text preview for this one. Use “Open original” to open it in its own app.</div>`;
    }
    main.innerHTML = h;
  }

  function show(k) {
    idx = Math.max(0, Math.min(list.length - 1, k));
    const it = list[idx], p = pathOf(it.href);
    stage.querySelectorAll("video, audio").forEach(v => v.pause());
    stage.innerHTML = "";
    if (!isVisual(p)) showOther(it, p);
    else if (VID.test(p)) {
      const v = document.createElement("video");
      v.controls = true; v.autoplay = true; v.src = it.href; if (it.thumb) v.poster = it.thumb;
      v.onerror = () => msg("This video can’t play in the browser. Use “Open original”.");
      stage.appendChild(v);
    } else if (OTHER_VID.test(p)) {
      if (it.thumb) { const im = document.createElement("img"); im.src = it.thumb; stage.appendChild(im); }
      msg("This video format can’t play in the browser. Use “Open original”.");
    } else {
      const full = HEIC.test(p) ? "/api/view?p=" + encodeURIComponent(p) : it.href;
      const im = document.createElement("img");
      im.alt = p.split("/").pop();
      if (it.thumb) { im.src = it.thumb; im.className = "ph"; }   // instant blurry preview, swapped when the full one loads
      const hi = new Image();
      hi.onload = () => { if (list[idx] === it) { im.src = full; im.className = ""; } };
      hi.onerror = () => { if (list[idx] === it) { im.className = ""; msg("Couldn’t load the full-size photo; showing the preview."); } };
      hi.src = full;
      if (!it.thumb) im.src = full;
      stage.appendChild(im);
      // warm up the neighbours
      for (const n of [list[idx + 1], list[idx - 1]]) if (n) { const q = pathOf(n.href); if (IMG.test(q) || HEIC.test(q)) new Image().src = HEIC.test(q) ? "/api/view?p=" + encodeURIComponent(q) : n.href; }
    }
    box.querySelector(".nm").textContent = (window.JOURNAL && JOURNAL.titles && JOURNAL.titles[p]) || p.split("/").pop();
    box.querySelector(".nm").title = p;
    box.querySelector(".dt").textContent = fmt(info(p));
    box.querySelector(".ct").textContent = list.length > 1 ? `${idx + 1} / ${list.length}` : "";
    box.querySelector(".orig").href = it.href;
    box.querySelector(".prev").disabled = idx === 0;
    box.querySelector(".next").disabled = idx === list.length - 1;
  }
  function msg(t) { const m = document.createElement("div"); m.className = "msg"; m.textContent = t; stage.appendChild(m); }

  function open(href) {
    list = collect();
    let k = list.findIndex(x => x.href === href);
    if (k < 0) { list.unshift({ href, el: null, thumb: null }); k = 0; }
    lastFocus = document.activeElement;
    box.classList.add("on");
    document.documentElement.style.overflow = "hidden";
    show(k);
  }
  function close() {
    stage.querySelectorAll("video, audio").forEach(v => v.pause());
    stage.innerHTML = "";
    box.classList.remove("on");
    document.documentElement.style.overflow = "";
    // keep your place: scroll the last-viewed item into view if it's offscreen
    const el = list[idx]?.el;
    if (el) { const r = el.getBoundingClientRect(); if (r.bottom < 0 || r.top > innerHeight) el.scrollIntoView({ block: "center" }); }
    lastFocus?.focus?.();
  }

  // capture phase, so pages' own "open in new tab" handlers never see the click
  document.addEventListener("click", e => {
    if (box.classList.contains("on")) {
      const b = e.target.closest("button");
      const ts = e.target.closest(".ts"), au = stage.querySelector("audio");
      if (ts && au) { const go = () => { au.currentTime = +ts.dataset.t; au.play(); }; au.readyState >= 1 ? go() : au.addEventListener("loadedmetadata", go, { once: true }); return; }
      if (b?.classList.contains("prev")) show(idx - 1);
      else if (b?.classList.contains("next")) show(idx + 1);
      else if (b?.classList.contains("close") || e.target === stage) close();
      return;
    }
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (e.target.closest("button, audio, input, select, textarea, label, .hb, [data-x], [data-pin]")) return;
    const el = e.target.closest('a[href*="sources/"], [data-href*="sources/"]');
    if (!el) return;
    const href = el.getAttribute("href") || el.dataset.href;
    if (!isMedia(href)) return;
    e.preventDefault(); e.stopPropagation();
    open(href);
  }, true);

  document.addEventListener("keydown", e => {
    if (!box.classList.contains("on")) return;
    if (e.key === "Escape") close();
    else if (e.key === "ArrowLeft") show(idx - 1);
    else if (e.key === "ArrowRight") show(idx + 1);
    else return;
    e.preventDefault(); e.stopPropagation();
  }, true);

  // swipe on touch screens
  let sx = null;
  box.addEventListener("touchstart", e => { sx = e.touches[0].clientX; }, { passive: true });
  box.addEventListener("touchend", e => { if (sx == null) return; const dx = e.changedTouches[0].clientX - sx; if (Math.abs(dx) > 50) show(idx + (dx < 0 ? 1 : -1)); sx = null; });
})();
