// Shared top bar for every page: <script src="nav.js"></script> as the first thing inside .viz-root.
// Main views are tabs; review pages and experiments live under ⚙ Tools (that tab lights up on them).
(function () {
  const TABS = [
    ["eras.html", "Eras"],
    ["months.html", "By month"],
    ["week.html", "By week"],
    ["otd.html", "On this day"],
    ["trips.html", "Trips"],
  ];
  const TOOLS = ["tools.html", "review.html", "review-trips.html", "experiment.html", "index.html"];
  const page = location.pathname.split("/").pop() || "index.html";
  const css = `
.jnav { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; margin: -6px 0 18px; padding: 0 0 10px; border-bottom: 1px solid var(--border); }
.jnav .brand { font-weight: 700; font-size: 15px; margin-right: 14px; color: var(--text-primary); text-decoration: none; letter-spacing: .01em; }
.jnav a.tab { font-size: 13px; padding: 5px 12px; border-radius: 8px; color: var(--text-secondary); text-decoration: none; border: 1px solid transparent; }
.jnav a.tab:hover { color: var(--text-primary); background: var(--surface-2); }
.jnav a.tab.cur { color: var(--surface-1); background: var(--text-primary); }
.jnav .gap { flex: 1; }
.jnav a.tools { font-size: 13px; }
.viz-root h1 .vtag { display: none; }`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
  const nav = document.createElement("nav");
  nav.className = "jnav";
  nav.innerHTML = `<a class="brand" href="otd.html">Journal</a>` +
    TABS.map(([href, label]) => `<a class="tab${page === href ? " cur" : ""}" href="${href}">${label}</a>`).join("") +
    `<span class="gap"></span><a class="tab tools${TOOLS.includes(page) ? " cur" : ""}" href="tools.html" title="Review pages, experiments and the original Default view">⚙ Tools</a>`;
  document.currentScript.insertAdjacentElement("beforebegin", nav);
  // in-page photo/video viewer for every page
  const lb = document.createElement("script"); lb.src = "lightbox.js"; document.head.appendChild(lb);
})();
