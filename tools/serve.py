#!/usr/bin/env python3
"""Local server for the timeline and the review page (127.0.0.1 only).

Serves the project folder, plus:
  GET  /api/decisions          -> current review decisions
  POST /api/decisions          {"items":[{"path","action","date"?}]}  action: keep|hide|redate|clear
  POST /api/rebuild            reruns build_index.py + flag_suspects.py + merge_streams.py
  GET  /api/search?q=...       full-text search over note text and voice memo transcripts
  GET  /api/trips              your answers on suggested trips (curation/trips.json)
  POST /api/trips              {"id", "record"} to save one trip, or {"id", "clear": true}
  POST /api/eras               {"id", "name"} to rename one era (curation/eras.json; nothing else in it changes)
  GET/POST /api/keep-undated   {"id", "decision": <year>|skip|""} undated Keep text review
                               (curation/keep-undated-decisions.tsv)
  GET/POST /api/website-scroll {"image", "decision": same|keep|skip|""} website scroll image review
                               (curation/website-scroll-decisions.tsv; "" clears an answer)
  POST /api/suggest-trips      reruns suggest_trips.py
  GET  /api/view?p=<path>      a JPEG of a HEIC/HEIF photo for the in-page viewer (cached in index/view-cache)

Decisions live in curation/review-decisions.tsv. They never touch the original files:
"hide" only leaves a file out of the index/timeline.

Usage: python3 tools/serve.py [port]
"""
import csv, json, os, re, subprocess, sys, threading
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DECISIONS = os.path.join(PROJECT, "curation", "review-decisions.tsv")
FIELDS = ["path", "action", "date", "decided_at"]
LOCK = threading.Lock()
TRIPS = os.path.join(PROJECT, "curation", "trips.json")
ERAS = os.path.join(PROJECT, "curation", "eras.json")
WEBSITE_DEC = os.path.join(PROJECT, "curation", "website-scroll-decisions.tsv")
KEEP_DEC = os.path.join(PROJECT, "curation", "keep-undated-decisions.tsv")
SOURCES = os.path.join(PROJECT, "sources")
VIEW_CACHE = os.path.join(PROJECT, "index", "view-cache")
VENV_PY = os.path.join(PROJECT, ".venv", "bin", "python")


def load_trips():
    if not os.path.exists(TRIPS):
        return {}
    with open(TRIPS) as f:
        return json.load(f)


def save_trips(d):
    tmp = TRIPS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1, sort_keys=True)
    os.replace(tmp, TRIPS)


def load():
    if not os.path.exists(DECISIONS):
        return {}
    with open(DECISIONS, newline="") as f:
        return {r["path"]: r for r in csv.DictReader(f, delimiter="\t")}


def save(d):
    tmp = DECISIONS + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for k in sorted(d):
            w.writerow(d[k])
    os.replace(tmp, DECISIONS)


