#!/usr/bin/env python3
"""Calendar stream: Google Calendar exports (.ics) -> event records.

Usage: python3 tools/import_calendar.py               # every export in account-data-stream/calendar/
       python3 tools/import_calendar.py <file.ics> …    # just these files

Reads the .ics files (never changes them) and writes index/streams/calendar.json in the shared
record format (tools/streams.py). merge_streams.py then decides which events are shown:
calendars hold plans, not facts, so this stream needs evidence that an event happened
(streams.json "needs_evidence"; the rule is streams.Evidence).

Exports are read oldest first; where two exports hold the same event (same UID), the newer copy
wins. Dropped here: cancelled events, events after today, Google's auto "[Important Dates]"
entries, and the same event entered twice (same title and start). Recurring series are kept once
(their first occurrence), not expanded.
"""
import hashlib, json, os, re, sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = ZoneInfo("America/New_York")


def unescape(s):
    return re.sub(r"\\([,;\\nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), s or "").strip()


def parse_ics(path):
    raw = open(path, encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
    raw = re.sub(r"\n[ \t]", "", raw)
    events = []
    for blk in re.findall(r"BEGIN:VEVENT\n(.*?)\nEND:VEVENT", raw, re.S):
        e = {}
        for ln in blk.split("\n"):
            if ":" not in ln:
                continue
            k, v = ln.split(":", 1)
            key, *params = k.split(";")
            if key in e:
                continue
            e[key] = v
            e[key + "_params"] = params
        events.append(e)
    return events


def when(e, key):
    """-> (local naive datetime, all_day) for DTSTART/DTEND."""
    v, params = e.get(key), e.get(key + "_params", [])
    if not v:
        return None, False
    if "VALUE=DATE" in params or re.fullmatch(r"\d{8}", v):
        return datetime.strptime(v[:8], "%Y%m%d"), True
    dt = datetime.strptime(v.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    tzid = next((p[5:] for p in params if p.startswith("TZID=")), None)
    if v.endswith("Z"):
        dt = dt.replace(tzinfo=timezone.utc).astimezone(LOCAL)
    elif tzid:
        try:
            dt = dt.replace(tzinfo=ZoneInfo(tzid)).astimezone(LOCAL)
        except Exception:
            pass
    return dt.replace(tzinfo=None), False


def load_events(paths):
    """Merge events from several .ics files (oldest first); a later file's copy of an event wins."""
    merged = {}
    for i, p in enumerate(paths):
        for e in parse_ics(p):
            ident = e.get("UID") and (e.get("UID"), e.get("RECURRENCE-ID", ""))
            merged[ident or ("anon", i, len(merged))] = e
    return list(merged.values())


def main():
    if len(sys.argv) > 1:
        paths = sys.argv[1:]
    else:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import streams
        ex = streams.exports("calendar")
        if not ex:
            sys.exit(f"no calendar exports in {streams.config()['root']}/calendar/ — is the drive mounted?")
        paths = [f for _, fs in ex for f in fs]
        print(f"calendar: {len(ex)} export(s), {len(paths)} file(s): " + ", ".join(d for d, _ in ex), file=sys.stderr)
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    raw = load_events(paths)
    out, stats, seen = {}, Counter(), {}
    for e in raw:
        title = unescape(e.get("SUMMARY", "")) or "(untitled event)"
        if (e.get("STATUS") or "").upper() == "CANCELLED":
            stats["cancelled"] += 1; continue
        if "[Important Dates]" in title:
            stats["important_dates"] += 1; continue
        st, all_day = when(e, "DTSTART")
        if not st:
            stats["no_date"] += 1; continue
        en, _ = when(e, "DTEND")
        if not en or en < st:
            en = st + (timedelta(days=1) if all_day else timedelta(hours=1))
        if st >= today:
            stats["future"] += 1; continue
        uid = e.get("UID", "") + e.get("RECURRENCE-ID", "") + e.get("DTSTART", "")
        # path doubles as the display name in the views: calendar/<id>/<title>
        safe = re.sub(r"\s+", " ", title.replace("/", "∕")).strip()[:90]
        key = "calendar/" + hashlib.sha1(uid.encode()).hexdigest()[:12] + "/" + safe
        # the same event often appears twice (e.g. a Meetup invite plus your own copy): keep one
        same = (re.sub(r"\W+", " ", title.lower()).strip(), st.strftime("%Y-%m-%dT%H:%M"))
        if key in out or same in seen:
            prev = seen.get(same)
            if prev and len(unescape(e.get("DESCRIPTION", ""))) + len(unescape(e.get("LOCATION", ""))) > \
                    len(out[prev]["text"]) + len(out[prev]["place"]):
                out[prev]["place"] = out[prev]["place"] or unescape(e.get("LOCATION", ""))[:200]
            stats["duplicate"] += 1; continue
        seen[same] = key

        stats["kept"] += 1
        desc = unescape(e.get("DESCRIPTION", ""))
        desc = re.sub(r"\n{3,}", "\n\n", desc)
        out[key] = {
            "id": key, "kind": "event", "title": title,
            "start": st.strftime("%Y-%m-%dT%H:%M") if not all_day else st.strftime("%Y-%m-%d"),
            "end": en.strftime("%Y-%m-%dT%H:%M") if not all_day else (en - timedelta(days=1)).strftime("%Y-%m-%d"),
            "allDay": all_day,
            "place": unescape(e.get("LOCATION", ""))[:200],
            "text": desc[:800],
            "meta": {"recurring": "RRULE" in e},
        }

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import streams
    n = streams.write_records("calendar", out.values(), sources=[os.path.relpath(p, streams.config()["root"]) if p.startswith(streams.config()["root"]) else p for p in paths], stats=stats)
    print(json.dumps(dict(stats, records=n)))


if __name__ == "__main__":
    main()
