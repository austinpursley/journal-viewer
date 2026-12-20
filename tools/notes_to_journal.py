#!/usr/bin/env python3
"""Consolidate notes into the journal's year folders (new files only; never changes or deletes
an existing file, never writes to the Obsidian vault).

  python3 tools/notes_to_journal.py obsidian [--dry-run]
      copy Obsidian notes dated before 2024 (by filename or the note's own date, not file
      modification time) to <year>/text/obsidian/<path in vault>, with the images they embed.
      The vault copy then counts as a duplicate, so each note shows once (the year-folder copy).

  python3 tools/notes_to_journal.py keep [--dry-run] [--out DIR]
      split every Google Keep export in the journal (Word/LibreOffice/markdown; PDFs and drafts
      skipped as copies) into one markdown file per day: <year>/text/keep/YYYY-MM-DD[_HH-MM]_keep.md,
      one section per timed or titled entry. Exports overlap a lot; the same entry is kept once
      (longest version). Dates only come from date lines in the text. Held back for review
      (index/keep-held.tsv): undated text, and long untimed entries (> 400 words) whose date
      probably covers only their first note.

  python3 tools/notes_to_journal.py undated [--dry-run] [--apply]
      the held text, once per distinct text (copies across exports merged; text already in the day
      notes dropped): filed by its export's year folder as <year>/text/keep/undated/<year>_keep_*.md
      (dated to the year). Text from exports with no year (000-misc, the vault) is listed on
      Tools → Review undated Keep text; --apply writes the ones you gave a year.
"""
import glob, os, re, shutil, sqlite3, sys
import paths

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = paths.JOURNAL
VAULT = paths.OBSIDIAN
BEFORE = "2024"
KEEP_EDITED = set()
BACKUPS = os.path.join(PROJECT, "backups", "dedupe-round4")


def trimmed_by_hand():
    """Day/undated notes whose repeated text was removed in a duplicate review
    (curation/text-dedupe-edits.tsv): a rerun must not put that text back."""
    f = os.path.join(PROJECT, "curation", "text-dedupe-edits.tsv")
    if not os.path.exists(f):
        return set()
    return {os.path.join(J, l.split("\t")[0]) for l in list(open(f, encoding="utf-8"))[1:] if l.strip()}


def vault_file(name):
    for root, _, files in os.walk(VAULT):
        if name in files:
            return os.path.join(root, name)


def obsidian(dry):
    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    rows = db.execute("SELECT path, date FROM files WHERE path LIKE 'obsidian-vault/%' AND kind='note' "
                      "AND date < ? AND date_src != 'mtime' AND NOT hidden", (BEFORE,)).fetchall()
    notes = files = 0
    for path, date in rows:
        rel = path[len("obsidian-vault/"):]
        src = os.path.join(VAULT, rel)
        dest = os.path.join(J, date[:4], "text", "obsidian", rel)
        text = open(src, encoding="utf-8", errors="replace").read()
        emb = re.findall(r"!\[\[([^\]|#]+)", text) + re.findall(r"!\[[^\]]*\]\((?!https?:)([^)]+)\)", text)
        if dry:
            print(dest, f"(+{len(emb)} embedded)" if emb else ""); notes += 1; continue
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(src, dest); notes += 1
        for e in emb:   # Obsidian finds embeds by name anywhere in the vault: put them beside the note
            name = os.path.basename(e.strip())
            s = os.path.join(os.path.dirname(src), e) if os.path.exists(os.path.join(os.path.dirname(src), e)) else vault_file(name)
            d = os.path.join(os.path.dirname(dest), name)
            if s and not os.path.exists(d):
                shutil.copy2(s, d); files += 1
            elif not s:
                print("embedded file not found:", e, "in", rel, file=sys.stderr)
    print(f"{'would copy' if dry else 'copied'} {notes} note(s), {files} embedded file(s)", file=sys.stderr)


KEEP_LABELS = [("introspection", "introspection"), ("question", "questions"), ("career", "career"),
               ("creative", "creative"), ("elephant", "elephant"), ("to-do", "todo"), ("todo", "todo"),
               ("reminder", "reminders"), ("brainstorm", "brainstorm"), ("m_f voice", "voice"),
               ("book-wishlist", "books"), ("north carolina", "north-carolina"), ("hiking", "hiking"),
               ("journal", "journal"), ("thoughts", "thoughts"), ("misc", "misc"), ("notes", "notes")]
