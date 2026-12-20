#!/usr/bin/env python3
"""Build a read-only index of the journal archive.

Walks the archive, reads metadata (EXIF date/GPS via exiftool, dates from
filenames/folders, tags from notes) and writes:
  index/journal.db   SQLite catalog (one row per file)
  viewer/data.js     compact data for the timeline page

Originals are never modified. Re-runs are incremental: files whose size and
mtime are unchanged reuse their cached metadata.

Usage: tools/link_sources.sh && python3 tools/build_index.py [--root sources]
"""
import argparse, json, os, re, sqlite3, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)

KINDS = {
    "photo": "jpg jpeg png heic heif gif webp bmp tif tiff",
    "video": "mp4 mov avi webm mkv 3gp m4v mts wmv",
    "audio": "wav m4a mp3 flac ogg aac amr opus wma",
    "note": "md txt odt docx doc rtf",
    "doc": "pdf ods xlsx xls csv pptx odp ppt",
}
EXT_KIND = {e: k for k, exts in KINDS.items() for e in exts.split()}
EXIF_EXTS = set(KINDS["photo"].split()) | set(KINDS["video"].split())
TEXT_EXTS = {"md", "txt"}
# Folders that are software/data dumps, not life records. Still indexed, as kind "other".
OTHER_DIR_HINTS = ("MinecraftFOLDER", "/data/google data", "site-packages", "node_modules")

MIXED_DUMP = "2014 and before/High School Hard Drive Keepers/"
# Top-level folders whose name carries a date that is not about their contents
UNDATED_TOPS = ("Obsidian-copy-", "obsidian-vault")

MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
MIN_YEAR, MAX_YEAR = 1990, datetime.now().year

RE_DT = re.compile(  # 20200125_215458, 2021-01-02_10-51, 2019.05.08, IMG_20200125...
    r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
    r"(?:[ _T-]?([01]\d|2[0-3])[-_.:h]?([0-5]\d)(?:[-_.:]?([0-5]\d))?)?(?!\d)")
RE_MDY = re.compile(  # US style: 8-11-2016 1501, 1-14-2016
    r"(?<!\d)(1[0-2]|0?[1-9])-(3[01]|[12]\d|0?[1-9])-((?:19|20)\d\d)(?:[ _]([01]\d|2[0-3])([0-5]\d))?(?!\d)")
