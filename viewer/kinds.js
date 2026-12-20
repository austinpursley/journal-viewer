// What each kind of file/record looks like in the views. Load before streams.js and a page's own script.
//   KINDS.icon(kind)   the kind's emoji (filter chips, cards, list rows)
//   KINDS.colors       a color per kind, NOT used by any view right now: the views color by era
//                      (eras.js). Kept here for a future view that wants to color by kind.
(function () {
  const emoji = {
    photo: "📷", screenshot: "📱", video: "🎥", audio: "🎙️", note: "📝", doc: "📄", event: "📅", other: "📎",
  };
  const colors = {
    light: { photo: "#257de0", screenshot: "#6a4ce2", video: "#f47230", audio: "#00b894", note: "#f2a600", doc: "#ee7fac", event: "#d1453b", other: "#9c9c9c" },
    dark:  { photo: "#338ced", screenshot: "#9887ef", video: "#e76624", audio: "#00a888", note: "#d28e05", doc: "#e24d8b", event: "#e8625a", other: "#777" },
  };
  window.KINDS = { emoji, colors, icon: k => emoji[k] || "•" };
})();
