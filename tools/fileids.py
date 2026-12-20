"""Content fingerprints for files, and the file registry that keeps each file's identity
when it is moved or renamed.

Fingerprint ("fid"): sha1 of the file size plus three 64 KB slices (start, middle, end); the
whole file when it is 256 KB or smaller. Cheap enough to run over the archive, and two different
files essentially never share one. Cached in index/fid-cache.json by (path, size, mtime).

Key: the stable id that thumbnails, extracted text, transcripts and previews are stored under.
A file's key is sha1(path)[:16] the first time it is seen, and then stays with the file:
  * same path as before            -> same key (even if the content changed, e.g. an edited note)
  * new path, but its fingerprint matches a registered file whose old path is gone
                                   -> it moved: it keeps its old key, and decisions follow it
  * otherwise                      -> a new file, new key
The registry (curation/file-registry.tsv: key, fid, size, path) is tracked in git, so moves can
be followed even if index/ is deleted.
"""
import csv, hashlib, json, os

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(PROJECT, "curation", "file-registry.tsv")
CACHE = os.path.join(PROJECT, "index", "fid-cache.json")
SLICE = 64 * 1024


def path_key(path):
    return hashlib.sha1(path.encode()).hexdigest()[:16]


def fingerprint(abspath, size):
    h = hashlib.sha1(str(size).encode() + b"|")
    with open(abspath, "rb") as f:
        if size <= 4 * SLICE:
            h.update(f.read())
        else:
            for off in (0, size // 2 - SLICE // 2, size - SLICE):
                f.seek(off)
                h.update(f.read(SLICE))
    return h.hexdigest()[:20]


class FidCache:
    def __init__(self):
        try:
            with open(CACHE) as f:
                self.d = json.load(f)
        except (OSError, ValueError):
            self.d = {}
        self.dirty = False

    def get(self, rel, abspath, size, mtime):
        c = self.d.get(rel)
        if c and c[0] == size and abs(c[1] - mtime) < 1:
            return c[2]
        fid = fingerprint(abspath, size)
        self.d[rel] = [size, mtime, fid]
        self.dirty = True
        return fid

    def save(self, keep=None):
        if keep is not None:
            n = len(self.d)
            self.d = {k: v for k, v in self.d.items() if k in keep}
            self.dirty |= len(self.d) != n
        if self.dirty:
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            tmp = CACHE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.d, f, separators=(",", ":"))
            os.replace(tmp, CACHE)


def load_registry():
    """{key: {"key","fid","size","path"}}"""
    if not os.path.exists(REGISTRY):
        return {}
    with open(REGISTRY, newline="", encoding="utf-8") as f:
        return {r["key"]: r for r in csv.DictReader(f, delimiter="\t")}


def save_registry(reg):
    tmp = REGISTRY + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["key", "fid", "size", "path"], delimiter="\t", lineterminator="\n")
        w.writeheader()
        for r in sorted(reg.values(), key=lambda r: r["path"]):
            w.writerow({k: r[k] for k in ("key", "fid", "size", "path")})
    os.replace(tmp, REGISTRY)


def resolve(files, reg):
    """files: [{"path","fid","size"}] currently on disk. Updates reg in place.
    Returns (key_by_path, moves[(old_path, new_path, key)])."""
    by_path = {r["path"]: k for k, r in reg.items()}
    present = {f["path"] for f in files}
    # registered files whose path has disappeared, by fingerprint: candidates for a move
    lost = {}
    for k, r in reg.items():
        if r["path"] not in present:
            lost.setdefault(r["fid"], []).append(k)
    key_by_path, moves, used = {}, [], set()
    for f in sorted(files, key=lambda f: f["path"]):
        k = by_path.get(f["path"])
        if k is None:
            cands = [c for c in lost.get(f["fid"], []) if c not in used]
            if cands and f["size"] > 0:
                k = cands[0]
                moves.append((reg[k]["path"], f["path"], k))
            else:
                k = path_key(f["path"])
                while k in reg and reg[k]["path"] != f["path"] and reg[k]["path"] in present:
                    k = path_key(k + f["path"])        # (vanishingly rare) clash with another live file
        used.add(k)
        key_by_path[f["path"]] = k
        reg[k] = {"key": k, "fid": f["fid"], "size": str(f["size"]), "path": f["path"]}
    return key_by_path, moves
