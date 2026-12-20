#!/usr/bin/env python3
"""One-time consolidation of the personal website's content into the journal.

Reads the website copy in account-data-stream/website/<date>/ (never the live site project) and
the older squawk export (account-data-stream/squawk/), and writes NEW files into the journal's
year folders. Never overwrites or changes an existing file.

  python3 tools/website_to_journal.py squawks [--dry-run]
      one markdown file per squawk: <year>/text/squawks/YYYY-MM-DD_HH-MM_squawk.md
      (both sources merged by squawk id; the website's copy wins where both have one)

  python3 tools/website_to_journal.py posts [--dry-run]
      each project write-up (projects/_posts, drafts included) as
      <year>/text/projects/<date>_<slug>/<date>_<slug>.md plus the images/files it uses; site links
      rewritten to the local files; post images that look like a journal photo are listed in
      curation/visual-duplicates.tsv so the timeline shows your original once
  python3 tools/website_to_journal.py plan
      match each scroll image to the closest journal photo (visual fingerprint + timestamp):
      index/website-scroll-plan.tsv, and the review page viewer/review-website.html
  python3 tools/website_to_journal.py apply [--dry-run]
      copy every scroll image to add (matcher's "copy" + your "Add to journal" answers) into
      <year>/pics/website/YYYY-MM-DD_HH-MM_website.<ext>; refuses while reviews are unanswered
"""
import csv, glob, html, os, re, sys
import paths

J = paths.JOURNAL
A = os.path.join(J, "account-data-stream")


def site_dir():
    return sorted(glob.glob(os.path.join(A, "website", "*")))[-1]


def md_text(s):
    s = re.sub(r'<a\b[^>]*href="([^"]*)"[^>]*>(.*?)</a>', lambda m: f"[{m[2]}]({m[1]})", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def squawks():
    out = {}
    for p in sorted(glob.glob(os.path.join(A, "squawk", "*", "data.csv"))):
        for text, stamp, sid in csv.reader(open(p, encoding="utf-8", errors="replace")):
            out[sid] = {"id": sid, "stamp": stamp, "text": text, "source": os.path.relpath(p, J)}
    p = os.path.join(site_dir(), "content", "data.csv")
    for when, kind, fname, text in csv.reader(open(p, encoding="utf-8")):
        if kind != "text":
            continue
        sid = fname.rsplit(".", 1)[0]
        out[sid] = {"id": sid, "stamp": sid.split("_")[-1], "text": text, "source": os.path.relpath(p, J)}
    return sorted(out.values(), key=lambda r: r["stamp"])


def write_squawks(dry):
    made = skipped = 0
    for r in squawks():
        s = r["stamp"]
        y, mo, d, hh, mm = s[:4], s[4:6], s[6:8], s[8:10], s[10:12]
        dest = os.path.join(J, y, "text", "squawks", f"{y}-{mo}-{d}_{hh}-{mm}_squawk.md")
        if os.path.exists(dest):
            skipped += 1
            continue
        body = (f"---\ndate: {y}-{mo}-{d}T{hh}:{mm}\nkind: squawk\nsquawk_id: {r['id']}\n"
                f"source: {r['source']}\n---\n\n{md_text(r['text'])}\n")
        if dry:
            print(dest, "|", md_text(r["text"])[:70])
        else:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "x", encoding="utf-8") as f:
                f.write(body)
        made += 1
    print(f"{'would write' if dry else 'wrote'} {made} squawk file(s), {skipped} already there", file=sys.stderr)


# ---- scroll images: match against journal photos --------------------------------------------
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HASHES = os.path.join(PROJECT, "index", "imghash.json")
PLAN = os.path.join(PROJECT, "index", "website-scroll-plan.tsv")
DECISIONS = os.path.join(PROJECT, "curation", "website-scroll-decisions.tsv")   # your review answers
REVIEW_JS = os.path.join(PROJECT, "viewer", "website-review-data.js")
THUMBS = os.path.join(PROJECT, "viewer", "thumbs", "website")


def dhash(img, n=16):
    """Difference hash: n*n bits, survives resizing and recompression."""
    from PIL import Image
    g = img.convert("L").resize((n + 1, n), Image.LANCZOS)
    px = list(g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata())
    bits = 0
    for r in range(n):
        row = px[r * (n + 1):(r + 1) * (n + 1)]
        for c in range(n):
            bits = bits << 1 | (row[c] > row[c + 1])
    return bits


def ham(a, b):
    return bin(a ^ b).count("1")


def journal_hashes():
    """dHash of every journal photo/screenshot thumbnail, cached by registry key."""
    import json, sqlite3
    from PIL import Image
    cache = json.load(open(HASHES)) if os.path.exists(HASHES) else {}
    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    rows = db.execute("SELECT key, path, date FROM files WHERE kind IN ('photo','screenshot','other') "
                      "AND dup_of IS NULL AND key IS NOT NULL").fetchall()
    out, new = [], 0
    for key, path, date in rows:
        t = os.path.join(PROJECT, "viewer", "thumbs", key + ".jpg")
        if key not in cache:
            if not os.path.exists(t):
                continue
            try:
                cache[key] = format(dhash(Image.open(t)), "x")
                new += 1
            except Exception:
                continue
        out.append((key, path, date or "", int(cache[key], 16)))
    if new:
        json.dump(cache, open(HASHES + ".tmp", "w")); os.replace(HASHES + ".tmp", HASHES)
    return out


