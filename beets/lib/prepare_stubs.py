"""prepare-stubs: metadata-only FLAC stubs of the music library.

For every selected album directory below /music, write two trees below
/data/stubs:

    ids/Artist/Album/NN Title.flac     tags exactly as in the library
    noids/Artist/Album/NN Title.flac   MusicBrainz/AcoustID identifiers removed

Each stub is "fLaC" + the original STREAMINFO block + the VORBIS_COMMENT
block and nothing else, so only the first few kilobytes of every source file
are read. Every stub is read back with beets' tag reader (mediafile) and
compared with the source; a random sample is additionally compared with what
mutagen reads from the original file.
"""

from __future__ import annotations

import argparse
import os
import shutil
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import common
import flacmeta
import manifest
from common import say

MAX_WORKERS = 16
STUBS = os.path.join(common.DATA, "stubs")
IDS_ROOT = common.variant_root("stubs", "ids")
NOIDS_ROOT = common.variant_root("stubs", "noids")

# Fields whose value our own parser and mediafile have to agree on, as a
# guard against the two readers disagreeing about the same bytes.
CROSSCHECK = (
    ("MUSICBRAINZ_ALBUMID", "mb_albumid_raw"),
    ("MUSICBRAINZ_TRACKID", "mb_trackid"),
    ("MUSICBRAINZ_RELEASEGROUPID", "mb_releasegroupid"),
    ("MUSICBRAINZ_RELEASETRACKID", "mb_releasetrackid"),
)


class StubError(Exception):
    pass


def _check(ok: bool, message: str) -> None:
    if not ok:
        raise StubError(message)


def _raw_tags(mf) -> list[tuple[str, str]]:
    """(KEY, value) pairs as mutagen parsed them, in file order."""
    tags = mf.mgfile.tags
    return [(k.upper(), v) for k, v in tags] if tags is not None else []


def _check_stream(mf, meta: flacmeta.FlacMeta, which: str) -> None:
    _check(mf.format == "FLAC", f"{which}: mediafile reports format {mf.format!r}")
    _check(abs(mf.length - meta.length) < 1e-9,
           f"{which}: length {mf.length!r} != {meta.length!r} from STREAMINFO")
    _check(mf.samplerate == meta.sample_rate,
           f"{which}: sample rate {mf.samplerate} != {meta.sample_rate}")
    _check(mf.bitdepth == meta.bits_per_sample,
           f"{which}: bit depth {mf.bitdepth} != {meta.bits_per_sample}")
    _check(mf.channels == meta.channels, f"{which}: channels {mf.channels} != {meta.channels}")


def write_and_verify(meta: flacmeta.FlacMeta, ids_path: str, noids_path: str) -> dict:
    """Write both stubs for one source file, read them back with mediafile
    and return the manifest track dict. Raises StubError on any mismatch."""
    from mediafile import MediaFile  # imported in the worker process

    for path, strip in ((ids_path, False), (noids_path, True)):
        tmp = path + ".part"
        with open(tmp, "wb") as fh:
            fh.write(flacmeta.build_stub(meta, strip_ids=strip))
        os.replace(tmp, path)

    try:
        ids, noids = MediaFile(ids_path), MediaFile(noids_path)
    except Exception as exc:  # mediafile.UnreadableFileError and friends
        raise StubError(f"mediafile cannot read the stub: {exc}") from exc

    _check_stream(ids, meta, "ids")
    _check_stream(noids, meta, "noids")

    ids_tags, noids_tags = _raw_tags(ids), _raw_tags(noids)
    track = manifest.read_track(ids_path, ids)
    for key, fld in CROSSCHECK:
        mine = meta.first(key)
        theirs = track[fld]
        if fld != "mb_albumid_raw":
            mine = manifest.mbid(mine)
        _check((mine or None) == (theirs or None),
               f"ids: {key} is {theirs!r} for mediafile but {mine!r} in the source")
    _check(not any(flacmeta.is_id_key(k) for k, _ in noids_tags),
           "noids: identifier comments left in the stub")
    _check(noids_tags == [(k, v) for k, v in ids_tags if not flacmeta.is_id_key(k)],
           "noids: comments differ from the source by more than the identifiers")
    left = manifest.leftover_ids(noids)
    _check(not left, f"noids: mediafile still sees {', '.join(left)}")
    return track


def stubs_present(rel: str, names: list[str]) -> bool:
    return all(os.path.isfile(os.path.join(root, rel, name))
               for root in (IDS_ROOT, NOIDS_ROOT) for name in names)