HELD = os.path.join(PROJECT, "index", "keep-held.tsv")
HELD_JSON = os.path.join(PROJECT, "index", "keep-held.json")       # held text, for `undated`
UNDATED_DEC = os.path.join(PROJECT, "curation", "keep-undated-decisions.tsv")   # your review answers
REVIEW_JS = os.path.join(PROJECT, "viewer", "keep-review-data.js")


def keep_sources(db):
    # every export, including ones left out of the views because the day notes cover them
    # (their content IS what the day notes are made of); exact copies merge anyway
    rows = db.execute("SELECT path FROM files WHERE kind IN ('note','doc') AND NOT hidden "
                      "AND path NOT LIKE 'obsidian-vault/%' AND path NOT LIKE '%/text/keep/%'").fetchall()
    out = [r[0] for r in rows if re.search(r"(?i)(google keep|\bkeep\b|from keep)", r[0]) and "Keepers" not in r[0]
           and not r[0].lower().endswith(".pdf") and "/editing 2016/draft" not in r[0]]
    # relic Keep notes still only in the Obsidian vault (read there, never changed)
    vault = db.execute("SELECT path FROM files WHERE path LIKE 'obsidian-vault/%' AND kind='note' "
                       "AND NOT hidden AND lower(path) LIKE '%keep%' AND (dup_of IS NULL OR dup_of NOT LIKE '%/text/obsidian/%')").fetchall()
    return out + [r[0] for r in vault]


def abspath(rel):
    return os.path.join(VAULT, rel[len("obsidian-vault/"):]) if rel.startswith("obsidian-vault/") else os.path.join(J, rel)


def label_tags(path):
    n = os.path.basename(path).lower()
    return sorted({t for k, t in KEEP_LABELS if k in n})


def fmt_time(t):
    h, m = int(t[:2]), t[3:]
    return f"{(h % 12) or 12}:{m} {'am' if h < 12 else 'pm'}"


