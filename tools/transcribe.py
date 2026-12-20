#!/usr/bin/env python3
"""Transcribe voice memos locally with faster-whisper (CPU). Nothing leaves this machine.

Resumable: each recording gets transcripts/<id>.json; finished ones are skipped, so you can
stop (Ctrl-C / kill) and restart any time. Long recordings are decoded in 20-minute windows so
multi-hour files don't need gigabytes of memory.

Usage:
  .venv/bin/python tools/transcribe.py [--model large-v3-turbo] [--order newest|oldest|shortest]
                                       [--limit N] [--threads 6]
Progress: transcripts/_progress.log
"""
import argparse, hashlib, json, os, signal, sqlite3, subprocess, sys, time
from datetime import datetime

import numpy as np
from faster_whisper import WhisperModel

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT, "sources")
OUT = os.path.join(PROJECT, "transcripts")
SR = 16000
WINDOW = 20 * 60  # seconds of audio decoded at a time
STOP = False


KEYS = {}   # path -> registry key, from the index (tools/fileids.py); filled in main()


def tid(path):
    return KEYS.get(path) or hashlib.sha1(path.encode()).hexdigest()[:16]


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def decode(path, start, length):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(length), "-i", path,
                          "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def transcribe_file(model, path, dur):
    segs, lang = [], None
    start = 0.0
    while start < dur and not STOP:
        audio = decode(path, start, WINDOW)
        if audio.size < SR // 2:
            break
        it, info = model.transcribe(audio, language="en", vad_filter=True, beam_size=1,
                                    condition_on_previous_text=False)
        lang = info.language
        for s in it:
            t = s.text.strip()
            if t:
                segs.append([round(start + s.start, 1), round(start + s.end, 1), t])
        start += WINDOW
    return segs, lang


def refresh_index():
    """Rebuild the index so new transcripts show up in the timeline and search (~5 s)."""
    subprocess.run(["python3", os.path.join(PROJECT, "tools", "build_index.py")],
                   capture_output=True, cwd=PROJECT)


def main():
    global STOP
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--order", default="newest", choices=["newest", "oldest", "shortest"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--threads", type=int, default=6)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    try:
        os.nice(10)  # stay out of the way of normal use
    except OSError:
        pass

    def stop(*_):
        global STOP
        STOP = True
        print("\nstopping after the current window…", file=sys.stderr, flush=True)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    cols = [c[1] for c in db.execute("PRAGMA table_info(files)")]
    if "key" in cols:
        KEYS.update(db.execute("SELECT path, key FROM files WHERE key IS NOT NULL"))
    rows = list(db.execute("SELECT path, date FROM files WHERE kind='audio' AND NOT hidden"
                           + (" AND dup_of IS NULL" if "dup_of" in cols else "")))
    todo = [(p, d) for p, d in rows if not os.path.exists(os.path.join(OUT, tid(p) + ".json"))]
    already = len(rows) - len(todo)
    if a.order == "newest":
        todo.sort(key=lambda r: r[1], reverse=True)
    elif a.order == "oldest":
        todo.sort(key=lambda r: r[1])
    durs = {p: duration(os.path.join(SRC, p)) for p, _ in todo}
    if a.order == "shortest":
        todo.sort(key=lambda r: durs[r[0]] or float("inf"))
    if a.limit:
        todo = todo[:a.limit]
    total = sum(durs[p] or 0 for p, _ in todo)
    log = open(os.path.join(OUT, "_progress.log"), "a")
    def say(msg):
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
        print(line, flush=True)
        log.write(line + "\n"); log.flush()

    say(f"start: {len(todo)} recordings, {total/3600:.1f} h of audio, model {a.model}, {already} already done")
    model = WhisperModel(a.model, device="cpu", compute_type="int8", cpu_threads=a.threads)
    done_audio, t0 = 0.0, time.time()
    for i, (p, d) in enumerate(todo, 1):
        if STOP:
            break
        src = os.path.join(SRC, p)
        dur = durs[p]
        if not dur:
            say(f"skip (unreadable): {p}")
            continue
        ts = time.time()
        try:
            segs, lang = transcribe_file(model, src, dur)
        except Exception as e:  # keep going; note the failure
            say(f"error: {p}: {e}")
            continue
        if STOP:
            break  # partial file: don't save, redo next run
        text = " ".join(s[2] for s in segs)
        rec = {"path": p, "model": a.model, "duration": round(dur, 1), "language": lang,
               "words": len(text.split()), "text": text, "segments": segs,
               "transcribed_at": datetime.now().isoformat(timespec="seconds")}
        tmp = os.path.join(OUT, tid(p) + ".json.tmp")
        with open(tmp, "w") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(OUT, tid(p) + ".json"))
        done_audio += dur
        el = time.time() - t0
        rate = done_audio / el if el else 0
        eta = (total - done_audio) / rate / 3600 if rate else 0
        say(f"[{i}/{len(todo)}] {dur/60:5.1f} min in {time.time()-ts:5.0f}s  {rec['words']:5d} words  "
            f"| {done_audio/3600:.1f}/{total/3600:.1f} h audio, ETA {eta:.1f} h  {p}")
        if i % 20 == 0:
            refresh_index()
    refresh_index()
    say("stopped" if STOP else "finished")


if __name__ == "__main__":
    main()
