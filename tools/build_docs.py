#!/usr/bin/env python3
"""Text + first-page previews for documents (Word, ODT, PDF, spreadsheets, slides, CSV).

Office files are converted to PDF in a temporary folder with LibreOffice (headless, its own
throwaway profile), then:
  extracted/<id>.txt          plain text (for snippets and full-text search)
  viewer/thumbs/<id>.jpg      240px image of the first page
PDFs with no text layer (scans) are OCR'd with ocrmypdf if it's installed; only the text is kept.
Originals are only read. Incremental: documents already done are skipped.

Usage: python3 tools/build_docs.py     (then python3 tools/build_index.py)
"""
import hashlib, os, shutil, sqlite3, subprocess, sys, tempfile

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT, "sources")
TXT = os.path.join(PROJECT, "extracted")
THUMBS = os.path.join(PROJECT, "viewer", "thumbs")
OFFICE = {"docx", "doc", "odt", "rtf", "xlsx", "xls", "ods", "pptx", "ppt", "odp"}


KEYS = {}   # path -> registry key, from the index (tools/fileids.py); filled in main()


def tid(path):
    return KEYS.get(path) or hashlib.sha1(path.encode()).hexdigest()[:16]


def pdf_outputs(pdf, i):
    subprocess.run(["pdftotext", "-layout", "-l", "40", pdf, os.path.join(TXT, i + ".txt")],
                   capture_output=True, timeout=120)
    base = os.path.join(TXT, i + "_page")
    subprocess.run(["pdftoppm", "-jpeg", "-jpegopt", "quality=70", "-f", "1", "-l", "1",
                    "-scale-to", "240", "-singlefile", pdf, base], capture_output=True, timeout=120)
    if os.path.exists(base + ".jpg"):
        os.makedirs(THUMBS, exist_ok=True)
        os.replace(base + ".jpg", os.path.join(THUMBS, i + ".jpg"))


def ocr_scans(rows):
    """PDFs with no text layer (scans, photos of paper): OCR with ocrmypdf into extracted/<id>.txt.
    The OCR'd PDF goes to a temp folder and is thrown away; only the text is kept."""
    if not shutil.which("ocrmypdf"):
        return
    todo = []
    for p, e in rows:
        i = tid(p)
        txt = os.path.join(TXT, i + ".txt")
        if e == "pdf" and os.path.getsize(txt) < 50 and not os.path.exists(os.path.join(TXT, i + ".ocr")):
            todo.append((p, i))
    if not todo:
        return
    print(f"OCR: {len(todo)} scanned PDFs", file=sys.stderr, flush=True)
    tmp = tempfile.mkdtemp(prefix="journal-ocr-")
    try:
        for n, (p, i) in enumerate(todo, 1):
            side = os.path.join(tmp, i + ".txt")
            r = subprocess.run(["ocrmypdf", "-q", "-l", "eng", "--skip-text", "--rotate-pages", "--jobs", "4",
                                "--sidecar", side, "--output-type", "pdf",
                                os.path.join(SRC, p), os.path.join(tmp, i + ".pdf")],
                               capture_output=True, text=True, timeout=1800)
            text = open(side, encoding="utf-8", errors="replace").read() if os.path.exists(side) else ""
            text = text.replace("[OCR skipped on page(s)", "").strip()
            if text:
                with open(os.path.join(TXT, i + ".txt"), "w") as f:
                    f.write(text)
            open(os.path.join(TXT, i + ".ocr"), "w").close()  # don't retry
            print(f"  [{n}/{len(todo)}] {len(text.split()):5d} words  {p}"
                  + (f"  (ocrmypdf exit {r.returncode})" if r.returncode else ""), file=sys.stderr, flush=True)
            for f in (side, os.path.join(tmp, i + ".pdf")):
                if os.path.exists(f):
                    os.remove(f)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    os.makedirs(TXT, exist_ok=True)
    db = sqlite3.connect(os.path.join(PROJECT, "index", "journal.db"))
    KEYS.update(db.execute("SELECT path, key FROM files WHERE key IS NOT NULL"))
    rows = list(db.execute("SELECT path, ext FROM files WHERE kind IN ('note','doc') AND NOT hidden "
                           "AND dup_of IS NULL AND ext NOT IN ('md','txt')"))
    todo = [(p, e) for p, e in rows if not os.path.exists(os.path.join(TXT, tid(p) + ".txt"))]
    print(f"{len(rows)} documents, {len(todo)} to process", file=sys.stderr)

    tmp = tempfile.mkdtemp(prefix="journal-docs-")
    profile = "file://" + os.path.join(tmp, "lo-profile")
    office = [(p, e) for p, e in todo if e in OFFICE]
    try:
        # LibreOffice converts in batches; feed it copies with safe names so outputs map back
        for start in range(0, len(office), 20):
            batch = office[start:start + 20]
            work = os.path.join(tmp, "in")
            os.makedirs(work, exist_ok=True)
            names = []
            for p, e in batch:
                n = f"{tid(p)}.{e}"
                shutil.copyfile(os.path.join(SRC, p), os.path.join(work, n))
                names.append(n)
            subprocess.run(["soffice", f"-env:UserInstallation={profile}", "--headless", "--norestore",
                            "--convert-to", "pdf", "--outdir", os.path.join(tmp, "out")]
                           + [os.path.join(work, n) for n in names], capture_output=True, timeout=900)
            for n in names:
                i = n.split(".")[0]
                pdf = os.path.join(tmp, "out", i + ".pdf")
                if os.path.exists(pdf):
                    pdf_outputs(pdf, i)
                    os.remove(pdf)
                else:
                    open(os.path.join(TXT, i + ".txt"), "w").close()  # mark as tried
                os.remove(os.path.join(work, n))
            print(f"office {min(start + 20, len(office))}/{len(office)}", file=sys.stderr, flush=True)
        for p, e in todo:
            i = tid(p)
            if e == "pdf":
                pdf_outputs(os.path.join(SRC, p), i)
            elif e in ("csv", "tsv"):
                with open(os.path.join(SRC, p), encoding="utf-8", errors="replace") as f:
                    text = f.read(200_000)
                with open(os.path.join(TXT, i + ".txt"), "w") as f:
                    f.write(text)
            if not os.path.exists(os.path.join(TXT, i + ".txt")):
                open(os.path.join(TXT, i + ".txt"), "w").close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ocr_scans(rows)
    done = [p for p, _ in rows if os.path.getsize(os.path.join(TXT, tid(p) + ".txt")) > 0]
    pages = [p for p, _ in rows if os.path.exists(os.path.join(THUMBS, tid(p) + ".jpg"))]
    print(f"text for {len(done)}/{len(rows)}, page previews for {len(pages)}/{len(rows)}", file=sys.stderr)


if __name__ == "__main__":
    main()