def read_tsv_dec(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return dict(l.rstrip("\n").split("\t", 1) for l in list(f)[1:] if "\t" in l)


def write_tsv_dec(path, head, key, dec):
    with LOCK:
        cur = read_tsv_dec(path)
        if dec:
            cur[key] = dec
        else:
            cur.pop(key, None)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(head + "".join(f"{k}\t{v}\n" for k, v in sorted(cur.items())))
        os.replace(path + ".tmp", path)


def read_website_dec():
    return read_tsv_dec(WEBSITE_DEC)


class Handler(SimpleHTTPRequestHandler):
    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if self.path.endswith((".js", ".html")) or self.path.endswith("/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_head(self):
        """Static files with HTTP Range support, so audio/video can seek."""
        rng = self.headers.get("Range")
        if not rng or not rng.startswith("bytes="):
            return super().send_head()
        path = self.translate_path(self.path)
        if os.path.isdir(path) or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        try:
            a, b = rng[6:].split(",")[0].split("-")
            start = int(a) if a else max(0, size - int(b))
            end = min(int(b), size - 1) if (a and b) else size - 1
        except ValueError:
            return super().send_head()
        if start >= size or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None
        f = open(path, "rb")
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self._remaining = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        n = getattr(self, "_remaining", None)
        if n is None:
            return super().copyfile(source, outputfile)
        self._remaining = None
        try:
            while n > 0:
                buf = source.read(min(1 << 16, n))
                if not buf:
                    break
                outputfile.write(buf)
                n -= len(buf)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser moved on (seeked again); normal for media

    def do_GET(self):
        if self.path == "/api/decisions":
            return self._json(200, load())
        if self.path.startswith("/api/search"):
            return self._search()
        if self.path == "/api/website-scroll":
            return self._json(200, read_website_dec())
        if self.path == "/api/keep-undated":
            return self._json(200, read_tsv_dec(KEEP_DEC))
        if self.path == "/api/trips":
            return self._json(200, load_trips())
        if self.path.startswith("/api/view?"):
            return self._view()
        return super().do_GET()

    def _view(self):
        """Serve a cached JPEG of a HEIC/HEIF photo. Only reads the original."""
        import hashlib
        from urllib.parse import urlparse, parse_qs
        rel = (parse_qs(urlparse(self.path).query).get("p") or [""])[0]
        src = os.path.normpath(os.path.join(SOURCES, rel))
        if not rel or not src.startswith(SOURCES + os.sep) or not src.lower().endswith((".heic", ".heif")) or not os.path.isfile(src):
            return self._json(404, {"error": "not found"})
        os.makedirs(VIEW_CACHE, exist_ok=True)
        out = os.path.join(VIEW_CACHE, hashlib.sha1(rel.encode()).hexdigest()[:20] + ".jpg")
        if not os.path.exists(out):
            py = VENV_PY if os.path.exists(VENV_PY) else sys.executable
            r = subprocess.run([py, os.path.join(PROJECT, "tools", "make_view.py"), src, out], capture_output=True, timeout=120)
            if r.returncode or not os.path.exists(out):
                return self._json(500, {"error": "could not convert", "detail": r.stderr.decode()[-300:]})
        with open(out, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def _search(self):
        from urllib.parse import urlparse, parse_qs
        q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0].strip()
        if not q:
            return self._json(200, {"hits": []})
        # each word must appear (prefix match); quotes keep FTS syntax out of user input
        terms = [t.replace('"', "") for t in q.split() if t.replace('"', "")]
        match = " ".join(f'"{t}"*' for t in terms)
        import sqlite3
        db = sqlite3.connect(f"file:{os.path.join(PROJECT, 'index', 'journal.db')}?mode=ro", uri=True)
        try:
            rows = db.execute("SELECT path, snippet(fts, 1, '[', ']', ' … ', 18) FROM fts WHERE fts MATCH ? "
                              "ORDER BY rank LIMIT 5000", (match,)).fetchall()
        except sqlite3.OperationalError as e:
            return self._json(400, {"error": str(e)})
        finally:
            db.close()
        return self._json(200, {"hits": [{"path": p, "snippet": sn} for p, sn in rows]})

    def do_POST(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self._json(403, {"error": "local only"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "bad json"})
        if self.path == "/api/decisions":
            now = datetime.now().isoformat(timespec="seconds")
            with LOCK:
                d = load()
                for it in data.get("items", []):
                    p, a = it.get("path"), it.get("action")
                    if not p or a not in ("keep", "hide", "redate", "clear"):
                        continue
                    if a == "clear":
                        d.pop(p, None)
                    else:
                        d[p] = {"path": p, "action": a, "date": it.get("date", "") if a == "redate" else "", "decided_at": now}
                save(d)
            return self._json(200, {"ok": True, "count": len(d)})
        if self.path == "/api/trips":
            tid = str(data.get("id") or "")
            if not tid or len(tid) > 80:
                return self._json(400, {"error": "id required"})
            with LOCK:
                d = load_trips()
                if data.get("clear"):
                    d.pop(tid, None)
                elif isinstance(data.get("record"), dict):
                    rec = {k: v for k, v in data["record"].items()
                           if k in ("status", "name", "start", "end", "kind", "old_kind", "comment", "added", "removed", "source", "merged_into", "notes", "folders")}
                    rec["decided_at"] = datetime.now().isoformat(timespec="seconds")
                    d[tid] = rec
                save_trips(d)
            return self._json(200, {"ok": True, "count": len(d)})
        if self.path == "/api/eras":
            eid, name = str(data.get("id") or ""), " ".join(str(data.get("name") or "").split())
            if not eid or not name or len(name) > 120:
                return self._json(400, {"error": "id and name required"})
            with LOCK:
                with open(ERAS, encoding="utf-8") as f:
                    cfg = json.load(f)
                hit = next((e for e in cfg.get("eras", []) if e.get("id") == eid), None)
                if not hit:
                    return self._json(404, {"error": "no such era"})
                hit["name"] = name
                tmp = ERAS + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
                os.replace(tmp, ERAS)
            return self._json(200, {"ok": True, "name": name})
        if self.path == "/api/website-scroll":
            img, dec = str(data.get("image") or ""), str(data.get("decision") or "")
            if not re.fullmatch(r"[\w.-]{1,80}", img) or dec not in ("same", "keep", "skip", ""):
                return self._json(400, {"error": "bad image or decision"})
            with LOCK:
                cur = read_website_dec()
                if dec:
                    cur[img] = dec
                else:
                    cur.pop(img, None)
                tmp = WEBSITE_DEC + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("image\tdecision\n" + "".join(f"{k}\t{v}\n" for k, v in sorted(cur.items())))
                os.replace(tmp, WEBSITE_DEC)
            return self._json(200, {"ok": True})
        if self.path == "/api/keep-undated":
            kid, dec = str(data.get("id") or ""), str(data.get("decision") or "")
            if not re.fullmatch(r"[0-9a-f]{12}", kid) or not re.fullmatch(r"|skip|(19|20)\d\d", dec):
                return self._json(400, {"error": "bad id or decision"})
            write_tsv_dec(KEEP_DEC, "id\tdecision\n", kid, dec)
            return self._json(200, {"ok": True})
        if self.path == "/api/suggest-trips":
            r = subprocess.run([sys.executable, os.path.join(PROJECT, "tools", "suggest_trips.py")],
                               capture_output=True, text=True, cwd=PROJECT)
            return self._json(500 if r.returncode else 200, {"ok": not r.returncode, "log": r.stderr.strip().splitlines()[:3]})
        if self.path == "/api/rebuild":
            out = []
            for script in ("build_index.py", "flag_suspects.py", "merge_streams.py"):
                r = subprocess.run([sys.executable, os.path.join(PROJECT, "tools", script)],
                                   capture_output=True, text=True, cwd=PROJECT)
                keep = [l.strip() for l in r.stderr.splitlines() if l.startswith(("indexed", "hidden by review")) or "files flagged" in l]
                out.extend(l.split(" -> ")[0] for l in keep)
                if r.returncode:
                    return self._json(500, {"error": r.stderr[-2000:]})
            return self._json(200, {"ok": True, "log": out})
        return self._json(404, {"error": "not found"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    os.makedirs(os.path.dirname(DECISIONS), exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=PROJECT))
    print(f"serving http://localhost:{port}/viewer/  (review: /viewer/review.html)", flush=True)
    srv.serve_forever()
