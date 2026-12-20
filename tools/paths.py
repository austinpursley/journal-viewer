"""Where the journal lives.

Set JOURNAL (the folder of year folders) and, optionally, OBSIDIAN (a live notes vault) in
journal.conf at the project root (copy journal.conf.example), one KEY=VALUE per line.
Environment variables of the same names win over the file.
"""
import os

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _conf():
    out = {}
    try:
        with open(os.path.join(PROJECT, "journal.conf"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return out


def get(name, default=""):
    return os.environ.get(name) or _conf().get(name) or default


JOURNAL = get("JOURNAL")
OBSIDIAN = get("OBSIDIAN")