def process_album(job: tuple[str, dict | None]) -> dict:
    """Worker: bring the stubs of one album up to date.

    Returns a dict with exactly one of "entry" (manifest object), "skipped"
    (reason) or "failures" (list of per-file errors)."""
    rel, previous = job
    t0 = time.monotonic()
    out = {"path": rel, "reused": False, "bytes_read": 0, "reads": 0, "stub_bytes": 0}
    src_dir = os.path.join(common.MUSIC, rel)
    try:
        files = common.list_album_files(src_dir)
    except OSError as exc:
        out["failures"] = [{"file": None, "error": f"cannot list directory: {exc}"}]
        return out
    flacs = [f for f in files if common.is_flac(f["name"])]
    other_audio = [f["name"] for f in files if common.is_audio(f["name"]) and not common.is_flac(f["name"])]
    if not flacs:
        out["skipped"] = (f"no FLAC files ({len(other_audio)} other audio files)"
                          if other_audio else "no audio files")
        return out

    state = [(f["name"], f["size"], f["mtime_ns"]) for f in flacs]
    if previous is not None:
        old = [(t["file"], t.get("src_size"), t.get("src_mtime_ns")) for t in previous["tracks"]]
        if old == state and stubs_present(rel, [f["name"] for f in flacs]):
            out.update(entry=previous, reused=True)
            return out

    ids_dir, noids_dir = os.path.join(IDS_ROOT, rel), os.path.join(NOIDS_ROOT, rel)
    for d in (ids_dir, noids_dir):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)

    tracks, failures = [], []
    for f in flacs:
        name = f["name"]
        try:
            meta = flacmeta.read_flac_meta(os.path.join(src_dir, name))
            out["bytes_read"] += meta.bytes_read
            out["reads"] += meta.reads
            track = write_and_verify(meta, os.path.join(ids_dir, name), os.path.join(noids_dir, name))
        except (flacmeta.FlacError, StubError, OSError) as exc:
            failures.append({"file": f"{rel}/{name}", "error": str(exc)})
            continue
        track.update(file=name, src_size=f["size"], src_mtime_ns=f["mtime_ns"])
        tracks.append(track)
        out["stub_bytes"] += (os.path.getsize(os.path.join(ids_dir, name))
                              + os.path.getsize(os.path.join(noids_dir, name)))

    if failures:
        # An album with a missing track would be a different matching problem
        # from the real one, so a single bad file drops the whole album.
        for d in (ids_dir, noids_dir):
            shutil.rmtree(d, ignore_errors=True)
        out["failures"] = failures
        return out

    entry = manifest.album_entry(rel, tracks)
    entry["source_bytes"] = sum(f["size"] for f in flacs)
    if other_audio:
        entry["flags"].append("non_flac_tracks_omitted")
        entry["omitted_files"] = other_audio
    out["entry"] = entry
    out["seconds"] = time.monotonic() - t0
    return out


def compare_with_original(item: tuple[str, str]) -> str | None:
    """Independent check: mutagen on the original file vs mutagen on the
    stubs. Returns an error message or None."""
    from mutagen.flac import FLAC

    rel, name = item
    try:
        orig = FLAC(os.path.join(common.MUSIC, rel, name))
        ids = FLAC(os.path.join(IDS_ROOT, rel, name))
        noids = FLAC(os.path.join(NOIDS_ROOT, rel, name))
    except Exception as exc:
        return f"{rel}/{name}: mutagen failed: {exc}"
    for attr in ("length", "sample_rate", "bits_per_sample", "channels", "total_samples"):
        a, b, c = (getattr(x.info, attr) for x in (orig, ids, noids))
        if not a == b == c:
            return f"{rel}/{name}: {attr} original={a!r} ids={b!r} noids={c!r}"
    otags = list(orig.tags or [])
    if list(ids.tags or []) != otags:
        return f"{rel}/{name}: ids stub tags differ from the original's"
    if list(noids.tags or []) != [(k, v) for k, v in otags if not flacmeta.is_id_key(k)]:
        return f"{rel}/{name}: noids stub tags are not original minus identifiers"
    return None


