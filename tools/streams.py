"""Shared helpers for account data streams (see streams.json).

Each stream lives in <root>/<stream>/<export folder>/…, one folder per export, named so that
sorting puts the newest last (YYYY-MM-DD-…). Importers read every export, oldest first, and let
newer records replace older ones with the same identity, so an old export still counts for
anything a newer one no longer includes.
"""
import glob, json, os
import paths

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(PROJECT, "streams.json")


def config():
    with open(CONFIG) as f:
        cfg = json.load(f)
    if not os.path.isabs(cfg["root"]):   # relative to the journal folder
        cfg["root"] = os.path.join(paths.JOURNAL, cfg["root"])
    return cfg


def exports(stream):
    """[(export_folder_name, [files…])] for a stream, oldest export first."""
    cfg = config()
    spec = cfg["streams"][stream]
    base = os.path.join(cfg["root"], stream)
    if not os.path.isdir(base):
        return []
    out = []
    for d in sorted(os.listdir(base)):
        p = os.path.join(base, d)
        if os.path.isdir(p):
            files = sorted(glob.glob(os.path.join(p, "**", spec.get("files", "*")), recursive=True))
            if files:
                out.append((d, files))
    return out


# ---------------------------------------------------------------------------------------------
# Records: what every importer produces (index/streams/<stream>.json), merged by merge_streams.py
#
#   {"id":     "<stream>/<stable id>/<readable title>"   path-like; used as the item's identity
#    "kind":   "event" | "listen" | "post" | …           how the views draw it
#    "start":  "YYYY-MM-DDTHH:MM" (or "YYYY-MM-DD" when allDay)
#    "end":    same format, optional
#    "allDay": bool
#    "title":  short text           "text": longer text (searchable)      "place": optional
#    "lat"/"lon": optional          "meta": anything stream-specific}
#
# The stable id comes from the source itself (calendar UID, play timestamp + track, post id…),
# so re-importing, or importing an overlapping newer export, never duplicates a record.
# ---------------------------------------------------------------------------------------------
import math, sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta

OUT_DIR = os.path.join(PROJECT, "index", "streams")


def write_records(stream, records, sources=(), stats=None):
    os.makedirs(OUT_DIR, exist_ok=True)
    seen, recs = set(), []
    for r in records:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        recs.append(r)
    data = {"stream": stream, "built": datetime.now().isoformat(timespec="seconds"),
            "sources": list(sources), "stats": dict(stats or {}), "records": recs}
    p = os.path.join(OUT_DIR, stream + ".json")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(p + ".tmp", p)
    return len(recs)


def _km(a, b, c, d):
    p = math.pi / 180
    x = (d - b) * p * math.cos((a + c) / 2 * p)
    y = (c - a) * p
    return 6371 * math.hypot(x, y)


class Evidence:
    """Did a planned thing (e.g. a calendar event) actually happen? Used for streams whose
    streams.json entry has "needs_evidence": true.

      timed:   a photo, video, voice memo, screenshot or note timestamped during it
               (30 min before to 60 min after), or it falls inside a confirmed trip;
      all-day: it falls inside a confirmed trip, or that day has a photo/video/memo taken more
               than 15 km from where you were living then (the month's most common photo spot).
    """
    MEDIA = {"photo", "video", "audio", "screenshot"}

    def __init__(self):
        db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
        rows = db.execute("SELECT substr(date,1,16), kind, lat, lon FROM files WHERE NOT hidden AND dup_of IS NULL "
                          "AND precision='time' AND kind IN ('photo','video','audio','screenshot','note')").fetchall()
        self.timed = sorted(rows, key=lambda t: t[0])
        self.keys = [t[0] for t in self.timed]
        self.cells = defaultdict(Counter)
        for d, k, la, lo in self.timed:
            if la is not None:
                self.cells[d[:7]][(round(la / 0.05) * 0.05, round(lo / 0.05) * 0.05)] += 1
        self.trips = []
        tp = os.path.join(PROJECT, "curation", "trips.json")
        if os.path.exists(tp):
            with open(tp) as f:
                for r in json.load(f).values():
                    if r.get("status") == "yes" and r.get("start") and r.get("end"):
                        self.trips.append((r["start"][:16], r["end"][:16], r.get("name", "")))

    def _home(self, month):
        y, m = int(month[:4]), int(month[5:7])
        c = Counter()
        for dm in (-1, 0, 1):
            mm = y * 12 + m - 1 + dm
            c.update(self.cells.get(f"{mm // 12:04d}-{mm % 12 + 1:02d}", {}))
        return c.most_common(1)[0][0] if c else None

    def _between(self, a, b):
        return self.timed[bisect_left(self.keys, a):bisect_right(self.keys, b)]

    def check(self, r):
        """-> (happened: bool, evidence: {"files": {kind: n}, "trip": name|None})"""
        all_day = r.get("allDay")
        if all_day:
            s16, e16 = r["start"][:10] + "T00:00", (r.get("end") or r["start"])[:10] + "T23:59"
        else:
            s16, e16 = r["start"][:16], (r.get("end") or r["start"])[:16]
        trip = next((n for a, b, n in self.trips if a <= s16 <= b or (a <= e16 <= b and not all_day)), None)
        if all_day:
            h = self._home(s16[:7])
            ev = [f for f in self._between(s16, e16) if f[1] in self.MEDIA and f[2] is not None and h
                  and _km(h[0], h[1], f[2], f[3]) > 15]
        else:
            st, en = datetime.fromisoformat(s16), datetime.fromisoformat(e16)
            ev = self._between((st - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M"),
                               (min(en, st + timedelta(hours=36)) + timedelta(minutes=60)).strftime("%Y-%m-%dT%H:%M"))
        return bool(ev) or bool(trip), {"files": dict(Counter(f[1] for f in ev)), "trip": trip}
