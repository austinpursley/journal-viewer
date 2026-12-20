#!/usr/bin/env python3
"""Suggest trips (vacations, backpacking trips, visits, day trips) from the index.

Signals, strongest first:
  1. GPS: photos taken > AWAY_KM from wherever "home" was at the time. Home is worked out
     per day as the densest cluster of photo locations within +/- HOME_WINDOW days, so a move
     (e.g. North Carolina -> DC) is picked up automatically.
  2. Folder names: event folders whose name looks like a trip ("2016 Padre Island National
     Seashore", "11_VA_Tuscarora_Trail_1"), trimmed to their main burst of dated photos.
  3. Trip notes in the Obsidian vault, matched to trips by name and month.
  4. Bursts: several consecutive days with lots of photos that nothing above explains.

Overlapping signals are merged into one suggestion with a start/end date-time.
Reads index/journal.db only. Writes viewer/trips-data.js (window.TRIPS).
Your answers live separately in curation/trips.json (written by the review page), so
re-running this never loses them.
"""
import hashlib, json, math, os, re, sqlite3, sys
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(PROJECT, "index", "journal.db")
OUT = os.path.join(PROJECT, "viewer", "trips-data.js")

AWAY_KM = 60          # further than this from home counts as away
HOME_RADIUS_KM = 30   # photo-days within this of each other are "the same place"
HOME_WINDOW = 45      # days either side used to decide where home was
MAX_GAP_H = 72        # away photos further apart than this start a new trip
FOLDER_GAP_D = 4      # within a folder, a gap this long splits it into separate bursts
MAX_TRIP_DAYS = 45

TRIP_WORDS = re.compile(r"trip|roadtrip|vacation|holiday|hike|hiking|trail|loop|park|\bsp\b|\bnp\b|national|forest|"
                        r"canyon|beach|island|seashore|camp|backpack|wilderness|mountain|\bmt\b|falls|lake|river|cave|"
                        r"cavern|europe|visit|tour|cabin|ski|kayak|\bat\b|pct|tmb|wonderland|tuscarora|refuge|state|"
                        r"bday|birthday|wedding|gorge|knob|peak|valley|rock|bend|zion|maine|utah", re.I)
NOT_TRIP = re.compile(r"gifs?\b|^IMG[_ ]\d|semester|^\d{4} (spring|summer|fall|winter)$|spring\b|\bfall\b|selfie|pose|posture|hair|body|"
                      r"edited|compress|scaled|favou?rites|\bbest\b|dups?\b|copy|sort later|misc|\bold\b|undated|"
                      r"screenshot|whatsapp|download|\bdata\b|archive|review|proxy|memory book|phone|keepers|highlights|"
                      r"org later|portraits?|christmas|thanksgiving|4th july|marching band|graduation|senior year|family trees|"
                      r"from old sd|^pics?$|^photos?$|^camera$|^dcim$|^\d{4}$", re.I)
GENERIC_LEAF = re.compile(r"^(day \d+.*|edit|edited.*|compressed.*|scaled.*|.*best|favou?rites|special mention|raw|jpe?g|"
                          r"export(ed)?|dups?|copy|selects?|video|videos|[\d._ -]+|IMG[_ ]\d.*)$", re.I)
# "07_VA", "02_VA_may_jun", "04_TX_VA_apr_may": month-by-month bucket folders, not trips by themselves
BUCKET = re.compile(r"^\d{1,2}_([A-Z]{2,3}(_[A-Z]{2,3})*)((_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))*)$", re.I)
HOME_REGIONS = {"VA", "DC", "MD", "NC"}
SEASONAL = re.compile(r"\b(spring|summer|fall|autumn|winter|semester|break|misc|pics|photos)\b|[\d\s._()+-]+", re.I)
NOTE_SKIP = re.compile(r"idea|brainstorm|\blog\b|lessons|scratchpad|tips|recs|list|wishlist|notes-travel|research|"
                       r"^plans?\b|plan-|permits|resupply|simpletodo|links|todo|check-list|spreadsheet|shipping|hosting", re.I)
