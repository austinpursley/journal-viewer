#!/usr/bin/env python3
"""Make small JPEG thumbnails (240px) for photos/screenshots/videos in the index.

Writes viewer/thumbs/<key>.jpg (the file's registry key from the index, see tools/fileids.py);
skips ones that already exist and duplicate copies.
Usage: .venv/bin/python tools/build_thumbs.py   (system python3 works too, minus HEIC decoding)
"""
import hashlib, io, os, sqlite3, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
from PIL import Image, ImageOps
try:  # full HEIC/HEIF decoding when available (installed in .venv)
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF = True
except ImportError:
    HEIF = False

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
ROOT = os.path.join(PROJECT, "sources")
OUT = os.path.join(PROJECT, "viewer", "thumbs")
SIZE = 240


def thumb_name(path):
    return hashlib.sha1(path.encode()).hexdigest()[:16] + ".jpg"


def make(args):
    path, kind, ext, key = args
    dst = os.path.join(OUT, (key + ".jpg") if key else thumb_name(path))
    if os.path.exists(dst):
        return 1
    src = os.path.join(ROOT, path)
    try:
        if kind == "video":
            for ss in ("1", "0"):  # very short clips have no frame at 1s
                subprocess.run(["ffmpeg", "-v", "error", "-ss", ss, "-i", src, "-frames:v", "1",
                                "-vf", f"scale={SIZE}:-2", "-q:v", "6", "-y", dst],
                               timeout=60, capture_output=True)
                if os.path.exists(dst):
                    break
            return int(os.path.exists(dst))
        if ext in ("heic", "heif") and not HEIF:
            data = subprocess.run(["exiftool", "-b", "-ThumbnailImage", src],
                                  capture_output=True, timeout=30).stdout
            if not data:
                return 0
            im = Image.open(io.BytesIO(data))
        else:
            im = Image.open(src)
            im.draft("RGB", (SIZE * 2, SIZE * 2))  # fast JPEG downscale on decode
            im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        im.thumbnail((SIZE, SIZE))
        im.save(dst, "JPEG", quality=70, optimize=True)
        return 1
    except Exception:
        return 0


def main():
    os.makedirs(OUT, exist_ok=True)
    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    jobs = list(db.execute("SELECT path, kind, ext, key FROM files WHERE kind IN ('photo','screenshot','video') AND dup_of IS NULL"))
    ok = 0
    with ProcessPoolExecutor(max(2, (os.cpu_count() or 4) - 2)) as ex:
        for i, r in enumerate(ex.map(make, jobs, chunksize=32), 1):
            ok += r
            if i % 1000 == 0:
                print(f"{i}/{len(jobs)}", file=sys.stderr, flush=True)
    print(f"thumbnails ok: {ok}/{len(jobs)}", file=sys.stderr)


if __name__ == "__main__":
    main()