def keep(dry, out=None):
    global KEEP_EDITED
    KEEP_EDITED = trimmed_by_hand()
    import keep_split as K
    from collections import defaultdict
    from difflib import SequenceMatcher
    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    days, held, n_src = defaultdict(list), [], 0
    held_text = []
    for rel in keep_sources(db):
        try:
            entries, undated = K.parse(abspath(rel))
        except Exception as e:
            held.append((rel, "", "", f"could not read: {e}", 0)); continue
        n_src += 1
        if undated:
            held.append((rel, "", "", "undated text before the first date", sum(len(p.split()) for p in undated)))
            held_text.append({"src": rel, "day": None, "title": None, "paras": undated})
        for e in entries:
            e["rel"] = rel
            words = len(" ".join(e["paras"]).split())
            if not words and not e["title"]:
                continue
            if not e["time"] and words > 400:
                held.append((rel, e["day"], e["title"] or "", "long entry without a time: date may cover only its first note", words))
                held_text.append({"src": rel, "day": e["day"], "title": e["title"], "paras": e["paras"]})
                continue
            days[e["day"]].append(e)
    root = out or J
    written = sections = 0
    for day, es in sorted(days.items()):
        es.sort(key=lambda e: -len(K.norm(e)))
        kept = []
        for e in es:
            dup = next((x for x in kept if K.same(x, e)), None)
            if dup:
                dup.setdefault("also", set()).add(e["rel"])
                # a lightly edited copy can carry a paragraph the kept one lacks: keep it too
                have = [" ".join(re.sub(r"[^a-z0-9]+", " ", q.lower()).split()) for q in dup["paras"]]
                for q in e["paras"]:
                    w = " ".join(re.sub(r"[^a-z0-9]+", " ", q.lower()).split())
                    if len(w) >= 4 and not any(w in h for h in have) and not any(
                            SequenceMatcher(None, w, h, autojunk=False).ratio() > 0.85 for h in have if abs(len(h) - len(w)) < len(w) * 0.3):
                        dup["paras"] = dup["paras"] + [q]; have.append(w)
            else:
                kept.append(e)
        order = {id(e): i for i, e in enumerate(sorted(es, key=lambda e: 0))}
        kept.sort(key=lambda e: (e["time"] or "", order.get(id(e), 0)))
        times = [e["time"] for e in kept if e["time"]]
        stem = day + (f"_{times[0].replace(':', '-')}" if times else "")
        dest = os.path.join(root, day[:4], "text", "keep", f"{stem}_keep.md")
        srcs = sorted({e["rel"] for e in kept} | {s for e in kept for s in e.get("also", ())})
        tags = sorted({t for s in srcs for t in label_tags(s)} | {"google-keep"})
        body = [f"---\ndate: {day}{'T' + times[0] if times else ''}\nkind: keep\ntags: [{', '.join(tags)}]\nsources:"]
        body += [f"  - {s}" for s in srcs]
        body += ["---", ""]
        for e in kept:
            head = " · ".join(x for x in (fmt_time(e["time"]) if e["time"] else None, e["title"]) if x)
            if head:
                body.append(f"## {head}\n")
            text = "\n".join(e["paras"]).strip()
            text = re.sub(r"\n{3,}", "\n\n", text)
            body.append(text + "\n")
            sections += 1
        if dry:
            written += 1; continue
        text = "\n".join(body).rstrip() + "\n"
        old = [p for p in glob.glob(os.path.join(os.path.dirname(dest), day + "*_keep.md"))]
        if any(p in KEEP_EDITED for p in old):
            continue                     # trimmed in a duplicate review: leave it as it is
        if old and all(open(p, encoding="utf-8").read() == text for p in old) and dest in old:
            continue
        for p in old:   # an earlier run's day note (ours: kind keep) is replaced when the day changed
            if "\nkind: keep\n" not in open(p, encoding="utf-8").read(400):
                sys.exit(f"refusing to replace a file this tool did not write: {p}")
            os.remove(p)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(text)
        written += 1
    import json
    with open(HELD_JSON, "w", encoding="utf-8") as f:
        json.dump(held_text, f, ensure_ascii=False)
    with open(HELD, "w", encoding="utf-8") as f:
        f.write("source\tday\ttitle\twhy\twords\n" + "".join("\t".join(map(str, h)) + "\n" for h in held))
    print(f"{n_src} export(s): {'would write' if dry else 'wrote'} {written} day file(s), {sections} entries; "
          f"held for review: {len(held)} item(s), {sum(h[4] for h in held):,} words (index/keep-held.tsv)", file=sys.stderr)


def source_year(rel):
    """The year a file's folder puts it in, or None (000-misc, the vault: no date at all)."""
    top = rel.split("/")[0]
    if re.fullmatch(r"(19|20)\d\d", top):
        return int(top)
    if top.startswith("2014 and before"):
        return 2014
    return None


def slug(t, n=50):
    t = re.sub(r"[^a-z0-9]+", "-", (t or "").lower()).strip("-")
    return t[:n].rstrip("-") or "note"


