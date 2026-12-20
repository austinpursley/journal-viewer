#!/usr/bin/env bash
# Build sources/: symlinks to everything that gets indexed. Nothing is copied.
#   - every top-level entry of the original journal drive (read-only use)
#   - the live Obsidian vault if one is set, linked as sources/obsidian-vault (read-only use)
#   - except account-data-stream/, which tools/update.py hands to each stream's importer
# Re-run after adding new top-level folders (e.g. a new year) to the drive.
set -euo pipefail
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
# JOURNAL and OBSIDIAN come from the environment, else from journal.conf (see journal.conf.example)
conf() { { [ -f "$PROJECT/journal.conf" ] && sed -n "s/^$1=//p" "$PROJECT/journal.conf" | tail -1 | sed -e 's/^"\(.*\)"$/\1/'; } || true; }
JOURNAL="${JOURNAL:-$(conf JOURNAL)}"
OBSIDIAN="${OBSIDIAN:-$(conf OBSIDIAN)}"
SRC="$PROJECT/sources"

[ -n "$JOURNAL" ] || { echo "set JOURNAL in journal.conf (see journal.conf.example)" >&2; exit 1; }
[ -d "$JOURNAL" ] || { echo "journal folder not found at $JOURNAL (drive not mounted?)" >&2; exit 1; }
mkdir -p "$SRC"
find "$SRC" -maxdepth 1 -type l -delete   # only removes our own links
for e in "$JOURNAL"/*; do
  case "$(basename "$e")" in
    account-data-stream) continue ;;   # raw account exports: read by their importers (streams.json), not indexed as files
  esac
  ln -s "$e" "$SRC/$(basename "$e")"
done
if [ -n "$OBSIDIAN" ]; then
  [ -d "$OBSIDIAN" ] || { echo "Obsidian vault not found at $OBSIDIAN" >&2; exit 1; }
  ln -s "$OBSIDIAN" "$SRC/obsidian-vault"
fi
ls "$SRC"