BACKPACK = re.compile(r"trail|loop|backpack|wilderness|\bat\b|pct|tmb|wonderland|tuscarora|massanutten|knob|"
                      r"\bmst\b|section|dcul|quehanna|otter creek|kennedy peak|eagle rock|caprock", re.I)
STOP = {"trip", "notes", "note", "the", "and", "with", "part", "dcul", "draft", "quick", "plan", "fam", "family",
        "state", "park", "trail", "loop", "national", "forest", "day", "hike", "2nd", "with", "from"}


def parse(d):
    if not d:
        return None
    try:
        if len(d) >= 19:
            return datetime.fromisoformat(d[:19])
        if len(d) >= 16:
            return datetime.fromisoformat(d[:16])
        if len(d) >= 10:
            return datetime.fromisoformat(d[:10] + "T12:00")
    except ValueError:
        return None
    return None


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    x = math.sin(lo2 - lo1) * math.cos(la2)
    y = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    deg = (math.degrees(math.atan2(x, y)) + 360) % 360
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


def tokens(s):
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    out = set()
    for t in re.split(r"[^a-z0-9]+", s.lower()):
        if t.isdigit() and len(t) <= 2:
            out.add("#" + str(int(t)))
        elif len(t) >= 3 and not t.isdigit() and t not in STOP:
            out.add(t)
    return out


MONTHS = {"JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"}


REGION_NAMES = {"AL": "Alabama", "AZ": "Arizona", "CA": "California", "CO": "Colorado", "CT": "Connecticut",
                "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "IL": "Illinois", "IN": "Indiana", "KY": "Kentucky",
                "LA": "Louisiana", "MA": "Massachusetts", "ME": "Maine", "MI": "Michigan", "MN": "Minnesota", "MO": "Missouri",
                "MX": "Mexico", "NC": "North Carolina", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
                "NV": "Nevada", "NY": "New York", "NYC": "New York City", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
                "PA": "Pennsylvania", "SC": "South Carolina", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
                "WA": "Washington", "WI": "Wisconsin", "WV": "West Virginia", "WY": "Wyoming"}
BUCKET_LABELS = set()


def bucket_regions(name):
    """'04_TX_VA_apr_may' -> ['TX', 'VA']"""
    return [x for x in name.upper().split("_")[1:] if x not in MONTHS]


def load_cities():
    """Reference cities from the system timezone table (offline): [(name, lat, lon)]."""
    out = []
    try:
        for line in open("/usr/share/zoneinfo/zone1970.tab"):
            if line.startswith("#"):
                continue
            f = line.split("\t")
            m = re.match(r"([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?", f[1])
            if not m:
                continue
            la = (int(m[2]) + int(m[3]) / 60 + int(m[4] or 0) / 3600) * (1 if m[1] == "+" else -1)
            lo = (int(m[6]) + int(m[7]) / 60 + int(m[8] or 0) / 3600) * (1 if m[5] == "+" else -1)
            out.append((f[2].strip().split("/")[-1].replace("_", " "), la, lo))
    except OSError:
        pass
    return out


def clean_name(n):
    n = re.sub(r"^\d{1,2}_", "", n)                           # "11_VA_Tuscarora" numbering
    n = re.sub(r"^\d{1,2}-\d{2}\s+", "", n)                     # "10-24 Big Bend"
    n = re.sub(r"^\d{4}([-_. ]\d{1,2}){0,2}[-_. ]+", "", n)    # "2025-06-07-europe", "2019-5 Cape Lookout"
    n = re.sub(r"^\d{1,2}\s+", "", n)                          # "2020 2 Summer ..." -> "Summer ..."
    n = re.sub(r"^[-_ ]+", "", n)
    n = n.replace("_", " ").replace("-", " ").strip()
    n = re.sub(r"\s+", " ", n)
    return n[:1].upper() + n[1:] if n else n


