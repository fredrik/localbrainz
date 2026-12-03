"""prepare-sample: full copies of a few albums for end-to-end import tests.

Picks N albums that carry one MusicBrainz release ID on every track, one
album per artist where possible, and copies them completely from /music to
/data/sample/orig (never modified afterwards). A second tree,
/data/sample/noids, holds the same files with every MusicBrainz/AcoustID
identifier removed from the tags; it is made of reflinks, so on btrfs it
costs almost no extra disk space.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import common
import flacmeta
import manifest
from common import say

SAMPLE = os.path.join(common.DATA, "sample")
ORIG_ROOT = common.variant_root("sample", "ids")
NOIDS_ROOT = common.variant_root("sample", "noids")

READERS = 8  # concurrent readers of the library while choosing albums
COPIERS = 4  # concurrent file copies from the library
FICLONE = 0x40049409


class SampleError(Exception):
    pass


# --- selection ----------------------------------------------------------------

def inspect_album(rel: str, pool: ThreadPoolExecutor) -> dict:
    """Decide whether the album can be part of the sample.

    Returns {"files": [...], "bytes": n} if every audio file is a FLAC file
    with the same MUSICBRAINZ_ALBUMID, else {"reject": reason}."""
    src_dir = os.path.join(common.MUSIC, rel)
    try:
        files = common.list_album_files(src_dir)
    except OSError as exc:
        return {"reject": f"unreadable directory ({exc.strerror})"}
    audio = [f for f in files if common.is_audio(f["name"])]
    flacs = [f for f in audio if common.is_flac(f["name"])]
    if not flacs:
        return {"reject": "no FLAC files"}
    if len(flacs) != len(audio):
        return {"reject": "not all audio files are FLAC"}

    def album_id(f: dict) -> str | None:
        try:
            meta = flacmeta.read_flac_meta(os.path.join(src_dir, f["name"]))
        except (flacmeta.FlacError, OSError):
            return None
        return manifest.mbid(meta.first("MUSICBRAINZ_ALBUMID"))

    ids = list(pool.map(album_id, flacs))
    if not all(ids):
        return {"reject": "no MusicBrainz release ID on some or all tracks"}
    if len(set(ids)) != 1:
        return {"reject": "tracks disagree about the MusicBrainz release ID"}
    return {"files": files, "bytes": sum(f["size"] for f in files), "mb_albumid": ids[0]}


def select(albums: list[str], want: int, seed: str, cap: int) -> tuple[list[dict], Counter, int]:
    """Walk the albums in seeded order and take the first `want` eligible ones
    that fit under the size cap, preferring artists not yet represented."""
    order = common.seeded_order(albums, seed)
    chosen: list[dict] = []
    chosen_paths: set[str] = set()
    artists: set[str] = set()
    inspected: dict[str, dict] = {}
    rejects: Counter = Counter()
    total = 0
    with ThreadPoolExecutor(max_workers=READERS) as pool:
        # Second pass only if the first one ran out of new artists.
        for allow_repeat_artist in (False, True):
            for rel in order:
                if len(chosen) >= want:
                    break
                artist = rel.split("/")[0]
                if rel in chosen_paths or (artist in artists and not allow_repeat_artist):
                    continue
                if rel not in inspected:
                    inspected[rel] = inspect_album(rel, pool)
                    if "reject" in inspected[rel]:
                        rejects[inspected[rel]["reject"]] += 1
                info = inspected[rel]
                if "reject" in info:
                    continue
                if total + info["bytes"] > cap:
                    if not info.get("counted_cap"):
                        info["counted_cap"] = True
                        rejects["would exceed the size cap"] += 1
                    continue
                chosen.append({"path": rel, **info})
                chosen_paths.add(rel)
                artists.add(artist)
                total += info["bytes"]
    chosen.sort(key=lambda a: a["path"])
    return chosen, rejects, len(inspected)


# --- copying ------------------------------------------------------------------

def is_current(src_file: dict, dst: str) -> bool:
    try:
        st = os.stat(dst)
    except OSError:
        return False
    return st.st_size == src_file["size"] and st.st_mtime_ns == src_file["mtime_ns"]


def copy_from_library(job: tuple[str, dict]) -> tuple[int, str | None]:
    """Copy one file from the library into orig/ unless it is already there.
    Returns (bytes copied, error message or None)."""
    rel, f = job
    src = os.path.join(common.MUSIC, rel, f["name"])
    dst = os.path.join(ORIG_ROOT, rel, f["name"])
    if is_current(f, dst):
        return 0, None
    tmp = dst + ".part"
    try:
        shutil.copyfile(src, tmp)
        if os.path.getsize(tmp) != f["size"]:
            os.unlink(tmp)
            return 0, f"{rel}/{f['name']}: copied size differs from the source"
        os.utime(tmp, ns=(f["mtime_ns"], f["mtime_ns"]))
        os.replace(tmp, dst)
    except OSError as exc:
        return 0, f"{rel}/{f['name']}: copy failed: {exc}"
    return f["size"], None


def clone(src: str, dst: str) -> bool:
    """Copy src to dst as a reflink if the file system can; True if it did."""
    with open(src, "rb") as s, open(dst, "wb") as d:
        try:
            fcntl.ioctl(d.fileno(), FICLONE, s.fileno())
            return True
        except OSError:
            shutil.copyfileobj(s, d, 4 << 20)
            return False


def stripped(meta: flacmeta.FlacMeta) -> list[tuple[str, str]]:
    return [(k, v) for k, v in meta.comments if not flacmeta.is_id_key(k)]


def make_noids(rel: str, f: dict, stats: Counter) -> None:
    """Bring noids/<rel>/<file> up to date with orig/<rel>/<file>."""
    from mediafile import MediaFile
    from mutagen.flac import FLAC

    name = f["name"]
    src = os.path.join(ORIG_ROOT, rel, name)
    dst = os.path.join(NOIDS_ROOT, rel, name)
    mtime = (f["mtime_ns"], f["mtime_ns"])

    if not common.is_flac(name):  # cover art, origin.yaml, ...
        if not is_current(f, dst):
            stats["reflinked" if clone(src, dst + ".part") else "copied"] += 1
            os.utime(dst + ".part", ns=mtime)
            os.replace(dst + ".part", dst)
        return

    orig = flacmeta.read_flac_meta(src)
    want = stripped(orig)
    if os.path.exists(dst):
        try:
            have = flacmeta.read_flac_meta(dst)
            if have.comments == want and have.streaminfo == orig.streaminfo:
                stats["noids_current"] += 1
                return
        except flacmeta.FlacError:
            pass

    tmp = dst + ".part"
    stats["reflinked" if clone(src, tmp) else "copied"] += 1
    audio = FLAC(tmp)
    if audio.tags is not None:
        for key in {k for k, _ in audio.tags}:
            if flacmeta.is_id_key(key):
                del audio.tags[key]
    # mutagen rewrites the metadata blocks in place and lets the padding
    # absorb the difference, so the audio frames stay shared with orig/.
    audio.save()

    have = flacmeta.read_flac_meta(tmp)
    if have.streaminfo != orig.streaminfo:
        raise SampleError(f"{rel}/{name}: STREAMINFO changed while stripping tags")
    if have.comments != want:
        raise SampleError(f"{rel}/{name}: stripped tags are not original minus identifiers")
    left = manifest.leftover_ids(MediaFile(tmp))
    if left:
        raise SampleError(f"{rel}/{name}: mediafile still sees {', '.join(left)}")
    os.utime(tmp, ns=mtime)
    os.replace(tmp, dst)
    stats["noids_written"] += 1


def sync_dirs(root: str, chosen: list[dict]) -> int:
    """Create the album directories below `root`, delete albums and files
    that are not part of the selection. Returns the number of removals."""
    keep = {a["path"]: {f["name"] for f in a["files"]} for a in chosen}
    removed = 0
    os.makedirs(root, exist_ok=True)
    for rel in common.scan_albums(root):
        if rel not in keep:
            common.remove_tree(os.path.join(root, common.safe_rel(rel)), root)
            removed += 1
    common.prune_empty_dirs(root)
    for rel, names in keep.items():
        album_dir = os.path.join(root, common.safe_rel(rel))
        os.makedirs(album_dir, exist_ok=True)
        for entry in os.listdir(album_dir):
            if entry not in names:
                common.remove_tree(os.path.join(album_dir, entry), root)
                removed += 1
    return removed


def tree_bytes(root: str) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        total += sum(os.path.getsize(os.path.join(dirpath, f)) for f in files)
    return total


def main(argv: list[str]) -> int:
    from mediafile import MediaFile

    ap = argparse.ArgumentParser(prog="harness prepare-sample", description=__doc__.split("\n\n")[0])
    ap.add_argument("--albums", type=int, default=24, metavar="N",
                    help="number of albums to copy (default: 24)")
    ap.add_argument("--seed", default="1", metavar="S",
                    help="selection seed; the same seed picks the same albums (default: 1)")
    ap.add_argument("--max-gb", type=float, default=12.0, metavar="G",
                    help="upper bound for the size of the copy in GB (default: 12)")
    args = ap.parse_args(argv)
    if args.albums < 1:
        common.die("--albums must be at least 1")
    cap = int(args.max_gb * 1e9)

    t_start = time.monotonic()
    albums = common.scan_albums(common.MUSIC)
    if not albums:
        common.die(f"no album directories found below {common.MUSIC}; is the library mounted?")
    chosen, rejects, inspected = select(albums, args.albums, args.seed, cap)
    total = sum(a["bytes"] for a in chosen)
    select_seconds = time.monotonic() - t_start
    say(f"prepare-sample: {len(chosen)} of {len(albums)} albums selected "
        f"({common.human_bytes(total)}, {len({a['path'].split('/')[0] for a in chosen})} artists; "
        f"{inspected} albums inspected in {common.human_seconds(select_seconds)})")
    for reason, count in rejects.most_common():
        say(f"  passed over {count}: {reason}")
    if len(chosen) < args.albums:
        say(f"prepare-sample: WARNING: only {len(chosen)} eligible albums fit under "
            f"{args.max_gb:g} GB; asked for {args.albums}")
    if not chosen:
        common.die("no album could be selected")

    os.makedirs(SAMPLE, exist_ok=True)
    removed = sync_dirs(ORIG_ROOT, chosen) + sync_dirs(NOIDS_ROOT, chosen)

    jobs = [(a["path"], f) for a in chosen for f in a["files"]]
    todo = sum(f["size"] for rel, f in jobs if not is_current(f, os.path.join(ORIG_ROOT, rel, f["name"])))
    free = shutil.disk_usage(SAMPLE).free
    if free < 2 * todo + (1 << 30):
        common.die(f"not enough free space below {SAMPLE}: need about "
                   f"{common.human_bytes(2 * todo)}, have {common.human_bytes(free)}")

    t_copy = time.monotonic()
    copied = 0
    failures: list[str] = []
    progress = common.Progress(len(jobs), "files", every=10.0)
    with ThreadPoolExecutor(max_workers=COPIERS) as pool:
        for n, err in pool.map(copy_from_library, jobs):
            copied += n
            progress.tick()
            if err:
                say(f"FAIL {err}")
                failures.append(err)
    if failures:
        common.die(f"{len(failures)} files could not be copied from the library; "
                   "fix the cause and run prepare-sample again (it resumes)")
    copy_seconds = time.monotonic() - t_copy
    say(f"prepare-sample: copied {common.human_bytes(copied)} from the library in "
        f"{common.human_seconds(copy_seconds)}"
        + (f" ({copied / 1e6 / copy_seconds:.0f} MB/s)" if copied and copy_seconds > 0.5 else "")
        + f"; {common.human_bytes(total - copied)} were already in place")

    t_noids = time.monotonic()
    stats: Counter = Counter()
    for a in chosen:
        for f in a["files"]:
            try:
                make_noids(a["path"], f, stats)
            except Exception as exc:
                msg = str(exc) if isinstance(exc, SampleError) else f"{a['path']}/{f['name']}: {exc}"
                say(f"FAIL {msg}")
                failures.append(msg)
    noids_seconds = time.monotonic() - t_noids

    entries = []
    for a in chosen:
        tracks = []
        for f in a["files"]:
            if not common.is_flac(f["name"]):
                continue
            path = os.path.join(ORIG_ROOT, a["path"], f["name"])
            try:
                track = manifest.read_track(path, MediaFile(path))
            except Exception as exc:
                say(f"FAIL {a['path']}/{f['name']}: mediafile cannot read the copy: {exc}")
                failures.append(f"{a['path']}/{f['name']}: {exc}")
                continue
            track.update(file=f["name"], src_size=f["size"], src_mtime_ns=f["mtime_ns"])
            tracks.append(track)
        entry = manifest.album_entry(a["path"], tracks)
        entry["source_bytes"] = a["bytes"]
        entry["other_files"] = [f["name"] for f in a["files"] if not common.is_flac(f["name"])]
        entries.append(entry)
    common.write_jsonl(common.manifest_path("sample"), entries)

    summary = {
        "dataset": "sample",
        "sample_format": common.SAMPLE_FORMAT,
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "requested_albums": args.albums,
        "seed": args.seed,
        "max_gb": args.max_gb,
        "library_albums": len(albums),
        "albums_inspected": inspected,
        "passed_over": dict(rejects),
        **manifest.summarize(entries),
        "files": len(jobs),
        "bytes": total,
        "bytes_copied_this_run": copied,
        "copy_seconds": round(copy_seconds, 1),
        "noids_seconds": round(noids_seconds, 1),
        "noids_files_written": stats["noids_written"],
        "noids_files_current": stats["noids_current"],
        "reflinked_files": stats["reflinked"],
        "fully_copied_files": stats["copied"],
        "removed_stale_entries": removed,
        "orig_bytes": tree_bytes(ORIG_ROOT),
        "noids_bytes": tree_bytes(NOIDS_ROOT),
        "seconds": round(time.monotonic() - t_start, 1),
        "failures": failures,
    }
    common.write_json(common.summary_path("sample"), summary)

    say(f"prepare-sample: noids variant: {stats['noids_written']} files rewritten, "
        f"{stats['noids_current']} already current ({stats['reflinked']} reflinks, "
        f"{stats['copied']} full copies) in {common.human_seconds(noids_seconds)}")
    say(f"prepare-sample: {summary['albums']} albums / {summary['tracks']} tracks, "
        f"{common.human_bytes(total)}, {summary['with_ground_truth']} with ground truth; "
        f"total {common.human_seconds(summary['seconds'])}")
    say(f"prepare-sample: manifest {common.host_path(common.manifest_path('sample'))}")
    if failures:
        say(f"prepare-sample: FAILED: {len(failures)} files had problems "
            f"(details in {common.host_path(common.summary_path('sample'))})")
        return 1
    return 0
