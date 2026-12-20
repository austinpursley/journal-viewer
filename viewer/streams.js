// Records from account data streams (calendar events, and later listens, posts…): card/line
// renderers shared by the views. Load after streams-data.js (tools/merge_streams.py writes it).
// Records have no file to open, so their links do nothing; the card shows everything we have.
// window.EVT is the renderer API the pages call: EVT.card(i), EVT.item(i).
(function () {
  const S = window.STREAMS || { records: {}, streams: {} };
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const css = `
.card.event { cursor: default; }
.card.event .ttl { -webkit-line-clamp: 3; }
.evwhen { font-size: 11.5px; color: var(--text-primary); margin: 2px 0 3px; }
.evloc { font-size: 11px; color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.evwhy { font-size: 10.5px; color: var(--text-secondary); margin-top: auto; padding-top: 3px; }`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  const get = p => S.records[p];
  // how each record kind looks; a new stream adds an entry here (falls back to "record")
  const LOOK = { event: { icon: (window.KINDS ? KINDS.icon("event") : "📅"), label: "event" } };
  const look = e => LOOK[e.kind] || { icon: "•", label: e.kind || "record" };
  const t12 = hm => { let [h, m] = hm.split(":").map(Number); const ap = h >= 12 ? "pm" : "am"; h = h % 12 || 12; return m ? `${h}:${String(m).padStart(2, "0")} ${ap}` : `${h} ${ap}`; };
  const day = d => new Date(d.slice(0, 10) + "T12:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
  function when(e) {
    if (e.allDay) return e.end && e.end !== e.start ? `${day(e.start)} – ${day(e.end)}` : "All day";
    const s = e.start, en = e.end || s;
    return s.slice(0, 10) === en.slice(0, 10) ? `${t12(s.slice(11))} – ${t12(en.slice(11))}` : `${t12(s.slice(11))} → ${day(en)} ${t12(en.slice(11))}`;
  }
  const LABEL = { photo: "photo", video: "video", audio: "memo", screenshot: "screenshot", note: "note" };
  function why(e) {
    if (!e.evidence) return "";
    const f = Object.entries(e.evidence.files || {}).map(([k, n]) => `${n} ${LABEL[k] || k}${n > 1 ? "s" : ""}`);
    const parts = [];
    if (f.length) parts.push((e.allDay ? "" : "during it: ") + f.join(", "));
    if (e.evidence.trip) parts.push("trip: " + e.evidence.trip);
    return parts.join(" · ");
  }
  const tip = e => [e.title, when(e), e.loc, e.desc, S.streams[e.stream]?.label && "from " + S.streams[e.stream].label].filter(Boolean).join("\n");

  window.EVT = {
    get, when, why,
    // square card (On this day, By week, By month, Experiment)
    card(i, hb = "") {
      const e = get(i.path); if (!e) return "";
      const L = look(e), w = why(e);
      return `<div class="card event k-${esc(e.kind)}" title="${esc(tip(e))}">${hb}<div class="body">
        <div class="kind"><span class="ki">${look(e).icon}</span>${esc(L.label)}${e.meta?.recurring ? " · repeats" : ""}</div>
        <div class="ttl">${esc(e.title)}</div>
        <div class="evwhen">${esc(when(e))}</div>${e.loc ? `<div class="evloc">📍 ${esc(e.loc)}</div>` : ""}
        <div class="txt">${esc(e.desc || "")}</div>
        ${w ? `<div class="evwhy">✓ ${esc(w)}</div>` : ""}</div></div>`;
    },
    // list row (Default view)
    item(i) {
      const e = get(i.path); if (!e) return "";
      const L = look(e);
      return `<div class="item event" title="${esc(tip(e))}"><span class="k"><span class="ki">${look(e).icon}</span>${esc(L.label)}</span>
        <div style="flex:1;min-width:0"><b>${esc(e.title)}</b> <span class="snip">· ${esc(when(e))}${e.loc ? " · 📍 " + esc(e.loc) : ""}</span>
        ${e.desc ? `<div class="snip">${esc(e.desc.slice(0, 220))}</div>` : ""}${why(e) ? `<div class="snip">✓ ${esc(why(e))}</div>` : ""}</div>
        <button class="hidebtn inline" data-hide="${esc(i.path)}" title="Hide from timeline">Hide</button></div>`;
    },
  };

  // records have no file: links to them go nowhere
  const recOf = href => { const i = (href || "").indexOf("sources/"); return i >= 0 && get(decodeURIComponent(href.slice(i + 8).split(/[?#]/)[0])); };
  document.addEventListener("click", ev => {
    const a = ev.target.closest('a[href*="sources/"]');
    if (a && recOf(a.getAttribute("href"))) ev.preventDefault();
  }, true);
})();
