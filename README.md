# Journal viewer

A local, read-only timeline over a personal archive: photos, videos, screenshots, voice memos,
notes and documents, kept in plain year folders on a drive. It indexes what is there, works out a
date for each file, and shows it all as a set of browser pages served from your own machine.

Nothing in the archive is moved or changed, and nothing leaves the computer.

## The views

- **Eras**: your life as a vertical timeline, each era as tall as it lasted and filled with its photos.
- **By week / By month**: a grid of every week or month you have files for, colored by era, darker
  where there is more. Click a box for its files.
- **On this day**: today's date across every year, one band per year. Arrow keys step through days.
- **Trips**: trips suggested from photo GPS, folder names and bursts of photos; you confirm them,
  and each gets a scrapbook page, day by day.
- **Review pages** (⚙ Tools): files that look out of place, trip suggestions, and so on.

Clicking a photo or video opens it in an in-page viewer. Search covers file names, note text and
voice memo transcripts.

## Setup

Needs Python 3.10+, `exiftool`, and for document previews `pdftotext`/`pdftoppm` (poppler) and
LibreOffice. Thumbnails need Pillow; voice memo transcripts need faster-whisper:

```bash
uv venv .venv && uv pip install --python .venv/bin/python pillow pillow-heif faster-whisper
```

Tell it where the archive is, then build and serve:

```bash
cp journal.conf.example journal.conf     # set JOURNAL=/path/to/your/archive
python3 tools/update.py                  # index, thumbnails, trip suggestions, health check
python3 tools/serve.py                   # http://localhost:8765/viewer/otd.html
```

The archive is expected to have one folder per year (`2019/`, `2020/`, ...), with anything inside.
Run `python3 tools/update.py` again whenever files are added; each step is incremental.

## How it is laid out

- `tools/`: `update.py` runs everything in order: `link_sources.sh` (symlinks to the archive),
  `build_index.py` (SQLite index + `viewer/data.js`), `build_docs.py` (text and first-page previews
  of Word/PDF/spreadsheets), `build_thumbs.py`, `flag_suspects.py`, `suggest_trips.py`, the stream
  importers, `check.py` (health check). `serve.py` is the local server; `transcribe.py`
  transcribes voice memos locally with Whisper.
- `viewer/`: the pages, plain HTML and JavaScript with no build step.
- `curation/`: your decisions, as small text files you can read and edit: eras (`eras.json`),
  confirmed trips (`trips.json`), files to hide or re-date (`review-decisions.tsv`), and the file
  registry. The ones here are empty starters, with example eras.
- `streams.json`: exports from online accounts (for example a Google Calendar `.ics`), read by an
  importer each and shown as records beside your files.
- Generated and not tracked: `sources/`, `index/`, `extracted/`, `transcripts/`, `viewer/thumbs/`,
  `viewer/*data.js`.

## How dates are chosen

EXIF capture date, then a date in the filename (`20200125_215458`, `2017.05.04`), then a note's
heading or front matter, then the folder name (`2017 Enchanted Rock`), then the file's modified
time when it agrees with its year folder. Anything that is not an exact day is marked with ≈.

## Moves and duplicates

Every file gets a content fingerprint and a stable key (`tools/fileids.py`). A file that is moved
or renamed keeps its key, so its thumbnail, transcript and your decisions follow it. Identical
copies in several folders are shown once; nothing is deleted.

## Notes

This was built for one person's archive, with Claude Code, and some of it shows: the one-time
converters (`website_to_journal.py`, `notes_to_journal.py`, `keep_split.py`) and their review pages
are specific to that archive, and `suggest_trips.py` has a hardcoded list of home regions
(`HOME_REGIONS`) you would change.
