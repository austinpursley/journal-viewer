"""Split Google Keep exports (Word/LibreOffice/markdown) into dated entries.

parse(path) -> (entries, undated_paragraphs)
  entry = {"day": "YYYY-MM-DD", "time": "HH:MM" | None, "label": heading text, "title": str | None,
           "paras": [...], "src": path}
Two layouts are understood:
  journal  a date line (5/30/2017, **12/16/2023**, "Journal September 29th, 2014 12:40a.m.") then
           time lines (12:24 am) each starting an entry;
  notes    a short title line with a date in it ('"idk 2" 10/15/15'), or a title line followed by
           a date line, starting an entry.
A date is only trusted when it has a year (2010-2024) and sits on a short line by itself or with a
title, never inside running text.
"""
import html, re, zipfile
from difflib import SequenceMatcher

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
R_MDY = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?![\d/])")
R_LONG = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)
R_TIME = re.compile(r"\b(\d{1,2}):(\d\d)\s*([ap])\.?\s*m\.?(?![a-z])", re.I)
R_TIME_LINE = re.compile(r"^\W*(\d{1,2}):(\d\d)\s*([ap])\.?\s*m\.?\W*$", re.I)


def paragraphs(path):
    low = path.lower()
    if low.endswith((".md", ".txt")):
        return open(path, encoding="utf-8", errors="replace").read().split("\n")
    z = zipfile.ZipFile(path)
    if low.endswith(".docx"):
        x = z.read("word/document.xml").decode("utf-8")
        out = []
        for p in re.findall(r"<w:p[ >].*?</w:p>|<w:p/>", x, re.S):
            p = p.replace("<w:tab/>", "\t").replace("<w:br/>", "\n")
            out.extend(html.unescape("".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p))).split("\n"))
        return out
    x = z.read("content.xml").decode("utf-8")
    body = x[x.find("<office:text"):]
    out = []
    for p in re.findall(r"<text:(?:p|h)\b[^>]*?(?:/>|>.*?</text:(?:p|h)>)", body, re.S):
        p = p.replace("<text:line-break/>", "\n").replace("<text:tab/>", "\t")
        p = re.sub(r'<text:s(?: text:c="(\d+)")?/>', lambda m: " " * int(m[1] or 1), p)
        out.extend(html.unescape(re.sub(r"<[^>]+>", "", p)).split("\n"))
    return out


def _year(y):
    y = int(y)
    return y + 2000 if y < 100 else y


def find_date(line):
    """A date in a header-like line -> (iso day, rest of line) or None."""
    s = line.strip().strip("*").strip()
    if not s or len(s) > 90:
        return None
    for rx, f in ((R_MDY, lambda m: (_year(m[3]), int(m[1]), int(m[2]))),
                  (R_LONG, lambda m: (int(m[3]), MONTHS[m[1].lower()[:3]], int(m[2])))):
        m = rx.search(s)
        if m:
            y, mo, d = f(m)
            if 2010 <= y <= 2024 and 1 <= mo <= 12 and 1 <= d <= 31:
                rest = (s[:m.start()] + " " + s[m.end():]).strip(" -–—,:()")
                return f"{y:04d}-{mo:02d}-{d:02d}", rest
    return None


def to24(h, m, ap):
    h = int(h) % 12 + (12 if ap.lower() == "p" else 0)
    return f"{h:02d}:{int(m):02d}"


def parse(path):
    paras = [p.rstrip() for p in paragraphs(path)]
    entries, undated = [], []
    day = None
    cur = None

    def new(day_, time_, label, title=None):
        nonlocal cur
        cur = {"day": day_, "time": time_, "label": label, "title": title, "paras": [], "src": path}
        entries.append(cur)

    for p in paras:
        s = p.strip()
        tl = R_TIME_LINE.match(s)
        if tl and day:
            new(day, to24(*tl.groups()), s.strip("* "))
            continue
        fd = find_date(s)
        if fd:
            day, rest = fd
            tm = R_TIME.search(rest)
            time_ = to24(*tm.groups()) if tm else None
            title = R_TIME.sub("", rest).strip(" -–—,:()\"'*") or None
            if title and title.lower() in ("journal", "journal/rant"):
                title = None
            if not title and cur and cur["paras"]:
                # a short title line just before a bare date line belongs to the new entry
                last = cur["paras"][-1].strip()
                if last and len(last) < 90 and not last.endswith((".", "?", "!", ":")) and not R_TIME_LINE.match(last):
                    cur["paras"].pop()
                    title = last.strip("*\" ")
            new(day, time_, s.strip("* "), title)
            continue
        if cur is None:
            if s:
                undated.append(p)
        else:
            cur["paras"].append(p)
    for e in entries:
        while e["paras"] and not e["paras"][-1].strip():
            e["paras"].pop()
        while e["paras"] and not e["paras"][0].strip():
            e["paras"].pop(0)
    return entries, undated


def norm(e):
    return re.sub(r"[^a-z0-9]+", "", " ".join(e["paras"]).lower())


def same(a, b):
    """Is entry b the same as entry a (exact, one contains the other, or a light edit at the same time)?"""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return na == nb and a["time"] == b["time"] and a["title"] == b["title"]
    if na == nb or (len(na) > 40 and na in nb) or (len(nb) > 40 and nb in na):
        return True
    if a["time"] == b["time"] and (a["time"] or a["title"] == b["title"]):
        return SequenceMatcher(None, na[:1500], nb[:1500], autojunk=False).ratio() > 0.8
    return False