RE_POST_DIR = re.compile(r"/text/projects/(\d{4}-\d\d-\d\d)_[^/]+/[^/]+$")
RE_YM = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.](0[1-9]|1[0-2])(?![\d])")
RE_YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")
RE_MON = re.compile(r"(?<![a-z])(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?![a-z])", re.I)
RE_SHORT_YM = re.compile(r"^(\d\d)(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)  # 26nov.md
RE_MON_YY = re.compile(r"(?<!\d)(\d{1,2})-(\d\d)(?!\d)")  # "10-24 Big Bend" -> Oct 2024
RE_TAG = re.compile(r"(?<![\w&/#])#([A-Za-z][\w/-]{1,40})")
RE_FRONT_DATE = re.compile(r"^(?:date|created|day)\s*:\s*['\"]?(\d{4}-\d\d-\d\d)", re.M | re.I)


def kind_of(rel, ext):
    if any(h in "/" + rel for h in OTHER_DIR_HINTS):
        return "other"
    k = EXT_KIND.get(ext, "other")
    # Old hard-drive dump: keep its photos, treat media libraries/rulebooks/etc. as "other"
    if rel.startswith(MIXED_DUMP) and k != "photo":
        return "other"
    low = rel.lower()
    if k == "photo" and ("screenshot" in low):
        return "screenshot"
    return k


def valid(y, m=1, d=1):
    try:
        return MIN_YEAR <= y <= MAX_YEAR and datetime(y, m, d)
    except ValueError:
        return False


def date_from_name(name, folder=False):
    """Most specific date found in a single path component -> (iso, precision)."""
    m = RE_DT.search(name)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        if valid(y, mo, d):
            if m[4]:
                return f"{y:04d}-{mo:02d}-{d:02d}T{m[4]}:{m[5]}:{m[6] or '00'}", "time"
            return f"{y:04d}-{mo:02d}-{d:02d}", "day"
    m = RE_MDY.search(name)
    if m and valid(int(m[3]), int(m[1]), int(m[2])):
        y, mo, d = int(m[3]), int(m[1]), int(m[2])
        if m[4]:
            return f"{y:04d}-{mo:02d}-{d:02d}T{m[4]}:{m[5]}:00", "time"
        return f"{y:04d}-{mo:02d}-{d:02d}", "day"
    m = RE_YM.search(name)
    if m and valid(int(m[1]), int(m[2])):
        return f"{m[1]}-{m[2]}", "month"
    m = RE_SHORT_YM.match(name)
    if m:
        return f"20{m[1]}-{MONTHS[m[2].lower()[:3]]:02d}", "month"
    years = [int(y) for y in RE_YEAR.findall(name) if valid(int(y))]
    mon = RE_MON.search(name)
    if len(years) == 1:
        if mon:
            return f"{years[0]}-{MONTHS[mon[1].lower()[:3]]:02d}", "month"
        return f"{years[0]}", "year"
    m = RE_MON_YY.match(name) if folder else None  # "10-24 Big Bend"; in a filename "8-10" is more likely Aug 10
    if m and 1 <= int(m[1]) <= 12 and valid(2000 + int(m[2])):
        return f"20{m[2]}-{int(m[1]):02d}", "month"
    return None, None


GENERIC_DIRS = {"pics", "pictures", "audio", "video", "misc", "text", "artifacts", "screenshots",
                "journal", "archive", "original", "highlights", "thumbnails", "_",
                "website", "squawks"}


def is_event_name(p):
    """A folder name that describes something (a trip, a season), not a camera burst or date."""
    if p.lower() in GENERIC_DIRS:
        return False
    rest = RE_DT.sub("", p)
    rest = re.sub(r"(?i)(?<![a-z])(img|vid|pxl|dsc|dcim|burst|mvimg|card)(?![a-z])|[\d_\-. ]+", " ", rest)
    return len(re.sub(r"[^A-Za-z]", "", rest)) >= 3


def folder_context(rel):
    """Walk folders from deepest to shallowest. Returns (year, month, event label)."""
    parts = rel.split("/")[:-1]
    if parts and parts[0].startswith(UNDATED_TOPS):
        parts = ["_"] + parts[1:]
    year = month = None
    event = None
    for p in reversed(parts):
        iso, prec = date_from_name(p, folder=True)
        if iso and year is None:
            year = int(iso[:4])
            if prec in ("month", "day", "time"):
                month = int(iso[5:7])
        elif iso is None and month is None and year is None:
            mon = RE_MON.search(p)
            if mon and re.match(r"^\d\d_", p):  # 07_MX_oct
                month = MONTHS[mon[1].lower()[:3]]
        if event is None and len(parts) > 1 and p != parts[0] and is_event_name(p):
            event = p
    if year is None and parts:
        if parts[0].startswith("2014 and before"):
            year = None  # unknown, <= 2014
    return year, month, event


def run_exiftool(paths):
    if not paths:
        return {}
    cmd = ["exiftool", "-fast2", "-j", "-n", "-q", "-q", "-charset", "filename=utf8",
           "-DateTimeOriginal", "-CreateDate", "-MediaCreateDate", "-GPSLatitude",
           "-GPSLongitude", "-Model", "-Duration", "-ImageWidth", "-ImageHeight", "-@", "-"]
    p = subprocess.run(cmd, input="\n".join(paths), capture_output=True, text=True)
    try:
        return {d["SourceFile"]: d for d in json.loads(p.stdout or "[]")}
    except json.JSONDecodeError:
        return {}


def parse_exif_date(s):
    if not s or not isinstance(s, str):
        return None
    m = re.match(r"(\d{4}):(\d\d):(\d\d)[ T](\d\d):(\d\d):(\d\d)", s)
    if not m or m[1] in ("0000",) or not valid(int(m[1]), int(m[2]), int(m[3])):
        return None
    if int(m[1]) < 2003:  # camera clock never set
        return None
    return f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6]}"


