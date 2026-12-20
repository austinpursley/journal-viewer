// Shared "hide from timeline" for the timeline views.
// Saves to the same curation/review-decisions.tsv the review page uses (through tools/serve.py).
// Hiding never touches the original file; it only leaves it out of the timeline.
// Usage: const H = initHide(render);  ...  items.filter(i => !H.hidden.has(i.path))
//        markup: <button class="hidebtn" data-hide="${esc(path)}" title="Hide from timeline">✕</button>
window.initHide = function (rerender) {
  const hidden = new Set();
  let rebuildT;

  const css = document.createElement("style");
  css.textContent = `
    .hidebtn { position: absolute; top: 5px; right: 5px; z-index: 3; width: 22px; height: 22px; border-radius: 50%;
      border: 1px solid rgba(255,255,255,.7); background: rgba(0,0,0,.6); color: #fff; font-size: 12px; line-height: 1;
      cursor: pointer; opacity: 0; transition: opacity .12s; padding: 0; }
    *:hover > .hidebtn, .hidebtn:focus-visible { opacity: 1; }
    .hidebtn:hover { background: #ec4647; border-color: #ec4647; }
    .hidebtn.inline { position: static; opacity: .55; width: auto; height: auto; border-radius: 6px; padding: 1px 8px;
      font-size: 11px; background: transparent; color: inherit; border: 1px solid var(--border, #ccc); }
    .hidebtn.inline:hover { opacity: 1; color: #fff; }
    .hide-toast { position: fixed; left: 50%; bottom: 22px; transform: translateX(-50%); z-index: 50; display: flex; gap: 12px;
      align-items: center; background: #191919; color: #efefef; border-radius: 10px; padding: 9px 14px; font-size: 13px;
      box-shadow: 0 6px 24px rgba(0,0,0,.3); max-width: 90vw; }
    .hide-toast b { font-weight: 600; word-break: break-all; }
    .hide-toast button { font: inherit; background: transparent; color: #8fc0ff; border: 0; cursor: pointer; font-weight: 600; }`;
  document.head.appendChild(css);

  const toast = Object.assign(document.createElement("div"), { className: "hide-toast", hidden: true });
  document.body.appendChild(toast);
  let toastT;

  async function save(paths, action) {
    const r = await fetch("/api/decisions", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: paths.map(path => ({ path, action })) }) });
    if (!r.ok) throw new Error("save failed");
    // refresh the index in the background a few seconds after the last change
    clearTimeout(rebuildT);
    rebuildT = setTimeout(() => fetch("/api/rebuild", { method: "POST" }).catch(() => {}), 4000);
  }

  function show(msg, undo) {
    toast.innerHTML = msg + (undo ? ` <button>Undo</button>` : "");
    toast.hidden = false;
    if (undo) toast.querySelector("button").onclick = undo;
    clearTimeout(toastT);
    toastT = setTimeout(() => toast.hidden = true, 7000);
  }

  async function hide(path) {
    hidden.add(path);
    rerender();
    const name = path.split("/").pop();
    try {
      await save([path], "hide");
      show(`Hidden <b>${name.replace(/[<&]/g, "")}</b>`, async () => {
        toast.hidden = true;
        hidden.delete(path);
        rerender();
        try { await save([path], "clear"); show("Restored"); } catch { show("Couldn't undo. Is tools/serve.py running?"); }
      });
    } catch {
      hidden.delete(path);
      rerender();
      show("Couldn't save. The timeline needs tools/serve.py running to hide things.");
    }
  }

  // Clicks on any ✕ button (capture phase so a surrounding link or card doesn't also fire)
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-hide]");
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    hide(b.dataset.hide);
  }, true);

  // Pick up decisions made since data.js was last built
  fetch("/api/decisions").then(r => r.json()).then(d => {
    let n = 0;
    for (const [p, v] of Object.entries(d)) if (v.action === "hide" && !hidden.has(p)) { hidden.add(p); n++; }
    if (n) rerender();
  }).catch(() => {});

  return { hidden, hide };
};
