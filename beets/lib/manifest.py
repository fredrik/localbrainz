"""Ground-truth manifest entries for a dataset.

Tags are read with beets' own tag reader (mediafile), so the manifest holds
exactly the values beets will see when it imports the same files.

One JSON object per album directory, written as JSON Lines to
/data/<dataset>/manifest.jsonl. See README.md ("Manifest format").
"""

from __future__ import annotations

import re

from mediafile import MediaFile

from common import plurality

MBID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

# mediafile fields that carry a MusicBrainz or AcoustID identifier. Used to
# check that a `noids` file really has none left.
ID_FIELDS = (
    "mb_albumid", "mb_releasegroupid", "mb_trackid", "mb_releasetrackid",
    "mb_artistid", "mb_albumartistid", "mb_workid", "mb_artistids",
    "mb_albumartistids", "acoustid_id", "acoustid_fingerprint",
)


def mbid(value) -> str | None:
    """A normalised MBID, or None when the tag is empty or not an MBID."""
    if not value:
        return None
    m = MBID_RE.search(str(value).lower())
    return m.group(0) if m else None


def _text(value) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def read_track(path: str, mf: MediaFile | None = None) -> dict:
    """Per-track facts from the file at `path`, as mediafile reports them."""
    mf = mf or MediaFile(path)
    return {
        "title": _text(mf.title),
        "artist": _text(mf.artist),
        "albumartist": _text(mf.albumartist),
        "album": _text(mf.album),
        "disc": mf.disc or None,
        "disctotal": mf.disctotal or None,
        "track": mf.track or None,
        "year": mf.year or None,
        "month": mf.month or None,
        "day": mf.day or None,
        "original_year": mf.original_year or None,
        "length": round(float(mf.length or 0.0), 3),
        "samplerate": mf.samplerate,
        "bitdepth": mf.bitdepth,
        "channels": mf.channels,
        "format": mf.format,
        "mb_albumid": mbid(mf.mb_albumid),
        "mb_albumid_raw": _text(mf.mb_albumid),
        "mb_releasegroupid": mbid(mf.mb_releasegroupid),
        "mb_trackid": mbid(mf.mb_trackid),
        "mb_releasetrackid": mbid(mf.mb_releasetrackid),
        "mb_albumartistid": mbid(mf.mb_albumartistid),
        "label": _text(mf.label),
        "catalognum": _text(mf.catalognum),
        "country": _text(mf.country),
        "media": _text(mf.media),
        "albumtype": _text(mf.albumtype),
        "albumstatus": _text(mf.albumstatus),
        "albumdisambig": _text(mf.albumdisambig),
    }


def leftover_ids(mf: MediaFile) -> list[str]:
    """Names of identifier fields that are still set on `mf`."""
    return [f for f in ID_FIELDS if getattr(mf, f, None)]


def album_entry(rel: str, tracks: list[dict]) -> dict:
    """Build the manifest object for the album at relative path `rel`.

    `tracks` are read_track() dicts, each extended by the caller with "file"
    (name inside the album directory) and optionally "src_size" and
    "src_mtime_ns"; they must be sorted by file name.
    """
    n = len(tracks)
    flags: list[str] = []

    album_ids = [t["mb_albumid"] for t in tracks]
    present = [a for a in album_ids if a]
    distinct = sorted(set(present))
    if any(t["mb_albumid_raw"] and not t["mb_albumid"] for t in tracks):
        flags.append("mb_albumid_invalid")
    if not present:
        flags.append("mb_albumid_missing")
    elif len(present) < n:
        flags.append("mb_albumid_missing_on_some_tracks")
    if len(distinct) > 1:
        flags.append("mb_albumid_disagree")
    # Ground truth = one release MBID, present on every track. This is also
    # exactly the condition under which beets looks a release up by its ID.
    has_ground_truth = n > 0 and len(present) == n and len(distinct) == 1

    rg_ids = sorted({t["mb_releasegroupid"] for t in tracks if t["mb_releasegroupid"]})
    if len(rg_ids) > 1:
        flags.append("mb_releasegroupid_disagree")
    elif not rg_ids:
        flags.append("mb_releasegroupid_missing")
    if any(not t["mb_trackid"] for t in tracks):
        flags.append("mb_trackid_missing" if not any(t["mb_trackid"] for t in tracks)
                     else "mb_trackid_missing_on_some_tracks")

    year, _ = plurality(t["year"] for t in tracks)
    month, _ = plurality(t["month"] for t in tracks if t["year"] == year)
    day, _ = plurality(t["day"] for t in tracks if t["year"] == year and t["month"] == month)
    date = None
    if year:
        date = f"{year:04d}" + (f"-{month:02d}" + (f"-{day:02d}" if day else "") if month else "")

    def common(field: str):
        return plurality(t[field] for t in tracks)[0]

    discs = {t["disc"] for t in tracks if t["disc"]}
    return {
        "path": rel,
        "albumartist": plurality(t["albumartist"] or t["artist"] for t in tracks)[0],
        "album": common("album"),
        "year": year,
        "date": date,
        "original_year": common("original_year"),
        "track_count": n,
        "disc_count": max([len(discs)] + [t["disctotal"] or 0 for t in tracks]) or None,
        "length": round(sum(t["length"] for t in tracks), 3),
        "has_ground_truth": has_ground_truth,
        "flags": flags,
        "mb_albumid": distinct[0] if len(distinct) == 1 else None,
        "mb_albumid_values": distinct if len(distinct) > 1 else None,
        "mb_releasegroupid": rg_ids[0] if len(rg_ids) == 1 else None,
        "mb_albumartistid": common("mb_albumartistid"),
        "mb_trackids": [t["mb_trackid"] for t in tracks],
        "mb_releasetrackids": [t["mb_releasetrackid"] for t in tracks],
        "label": common("label"),
        "catalognum": common("catalognum"),
        "country": common("country"),
        "media": common("media"),
        "albumtype": common("albumtype"),
        "albumstatus": common("albumstatus"),
        "albumdisambig": common("albumdisambig"),
        "tracks": [
            {k: t.get(k) for k in ("file", "disc", "track", "title", "artist", "length",
                                   "mb_trackid", "mb_releasetrackid", "src_size",
                                   "src_mtime_ns") if k in t}
            for t in tracks
        ],
    }


def summarize(entries: list[dict]) -> dict:
    """Counts for summary.json and the console."""
    flags: dict[str, int] = {}
    for e in entries:
        for f in e["flags"]:
            flags[f] = flags.get(f, 0) + 1
    return {
        "albums": len(entries),
        "tracks": sum(e["track_count"] for e in entries),
        "artists": len({e["path"].split("/")[0] for e in entries}),
        "with_ground_truth": sum(1 for e in entries if e["has_ground_truth"]),
        "without_ground_truth": sum(1 for e in entries if not e["has_ground_truth"]),
        "with_releasegroup_id": sum(1 for e in entries if e["mb_releasegroupid"]),
        "flags": dict(sorted(flags.items())),
        "hours_of_audio": round(sum(e["length"] for e in entries) / 3600, 1),
    }
