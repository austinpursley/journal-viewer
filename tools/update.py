#!/usr/bin/env python3
"""Bring everything up to date in one go, then say what changed.

    python3 tools/update.py            # full update
    python3 tools/update.py --quick    # skip document text/previews and thumbnails

Steps, in order (each is incremental, so re-running is cheap and safe):
  1. link_sources.sh      links to the journal drive and the Obsidian vault (read-only)
  2. build_index.py       the file index (viewer/data.js)
  3. build_docs.py        text + page previews for new Word/PDF/sheets, then the index again
  4. flag_suspects.py     the Review page
  5. build_thumbs.py      thumbnails for new photos and videos (.venv, for HEIC)
  6. suggest_trips.py     trip suggestions for Review trips
  7. stream importers     every stream in streams.json (account-data-stream on the drive)
  8. merge_streams.py     stream records into the index, search and the views
  9. check.py             health check of curation/ and the viewer wiring

Originals are never written. Voice memo transcription is separate (tools/transcribe.py runs
for days); its progress is shown at the end, and new transcripts are picked up by step 2.
"""
import argparse, json, os, subprocess, sys, time
from collections import Counter

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(PROJECT, "tools")
PY = sys.executable
VENV_PY = os.path.join(PROJECT, ".venv", "bin", "python")
sys.path.insert(0, TOOLS)
import streams  # noqa: E402


def load_js(name, key=None):
    p = os.path.join(PROJECT, "viewer", name)
    if not os.path.exists(p):
        return None
    txt = open(p, encoding="utf-8").read().split("=", 1)[1]
    txt = txt.split(";\n", 1)[0] if key == "first" else txt.rstrip().rstrip(";")
    return json.loads(txt)


def snapshot():
    s = {"kinds": Counter(), "paths": set(), "streams": {}, "sugg": set(), "tr": 0, "dups": set(), "moves": 0}
    ml = os.path.join(PROJECT, "index", "moves.log")
    if os.path.exists(ml):
        s["moves"] = sum(1 for _ in open(ml))
    J = load_js("data.js")
    if J:
        for r in J["rows"]:
            s["kinds"][J["kinds"][r[1]]] += 1
            s["paths"].add(r[0])
            s["tr"] += bool(r[14])
        s["dups"] = set(J.get("dups", {}))
    S = load_js("streams-data.js", "first")
    if S:
        s["streams"] = {n: v.get("shown", 0) for n, v in S["streams"].items()}
    T = load_js("trips-data.js")
    if T:
        s["sugg"] = {x["id"] for x in T["suggestions"]}
    return s


def run(label, cmd):
    t = time.time()
    print(f"• {label} …", end="", flush=True)
    r = subprocess.run(cmd, cwd=PROJECT, capture_output=True, text=True)
    if r.returncode:
        print(" FAILED")
        print("\n".join((r.stdout + r.stderr).strip().splitlines()[-15:]))
        sys.exit(f"\nStopped at: {label}. Nothing after it ran; fix the problem and re-run.")
    print(f" done ({time.time() - t:.0f}s)")
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="skip document previews and thumbnails")
    a = ap.parse_args()

    drive = os.path.dirname(streams.config()["root"])
    if not os.path.isdir(drive):
        sys.exit(f"The journal drive isn't mounted ({drive}). Mount it and re-run.")

    before = snapshot()
    run("Linking sources", ["bash", os.path.join(TOOLS, "link_sources.sh")])
    run("Indexing files", [PY, os.path.join(TOOLS, "build_index.py")])
    if not a.quick:
        run("Document text + previews", [PY, os.path.join(TOOLS, "build_docs.py")])
        run("Indexing again (document text)", [PY, os.path.join(TOOLS, "build_index.py")])
    run("Flagging suspect files", [PY, os.path.join(TOOLS, "flag_suspects.py")])
    if not a.quick:
        run("Thumbnails", [VENV_PY if os.path.exists(VENV_PY) else PY, os.path.join(TOOLS, "build_thumbs.py")])
    run("Trip suggestions", [PY, os.path.join(TOOLS, "suggest_trips.py")])
    for name, spec in streams.config()["streams"].items():
        if not streams.exports(name):
            print(f"• Stream '{name}': no exports in account-data-stream/{name}/ yet, skipped")
            continue
        run(f"Stream '{name}'", [PY, os.path.join(PROJECT, spec["importer"])])
    run("Merging streams into the index", [PY, os.path.join(TOOLS, "merge_streams.py")])
    run("Health check (tools/check.py)", [PY, os.path.join(TOOLS, "check.py")])
    after = snapshot()

    # ---------- what changed ----------
    print("\nWhat changed")
    new, gone = after["paths"] - before["paths"], before["paths"] - after["paths"]
    diff = {k: after["kinds"][k] - before["kinds"][k] for k in set(after["kinds"]) | set(before["kinds"])}
    moved = {k: v for k, v in diff.items() if v}
    print(f"  Files: {sum(after['kinds'].values()):,} indexed · " +
          (", ".join(f"{v:+,} {k}" for k, v in sorted(moved.items(), key=lambda kv: -abs(kv[1]))) or "no change"))
    moved = after["moves"] - before["moves"]
    if moved:
        print(f"  {moved:,} files were moved or renamed on the drive; they kept their transcripts, thumbnails"
              " and your decisions (list: index/moves.log)")
    newdup = after["dups"] - before["dups"]
    if newdup:
        print(f"  {len(newdup):,} new duplicate copies found; one copy of each is shown (list: index/duplicates.tsv)")
    gone -= newdup
    if gone:
        print(f"  {len(gone):,} files no longer in the views (deleted, hidden, or moved). Examples:")
        for p in sorted(gone)[:5]:
            print("    -", p)
    if after["tr"] != before["tr"]:
        print(f"  Voice memos with transcripts: {before['tr']:,} → {after['tr']:,}")
    for n in sorted(set(after["streams"]) | set(before["streams"])):
        a_, b_ = after["streams"].get(n, 0), before["streams"].get(n)
        if a_ != b_:
            print(f"  Stream '{n}': {a_:,} shown" + (f" (was {b_:,})" if b_ is not None else ""))

    answered = {}
    tp = os.path.join(PROJECT, "curation", "trips.json")
    if os.path.exists(tp):
        answered = json.load(open(tp))
    fresh = after["sugg"] - before["sugg"] - set(answered)
    waiting = after["sugg"] - set(answered)
    if waiting:
        print(f"  Trip suggestions waiting in Review trips: {len(waiting)}" + (f" ({len(fresh)} new)" if fresh else ""))
    orphans = [k for k, v in answered.items() if v.get("source", "suggested") == "suggested"
               and k in before["sugg"] and k not in after["sugg"] and v.get("status") == "yes"]
    if orphans:
        print(f"  ⚠ {len(orphans)} confirmed trip(s) are no longer suggested under the same id; they still show,")
        print("    but check them in Trips:", ", ".join(answered[k].get("name", k) for k in orphans[:6]))

    prog = os.path.join(PROJECT, "transcripts", "_progress.log")
    if os.path.exists(prog):
        last = open(prog).read().strip().splitlines()[-1]
        print("  Transcription (runs separately), last line:\n    " + last[:150])

    r = subprocess.run(["git", "status", "--porcelain", "--", "curation", "streams.json"], cwd=PROJECT, capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        print(f"  Your decisions have {len(r.stdout.strip().splitlines())} uncommitted change(s) in git "
              "(curation/). Commit them to keep a history:  git add curation && git commit -m 'Decisions'")


if __name__ == "__main__":
    main()
