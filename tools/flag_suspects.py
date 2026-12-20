#!/usr/bin/env python3
"""Flag files that look out of place or misdated, for manual review.

Reads index/journal.db (decisions from curation/review-decisions.tsv are applied by the page),
and writes viewer/review-data.js for viewer/review.html. Each flagged file gets one or
more reasons; files are grouped by folder so a whole album/download dump can be decided at once.

Usage: python3 tools/flag_suspects.py   (run after build_index.py)
"""
import csv, hashlib, json, os, re, sqlite3, sys
from collections import defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
ROOT = os.path.join(PROJECT, "sources")
DECISIONS = os.path.join(PROJECT, "curation", "review-decisions.tsv")

# reason id -> (group label, explanation shown in the review page)
REASONS = {
    "music-folder":  ("Not yours: media library", "Image sits in a folder of music/audiobook files (album art, booklets)."),
    "web-name":      ("Not yours: downloaded / web image", "No camera info and a filename typical of downloads (hash, Facebook/Reddit id, size suffix, giphy, wiki)."),
    "no-camera-folder": ("Not yours: folder of non-camera images", "A folder of 8+ images where none has camera info or a date in its name (downloads, game art, clip art)."),
    "small-image":   ("Not yours: tiny image", "Under 300px with no camera info: icons, clip art, thumbnails."),
    "duplicate":     ("Duplicate", "Same bytes as another file. The copy in its original folder is left unflagged; this is the extra copy (a dups/favs/selfie-project folder, etc.)."),
    "folder-conflict": ("Date: far from its folder", "Its own date is more than a year away from the year folder it lives in."),
    "clock-mismatch": ("Date: camera clock vs filename", "Camera date and the date in the filename disagree by more than 2 days."),
    "outlier-year":  ("Date: implausible year", "Dated before 2005 outside the '2014 and before' folder, or in the future."),
}

RE_WEB = re.compile(r"""(?ix)
    ^[0-9a-f]{24,}                                  # long hex hash
  | ^\d{6,}_\d{6,}_\d+_[no]\.                       # facebook 244768803_10221216545062596_..._n.jpg
  | ^[a-z0-9]{13}\.(jpe?g|png|webp|gif)$            # reddit 0xmia3ajkluc1.jpeg
  | -t?\d{2,4}x\d{2,4}(-\d+)?\.                     # size suffix -460x460, soundcloud -t500x500
  | ^artworks-                                      # soundcloud cover art
  | ^[A-Za-z0-9_-]{15}(_crop)?\.(jpe?g|png|webp)$   # twitter/X media id F36vRDRWQAAEA3c.jpg
  | _icon\.|clipart
  | ^(giphy|download|images?|unnamed|maxresdefault|hqdefault|tenor)\b
  | -_-                                             # wikimedia "Artist_-_Title_-_..."
  | ^-?1x-1\.
""")
RE_COPY_DIR = re.compile(r"(?i)(dups?|cop(y|ies)|favs?|best|editing|edited|sort later|selfie_project|fits|highlights|keepers)")
MUSIC_EXT = {"mp3", "flac", "wma", "ogg", "m4b"}


