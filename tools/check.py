#!/usr/bin/env python3
"""Health check for the project: catches broken decisions files and viewer wiring before they bite.

    python3 tools/check.py          # also run as the last step of tools/update.py

Reads only (project files and curation/; the drive is not needed). Prints one line per check and
exits 1 if anything is broken. Warnings (⚠) are worth a look but don't fail the run.

  tools        every tools/*.py compiles
  curation     JSON parses; each TSV keeps one column count; eras are in order and don't overlap;
               trips have the fields the views need
  references   paths in superseded / visual-duplicates / review-decisions / dedupe edits are known files
               (in curation/file-registry.tsv); dedupe-edited notes have their pre-edit backup
  streams      streams.json importers exist
  viewer       every <script src> / stylesheet a page loads exists (generated data files: warning only)
"""
import csv, glob, json, os, re, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUR = os.path.join(PROJECT, "curation")
GENERATED = {"data.js", "review-data.js", "trips-data.js", "streams-data.js", "website-review-data.js", "keep-review-data.js"}
fails, warns = [], []


def ok(label, problems, warn_only=False):
    (warns if warn_only else fails).extend(f"{label}: {p}" for p in problems)
    mark = "✓" if not problems else ("⚠" if warn_only else "✗")
    print(f"{mark} {label}" + (f" ({len(problems)} problem{'s' * (len(problems) > 1)})" if problems else ""))
    for p in problems[:8]:
        print("    -", p)
    if len(problems) > 8:
        print(f"    … and {len(problems) - 8} more")


def tsv(name):
    p = os.path.join(CUR, name)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def main():
    # ---------- tools ----------
    probs = []
    for f in sorted(glob.glob(os.path.join(PROJECT, "tools", "*.py"))):
        try:
            compile(open(f, encoding="utf-8").read(), f, "exec")
        except SyntaxError as e:
            probs.append(f"{os.path.basename(f)} line {e.lineno}: {e.msg}")
    ok("tools compile", probs)

    # ---------- curation: TSV shape ----------
    probs = []
    for p in sorted(glob.glob(os.path.join(CUR, "*.tsv"))):
        with open(p, encoding="utf-8") as f:
            widths = {}
            for n, line in enumerate(f, 1):
                if line.strip():
                    widths.setdefault(line.count("\t") + 1, n)
        if len(widths) > 1:
            probs.append(f"{os.path.basename(p)}: rows with {sorted(widths)} columns (first odd row: line {max(widths.values())})")
    ok("curation TSVs have one column count each", probs)

    # ---------- curation: eras ----------
    probs = []
    try:
        eras = json.load(open(os.path.join(CUR, "eras.json")))["eras"]
        ids = [e.get("id") for e in eras]
        if len(set(ids)) != len(ids):
            probs.append("duplicate era ids")
        for i, e in enumerate(eras):
            for k in ("id", "name", "start"):
                if not e.get(k):
                    probs.append(f"era {i + 1} has no '{k}'")
            if e.get("end") and e["end"] <= e.get("start", ""):
                probs.append(f"{e.get('id')}: end {e['end']} is not after start {e.get('start')}")
            if i + 1 < len(eras):
                if not e.get("end"):
                    probs.append(f"{e.get('id')}: only the last era may be open-ended")
                elif e["end"] != eras[i + 1].get("start"):
                    probs.append(f"{e.get('id')} ends {e['end']} but {eras[i + 1].get('id')} starts {eras[i + 1].get('start')} (gap or overlap)")
    except Exception as ex:
        probs.append(f"eras.json: {ex}")
    ok("eras.json is in order with no gaps", probs)

    # ---------- curation: trips ----------
    probs = []
    try:
        trips = json.load(open(os.path.join(CUR, "trips.json")))
        for tid, t in trips.items():
            if t.get("status") == "yes":
                for k in ("name", "start", "end"):
                    if not t.get(k):
                        probs.append(f"{tid}: confirmed trip has no '{k}' (uses its suggestion's)")
                if t.get("start") and t.get("end") and t["end"] < t["start"]:
                    probs.append(f"{tid}: ends before it starts")
    except Exception as ex:
        probs.append(f"trips.json: {ex}")
    # a confirmed trip without its own name/dates takes its suggestion's: expected, so not a problem
    soft = [p for p in probs if "uses its suggestion" in p]
    ok("trips.json", [p for p in probs if p not in soft])
    if soft:
        print(f"    ({len(soft)} confirmed trips take their name/dates from the suggestion; that's expected)")

    # ---------- references to files ----------
    known = {r["path"] for r in tsv("file-registry.tsv")}
    try:   # hidden stream records (calendar/<id>/…) are not files
        records = tuple(n + "/" for n in json.load(open(os.path.join(PROJECT, "streams.json")))["streams"])
    except Exception:
        records = ()
    probs = []
    for name, col in (("superseded.tsv", "path"), ("visual-duplicates.tsv", "copy"), ("visual-duplicates.tsv", "original"),
                      ("review-decisions.tsv", "path"), ("text-dedupe-edits.tsv", "path")):
        rows = tsv(name)
        missing = [r[col] for r in rows if r.get(col) and r[col] not in known and not r[col].startswith(records)]
        if missing:
            probs.append(f"{name} [{col}]: {len(missing)} path(s) not in the file registry, e.g. {missing[0]}")
    ok("decision files point at known files", probs, warn_only=True)

    probs = []
    bdir = os.path.join(PROJECT, "backups", "dedupe-round4")
    if os.path.isdir(bdir):
        for r in tsv("text-dedupe-edits.tsv"):
            if not os.path.exists(os.path.join(bdir, r["path"])):
                probs.append(f"no backup for {r['path']}")
    else:
        probs.append("backups/dedupe-round4/ is missing (pre-edit copies of the round-4 notes; keep it in your backup)")
    ok("round-4 dedupe backups present", probs, warn_only=True)

    # ---------- streams ----------
    probs = []
    try:
        cfg = json.load(open(os.path.join(PROJECT, "streams.json")))
        for n, s in cfg["streams"].items():
            if not os.path.exists(os.path.join(PROJECT, s.get("importer", ""))):
                probs.append(f"{n}: importer {s.get('importer')} not found")
    except Exception as ex:
        probs.append(f"streams.json: {ex}")
    ok("streams.json importers exist", probs)

    # ---------- viewer wiring ----------
    probs, gen = [], []
    vdir = os.path.join(PROJECT, "viewer")
    for page in sorted(glob.glob(os.path.join(vdir, "*.html"))):
        html = open(page, encoding="utf-8").read()
        for ref in re.findall(r'<script src="([^"]+)"', html) + re.findall(r'<link rel="stylesheet" href="([^"]+)"', html):
            if ref.startswith(("http:", "https:", "/")) or os.path.exists(os.path.join(vdir, ref.split("?")[0])):
                continue
            (gen if ref in GENERATED else probs).append(f"{os.path.basename(page)} loads {ref}")
    nav = open(os.path.join(vdir, "nav.js"), encoding="utf-8").read()
    for href in set(re.findall(r'"([a-z0-9-]+\.html)"', nav)):
        if not os.path.exists(os.path.join(vdir, href)):
            probs.append(f"nav.js links to missing {href}")
    ok("viewer pages load files that exist", probs)
    if gen:
        ok("generated viewer data present (run tools/update.py)", sorted(set(gen)), warn_only=True)

    print(f"\n{'All good' if not fails else f'{len(fails)} problem(s)'}" + (f", {len(warns)} warning(s)" if warns else "") + ".")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
