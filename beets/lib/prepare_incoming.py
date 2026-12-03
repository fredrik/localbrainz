"""prepare-incoming: take stock of a directory of new releases that beets has
not seen yet and write the manifest for `import --dataset incoming`.

One subdirectory is one release, and it is used where it is: nothing is
copied, the directory is mounted read-only, and this command can be repeated
at any time while files are still arriving.

A release directory may contain an `origin.yaml` sidecar file that lists the
edition (label, catalogue number, year, media) and the expected files with
their sizes. It serves two purposes here: it tells whether the release is
completely there, and it is the reference `report` compares beets' choice
with. A release without one counts as complete once none of its files has
been modified for a while.
"""

from __future__ import annotations

import argparse
import html
import os
import time
from collections import Counter

import yaml

import common
import manifest
from common import say

INCOMING_FORMAT = 1
DATASET_DIR = os.path.join(common.DATA, "incoming")

# origin.yaml key -> key in the manifest's "origin" object.
ORIGIN_FIELDS = {
    "Artist": "artist",
    "Name": "album",
    "Release type": "release_type",
    "Record label": "label",
    "Catalog number": "catalognum",
    "Edition": "edition",
    "Edition year": "edition_year",
    "Original year": "original_year",
    "Media": "media",
    "Format": "format",
    "Encoding": "encoding",
}
NULLS = ("", "~", "null", "none")


class OriginError(Exception):
    pass


def _value(raw) -> str | None:
    if raw is None or isinstance(raw, (list, dict)):
        return None
    text = html.unescape(str(raw)).strip()
    return None if text.lower() in NULLS else text


def _year(raw) -> int | None:
    text = _value(raw)
    return int(text) if text and text.isdigit() and int(text) > 0 else None


