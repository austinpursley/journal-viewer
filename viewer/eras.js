// Shared era lookup and colors (eras come from curation/eras.json, edited by hand).
// Load before a page's own script; it reads the file synchronously so pages can color on first render.
//   JERAS.list            [{id, name, start, end, open, color}]  oldest first
//   JERAS.of(date)        era for "YYYY", "YYYY-MM", "YYYY-MM-DD" or a full timestamp (or null)
//   JERAS.color(date)     that era's color (gray if none)
//   JERAS.yearColor(y)    color of the era covering most of year y (for year labels)
//   JERAS.legend()        small HTML legend of the eras
(function () {
  const DARK = matchMedia("(prefers-color-scheme: dark)").matches;
  const TODAY = new Date().toISOString().slice(0, 10);
  let cfg = { eras: [] };
  try {
    const x = new XMLHttpRequest();
    x.open("GET", "../curation/eras.json?t=" + Date.now(), false);   // always the latest edits
    x.send();
    if (x.status === 200) cfg = JSON.parse(x.responseText);
  } catch (e) { console.warn("eras.json not loaded", e); }
  // same ramp as the Eras page: oldest era cool blue … newest warm orange
  const eraColor = (i, n) => { const t = n > 1 ? 1 - i / (n - 1) : 0;
    return `oklch(${DARK ? 0.70 : 0.60} 0.17 ${(((55 - t * 190) % 360) + 360) % 360})`; };
  // your chosen color (eras.json "color": {light, dark}) wins; otherwise the ramp
  const pick = (e, i, n) => (e.color && (typeof e.color === "string" ? e.color : DARK ? e.color.dark || e.color.light : e.color.light)) || eraColor(i, n);
  const list = cfg.eras.map((e, i, a) => ({ ...e, end: e.end || "9999-12-31", open: !e.end, color: pick(e, i, a.length) }));
  const norm = d => { d = String(d || ""); return d.length === 4 ? d + "-07-01" : d.length === 7 ? d + "-15" : d.slice(0, 10); };
  const of = d => { const k = norm(d); return list.find(e => k >= e.start && k < e.end) || (k < (list[0]?.start || "") ? list[0] : null); };
  const GRAY = DARK ? "#777" : "#9c9c9c";
  const color = d => of(d)?.color || GRAY;
  const ycache = {};
  function yearColor(y) {
    if (ycache[y]) return ycache[y];
    const days = {};
    for (let m = 1; m <= 12; m++) { const e = of(`${y}-${String(m).padStart(2, "0")}-15`); if (e) days[e.id] = (days[e.id] || 0) + 1; }
    const best = Object.entries(days).sort((a, b) => b[1] - a[1])[0];
    return ycache[y] = best ? list.find(e => e.id === best[0]).color : GRAY;
  }
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const legend = () => list.map(e => `<a href="eras.html#e=${e.id}" title="${esc(e.name)}" style="display:inline-flex;align-items:center;gap:4px;margin-right:10px;color:inherit;text-decoration:none;white-space:nowrap">` +
    `<i style="width:10px;height:10px;border-radius:3px;background:${e.color};display:inline-block"></i>${esc(e.name)}</a>`).join("");
  window.JERAS = { list, of, color, yearColor, legend, TODAY };
})();