def main():
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    rows = db.execute("SELECT path, kind, date, precision, lat, lon, event FROM files "
                      "WHERE NOT hidden AND dup_of IS NULL AND kind != 'other' AND path NOT LIKE '%/text/projects/%'").fetchall()

    # ---------- 1. home + GPS away stretches ----------
    pts = []
    for p, k, d, prec, la, lo, ev in rows:
        t = parse(d)
        if t and la is not None and lo is not None and not (abs(la) < 1e-6 and abs(lo) < 1e-6) and len(d) >= 16:
            pts.append((t, la, lo, p))
    pts.sort()
    byday = defaultdict(list)
    for t, la, lo, p in pts:
        byday[t.date()].append((la, lo))
    days = sorted(byday)
    daypt = {d: (median(x[0] for x in byday[d]), median(x[1] for x in byday[d])) for d in days}

    def densest(cands):
        best, bn = None, -1
        for c in cands:
            n = sum(1 for o in cands if km(c, o) < HOME_RADIUS_KM)
            if n > bn:
                best, bn = c, n
        return best, bn

    home = {}
    import bisect
    for i, d in enumerate(days):
        lo_i = bisect.bisect_left(days, d - timedelta(days=HOME_WINDOW))
        hi_i = bisect.bisect_right(days, d + timedelta(days=HOME_WINDOW))
        win = [daypt[x] for x in days[lo_i:hi_i]]
        home[d] = densest(win)[0] if len(win) >= 5 else None
    # fill sparse stretches with the nearest known home
    known = [d for d in days if home[d]]
    for d in days:
        if not home[d] and known:
            j = min(known, key=lambda k: abs((k - d).days))
            home[d] = home[j]

    def home_at(t):
        if not known:
            return None
        d = t.date()
        if d in home and home[d]:
            return home[d]
        j = bisect.bisect_left(known, d)
        cand = [known[x] for x in (j - 1, j) if 0 <= x < len(known)]
        return home[min(cand, key=lambda k: abs((k - d).days))]

    # home periods for display: run-length of home location (rounded)
    periods = []
    for d in days:
        h = home[d]
        if not h:
            continue
        if periods and km(periods[-1]["pt"], h) < HOME_RADIUS_KM:
            periods[-1]["to"] = d.isoformat()
            periods[-1]["n"] += 1
        else:
            periods.append({"from": d.isoformat(), "to": d.isoformat(), "pt": h, "n": 1})
    periods = [p for p in periods if p["n"] >= 20]

    stretches, cur, last = [], [], None
    for t, la, lo, p in pts:
        h = home_at(t)
        if not h:
            continue
        dist = km(h, (la, lo))
        if dist > AWAY_KM:
            if cur and (t - cur[-1][0]).total_seconds() > MAX_GAP_H * 3600:
                stretches.append(cur)
                cur = []
            cur.append((t, la, lo, p, dist, h))
        elif cur:
            stretches.append(cur)
            cur = []
    if cur:
        stretches.append(cur)

    cities = load_cities()

    def near(pt):
        if not cities:
            return None
        c = min(cities, key=lambda c: km(pt, (c[1], c[2])))
        return c[0] if km(pt, (c[1], c[2])) < 80 else None

    def home_frac(t0, t1):
        """Share of GPS photos between t0 and t1 taken at home (None if too few to tell)."""
        i, j = bisect.bisect_left(pts, (t0,)), bisect.bisect_right(pts, (t1, 999, 999, "\uffff"))
        sub = pts[i:j]
        if len(sub) < 3:
            return None
        return sum(1 for t, la, lo, p in sub if home_at(t) and km(home_at(t), (la, lo)) <= AWAY_KM) / len(sub)

    cands = []
    for s in stretches:
        multi = s[0][0].date() != s[-1][0].date()
        if len(s) < (3 if multi else 5):
            continue
        start, end = s[0][0], s[-1][0]
        far = max(s, key=lambda x: x[4])
        h = s[0][5]
        cen = (median(x[1] for x in s), median(x[2] for x in s))
        dkm = km(h, cen)
        cands.append({"src": "gps", "start": start, "end": end, "n": len(s), "cen": cen,
                      "km": round(max(dkm, 1)), "far_km": round(far[4]), "dir": bearing(h, cen), "near": near(cen),
                      "reason": f"{len(s)} photos {round(dkm):,} km {bearing(h, cen)} of home"
                                + (f", near {near(cen)}" if near(cen) else "")
                                + (f" (up to {round(far[4]):,} km)" if far[4] > dkm * 1.5 and far[4] - dkm > 50 else "")})

    # ---------- 2. trip-like folders ----------
    groups = defaultdict(list)
    for p, k, d, prec, la, lo, ev in rows:
        if k not in ("photo", "video", "screenshot") or p.startswith("obsidian-vault/"):
            continue
        t = parse(d) if d and len(d) >= 10 else None
        if not t:
            continue
        parts = p.split("/")[:-1]
        while len(parts) > 1 and GENERIC_LEAF.match(parts[-1]):
            parts = parts[:-1]
        name = parts[-1]
        b = BUCKET.match(name)
        if b and set(bucket_regions(name)) <= HOME_REGIONS:
            continue                                   # "07_VA": a month at home
        if not b and NOT_TRIP.search(name) and not TRIP_WORDS.search(name):
            continue
        if not b and not SEASONAL.sub("", clean_name(name)).strip():
            continue                                   # "2020 0 Winter", "2011-2012"
        if re.fullmatch(r"(19|20)\d\d( and before)?|pics?|photos?|camera|dcim|misc|images?|phone", name, re.I):
            continue
        groups["/".join(parts)].append(t)
    for key, ts in groups.items():
        ts.sort()
        name = key.split("/")[-1]
        b = BUCKET.match(name)
        strong = bool(TRIP_WORDS.search(name)) or bool(b)
        clusters, c = [], [ts[0]]
        for t in ts[1:]:
            if (t - c[-1]).days >= FOLDER_GAP_D:
                clusters.append(c)
                c = []
            c.append(t)
        clusters.append(c)
        for c in clusters:
            if len(c) < 8 or (c[-1] - c[0]).days > (31 if b else MAX_TRIP_DAYS):
                continue
            label = " + ".join(REGION_NAMES.get(x, x) for x in bucket_regions(name) if x not in HOME_REGIONS) if b else clean_name(name)
            if b:
                BUCKET_LABELS.add(label)
            cands.append({"src": "folder", "start": c[0], "end": c[-1], "n": len(c), "folder": key,
                          "name": label, "strong": strong, "bucket": bool(b),
                          "reason": f"Folder “{name}” ({len(c)} photos)"})

    # ---------- 4. bursts of photos on consecutive days ----------
    perday = defaultdict(list)
    for p, k, d, prec, la, lo, ev in rows:
        if k in ("photo", "video") and d and len(d) >= 16:
            t = parse(d)
            if t:
                perday[t.date()].append(t)
    busy = sorted(d for d, v in perday.items() if len(v) >= 12)
    run = []
    for d in busy + [None]:
        if run and (d is None or (d - run[-1]).days > 1):
            if len(run) >= 2:
                ts = sorted(t for x in run for t in perday[x])
                hf = home_frac(ts[0], ts[-1])
                if hf is None or hf < 0.7:     # skip busy weekends that GPS shows were at home
                    cands.append({"src": "burst", "start": ts[0], "end": ts[-1], "n": len(ts),
                                  "reason": f"Busy photo days: {len(ts)} photos over {len(run)} days"})
            run = []
        if d is not None:
            run.append(d)

    # ---------- 3. trip notes ----------
    notes = []
    for p, k, d, prec, la, lo, ev in rows:
        if not p.startswith("obsidian-vault/adventure") or k != "note":
            continue
        base = os.path.splitext(os.path.basename(p))[0]
        folder = p.split("/")[-2]
        in_trip_folder = folder.startswith("adventure-20")
        if (NOTE_SKIP.search(base) and not in_trip_folder) or ("/trip-notes/" not in p and "/archive/" not in p):
            continue
        if in_trip_folder and base not in ("journal",):
            continue                                   # one note stands for a trip folder
        label = folder if in_trip_folder else base
        notes.append({"path": p, "label": label, "tok": tokens(clean_name(label)) - {"#" + str(int(x)) for x in re.findall(r"\b\d{1,2}\b", label[:8])},
                      "date": d or "", "year": (d or "")[:4]})
    # notes with an exact date and nothing else become candidates of their own
    for n in notes:
        if len(n["date"]) >= 10 and not re.search(r"T\d\d:\d\d:\d\d$", n["date"]):
            t = parse(n["date"])
            cands.append({"src": "note", "start": t.replace(hour=8, minute=0), "end": t.replace(hour=18, minute=0), "n": 0,
                          "reason": f"Trip note “{os.path.basename(n['path'])}” is dated {n['date'][:10]} (times are a guess)",
                          "note": n})

    # ---------- merge overlapping candidates ----------
    cands.sort(key=lambda c: c["start"])
    merged = []
    tol = timedelta(hours=8)
    for c in cands:
        m = merged[-1] if merged else None
        if m and c["start"] <= m["end"] + tol:
            m["parts"].append(c)
            m["end"] = max(m["end"], c["end"])
        else:
            merged.append({"start": c["start"], "end": c["end"], "parts": [c]})

    # range + name tokens per merged trip
    for m in merged:
        core = [c for c in m["parts"] if c["src"] in ("gps", "folder", "note")] or m["parts"]
        m["start"], m["end"] = min(c["start"] for c in core), max(c["end"] for c in core)
        m["tok"] = set()
        for c in m["parts"]:
            if c["src"] == "folder":
                m["tok"] |= tokens(c["name"])
        m["months"] = {(m["start"] + timedelta(days=i)).strftime("%Y-%m") for i in range((m["end"] - m["start"]).days + 1)}

    # match each note to its single best trip: shared name words (same year) beat same month
    for n in notes:
        if any(c.get("note") is n for m in merged for c in m["parts"]):
            n["used"] = True
            continue
        best, bs, ties = None, 0, 0
        for m in merged:
            if n["year"] and n["year"] not in {x[:4] for x in m["months"]}:
                continue
            sc = 0
            shared = n["tok"] & m["tok"]
            words = {t for t in shared if not t.startswith("#")}
            if words:
                sc = 10 * len(words) + 5 * len(shared - words)
                if n["tok"] & {t for t in n["tok"] if t.startswith("#")} and not (shared - words):
                    sc -= 6                           # "tuscarora 2" vs "tuscarora 3"
            if len(n["date"]) == 7 and n["date"] in m["months"]:
                sc += 3
            if sc > bs:
                best, bs, ties = m, sc, 1
            elif sc == bs and sc:
                ties += 1
        if best and (bs >= 10 or ties == 1):
            best.setdefault("notes", []).append(n)
            n["used"] = True
        elif best:
            for m in merged:   # several trips that month: mention, don't use for naming
                if len(n["date"]) == 7 and n["date"] in m["months"]:
                    m.setdefault("maybe", []).append(n)
                    n["maybe"] = True

    suggestions = []
    places = []
    for m in merged:
        parts = m["parts"]
        srcs = {c["src"] for c in parts}
        gps = [c for c in parts if c["src"] == "gps"]
        folders = [c for c in parts if c["src"] == "folder"]
        matched = m.get("notes", []) + [c["note"] for c in parts if c["src"] == "note"]
        start, end = m["start"], m["end"]
        hours = (end - start).total_seconds() / 3600
        multi = hours >= 20 or start.date() != end.date()
        names = []
        for c in sorted(folders, key=lambda c: (c["bucket"], c["start"])):
            if c["name"] and c["name"] not in names:
                names.append(c["name"])
        named = [x for x in names if x not in BUCKET_LABELS]   # "Texas" from "05_TX_sep" is a weak name
        if not named and matched:
            names = [clean_name(matched[0]["label"])] + names
        g = max(gps, key=lambda c: c["n"]) if gps else None
        if not names:
            names = [f"Near {g['near']}" if g and g["near"] else
                     f"~{g['km']:,} km {g['dir']} of home" if g else "Busy photo days"]
        name = " + ".join(names[:2]) + (f" (+{len(names) - 2})" if len(names) > 2 else "")
        alltext = " ".join(names + [n["label"] for n in matched])
        # every suggestion is just a "trip" for now; the guessed style is kept in "style" in case it's useful later
        style = "backpacking" if BACKPACK.search(alltext) and multi else ("trip" if multi else "day trip")
        kind = "trip"
        if gps and (folders or matched) and multi:
            conf = "high"
        elif (gps and multi) or (folders and (multi or any(c["strong"] for c in folders))) or matched:
            conf = "medium"
        elif g and g["km"] >= 150 and g["n"] >= 10:
            conf = "medium"
        else:
            conf = "low"
        reasons = [c["reason"] for c in gps] + [c["reason"] for c in folders] + \
                  [c["reason"] for c in parts if c["src"] == "note"] + \
                  [f"Trip note “{os.path.basename(n['path'])}”" for n in m.get("notes", [])] + \
                  [f"Maybe related: note “{os.path.basename(n['path'])}” (same month as other trips)" for n in m.get("maybe", [])] + \
                  [c["reason"] for c in parts if c["src"] == "burst"]
        key = "|".join(sorted({c.get("folder", c["src"]) for c in parts}))
        sid = "t" + start.strftime("%Y%m%d") + "-" + hashlib.sha1(key.encode()).hexdigest()[:6]
        cen = g["cen"] if g else None
        suggestions.append({"id": sid, "name": name, "start": start.isoformat(timespec="minutes"),
                            "end": end.isoformat(timespec="minutes"), "kind": kind, "style": style, "confidence": conf,
                            "signals": sorted(srcs | ({"note"} if matched else set())), "reasons": reasons,
                            "folders": [c["folder"] for c in folders], "notes": [n["path"] for n in matched],
                            "km": g["km"] if g else None, "dir": g["dir"] if g else None,
                            "lat": round(cen[0], 2) if cen else None, "lon": round(cen[1], 2) if cen else None})
    # recurring destinations: GPS trips whose centres are within 40 km of each other
    gs = [s for s in suggestions if s["lat"] is not None and s["km"] and s["km"] > AWAY_KM]
    for s in gs:
        same = [o for o in gs if o is not s and km((s["lat"], s["lon"]), (o["lat"], o["lon"])) < 40]
        if len(same) >= 2:
            s["reasons"].append(f"Same area as {len(same)} other suggested trips (a regular spot)")
            s["repeat"] = len(same) + 1

    orphans = [{"path": n["path"], "label": n["label"], "date": n["date"]} for n in notes if not n.get("used") and not n.get("maybe")]
    home_out = [{"from": p["from"], "to": p["to"], "lat": round(p["pt"][0], 2), "lon": round(p["pt"][1], 2)} for p in periods]
    out = {"built": datetime.now().isoformat(timespec="seconds"), "away_km": AWAY_KM, "home": home_out,
           "suggestions": suggestions, "orphan_notes": orphans}
    with open(OUT + ".tmp", "w") as f:
        f.write("window.TRIPS = " + json.dumps(out, separators=(",", ":")) + ";\n")
    os.replace(OUT + ".tmp", OUT)

    from collections import Counter
    print(f"{len(suggestions)} suggested trips -> {os.path.relpath(OUT, PROJECT)}", file=sys.stderr)
    print("  by confidence:", dict(Counter(s["confidence"] for s in suggestions)), file=sys.stderr)
    print("  by style:", dict(Counter(s["style"] for s in suggestions)), file=sys.stderr)
    print(f"  trip notes not matched to photos: {len(orphans)}", file=sys.stderr)
    print("  homes:", ", ".join(f"{h['from'][:7]}..{h['to'][:7]} ({h['lat']},{h['lon']})" for h in home_out), file=sys.stderr)


if __name__ == "__main__":
    main()
