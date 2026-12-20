#!/usr/bin/env python3
"""Merge every stream's records (index/streams/<stream>.json, written by the importers) into
the index, search and the views.

Usage: python3 tools/merge_streams.py     (update.py runs it after build_index and the importers)

For each stream in streams.json:
  * "needs_evidence": true  -> a record is shown only if streams.Evidence says it happened
                               (calendars hold plans, not facts)
  * records you hid (curation/review-decisions.tsv, action "hide") are left out
Writes:
  index/journal.db   table `records` (every record, shown or not, with its evidence) and the
                     shown ones added to full-text search (table fts, path = record id)
  viewer/streams-data.js   window.STREAMS (shown records) + adds them to window.JOURNAL rows,
                           so every view lists them like files; viewer/streams.js draws them.
build_index.py recreates the search table, so run this after every index build.
"""
import csv, json, os, sqlite3, sys
from collections import Counter
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import streams  # noqa: E402

PROJECT = streams.PROJECT
OUT = os.path.join(PROJECT, "viewer", "streams-data.js")
SCHEMA = """
DROP TABLE IF EXISTS records;
CREATE TABLE records (
  id TEXT PRIMARY KEY, stream TEXT, kind TEXT, start TEXT, end TEXT, all_day INTEGER,
  title TEXT, text TEXT, place TEXT, lat REAL, lon REAL, meta TEXT,
  shown INTEGER, evidence TEXT
);
CREATE INDEX records_start ON records(start);
"""


def main():
    cfg = streams.config()
    hidden = set()
    dp = os.path.join(PROJECT, "curation", "review-decisions.tsv")
    if os.path.exists(dp):
        with open(dp, newline="") as f:
            hidden = {r["path"] for r in csv.DictReader(f, delimiter="\t") if r["action"] == "hide"}

    ev = None
    out, info, rows = {}, {}, []
    for name, spec in cfg["streams"].items():
        p = os.path.join(streams.OUT_DIR, name + ".json")
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        st = Counter()
        for r in data["records"]:
            evidence = None
            shown = True
            if spec.get("needs_evidence"):
                ev = ev or streams.Evidence()
                shown, evidence = ev.check(r)
            if r["id"] in hidden:
                shown = False
                st["hidden"] += 1
            st["shown" if shown else "not_shown"] += 1
            rows.append((r["id"], name, r["kind"], r["start"], r.get("end"), int(bool(r.get("allDay"))),
                         r.get("title"), r.get("text"), r.get("place"), r.get("lat"), r.get("lon"),
                         json.dumps(r.get("meta") or {}, ensure_ascii=False), int(shown),
                         json.dumps(evidence) if evidence else None))
            if shown:
                o = {"stream": name, "kind": r["kind"], "title": r.get("title") or "", "start": r["start"],
                     "end": r.get("end"), "allDay": bool(r.get("allDay")), "loc": r.get("place") or "",
                     "desc": r.get("text") or "", "meta": r.get("meta") or {}}
                if evidence:
                    o["evidence"] = evidence
                if r.get("lat") is not None:
                    o["lat"], o["lon"] = r["lat"], r["lon"]
                out[r["id"]] = o
        info[name] = {"label": spec.get("label", name), "built": data.get("built"), "sources": data.get("sources", []),
                      **dict(st)}
        print(f"{name}: {len(data['records'])} records, {st['shown']} shown" +
              (f" ({st['not_shown'] - st['hidden']} without evidence)" if spec.get("needs_evidence") else "") +
              (f", {st['hidden']} hidden by you" if st["hidden"] else ""), file=sys.stderr)

    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    db.executescript(SCHEMA)
    db.executemany(f"INSERT INTO records VALUES ({','.join('?' * 14)})", rows)
    if db.execute("SELECT name FROM sqlite_master WHERE name='fts'").fetchone():
        db.executemany("INSERT INTO fts (path, body) VALUES (?, ?)",
                       [(i, " · ".join(x for x in (o["title"], o["loc"], o["desc"]) if x)) for i, o in out.items()])
    db.commit()

    data = {"built": datetime.now().isoformat(timespec="seconds"), "streams": info, "records": out}
    js = ("window.STREAMS = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n" + r"""
// Add the shown records to the index like files (cols: path, kind, date, precision, src, …, snippet at 10).
(function () {
  const J = window.JOURNAL, S = window.STREAMS;
  if (!J || !S) return;
  for (const [id, r] of Object.entries(S.records)) {
    let k = J.kinds.indexOf(r.kind);
    if (k < 0) { J.kinds.push(r.kind); k = J.kinds.length - 1; }
    const snip = [r.title, r.loc, r.desc].filter(Boolean).join(" · ").slice(0, 300);
    J.rows.push([id, k, r.start, r.allDay ? "d" : "t", r.stream, r.lat ?? null, r.lon ?? null, null, null, null, snip, 0, null, null, null, null, null]);
  }
})();
""")
    with open(OUT + ".tmp", "w", encoding="utf-8") as f:
        f.write(js)
    os.replace(OUT + ".tmp", OUT)
    old = os.path.join(PROJECT, "viewer", "calendar-data.js")   # replaced by streams-data.js
    if os.path.exists(old):
        os.remove(old)


if __name__ == "__main__":
    main()