def apply(dry):
    import shutil
    plan = list(csv.DictReader(open(PLAN, encoding="utf-8"), delimiter="\t"))
    dec = {}
    if os.path.exists(DECISIONS):
        dec = {r["image"]: r["decision"] for r in csv.DictReader(open(DECISIONS, encoding="utf-8"), delimiter="\t")}
    open_ = [p["image"] for p in plan if p["action"] == "review" and p["image"] not in dec]
    if open_:
        sys.exit(f"{len(open_)} image(s) still need an answer on the review page (Tools → Review website images)")
    site = site_dir()
    made = skipped = 0
    for p in plan:
        d = dec.get(p["image"]) or {"match": "same", "copy": "keep"}.get(p["action"])
        if d != "keep":
            continue
        if not p["date"]:
            print("no date, not copied:", p["image"], file=sys.stderr); continue
        ext = p["image"].rsplit(".", 1)[-1].lower()
        stem = p["date"].replace("T", "_").replace(":", "-") + "_website"
        dest = os.path.join(J, p["date"][:4], "pics", "website", f"{stem}.{ext}")
        n = 2
        while os.path.exists(dest):
            if os.path.getsize(dest) == os.path.getsize(os.path.join(site, "content", "images", p["image"])):
                dest = None; break
            dest = os.path.join(J, p["date"][:4], "pics", "website", f"{stem}-{n}.{ext}"); n += 1
        if not dest:
            skipped += 1; continue
        if dry:
            print(p["image"], "->", dest)
        else:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(site, "content", "images", p["image"]), dest)
        made += 1
    print(f"{'would copy' if dry else 'copied'} {made} image(s), {skipped} already there", file=sys.stderr)


SITE_URL = paths.get("SITE_URL", "https://example.com")   # the website's address, for rewriting its own links
VISUAL_DUPS = os.path.join(PROJECT, "curation", "visual-duplicates.tsv")


def posts(dry):
    import shutil
    from PIL import Image, ImageOps
    try:
        import pillow_heif; pillow_heif.register_heif_opener()
    except ImportError:
        pass
    S = site_dir()
    srcs = sorted(glob.glob(os.path.join(S, "projects", "_posts", "*.md")))
    drafts = sorted(glob.glob(os.path.join(S, "projects", "_posts", "_drafts", "*.md"))) + \
        sorted(glob.glob(os.path.join(S, "_drafts", "*.md")))
    info = {}
    for p in srcs + drafts:
        m = re.search(r"(\d{4})-(\d\d)-(\d\d)-(.+)\.md$", os.path.basename(p))
        stem = f"{m[1]}-{m[2]}-{m[3]}_{m[4]}"
        info[os.path.basename(p)[:-3].replace("draft-", "")] = {
            "src": p, "date": f"{m[1]}-{m[2]}-{m[3]}", "draft": p in drafts,
            "dir": os.path.join(m[1], "text", "projects", stem), "file": stem + ".md"}
    J_ = None
    vis = []
    made = files = 0
    for slug, it in info.items():
        text = open(it["src"], encoding="utf-8").read()
        dest_dir = os.path.join(J, it["dir"])
        assets = {}

        def asset(m):
            name = m[2]
            for c in (os.path.join(S, "assets", "images", name), os.path.join(S, "assets", name)):
                if os.path.isfile(c):
                    assets[os.path.basename(name)] = c
                    return m[1] + os.path.basename(name)
            return m[1] + SITE_URL + "/assets/" + name

        def post_url(m):
            t = info.get(m[1].split("/")[-1])
            if not t:
                return SITE_URL + "/projects/"
            return os.path.relpath(os.path.join(J, t["dir"], t["file"]), dest_dir)

        body = re.sub(r"\{%\s*post_url\s+([^\s%]+)\s*%\}", post_url, text)
        body = re.sub(r"""(\(|["'])/assets/(?:images/)?([^)"'\s]+)""", lambda m: asset((None, m[1], m[2])), body)
        body = re.sub(r"""(\(|["'])\.\./content/""", lambda m: m[1] + SITE_URL + "/content/", body)
        fm = re.match(r"---\n(.*?)\n---\n", body, re.S)
        meta = fm[1] if fm else ""
        tn = re.search(r"^thumbnail:\s*(\S+)", meta, re.M)
        if tn:
            asset((None, "", tn[1]))
        extra = (f"date: {it['date']}\nkind: project write-up\n" + ("draft: true\n" if it["draft"] else "") +
                 f"source: {os.path.relpath(it['src'], J)}\n")
        body = ("---\n" + extra + meta + "\n---\n" + body[fm.end():]) if fm else ("---\n" + extra + "---\n\n" + body)
        target = os.path.join(dest_dir, it["file"])
        if os.path.exists(target):
            continue
        made += 1
        if dry:
            print(target, len(assets), "files"); continue
        os.makedirs(dest_dir, exist_ok=True)
        with open(target, "x", encoding="utf-8") as f:
            f.write(body)
        for name, src in assets.items():
            d = os.path.join(dest_dir, name)
            if not os.path.exists(d):
                shutil.copy2(src, d); files += 1
            if re.search(r"\.(jpe?g|png|webp|gif)$", name, re.I) and not name.lower().endswith(".gif"):
                J_ = J_ or journal_hashes()
                try:
                    h = dhash(ImageOps.exif_transpose(Image.open(src)))
                except Exception:
                    continue
                b = min(J_, key=lambda j: ham(h, j[3]))
                if ham(h, b[3]) <= 10 and "/text/projects/" not in b[1]:
                    vis.append((os.path.relpath(d, J), b[1]))
    if not dry and vis:
        have = []
        if os.path.exists(VISUAL_DUPS):
            have = [tuple(l.rstrip("\n").split("\t")) for l in list(open(VISUAL_DUPS, encoding="utf-8"))[1:]]
        allv = sorted(set(have) | set(vis))
        with open(VISUAL_DUPS, "w", encoding="utf-8") as f:
            f.write("copy\toriginal\n" + "".join(f"{c}\t{o}\n" for c, o in allv))
    print(f"{'would write' if dry else 'wrote'} {made} post(s), {files} attached file(s); "
          f"{len(vis)} post image(s) are copies of journal photos", file=sys.stderr)