def load_decisions():
    d = {}
    if os.path.exists(DECISIONS):
        with open(DECISIONS, newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                d[row["path"]] = row
    return d


def head_hash(path, n=1 << 16):
    try:
        with open(os.path.join(ROOT, path), "rb") as f:
            return hashlib.sha1(f.read(n)).hexdigest()
    except OSError:
        return None


def main():
    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    db.row_factory = sqlite3.Row
    rows = [dict(r) for r in db.execute("SELECT * FROM files WHERE kind != 'other' AND dup_of IS NULL")]
    for r in rows:  # judge redated files by their original automatic date, so they stay reviewable
        if r["date_src"] == "manual" and r["auto_date"]:
            r["manual_date"], r["date"] = r["date"], r["auto_date"]
    decided = load_decisions()
    flags = defaultdict(list)
    this_year = datetime.now().year

    # a "music folder" has 3+ music files whose names carry no date (voice memos do)
    music = defaultdict(int)
    for (p,) in db.execute(f"SELECT path FROM files WHERE ext IN ({','.join('?'*len(MUSIC_EXT))})", tuple(MUSIC_EXT)):
        if not re.search(r"(19|20)\d\d[-_.]?\d\d", os.path.basename(p)):
            music[os.path.dirname(p)] += 1
    dirs_music = {d for d, n in music.items() if n >= 3}

    for r in rows:
        p, name, kind = r["path"], os.path.basename(r["path"]), r["kind"]
        ex = json.loads(r["raw_exif"]) if r["raw_exif"] else {}
        is_img = kind in ("photo", "screenshot")
        if is_img and (os.path.dirname(p) in dirs_music or re.search(r"(?i)^(albumart|folder\.|front\.|back\.|booklet)", name)):
            flags[p].append("music-folder")
        if kind == "photo" and not r["camera"] and RE_WEB.search(name):
            flags[p].append("web-name")
        w, h = ex.get("ImageWidth"), ex.get("ImageHeight")
        if kind == "photo" and not r["camera"] and isinstance(w, int) and isinstance(h, int) and max(w, h) < 300:
            flags[p].append("small-image")
        if r["conflict"]:
            flags[p].append("folder-conflict")
        y = int(r["date"][:4])
        if (y < 2005 and not p.startswith("2014 and before")) or y > this_year:
            flags[p].append("outlier-year")
        if r["date_src"] == "exif":
            iso = None
            m = re.search(r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)", name)
            if m:
                try:
                    fn = datetime(int(m[1]), int(m[2]), int(m[3]))
                    ed = datetime.fromisoformat(r["date"][:10])
                    if abs((fn - ed).days) > 2:
                        flags[p].append("clock-mismatch")
                except ValueError:
                    pass

    # folders where no image came from a camera
    per_dir = defaultdict(list)
    for r in rows:
        if r["kind"] == "photo":
            per_dir[os.path.dirname(r["path"])].append(r)
    for d, rs in per_dir.items():
        if len(rs) >= 8 and not any(r["camera"] or r["date_src"] in ("exif", "filename") for r in rs):
            for r in rs:
                flags[r["path"]].append("no-camera-folder")

    # exact duplicates: same size, then same first 64 KB
    by_size = defaultdict(list)
    for r in rows:
        if r["size"] > 1024:
            by_size[(r["size"], r["ext"])].append(r["path"])
    for paths in by_size.values():
        if len(paths) < 2:
            continue
        by_hash = defaultdict(list)
        for p in paths:
            hh = head_hash(p)
            if hh:
                by_hash[hh].append(p)
        for group in by_hash.values():
            if len(group) < 2:
                continue
            # keep the original: not in a copy-ish folder, then the shallowest path
            keep = min(group, key=lambda q: (bool(RE_COPY_DIR.search(os.path.dirname(q))), q.count("/"), len(q)))
            for q in group:
                if q != keep:
                    flags[q].append("duplicate")
                    flags[q + "\0dup"] = [keep]

    info = {r["path"]: r for r in rows}
    out = []
    for p, rs in flags.items():
        if "\0" in p:
            continue
        r = info[p]
        out.append({
            "path": p, "kind": r["kind"], "date": r["date"], "src": r["date_src"], "prec": r["precision"],
            "reasons": rs, "dupOf": (flags.get(p + "\0dup") or [None])[0],
            "thumb": (r.get("key") or hashlib.sha1(p.encode()).hexdigest()[:16]) if r["kind"] in ("photo", "screenshot", "video") else None,
            "snippet": r["snippet"], "event": r["event"],
        })
    out.sort(key=lambda x: x["path"])
    js = os.path.join(PROJECT, "viewer", "review-data.js")
    with open(js, "w") as f:
        f.write("window.REVIEW=")
        json.dump({"built": datetime.now().isoformat(timespec="seconds"), "reasons": REASONS,
                   "items": out, "decided": len(decided)}, f, separators=(",", ":"))
        f.write(";\n")
    counts = defaultdict(int)
    for o in out:
        for x in o["reasons"]:
            counts[x] += 1
    print(f"{len(out)} files flagged ({sum(o['path'] in decided for o in out)} already decided) -> {js}", file=sys.stderr)
    for k in REASONS:
        print(f"  {k:16} {counts[k]}", file=sys.stderr)


if __name__ == "__main__":
    main()