def load_origin(path: str) -> tuple[dict, list[tuple[str, int]]]:
    """(edition fields, [(relative file name, size)]) from an origin.yaml.

    Raises OriginError if the file cannot be trusted, which includes a file
    that is only partly there."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            # BaseLoader keeps every scalar a string: an album called "1989",
            # "Yes" or "2015-01-01" must not turn into a number, bool or date.
            data = yaml.load(fh, Loader=yaml.BaseLoader)
    except (OSError, yaml.YAMLError) as exc:
        raise OriginError(f"cannot be parsed ({type(exc).__name__})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("Files"), list):
        raise OriginError("has no file list")
    files = []
    for item in data["Files"]:
        try:
            files.append((html.unescape(str(item["Name"])), int(str(item["Size"]))))
        except (TypeError, KeyError, ValueError) as exc:
            raise OriginError("has a malformed file list") from exc
    count = _value(data.get("File count"))
    if count is not None and count.isdigit() and int(count) != len(files):
        raise OriginError(f"lists {len(files)} files but announces {count}")
    origin = {key: _value(data.get(field)) for field, key in ORIGIN_FIELDS.items()}
    origin["edition_year"] = _year(data.get("Edition year"))
    origin["original_year"] = _year(data.get("Original year"))
    return origin, files


def files_on_disk(release_dir: str) -> dict[str, os.stat_result]:
    """{path relative to the release directory: stat} for every regular file."""
    found = {}
    for dirpath, dirnames, names in os.walk(release_dir):
        dirnames.sort()
        for name in names:
            path = os.path.join(dirpath, name)
            try:
                st = os.stat(path)
            except OSError:
                continue  # vanished between listing and stat
            if os.path.isfile(path):
                found[os.path.relpath(path, release_dir)] = st
    return found


def inspect_release(name: str, settle: float, now: float) -> dict:
    """Manifest entry for one release directory."""
    release_dir = os.path.join(common.INCOMING, name)
    disk = files_on_disk(release_dir)
    audio = sorted(rel for rel in disk if common.is_audio(rel))
    fresh = [rel for rel, st in disk.items() if now - st.st_mtime < settle]
    entry: dict = {
        "path": name,
        "state": None,
        "complete": False,
        "completeness": "mtime",
        "problems": [],
        "notes": [],
        "origin": None,
        "audio_present": len(audio),
        "audio_bytes": sum(disk[rel].st_size for rel in audio),
        "audio_dirs": sorted({os.path.dirname(rel) for rel in audio}),
    }
    problems, notes = entry["problems"], entry["notes"]

    origin_path = os.path.join(release_dir, "origin.yaml")
    listed: list[tuple[str, int]] | None = None
    if "origin.yaml" in disk:
        try:
            entry["origin"], listed = load_origin(origin_path)
            entry["completeness"] = "origin"
        except OriginError as exc:
            if "origin.yaml" in fresh:
                problems.append(f"origin.yaml {exc}; it was written moments ago")
            else:
                notes.append(f"origin.yaml {exc}; judged by file age instead")
    else:
        notes.append("no origin.yaml; judged by file age")

    if listed is not None:
        listed_audio = [(rel, size) for rel, size in listed if common.is_audio(rel)]
        entry["listed_files"], entry["listed_audio"] = len(listed), len(listed_audio)
        missing = [rel for rel, _ in listed_audio if rel not in disk]
        short = [rel for rel, size in listed_audio if rel in disk and disk[rel].st_size < size]
        longer = [rel for rel, size in listed_audio if rel in disk and disk[rel].st_size > size]
        if missing:
            problems.append(f"{len(missing)} of {len(listed_audio)} audio files are not there yet")
        if short:
            problems.append(f"{len(short)} audio files are shorter than listed "
                            f"(still arriving, or cut off): {short[0]}")
        if longer:
            notes.append(f"{len(longer)} audio files are larger than listed")
        # Files that are not audio do not decide anything: beets does not read
        # them, and their listed sizes turned out not to be reliable.
        other = [(rel, size) for rel, size in listed if not common.is_audio(rel)]
        other_missing = sum(1 for rel, _ in other if rel not in disk)
        other_differ = sum(1 for rel, size in other if rel in disk and disk[rel].st_size != size)
        if other_missing:
            notes.append(f"{other_missing} listed files that are not audio are missing")
        if other_differ:
            notes.append(f"{other_differ} files that are not audio differ in size from the list")
        names = {rel for rel, _ in listed}
        unlisted = [rel for rel in audio if rel not in names]
        if unlisted:
            notes.append(f"{len(unlisted)} audio files are not in origin.yaml's list")
            if any(rel in fresh for rel in unlisted):
                problems.append("an audio file that is not in the list was modified moments ago")
    elif not problems and fresh:
        problems.append(f"{len(fresh)} files were modified in the last "
                        f"{settle / 60:g} minutes")

    if not audio:
        entry["state"] = "no_audio"
    elif problems:
        entry["state"] = "incomplete"
    else:
        entry["state"], entry["complete"] = "complete", True
    return entry


def read_tags(entry: dict) -> dict:
    """Add the tags as they are (through beets' reader) to a complete entry."""
    from mediafile import MediaFile

    release_dir = os.path.join(common.INCOMING, entry["path"])
    tracks, unreadable = [], []
    for dirpath, dirnames, names in os.walk(release_dir):
        dirnames.sort()
        for name in sorted(names):
            if not common.is_audio(name):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, release_dir)
            try:
                st = os.stat(path)
                track = manifest.read_track(path, MediaFile(path))
            except Exception as exc:  # mediafile.UnreadableFileError and friends
                unreadable.append(f"{rel}: {type(exc).__name__}")
                continue
            track.update(file=rel, src_size=st.st_size, src_mtime_ns=st.st_mtime_ns)
            tracks.append(track)
    tagged = manifest.album_entry(entry["path"], tracks)
    tagged.update(entry)
    tagged["formats"] = dict(Counter(t["format"] or "?" for t in tracks))
    tagged["tags_have_mbids"] = any(t["mb_albumid"] or t["mb_trackid"] for t in tracks)
    tagged["tag_albums"] = len({(t["albumartist"] or t["artist"], t["album"]) for t in tracks})
    if unreadable:
        tagged["notes"] = tagged["notes"] + [f"{len(unreadable)} audio files cannot be read: "
                                             f"{unreadable[0]}"]
    return tagged


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="harness prepare-incoming",
                                 description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", metavar="DIR",
                    help="directory with one release per subdirectory (default: "
                         "BEETS_HARNESS_INCOMING)")
    ap.add_argument("--settle-minutes", type=float, default=10.0, metavar="N",
                    help="a release without origin.yaml is complete when none of its files "
                         "was modified in the last N minutes (default: 10)")
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    if not os.path.isdir(common.INCOMING):
        common.die("the incoming directory is not mounted; start this through beets/harness")
    names = sorted(e.name for e in os.scandir(common.INCOMING)
                   if e.is_dir() and not e.name.startswith("."))
    loose = sum(1 for e in os.scandir(common.INCOMING) if e.is_file() and common.is_audio(e.name))
    now = time.time()
    entries = []
    for name in names:
        entry = inspect_release(name, args.settle_minutes * 60, now)
        entries.append(read_tags(entry) if entry["complete"] else entry)

    os.makedirs(DATASET_DIR, exist_ok=True)
    common.write_jsonl(common.manifest_path("incoming"), entries)
    states = Counter(e["state"] for e in entries)
    complete = [e for e in entries if e["complete"]]
    formats: Counter = Counter()
    for e in complete:
        formats.update(e["formats"])
    summary = {
        "dataset": "incoming",
        "incoming_format": INCOMING_FORMAT,
        "source": os.environ.get("HARNESS_HOST_INCOMING"),
        "scanned": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "settle_minutes": args.settle_minutes,
        "releases": len(entries),
        "complete": states["complete"],
        "incomplete": states["incomplete"],
        "no_audio": states["no_audio"],
        "judged_by_origin": sum(1 for e in entries if e["completeness"] == "origin"),
        "judged_by_file_age": sum(1 for e in entries if e["completeness"] == "mtime"),
        "loose_audio_files_ignored": loose,
        "complete_tracks": sum(e["track_count"] for e in complete),
        "complete_audio_bytes": sum(e["audio_bytes"] for e in complete),
        "complete_formats": dict(formats),
        "complete_in_several_directories": sum(1 for e in complete if len(e["audio_dirs"]) > 1),
        "complete_with_musicbrainz_ids_in_tags": sum(1 for e in complete if e["tags_have_mbids"]),
        "complete_with_release_id_on_every_track": sum(1 for e in complete if e["has_ground_truth"]),
        "complete_with_notes": sum(1 for e in complete if e["notes"]),
        "seconds": round(time.monotonic() - t0, 1),
        "not_complete": [{"path": e["path"], "state": e["state"], "problems": e["problems"]}
                         for e in entries if not e["complete"]],
    }
    common.write_json(common.summary_path("incoming"), summary)

    say(f"prepare-incoming: {len(entries)} release directories in "
        f"{summary['source'] or common.INCOMING}: {states['complete']} complete, "
        f"{states['incomplete']} incomplete, {states['no_audio']} without audio yet")
    say(f"prepare-incoming: complete releases: {summary['complete_tracks']} tracks, "
        f"{common.human_bytes(summary['complete_audio_bytes'])}, formats "
        f"{', '.join(f'{k} {v}' for k, v in formats.most_common()) or 'none'}; "
        f"{summary['complete_in_several_directories']} span several directories, "
        f"{summary['complete_with_musicbrainz_ids_in_tags']} carry MusicBrainz IDs in their tags")
    say(f"prepare-incoming: completeness judged by origin.yaml for "
        f"{summary['judged_by_origin']}, by file age for {summary['judged_by_file_age']}"
        + (f"; {loose} audio files directly in the directory were ignored" if loose else ""))
    incomplete = [item for item in summary["not_complete"] if item["state"] == "incomplete"]
    for item in incomplete[:8]:
        say(f"  incomplete: {item['path']}: {'; '.join(item['problems'])}")
    if len(incomplete) > 8:
        say(f"  ... and {len(incomplete) - 8} more (see "
            f"{common.host_path(common.summary_path('incoming'))})")
    say(f"prepare-incoming: manifest {common.host_path(common.manifest_path('incoming'))} "
        f"({common.human_seconds(summary['seconds'])})")
    return 0