def prune(keep: set[str]) -> int:
    """Delete stub album directories that are not in the manifest."""
    removed = 0
    for root in (IDS_ROOT, NOIDS_ROOT):
        if not os.path.isdir(root):
            continue
        for rel in common.scan_albums(root):
            if rel not in keep:
                common.remove_tree(os.path.join(root, common.safe_rel(rel)), root)
                removed += 1
        common.prune_empty_dirs(root)
    return removed


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="harness prepare-stubs", description=__doc__.split("\n\n")[0])
    ap.add_argument("--limit", type=int, default=0, metavar="N",
                    help="only a deterministic pseudo-random subset of N albums (default: all)")
    ap.add_argument("--seed", default="1", metavar="S", help="seed for --limit (default: 1)")
    ap.add_argument("--workers", type=int, default=12, metavar="W",
                    help=f"parallel readers of the library, at most {MAX_WORKERS} (default: 12)")
    ap.add_argument("--verify-originals", type=int, default=50, metavar="N",
                    help="compare N random stubs with mutagen's view of the original (default: 50)")
    ap.add_argument("--force", action="store_true", help="regenerate every stub")
    args = ap.parse_args(argv)
    workers = max(1, min(args.workers, MAX_WORKERS))
    if workers != args.workers:
        say(f"prepare-stubs: using {workers} workers (limit is {MAX_WORKERS})")

    t_start = time.monotonic()
    albums = common.scan_albums(common.MUSIC)
    if not albums:
        common.die(f"no album directories found below {common.MUSIC}; is the library mounted?")
    selected = sorted(common.seeded_order(albums, args.seed)[:args.limit]) if args.limit > 0 else albums
    say(f"prepare-stubs: {len(albums)} album directories in the library, {len(selected)} selected")

    previous: dict[str, dict] = {}
    if not args.force and os.path.exists(common.manifest_path("stubs")):
        try:
            if common.read_json(common.summary_path("stubs")).get("stub_format") == common.STUB_FORMAT:
                previous = {e["path"]: e for e in common.read_jsonl(common.manifest_path("stubs"))}
        except (OSError, ValueError):
            previous = {}
    os.makedirs(IDS_ROOT, exist_ok=True)
    os.makedirs(NOIDS_ROOT, exist_ok=True)

    entries, skipped, failures = [], [], []
    stats = {"reused_albums": 0, "generated_albums": 0, "bytes_read": 0, "reads": 0, "stub_bytes": 0}
    progress = common.Progress(len(selected), "albums")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(process_album, (rel, previous.get(rel))) for rel in selected]
        for fut in as_completed(futures):
            res = fut.result()
            progress.tick()
            for key in ("bytes_read", "reads", "stub_bytes"):
                stats[key] += res[key]
            if "entry" in res:
                entries.append(res["entry"])
                stats["reused_albums" if res["reused"] else "generated_albums"] += 1
            elif "skipped" in res:
                skipped.append({"path": res["path"], "reason": res["skipped"]})
            else:
                for failure in res["failures"]:
                    say(f"FAIL {failure['file'] or res['path']}: {failure['error']}")
                failures.append({"path": res["path"], "files": res["failures"]})
    scan_seconds = progress.elapsed()

    entries.sort(key=lambda e: e["path"])
    skipped.sort(key=lambda s: s["path"])
    failures.sort(key=lambda f: f["path"])
    pruned = prune({e["path"] for e in entries})

    # Independent comparison with the originals for a random sample of tracks.
    sample = common.seeded_order(
        [f"{e['path']}/{t['file']}" for e in entries for t in e["tracks"]], args.seed
    )[:max(0, args.verify_originals)]
    original_mismatches = []
    with ThreadPoolExecutor(max_workers=min(8, workers)) as pool:
        for err in pool.map(compare_with_original, [tuple(s.rsplit("/", 1)) for s in sample]):
            if err:
                say(f"FAIL {err}")
                original_mismatches.append(err)

    common.write_jsonl(common.manifest_path("stubs"), entries)
    failed_files = sum(len(f["files"]) for f in failures)
    summary = {
        "dataset": "stubs",
        "stub_format": common.STUB_FORMAT,
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "limit": args.limit or None,
        "seed": args.seed,
        "library_albums": len(albums),
        "selected_albums": len(selected),
        **manifest.summarize(entries),
        "skipped_albums": len(skipped),
        "failed_albums": len(failures),
        "failed_files": failed_files,
        "originals_compared": len(sample),
        "originals_mismatched": len(original_mismatches),
        "generated_albums": stats["generated_albums"],
        "reused_albums": stats["reused_albums"],
        "pruned_album_dirs": pruned,
        "library_bytes_read": stats["bytes_read"],
        "library_reads": stats["reads"],
        "stub_bytes_written": stats["stub_bytes"],
        "source_bytes": sum(e.get("source_bytes", 0) for e in entries),
        "workers": workers,
        "seconds": round(time.monotonic() - t_start, 1),
        "skipped": skipped,
        "failures": failures,
        "original_mismatches": original_mismatches,
    }
    common.write_json(common.summary_path("stubs"), summary)

    say(f"prepare-stubs: {summary['albums']} albums / {summary['tracks']} tracks in the manifest "
        f"({summary['with_ground_truth']} with ground truth, "
        f"{summary['without_ground_truth']} without); "
        f"{stats['generated_albums']} generated, {stats['reused_albums']} already up to date, "
        f"{len(skipped)} skipped, {pruned} stale directories removed")
    say(f"prepare-stubs: read {common.human_bytes(stats['bytes_read'])} from the library in "
        f"{stats['reads']} reads ({common.human_seconds(scan_seconds)}, {workers} workers); "
        f"total {common.human_seconds(summary['seconds'])}")
    say(f"prepare-stubs: {len(sample)} stubs compared with their originals, "
        f"{len(original_mismatches)} mismatches")
    for s in skipped:
        say(f"  skipped {s['path']}: {s['reason']}")
    say(f"prepare-stubs: manifest {common.host_path(common.manifest_path('stubs'))}")
    if failures or original_mismatches:
        say(f"prepare-stubs: FAILED: {failed_files} files in {len(failures)} albums could not "
            f"be stubbed, {len(original_mismatches)} stubs differ from their originals "
            f"(details in {common.host_path(common.summary_path('stubs'))})")
        return 1
    return 0
