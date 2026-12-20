// File cards shared by every view that shows files as squares (On this day, By week, By month, Trips, Experiment).
// Styles: cards.css. Load after kinds.js and streams.js.
//   CARDS.html(i, {hb, hit, ec})  one card. i: {path, name, kind, date, src, approx, words, tags, snippet, thumb, tr, page}
//                                 hb: button markup for the top-right corner (hide ✕, remove from trip ✕ …)
//                                 hit: search hit text with [matches] marked; ec: era color for the bottom stripe
//   CARDS.bind(el)                ▶ Play in place and the transcript window, for cards inside el
//   A click on a card opens it in the in-page viewer (lightbox.js, loaded by nav.js) via data-href.
(function () {
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fileUrl = p => "../sources/" + p.split("/").map(encodeURIComponent).join("/");
  const icon = k => (window.KINDS ? KINDS.icon(k) : "");

  function html(i, { hb = "", hit = null, ec = "" } = {}) {
    let h = raw(i, hb, hit);
    if (ec) h = h.replace('<div class="card', `<div style="--ec:${ec}" class="card`);
    return h;
  }
  function raw(i, hb, hit) {
    const href = fileUrl(i.path);
    if (window.EVT && EVT.get(i.path)) return EVT.card(i, hb);
    const approx = i.approx ? `<span class="approx" title="Approximate: date comes from the file's ${esc(i.src)}">≈</span>` : "";
    const aIn = i.approx ? ` <span title="Approximate: date comes from the file's ${esc(i.src)}">≈ ${i.src === "mtime" ? "edited" : esc(i.src)}</span>` : "";
    const kindRow = (extra = "") => `<div class="kind"><span class="ki">${icon(i.kind)}</span>${i.kind}${aIn}${extra}</div>`;
    const text = hit ? "…" + esc(hit).replace(/\[/g, "<mark>").replace(/\]/g, "</mark>") + "…" : esc(i.snippet || "");
    const tags = i.tags ? `<div class="tg">${i.tags.split(" ").map(t => "#" + esc(t)).join(" ")}</div>` : "";
    const words = i.words ? `<span class="w">${i.words.toLocaleString()} w</span>` : "";
    if (i.thumb) {
      return `<div class="card media" data-href="${href}" title="${esc(i.path)}">` +
        `<img class="full" loading="lazy" src="thumbs/${i.thumb}.jpg" alt="${esc(i.name)}" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'noimg',textContent:${JSON.stringify(i.name).replace(/"/g, "&quot;")}}))">` +
        (i.kind !== "photo" ? `<span class="badge">${i.kind === "video" ? "▶ video" : "screenshot"}</span>` : "") + approx + hb + `</div>`;
    }
    if (i.kind === "audio") {
      const playable = /\.(wav|m4a|mp3|ogg|flac|aac)$/i.test(i.name);
      const when = /T\d\d:\d\d/.test(i.date) ? i.date.slice(11, 16) : "";
      return `<div class="card audio" data-href="${href}" title="${esc(i.path)}">${hb}<div class="body">
      ${kindRow(`${when ? " · " + when : ""}${words}`)}
      <div class="ttl">${esc(i.name)}</div>
      <div class="txt">${text || (i.tr ? "" : "<i>Not transcribed yet</i>")}</div>
      <div class="acts">${playable ? `<button data-play="${href}">▶ Play</button>` : ""}</div>
    </div></div>`;
    }
    const pg = i.page ? `<div class="pg"><img loading="lazy" src="thumbs/${i.page}.jpg" alt=""></div>` : "";
    return `<div class="card ${i.kind}" data-href="${href}" title="${esc(i.path)}">${hb}${pg}<div class="body">
      ${kindRow(words)}<div class="ttl">${esc(i.name.replace(/\.(md|txt)$/i, ""))}</div>
      <div class="txt">${text}</div>${i.page ? "" : tags}</div></div>`;
  }

  // ▶ Play in place; the transcript window
  const fmtT = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const player = new Audio(); let playingCard = null, dlg = null;
  player.addEventListener("ended", () => { playingCard?.classList.remove("playing"); playingCard = null; });
  function dialog() {
    if (dlg) return dlg;
    dlg = Object.assign(document.createElement("dialog"), { className: "trd" });
    (document.querySelector(".viz-root") || document.body).appendChild(dlg);  // inside .viz-root so it gets the theme colors
    dlg.addEventListener("click", e => {
      if (e.target === dlg || e.target.closest(".close")) { dlg.querySelector("audio")?.pause(); dlg.close(); return; }
      const ts = e.target.closest(".ts"), audio = dlg.querySelector("audio");
      if (ts && audio) {
        const go = () => { audio.currentTime = +ts.dataset.t; audio.play(); };
        if (audio.readyState >= 1) go(); else { audio.addEventListener("loadedmetadata", go, { once: true }); audio.load(); }
      }
    });
    dlg.addEventListener("close", () => dlg.querySelector("audio")?.pause());
    return dlg;
  }
  async function openTranscript(id, name, src) {
    const d = dialog();
    d.innerHTML = `<header><div class="row"><b>${esc(name)}</b><button class="close">Close</button></div>` +
      (src ? `<audio controls preload="metadata" src="${src}"></audio>` : "") + `</header><div class="tr">Loading…</div>`;
    d.showModal();
    try {
      const t = await (await fetch("../transcripts/" + id + ".json")).json();
      d.querySelector(".tr").innerHTML = t.segments.length
        ? t.segments.map(([s, , x]) => `<p><span class="ts" data-t="${s}">${fmtT(s)}</span>${esc(x)}</p>`).join("")
        : `<p class="snip">No speech detected.</p>`;
    } catch { d.querySelector(".tr").textContent = "Couldn't load the transcript."; }
  }
  function bind(el) {
    el.addEventListener("click", e => {
      const play = e.target.closest("[data-play]"), trb = e.target.closest("button[data-tr]");
      if (play) {
        const card = play.closest(".card");
        if (playingCard === card && !player.paused) { player.pause(); play.textContent = "▶ Play"; card.classList.remove("playing"); return; }
        document.querySelectorAll("[data-play]").forEach(b => b.textContent = "▶ Play");
        playingCard?.classList.remove("playing");
        if (player.src !== new URL(play.dataset.play, location.href).href) player.src = play.dataset.play;
        player.play(); play.textContent = "❚❚ Pause"; card.classList.add("playing"); playingCard = card;
        return;
      }
      if (trb) { player.pause(); openTranscript(trb.dataset.tr, trb.dataset.name, trb.dataset.src); return; }
      const card = e.target.closest(".card");
      if (card && card.dataset.href && !e.target.closest("button")) window.open(card.dataset.href, "_blank");
    });
  }
  // an era section: tinted block in the era's color with a sticky header (styles in cards.css)
  const section = (color, head, body, attrs = "") =>
    `<section class="ysec"${attrs ? " " + attrs : ""} style="--yc:${color}"><div class="yearhead"><span class="ychip"></span>${head}</div>${body}</section>`;
  // files grouped into one era section per month, newest month last; render(list, limit) draws a month's cards
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  function byMonth(list, render, { limit = 400, count = () => "" } = {}) {
    const groups = new Map();
    list.slice().sort((a, b) => a.date.localeCompare(b.date)).forEach(i => {
      const k = i.prec === "y" ? i.date.slice(0, 4) : i.date.slice(0, 7);
      if (!groups.has(k)) groups.set(k, []); groups.get(k).push(i);
    });
    let h = "", left = limit;
    for (const [k, g] of groups) {
      if (left <= 0) break;
      const y = k.slice(0, 4), m = k.length > 4 ? +k.slice(5, 7) : 0;
      const d = m ? `${k}-15` : y, era = window.JERAS ? JERAS.of(d) : null;
      const color = window.JERAS ? (m ? JERAS.color(d) : JERAS.yearColor(+y)) : "var(--border)";
      const head = `${m ? MONTHS[m - 1] + " " + y : y + " · month unknown"}<span class="eranm">${esc(era?.name || "")}</span><span class="cnt">${count(g)}</span>`;
      h += section(color, head, render(g, left));
      left -= g.length;
    }
    if (list.length > limit) h += `<div class="meta more">Showing ${limit} of ${list.length.toLocaleString()} — narrow with the filters or search.</div>`;
    return h;
  }
  window.CARDS = { html, bind, openTranscript, section, byMonth };
})();