def unquote(v):
    """YAML-ish: "x" or 'x' -> x (one matching pair only, so inner quotes survive)."""
    return v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v


def read_note(abspath):
    try:
        with open(abspath, encoding="utf-8", errors="replace") as f:
            text = f.read(400_000)
    except OSError:
        return {}
    body = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
    tags = sorted({t.lower() for t in RE_TAG.findall(body) if not t.isdigit()})
    heading = re.search(r"^#\s+(.+)$", body, re.M)
    fm_title = re.match(r"---\n(?:.*\n)*?title:\s*(.+?)\s*\n(?:.*\n)*?---\n", text)
    fm = RE_FRONT_DATE.search(text)
    snippet = re.sub(r"\s+", " ", re.sub(r"[#*>\[\]`_-]+", " ", body)).strip()[:240]
    return {
        "words": len(body.split()),
        "tags": tags,
        "heading": heading[1].strip() if heading else None,
        "title": unquote(fm_title[1].strip()) if fm_title else None,
        "front_date": fm[1] if fm else None,
        "snippet": snippet,
    }


def resolve(rec, exif, note):
    """Pick the best date. Order: EXIF > filename > note heading/frontmatter > folder > mtime."""
    rel, name = rec["path"], os.path.basename(rec["path"])
    fy, fmon, event = folder_context(rel)
    rec["event"] = event
    rec["folder_year"] = fy
    cand = []
    if exif:
        for k in ("DateTimeOriginal", "CreateDate", "MediaCreateDate"):
            d = parse_exif_date(exif.get(k))
            if d:
                cand.append((d, "time", "exif"))
                break
    iso, prec = date_from_name(os.path.splitext(name)[0])
    if iso:
        cand.append((iso, prec, "filename"))
    if note:
        for v in (note.get("front_date"), note.get("heading")):
            if v:
                i2, p2 = date_from_name(v)
                # a bare year in a heading is usually a mention ("since 2010"), not the note's date
                if i2 and (p2 != "year" or v is note.get("front_date")):
                    cand.append((i2, p2, "note"))
    m = RE_POST_DIR.search(rel)
    if m:   # files attached to a project write-up (<year>/text/projects/<date>_<slug>/): the post's day
        cand.append((m[1], "day", "folder"))
    elif fy:
        cand.append((f"{fy}-{fmon:02d}" if fmon else f"{fy}", "month" if fmon else "year", "folder"))
    mt = datetime.fromtimestamp(rec["mtime"])
    cand.append((mt.strftime("%Y-%m-%dT%H:%M:%S"), "time", "mtime"))

    rank = {"time": 0, "day": 1, "month": 2, "year": 3}
    best = None
    for d, p, src in cand:
        if src == "mtime":
            # mtime is only trusted when it agrees with the folder year (or there's nothing else)
            if best:
                break
            if fy and int(d[:4]) != fy:
                d, p = (f"{fy}-{fmon:02d}", "month") if fmon else (f"{fy}", "year")
                src = "folder"
        if best is None:
            best = (d, p, src)
        elif d.startswith(best[0]) and rank[p] < rank[best[1]]:
            best = (d, p, src)  # more specific and consistent with what we had
        if src in ("exif", "filename") and rank[best[1]] <= 1:
            break
    rec["date"], rec["precision"], rec["date_src"] = best
    # flag when the chosen date disagrees with the year folder it lives in
    top = rel.split("/")[0]
    rec["conflict"] = int(bool(re.fullmatch(r"\d{4}", top) and rec["date_src"] in ("exif", "filename")
                               and abs(int(rec["date"][:4]) - int(top)) > 1))
    if exif:
        lat, lon = exif.get("GPSLatitude"), exif.get("GPSLongitude")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat or lon):
            rec["lat"], rec["lon"] = round(lat, 5), round(lon, 5)
        rec["camera"] = exif.get("Model")
        dur = exif.get("Duration")
        rec["duration"] = round(dur, 1) if isinstance(dur, (int, float)) else None
    if note:
        rec["words"] = note.get("words")
        rec["tags"] = " ".join(note.get("tags") or [])
        rec["snippet"] = note.get("snippet")
        rec["title"] = note.get("title")
    return rec


SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, kind TEXT, ext TEXT, size INTEGER, mtime REAL,
  date TEXT, precision TEXT, date_src TEXT, conflict INTEGER, folder_year INTEGER, event TEXT,
  lat REAL, lon REAL, camera TEXT, duration REAL, words INTEGER, tags TEXT, snippet TEXT,
  raw_exif TEXT, hidden INTEGER DEFAULT 0, auto_date TEXT, key TEXT, fid TEXT, dup_of TEXT, title TEXT
);
CREATE INDEX IF NOT EXISTS files_date ON files(date);
CREATE INDEX IF NOT EXISTS files_kind ON files(kind);
"""
COLS = ["path", "kind", "ext", "size", "mtime", "date", "precision", "date_src", "conflict",
        "folder_year", "event", "lat", "lon", "camera", "duration", "words", "tags", "snippet",
        "raw_exif", "hidden", "auto_date", "key", "fid", "dup_of", "title"]

# Duplicate copies (same content fingerprint): one copy is shown, the rest are listed in
# index/duplicates.tsv and data.js "dups". The shown copy is the one in the main year folders,
# not in a "copy/favs/dups/best" collection, in a named event folder, with GPS, shortest path.
COPYISH = re.compile(r"(^|/)(000-misc|[^/]*(dups?|cop(y|ies)|favs?|favorites|best|selected|edited|backup)[^/]*)/", re.I)
DEDUPE_KINDS = {"photo", "video", "screenshot", "audio", "doc"}   # not notes (edited in place) or "other" (tiny
# identical system files are separate files, not copies)
DEDUPE_MIN = 10 * 1024


def primary_score(r, decisions):
    p = r["path"]
    return (0 if decisions.get(p, {}).get("action") in ("keep", "redate") else 1,
            0 if re.match(r"(\d{4}|2014 and before)/", p) else 1,
            1 if COPYISH.search(p) else 0,
            0 if r.get("event") else 1,          # in a named event/trip folder
            0 if r.get("lat") is not None else 1,
            len(p), p)


def follow_moves(moves, decisions_path, exclude_path):
    """A file kept its identity under a new path: point your decisions at the new path."""
    import csv
    old2new = {o: n for o, n, _ in moves}
    # folders that moved wholesale (every registered file in it moved to the same new folder)
    dmap = {}
    for o, n, _ in moves:
        dmap.setdefault(os.path.dirname(o), set()).add(os.path.dirname(n))
    dmap = {o: next(iter(n)) for o, n in dmap.items() if len(n) == 1}
    changed = []
    if os.path.exists(decisions_path):
        with open(decisions_path, newline="") as f:
            rd = csv.DictReader(f, delimiter="\t"); fields = rd.fieldnames; rows = list(rd)
        n = 0
        for r in rows:
            if r["path"] in old2new:
                r["path"] = old2new[r["path"]]; n += 1
        if n:
            tmp = decisions_path + ".tmp"
            with open(tmp, "w", newline="") as f:
                w = csv.DictWriter(f, fields, delimiter="\t", lineterminator="\n"); w.writeheader(); w.writerows(rows)
            os.replace(tmp, decisions_path); changed.append(f"{n} review decisions")
    if exclude_path and os.path.exists(exclude_path):
        with open(exclude_path, newline="") as f:
            rd = csv.DictReader(f, delimiter="\t"); fields = rd.fieldnames; rows = list(rd)
        n = 0
        for r in rows:
            head, _, rel = (r.get("original_path") or "").partition("/")
            rel = re.sub(r"^Obsidian-copy-[^/]+/", "obsidian-vault/", rel)
            if rel in old2new:
                r["original_path"] = head + "/" + old2new[rel]; n += 1
        if n:
            tmp = exclude_path + ".tmp"
            with open(tmp, "w", newline="") as f:
                w = csv.DictWriter(f, fields, delimiter="\t", lineterminator="\n"); w.writeheader(); w.writerows(rows)
            os.replace(tmp, exclude_path); changed.append(f"{n} exclusions")
    tp = os.path.join(PROJECT, "curation", "trips.json")
    if os.path.exists(tp):
        with open(tp) as f:
            trips = json.load(f)
        n = 0
        for t in trips.values():
            for fld in ("added", "removed", "notes"):
                if isinstance(t.get(fld), list):
                    new = [old2new.get(x, x) for x in t[fld]]
                    n += sum(a != b for a, b in zip(new, t[fld])); t[fld] = new
            if isinstance(t.get("folders"), list):
                new = [dmap.get(x, x) for x in t["folders"]]
                n += sum(a != b for a, b in zip(new, t["folders"])); t["folders"] = new
        if n:
            tmp = tp + ".tmp"
            with open(tmp, "w") as f:
                json.dump(trips, f, indent=1, sort_keys=True)
            os.replace(tmp, tp); changed.append(f"{n} trip references")
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(PROJECT, "sources"))
    ap.add_argument("--exclude", default=os.path.join(PROJECT, "curation", "excluded-files.tsv"),
                    help="TSV with an original_path column of files to leave out")
    ap.add_argument("--decisions", default=os.path.join(PROJECT, "curation", "review-decisions.tsv"),
                    help="review page output: keep / hide / redate per file")
    ap.add_argument("--db", default=os.path.join(PROJECT, "index", "journal.db"))
    ap.add_argument("--js", default=os.path.join(PROJECT, "viewer", "data.js"))
    ap.add_argument("--workers", type=int, default=max(2, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    os.makedirs(os.path.dirname(a.db), exist_ok=True)
    os.makedirs(os.path.dirname(a.js), exist_ok=True)
    db = sqlite3.connect(a.db)
    have = [c[1] for c in db.execute("PRAGMA table_info(files)")]
    if have and "hidden" not in have:
        db.execute("DROP TABLE IF EXISTS files")  # schema changed; cache is rebuilt
    elif have:
        for c in ("key", "fid", "dup_of", "title"):
            if c not in have:
                db.execute(f"ALTER TABLE files ADD COLUMN {c} TEXT")
    db.executescript(SCHEMA)
    cached = {r[0]: (r[1], r[2], r[3]) for r in db.execute("SELECT path,size,mtime,raw_exif FROM files")}

    t0 = time.time()
    recs, xrecs = [], []   # xrecs: excluded files (not indexed, but tracked so exclusions follow moves)
    excluded = set()
    if a.exclude and os.path.exists(a.exclude):
        import csv
        with open(a.exclude, newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                p = (row.get("original_path") or "").split("/", 1)
                if len(p) == 2:
                    rel_ = p[1]  # drop the leading "sample-journal-copy/"
                    # exclusions were recorded against the old vault snapshot; apply them to the live vault
                    rel_ = re.sub(r"^Obsidian-copy-[^/]+/", "obsidian-vault/", rel_)
                    excluded.add(rel_)
    for dp, dns, fns in os.walk(root, followlinks=True):
        # skip hidden dirs and Audacity project scratch data (X_data next to X.aup)
        dns[:] = sorted(d for d in dns if not d.startswith(".")
                        and not (d.endswith("_data") and d[:-5] + ".aup" in fns))
        for fn in fns:
            if fn.startswith(".") or fn.endswith(".tmp"):
                continue
            ap_ = os.path.join(dp, fn)
            try:
                st = os.stat(ap_)
            except OSError:
                continue
            rel = os.path.relpath(ap_, root)
            if fn.endswith((".aup",)):
                continue
            if rel in excluded:
                xrecs.append({"path": rel, "size": st.st_size, "mtime": st.st_mtime})
                continue
            ext = os.path.splitext(fn)[1].lstrip(".").lower()
            recs.append({"path": rel, "ext": ext, "kind": kind_of(rel, ext),
                         "size": st.st_size, "mtime": st.st_mtime})
    print(f"walked {len(recs)} files in {time.time()-t0:.1f}s", file=sys.stderr)

    # ---------- identity: content fingerprints + the file registry (tools/fileids.py) ----------
    sys.path.insert(0, HERE)
    import fileids
    fc = fileids.FidCache()
    for r in recs + xrecs:
        try:
            r["fid"] = fc.get(r["path"], os.path.join(root, r["path"]), r["size"], r["mtime"])
        except OSError:
            r["fid"] = "unreadable:" + r["path"]
    fc.save(keep={r["path"] for r in recs + xrecs})
    reg = fileids.load_registry()
    key_by_path, moves = fileids.resolve(recs + xrecs, reg)
    fileids.save_registry(reg)
    for r in recs:
        r["key"] = key_by_path[r["path"]]
    if moves:
        changed = follow_moves(moves, a.decisions, a.exclude)
        print(f"moved/renamed: {len(moves)} files kept their identity" +
              (f"; updated {', '.join(changed)}" if changed else ""), file=sys.stderr)
        for o, n_, _ in moves[:10]:
            print(f"  {o}  ->  {n_}", file=sys.stderr)
        moved_excl = {n_ for o, n_, _ in moves if o in excluded}
        recs = [r for r in recs if r["path"] not in moved_excl]   # an excluded file that moved stays excluded
        with open(os.path.join(PROJECT, "index", "moves.log"), "a") as f:
            for o, n_, k in moves:
                f.write(f"{datetime.now().isoformat(timespec='seconds')}\t{k}\t{o}\t{n_}\n")

    need = [r["path"] for r in recs if r["ext"] in EXIF_EXTS and r["kind"] != "other"
            and not (r["path"] in cached and cached[r["path"]][0] == r["size"]
                     and abs(cached[r["path"]][1] - r["mtime"]) < 1)]
    exif = {}
    if need:
        chunks = [need[i:i + 400] for i in range(0, len(need), 400)]
        done = 0
        os.chdir(root)
        with ThreadPoolExecutor(a.workers) as ex:
            for res in ex.map(run_exiftool, chunks):
                exif.update(res)
                done += 1
                print(f"\rexiftool {done}/{len(chunks)} chunks", end="", file=sys.stderr)
        print(file=sys.stderr)
    for r in recs:
        if r["path"] not in exif and r["path"] in cached and cached[r["path"]][2]:
            exif[r["path"]] = json.loads(cached[r["path"]][2])

    decisions = {}
    if os.path.exists(a.decisions):
        import csv
        with open(a.decisions, newline="") as f:
            decisions = {d["path"]: d for d in csv.DictReader(f, delimiter="\t")}
    rows = []
    for r in recs:
        e = exif.get(r["path"])
        note = read_note(os.path.join(root, r["path"])) if r["ext"] in TEXT_EXTS and r["kind"] == "note" else None
        r = resolve(r, e, note)
        if e:
            e = {k: v for k, v in e.items() if k != "SourceFile"}
        r["raw_exif"] = json.dumps(e) if e else None
        dec = decisions.get(r["path"])
        r["hidden"] = int(bool(dec and dec["action"] == "hide"))
        if dec and dec["action"] == "redate" and dec.get("date"):
            r["auto_date"] = r["date"]
            r["date"], r["date_src"] = dec["date"], "manual"
            r["precision"] = {4: "year", 7: "month"}.get(len(dec["date"]), "day")
        rows.append(r)

    # Voice memo transcripts (tools/transcribe.py) -> word count + snippet on the audio row
    tdir = os.path.join(PROJECT, "transcripts")
    fulltext = []  # (path, body) for full-text search
    n_tr = 0
    for r in rows:
        if r["kind"] == "audio":
            tp = os.path.join(tdir, r["key"] + ".json")
            if os.path.exists(tp):
                try:
                    with open(tp) as f:
                        t = json.load(f)
                except (OSError, json.JSONDecodeError):
                    continue
                r["words"], r["snippet"] = t["words"], t["text"][:240]
                r["transcribed"] = os.path.basename(tp)[:-5]  # transcript id, used by the viewer
                fulltext.append((r["path"], t["text"]))
                n_tr += 1
        elif r["kind"] in ("note", "doc") and r["ext"] not in TEXT_EXTS:
            # text pulled out of Word/PDF/spreadsheets by tools/build_docs.py
            i = r["key"]
            xp = os.path.join(PROJECT, "extracted", i + ".txt")
            if os.path.exists(xp):
                with open(xp, encoding="utf-8", errors="replace") as f:
                    body = f.read(400_000)
                if body.strip():
                    r["words"] = len(body.split())
                    r["snippet"] = re.sub(r"\s+", " ", body).strip()[:240]
                    fulltext.append((r["path"], body))
            if os.path.exists(os.path.join(PROJECT, "viewer", "thumbs", i + ".jpg")):
                r["page"] = i
        elif r["kind"] == "note" and r["ext"] in TEXT_EXTS:
            try:
                with open(os.path.join(root, r["path"]), encoding="utf-8", errors="replace") as f:
                    fulltext.append((r["path"], f.read(400_000)))
            except OSError:
                pass
    # duplicates: same fingerprint, several paths -> show one
    groups = {}
    for r in rows:
        if not r["hidden"] and r["kind"] in DEDUPE_KINDS and r["size"] >= DEDUPE_MIN:
            groups.setdefault(r["fid"], []).append(r)
        elif not r["hidden"] and r["kind"] == "note" and r["size"] > 0:
            groups.setdefault(("note", r["fid"]), []).append(r)
    dup_rows = []
    for gk, g in groups.items():
        # identical notes: only collapse a vault note and its copy in a year folder
        # (notes_to_journal.py); other identical notes wait for the text duplicate review
        if isinstance(gk, tuple) and not any(r["path"].startswith("obsidian-vault/") for r in g):
            continue
        if len(g) > 1:
            g.sort(key=lambda r: primary_score(r, decisions))
            for r in g[1:]:
                r["dup_of"] = g[0]["path"]
                dup_rows.append((r["path"], g[0]["path"]))
    # copies that only LOOK the same (resized/re-encoded, e.g. a website post's image of a journal
    # photo): curation/visual-duplicates.tsv lists copy -> original; the original is shown
    vp = os.path.join(PROJECT, "curation", "visual-duplicates.tsv")
    if os.path.exists(vp):
        by_path = {r["path"]: r for r in rows}
        with open(vp, encoding="utf-8") as f:
            for line in list(f)[1:]:
                c, o = (line.rstrip("\n").split("\t") + [""])[:2]
                if c in by_path and o in by_path and not by_path[c].get("dup_of") and c != o:
                    by_path[c]["dup_of"] = by_path[o].get("dup_of") or o
                    dup_rows.append((c, by_path[c]["dup_of"]))
    # text whose content is shown elsewhere: Keep exports split into day notes, and documents
    # with the same text as another (curation/superseded.tsv: path, shown_as, why). Left out of
    # the views and search like duplicates; the files themselves are untouched.
    sp = os.path.join(PROJECT, "curation", "superseded.tsv")
    if os.path.exists(sp):
        by_path = {r["path"]: r for r in rows}
        with open(sp, encoding="utf-8") as f:
            for line in list(f)[1:]:
                c, o = (line.rstrip("\n").split("\t") + ["", ""])[:2]
                if c in by_path and not by_path[c].get("dup_of"):
                    by_path[c]["dup_of"] = o
                    dup_rows.append((c, o))
    with open(os.path.join(PROJECT, "index", "duplicates.tsv"), "w") as f:
        f.write("copy\tshown_as\n")
        for c, p in sorted(dup_rows, key=lambda x: (x[1], x[0])):
            f.write(f"{c}\t{p}\n")
    dups = {c for c, _ in dup_rows}
    fulltext = [(p, b) for p, b in fulltext if p not in dups]

    db.execute("DROP TABLE IF EXISTS fts")
    db.execute("CREATE VIRTUAL TABLE fts USING fts5(path UNINDEXED, body, tokenize='porter unicode61')")
    db.executemany("INSERT INTO fts (path, body) VALUES (?, ?)",
                   [(p, b) for p, b in fulltext if not decisions.get(p, {}).get("action") == "hide"])

    db.execute("DELETE FROM files")
    db.executemany(f"INSERT INTO files ({','.join(COLS)}) VALUES ({','.join('?'*len(COLS))})",
                   [tuple(r.get(c) for c in COLS) for r in rows])
    db.commit()

    # Compact export for the viewer: arrays instead of objects to keep it small.
    rows = [r for r in rows if not r["hidden"] and not r.get("dup_of")]
    rows.sort(key=lambda r: r["date"])
    kinds = sorted({r["kind"] for r in rows})
    out = {
        "root": root, "built": datetime.now().isoformat(timespec="seconds"), "kinds": kinds,
        "cols": ["path", "kind", "date", "precision", "src", "lat", "lon", "event", "words", "tags", "snippet", "size", "conflict", "thumb", "transcribed", "page", "key"],
        "rows": [[r["path"], kinds.index(r["kind"]), r["date"], r["precision"][0], r["date_src"],
                  r.get("lat"), r.get("lon"), r.get("event"), r.get("words"), r.get("tags"),
                  r.get("snippet"), r["size"], r["conflict"],
                  r["key"] if r["kind"] in ("photo", "screenshot", "video") else None,
                  r.get("transcribed"), r.get("page"), r["key"]]
                 for r in rows],
        "dups": {c: p for c, p in dup_rows},   # hidden copy -> the copy that is shown
        "titles": {r["path"]: r["title"] for r in rows if r.get("title")},   # notes with a front-matter title
    }
    with open(a.js, "w") as f:
        f.write("window.JOURNAL=")
        json.dump(out, f, separators=(",", ":"))
        f.write(";\n")

    # Summary
    from collections import Counter
    print(f"indexed {len(rows)} files in {time.time()-t0:.1f}s -> {a.db}", file=sys.stderr)
    print(f"transcripts: {n_tr}  full-text docs: {len(fulltext)}", file=sys.stderr)
    print(f"duplicate copies (not shown, see index/duplicates.tsv): {len(dup_rows)}", file=sys.stderr)
    print("hidden by review:", sum(1 for d in decisions.values() if d["action"] == "hide"),
          " redated:", sum(1 for d in decisions.values() if d["action"] == "redate"), file=sys.stderr)
    print("by kind:", dict(Counter(r["kind"] for r in rows)), file=sys.stderr)
    print("date source:", dict(Counter(r["date_src"] for r in rows)), file=sys.stderr)
    print("precision:", dict(Counter(r["precision"] for r in rows)), file=sys.stderr)
    print("with GPS:", sum(1 for r in rows if r.get("lat")), " conflicts:", sum(r["conflict"] for r in rows), file=sys.stderr)


if __name__ == "__main__":
    main()