def undated(dry, apply_reviewed=False):
    global KEEP_EDITED
    KEEP_EDITED = trimmed_by_hand()
    """Held Keep text (undated, or long without a time): filed by the year folder of its export;
    text from exports with no year folder (000-misc, the vault) waits for your review."""
    import hashlib, json, time, keep_split as K
    items = json.load(open(HELD_JSON, encoding="utf-8"))
    # what the day notes already hold (8-word shingles), so covered text is not written twice
    def shingles(t):
        w = re.sub(r"[^a-z0-9]+", " ", t.lower()).split()
        return {" ".join(w[i:i + 8]) for i in range(max(1, len(w) - 7))}
    have, flat = set(), []
    for p in glob.glob(os.path.join(J, "*", "text", "keep", "*_keep.md")):
        # a day note trimmed in a duplicate review: its removed text is shown in another note,
        # so it still counts as covered (backups/ holds the note as it was before the trim)
        b = os.path.join(BACKUPS, os.path.relpath(p, J))
        t = open(b if p in KEEP_EDITED and os.path.exists(b) else p, encoding="utf-8").read()
        have |= shingles(t)
        flat.append(" ".join(re.sub(r"[^a-z0-9]+", " ", t.lower()).split()))
    flat = " ".join(flat)
    def known(p):
        w = " ".join(re.sub(r"[^a-z0-9]+", " ", p.lower()).split())
        return len(w) < 4 or (shingles(p) <= have if len(w.split()) >= 8 else w in flat)
    groups = []
    for it in items:
        it["time"] = None
        n = K.norm(it)
        if len(n) < 40:
            continue
        # skip only when every real paragraph is already in a day note (a 90% rule lost the other 10%)
        if all(known(p) for p in it["paras"]):
            continue
        g = next((g for g in groups if K.same(g[0], it)), None)
        (g.append(it) if g else groups.append([it]))
    dec = {}
    if os.path.exists(UNDATED_DEC):
        dec = dict(l.rstrip("\n").split("\t")[:2] for l in list(open(UNDATED_DEC, encoding="utf-8"))[1:] if "\t" in l)
    review, written, skipped = [], 0, 0
    for g in groups:
        g.sort(key=lambda e: (source_year(e["src"]) is None, -len(K.norm(e))))
        best = max(g, key=lambda e: len(K.norm(e)))
        gid = hashlib.sha1(K.norm(best)[:2000].encode()).hexdigest()[:12]
        year = next((source_year(e["src"]) for e in g if source_year(e["src"])), None)
        srcs = sorted({e["src"] for e in g})
        # the longest copy, plus any paragraph only another copy has (nothing is dropped)
        paras = list(best["paras"])
        seen = {" ".join(re.sub(r"[^a-z0-9]+", " ", q.lower()).split()) for q in paras}
        for e in g:
            if e is best:
                continue
            for q in e["paras"]:
                w = " ".join(re.sub(r"[^a-z0-9]+", " ", q.lower()).split())
                if w and w not in seen and not any(w in x for x in seen) and not known(q):
                    paras.append(q); seen.add(w)
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(paras).strip())
        first = text.split("\n", 1)[0]
        if year is None:
            d = dec.get(gid, "")
            if apply_reviewed and not d:   # no answer: the year of its first dated note, else of the file
                d = best["day"][:4] if best.get("day") else time.strftime("%Y", time.localtime(os.path.getmtime(abspath(best["src"]))))
            if not apply_reviewed or not d:
                review.append({"id": gid, "suggest": int(best["day"][:4]) if best.get("day") else None,
                               "title": best.get("title") or first[:80], "words": len(text.split()),
                               "text": text[:1500], "sources": srcs, "decision": d})
                continue
            if d == "skip":
                skipped += 1; continue
            year = int(d)
        top = "2014 and before" if year <= 2014 and any(e["src"].startswith("2014 and before") for e in g) else str(year)
        dest = os.path.join(J, top, "text", "keep", "undated", f"{year}_keep_{slug(best.get('title') or first)}_{gid[:6]}.md")
        head = ["---", f"kind: keep", "undated: true", f"tags: [google-keep, undated]"]
        if best.get("day"):
            head.append(f"first_dated_note: {best['day']}")
        head += ["sources:"] + [f"  - {s}" for s in srcs] + ["---", ""]
        if best.get("title"):
            head.append(f"## {best['title']}\n")
        body = "\n".join(head) + text + "\n"
        old = glob.glob(os.path.join(J, "*", "text", "keep", "undated", f"*_{gid[:6]}.md"))
        if old and old[0] in KEEP_EDITED:
            continue                     # trimmed in a duplicate review: leave it as it is
        if old and open(old[0], encoding="utf-8").read() == body:
            continue
        if old and "kind: keep" not in open(old[0], encoding="utf-8").read(400):
            continue                     # never replace a file this tool did not write
        if dry:
            print(("update " if old else "new ") + dest, len(text.split()), "words"); written += 1; continue
        if old and old[0] != dest:
            os.remove(old[0])            # its own earlier note, renamed
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(body)
        written += 1
    with open(REVIEW_JS, "w", encoding="utf-8") as f:
        f.write("window.KEEP_REVIEW = " + json.dumps(review, ensure_ascii=False) + ";\n")
    print(f"{len(groups)} distinct held text(s): {'would write' if dry else 'wrote'} {written} by folder year"
          f"{', skipped ' + str(skipped) if skipped else ''}; {len(review)} need a year from you "
          f"(Tools → Review undated Keep text)", file=sys.stderr)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "undated":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        undated("--dry-run" in sys.argv, "--apply" in sys.argv)
    elif cmd == "keep":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        o = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
        keep("--dry-run" in sys.argv, o)
    elif cmd == "obsidian":
        obsidian("--dry-run" in sys.argv)
    else:
        print(__doc__)