def colour_diff(img, key):
    """Mean per-channel difference (0-255) of 4x4 colour grids: high = recoloured/edited."""
    from PIL import Image
    def grid(im):
        g = im.convert("RGB").resize((4, 4), Image.BOX)
        return list(g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata())
    b = Image.open(os.path.join(PROJECT, "viewer", "thumbs", key + ".jpg"))
    return sum(abs(p - q) for u, v in zip(grid(img), grid(b)) for p, q in zip(u, v)) / 48


def scroll_plan():
    from PIL import Image, ImageOps
    from datetime import datetime
    site = site_dir()
    J_ = journal_hashes()
    items = []
    for when, kind, fname, text in csv.reader(open(os.path.join(site, "content", "data.csv"), encoding="utf-8")):
        if kind != "image":
            continue
        src = os.path.join(site, "content", "images", fname)
        st = re.match(r"(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)", fname)
        iso = f"{st[1]}-{st[2]}-{st[3]}T{st[4]}:{st[5]}" if st else ""
        try:
            a_img = ImageOps.exif_transpose(Image.open(src))
            h = dhash(a_img)
            os.makedirs(THUMBS, exist_ok=True)
            tp = os.path.join(THUMBS, fname.rsplit(".", 1)[0] + ".jpg")
            if not os.path.exists(tp):
                t = a_img.convert("RGB"); t.thumbnail((480, 480)); t.save(tp, quality=82)
        except Exception as e:
            items.append((fname, iso, "error", "", "", "", str(e))); continue
        best = min(J_, key=lambda j: ham(h, j[3]))
        d = ham(h, best[3])
        dt = ""
        if iso and best[2][:16]:
            try:
                dt = abs((datetime.fromisoformat(iso) - datetime.fromisoformat(best[2][:16])).total_seconds()) / 3600
            except ValueError:
                pass
        same_time = dt != "" and dt <= 0.1
        note = ""
        if d <= 20 or (same_time and d <= 80):
            action = "match"
            cd = colour_diff(a_img, best[0])
            if cd >= 10:      # same picture, but colours changed: maybe an edited version
                action, note = "review", f"edited? colour difference {cd:.0f}"
        elif d <= 60 or (d <= 80 and dt == ""):
            action, note = "review", "looks similar"
        else:
            action = "copy"
        items.append((fname, iso, action, best[1], str(d), f"{dt:.1f}" if dt != "" else "", note))
    with open(PLAN, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["image", "date", "action", "closest_journal_file", "hash_distance", "hours_apart", "note"])
        w.writerows(items)
    import json
    keys = {j[1]: j[0] for j in J_}
    rev = [{"image": i[0], "thumb": i[0].rsplit(".", 1)[0] + ".jpg", "date": i[1], "action": i[2],
            "match": i[3], "matchKey": keys.get(i[3]), "dist": i[4], "hours": i[5], "note": i[6]} for i in items]
    with open(REVIEW_JS, "w", encoding="utf-8") as f:
        f.write("window.WEBSITE_PLAN = " + json.dumps(rev, ensure_ascii=False) + ";\n")
    from collections import Counter
    print(Counter(i[2] for i in items), file=sys.stderr)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plan":
        scroll_plan()
    elif cmd == "posts":
        posts("--dry-run" in sys.argv)
    elif cmd == "apply":
        apply("--dry-run" in sys.argv)
    elif cmd == "squawks":
        write_squawks("--dry-run" in sys.argv)
    else:
        print(__doc__)
