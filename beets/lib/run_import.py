"""import: run `beet import` quietly against a MusicBrainz server and keep
everything needed to judge the result in var/beets/runs/<run>/.

Exit status: 0 the run completed cleanly; 3 beets ran but something went
wrong (failed HTTP requests, albums beets never decided on, a crash); 4 the
server failed the preflight check and beets was not started; 1 or 2 usage
errors.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import platform
import re
import subprocess
import sys
import time
from importlib.metadata import version

import yaml

import common
import mbserver
import rundata
from common import say

HARNESS_FORMAT = 1
EXIT_PROBLEMS = 3  # beets ran, the result cannot be trusted
EXIT_SERVER = 4  # the server failed the preflight check
PUBLIC_ALBUM_LIMIT = 50
PLUGINS_DIR = "/plugins"  # beets/plugins of the repository, mounted read-only
LS_FORMAT = "\t".join(["$id", "$item_count", "$year", "$mb_albumid", "$mb_releasegroupid",
                       "$albumartist", "$album", "$path"])

# Settings the harness depends on; --set must not change them.
PROTECTED = ("library", "directory", "statefile", "pluginpath", "plugins", "lbtrace",
             "import.log", "import.quiet", "musicbrainz.host", "musicbrainz.https",
             "musicbrainz.ratelimit")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="harness import", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True, choices=common.DATASETS)
    ap.add_argument("--variant", choices=common.VARIANTS,
                    help="sample and stubs: ids (tags as in the library) or noids "
                         "(MusicBrainz/AcoustID IDs removed), required. incoming: only asis "
                         "(tags as they are), the default")
    ap.add_argument("--source", metavar="DIR",
                    help="incoming: the directory prepare-incoming read (default: "
                         "BEETS_HARNESS_INCOMING)")
    ap.add_argument("--server", required=True, metavar="HOST[:PORT]",
                    help="MusicBrainz server, e.g. 127.0.0.1:5000 or musicbrainz.org")
    ap.add_argument("--https", action="store_true",
                    help="use https (always on for musicbrainz.org)")
    ap.add_argument("--ratelimit", type=int, metavar="N",
                    help="musicbrainz.ratelimit: requests per second beets may send "
                         "(default: 100; forced to 1 for musicbrainz.org). beets never "
                         "sends more than 4 per second per process, whatever N is")
    ap.add_argument("--full-speed", action="store_true",
                    help="load the localbrainz plugin (beets/plugins), which removes beets' "
                         "fixed 0.25 s between requests to a private mirror; not for "
                         "musicbrainz.org")
    ap.add_argument("--limit", type=int, default=0, metavar="N",
                    help="only a deterministic pseudo-random subset of N albums")
    ap.add_argument("--seed", default="1", metavar="S", help="seed for --limit (default: 1)")
    ap.add_argument("--only", action="append", default=[], metavar="GLOB",
                    help="only albums whose path in the dataset (Artist/Album, or the release "
                         "directory) equals or matches the pattern (repeatable)")
    ap.add_argument("--mode", choices=("tagonly", "full"),
                    help="tagonly: no copy, no tag writing (default for stubs and incoming); "
                         "full: copy into a throwaway library, as reflinks where the file "
                         "system can, and write tags there (default for sample)")
    ap.add_argument("--max-copy-gb", type=float, default=20.0, metavar="G",
                    help="full mode: refuse to copy more than G GB of music; narrow the "
                         "selection with --limit or --only, or raise this (default: 20)")
    ap.add_argument("--jobs", type=int, default=1, metavar="N",
                    help="split the albums over N concurrent beets processes (default: 1)")
    ap.add_argument("--run-name", metavar="NAME",
                    help="directory name below var/beets/runs (default: timestamp-dataset-variant-server)")
    ap.add_argument("--force", action="store_true", help="replace an existing run of that name")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", dest="sets",
                    help="extra beets setting, dotted key and YAML value, e.g. "
                         "musicbrainz.search_limit=10 (repeatable)")
    ap.add_argument("--keep-library", action="store_true",
                    help="full mode: keep the copied music files after the run")
    ap.add_argument("--no-preflight", action="store_true",
                    help="start beets even if the server does not answer a test lookup and search")
    ap.add_argument("--public-ok", action="store_true",
                    help=f"allow more than {PUBLIC_ALBUM_LIMIT} albums against musicbrainz.org")
    return ap.parse_args(argv)


def select_albums(args: argparse.Namespace) -> list[dict]:
    path = common.manifest_path(args.dataset)
    if not os.path.exists(path):
        common.die(f"dataset {args.dataset!r} has not been prepared; "
                   f"run: beets/harness prepare-{args.dataset}")
    entries = common.read_jsonl(path)
    if args.dataset == "incoming":
        prepared_from = common.read_json(common.summary_path("incoming")).get("source")
        mounted = os.environ.get("HARNESS_HOST_INCOMING")
        if prepared_from != mounted:
            common.die(f"the incoming manifest was prepared from {prepared_from}, but this run "
                       f"reads {mounted}; run prepare-incoming again or pass --source")
        # Only releases that are completely there; the rest stays in the
        # manifest so that prepare-incoming can say what is missing.
        entries = [e for e in entries if e.get("complete") and e["track_count"] > 0]
    if args.only:
        # Release directories are full of [brackets], which are character
        # classes to fnmatch: an exact name always matches as well.
        entries = [e for e in entries
                   if any(e["path"] == glob or fnmatch.fnmatchcase(e["path"], glob)
                          for glob in args.only)]
    if args.limit > 0:
        keep = set(common.seeded_order([e["path"] for e in entries], args.seed)[:args.limit])
        entries = [e for e in entries if e["path"] in keep]
    entries.sort(key=lambda e: e["path"])
    if not entries:
        common.die("no albums selected")
    root = common.variant_root(args.dataset, args.variant)
    missing = [e["path"] for e in entries if not os.path.isdir(os.path.join(root, e["path"]))]
    if missing:
        common.die(f"{len(missing)} albums of the manifest are missing below "
                   f"{common.host_path(root)} (first: {missing[0]}); "
                   f"run: beets/harness prepare-{args.dataset}")
    return entries


def unchanged(root: str, entry: dict) -> bool:
    """Whether every file of a manifest entry still has the size and
    modification time it had when the manifest was written. `incoming` is a
    directory other programs write to, and a file that is being rewritten
    would give beets a truncated album."""
    for track in entry["tracks"]:
        try:
            st = os.stat(os.path.join(root, entry["path"], track["file"]))
        except OSError:
            return False
        if (st.st_size, st.st_mtime_ns) != (track["src_size"], track["src_mtime_ns"]):
            return False
    return True


def check_copies(rows: list[dict]) -> tuple[int, int]:
    """(files, of the library copy, that carry a MusicBrainz release and
    recording ID in their tags; files that do not): did beets write the tags?"""
    from mediafile import MediaFile

    tagged = untagged = 0
    for row in rows:
        for item in row["items"]:
            try:
                mf = MediaFile(item["path"])
                ok = bool(mf.mb_albumid and mf.mb_trackid)
            except Exception:
                ok = False
            tagged, untagged = tagged + ok, untagged + (not ok)
    return tagged, untagged


def copy_bytes(dataset: str, entries: list[dict]) -> int:
    """How much music `--mode full` would copy."""
    key = {"incoming": "audio_bytes", "sample": "source_bytes"}.get(dataset)
    return sum(e.get(key) or 0 for e in entries) if key else 0


def parse_sets(sets: list[str]) -> dict:
    out = {}
    for item in sets:
        key, sep, raw = item.partition("=")
        key = key.strip()
        if not sep or not key:
            common.die(f"--set expects KEY=VALUE, got {item!r}")
        if any(key == p or key.startswith(p + ".") for p in PROTECTED):
            common.die(f"--set {key}: this setting is controlled by the harness")
        try:
            out[key] = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            common.die(f"--set {key}: value is not valid YAML: {exc}")
    return out


def beets_config(shard_dir: str, server: mbserver.Server, ratelimit: int, mode: str,
                 sets: dict, full_speed: bool = False) -> dict:
    full = mode == "full"
    cfg = {
        "directory": os.path.join(shard_dir, "library"),
        "library": os.path.join(shard_dir, "library.db"),
        "statefile": os.path.join(shard_dir, "state.pickle"),
        # A brand-new library needs no backup before beets' schema migrations.
        "create_backup_before_migrations": False,
        # The only plugins: beets' MusicBrainz source and the harness' passive
        # observer. An explicit list replaces beets' default, so `musicbrainz`
        # has to be named.
        "pluginpath": ["/harness/beetsplug"],
        "plugins": ["musicbrainz", "lbtrace"],
        "musicbrainz": {
            "host": server.host,
            "https": server.https,
            "ratelimit": ratelimit,
            "ratelimit_interval": 1,
        },
        "import": {
            "copy": full,
            "write": full,
            "move": False,
            "link": False,
            "hardlink": False,
            # A copy that shares its data with the source where the file system
            # can do that (btrfs, XFS), an ordinary copy elsewhere. beets turns
            # `copy` off by itself when this is set.
            "reflink": "auto" if full else False,
            "delete": False,
            "autotag": True,
            "quiet": True,
            "quiet_fallback": "skip",
            "timid": False,
            "resume": False,
            "incremental": False,
            # Two directories that resolve to the same artist/album are both
            # kept; the default in quiet mode would silently skip the second.
            "duplicate_action": "keep",
            "log": os.path.join(shard_dir, "import.log"),
        },
        "ui": {"color": False},
        "lbtrace": {"dir": shard_dir},
    }
    if full_speed:
        # After lbtrace, so that anything the plugin logs while loading is recorded.
        cfg["pluginpath"].append(PLUGINS_DIR)
        cfg["plugins"].append("localbrainz")
    for dotted, value in sets.items():
        node = cfg
        *parents, leaf = dotted.split(".")
        for part in parents:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                common.die(f"--set {dotted}: {part} is not a section")
        node[leaf] = value
    return cfg


def count_events(shard_dirs: list[str]) -> tuple[int, int]:
    decided = imported = 0
    for d in shard_dirs:
        try:
            with open(os.path.join(d, "tasks.jsonl"), encoding="ascii") as fh:
                for line in fh:
                    decided += '"event": "choice"' in line
                    imported += '"event": "imported"' in line
        except OSError:
            pass
    return decided, imported


def tree_size(path: str) -> tuple[int, int]:
    files = size = 0
    for dirpath, _dirs, names in os.walk(path):
        for name in names:
            files += 1
            size += os.path.getsize(os.path.join(dirpath, name))
    return files, size


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    variants = common.DATASET_VARIANTS[args.dataset]
    if args.variant is None and len(variants) == 1:
        args.variant = variants[0]
    if args.variant not in variants:
        common.die(f"--variant for the {args.dataset} dataset has to be "
                   f"{' or '.join(variants)}" + (f", not {args.variant}" if args.variant else ""))
    server = mbserver.parse_server(args.server, args.https)
    mode = args.mode or ("full" if args.dataset == "sample" else "tagonly")
    sets = parse_sets(args.sets)
    entries = select_albums(args)
    source_root = common.variant_root(args.dataset, args.variant)
    changed = []
    if args.dataset == "incoming":
        changed = [e["path"] for e in entries if not unchanged(source_root, e)]
        if changed:
            say(f"import: leaving out {len(changed)} releases whose files changed since "
                f"prepare-incoming (first: {changed[0]}); run prepare-incoming again to "
                "get them back")
            entries = [e for e in entries if e["path"] not in set(changed)]
            if not entries:
                common.die("no releases left to import")
    to_copy = copy_bytes(args.dataset, entries) if mode == "full" else 0
    if to_copy > args.max_copy_gb * 1e9:
        common.die(f"--mode full would copy {common.human_bytes(to_copy)} of music; narrow the "
                   f"selection with --limit or --only, or raise --max-copy-gb "
                   f"(now {args.max_copy_gb:g})")

    ratelimit = args.ratelimit if args.ratelimit is not None else (1 if server.public else 100)
    if ratelimit < 1:
        common.die("--ratelimit must be a positive integer")
    jobs = max(1, min(args.jobs, len(entries)))
    if server.public:
        if ratelimit != 1:
            say("import: musicbrainz.org is always queried at 1 request/second; "
                "ignoring --ratelimit")
            ratelimit = 1
        if jobs != 1:
            common.die("--jobs is not allowed with musicbrainz.org: every beets process "
                       "would add another request per second")
        if args.full_speed:
            common.die("--full-speed is for a private mirror, not for musicbrainz.org")
        if any(k.startswith("musicbrainz.ratelimit") for k in sets):
            common.die("rate limit settings cannot be changed for musicbrainz.org")
        if len(entries) > PUBLIC_ALBUM_LIMIT and not args.public_ok:
            common.die(f"{len(entries)} albums against the public server; use --limit, or "
                       f"--public-ok if you really mean it (the limit without is "
                       f"{PUBLIC_ALBUM_LIMIT})")

    if args.full_speed and not os.path.isfile(os.path.join(PLUGINS_DIR, "localbrainz.py")):
        common.die("--full-speed needs beets/plugins/localbrainz.py, which is not there")

    stamp = os.environ.get("HARNESS_STAMP") or time.strftime("%Y%m%d-%H%M%S")
    name = args.run_name or f"{stamp}-{args.dataset}-{args.variant}-{server.label}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        common.die(f"invalid run name {name!r}: use letters, digits, '.', '_' and '-'")
    run_dir = os.path.join(common.RUNS, name)
    if os.path.exists(run_dir):
        if not args.force and os.listdir(run_dir):
            common.die(f"run {name!r} already exists; choose another --run-name or pass --force")
        common.remove_tree(run_dir, common.RUNS)
    os.makedirs(run_dir)

    shard_entries = [entries[i::jobs] for i in range(jobs)]
    shard_dirs = [run_dir] if jobs == 1 else [os.path.join(run_dir, f"shard-{i + 1:02d}")
                                              for i in range(jobs)]
    beet_argv = ["beet", "-vv", "import", "-q", "-l"]

    meta = {
        "harness_format": HARNESS_FORMAT,
        "run": name,
        "status": "running",
        "dataset": args.dataset,
        "variant": args.variant,
        "mode": mode,
        "server": {"host": server.host, "https": server.https, "base_url": server.base_url,
                   "public": server.public},
        "musicbrainz_config": {"ratelimit": ratelimit, "ratelimit_interval": 1},
        "full_speed": bool(args.full_speed),
        "beets_version": version("beets"),
        "python_version": platform.python_version(),
        "packages": {p: version(p) for p in ("mediafile", "mutagen", "requests",
                                             "requests-ratelimiter", "urllib3")},
        "image": os.environ.get("HARNESS_IMAGE"),
        "limit": args.limit or None,
        "seed": args.seed,
        "only": args.only,
        "set": sets,
        "jobs": jobs,
        "beet_command": beet_argv + ["<import.log>", "<album directories>"],
        "album_count": len(entries),
        "track_count": sum(e["track_count"] for e in entries),
        "ground_truth_albums": sum(1 for e in entries if e["has_ground_truth"]),
        "left_out_because_changed": changed,
        "copy_bytes": to_copy if mode == "full" else None,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "shards": [{"dir": os.path.relpath(d, run_dir), "albums": len(e)}
                   for d, e in zip(shard_dirs, shard_entries)],
        "albums": [e["path"] for e in entries],
    }
    run_json = os.path.join(run_dir, "run.json")
    common.write_json(run_json, meta)
    # Ground truth as it was when the run started: the report must not change
    # when the dataset is prepared again later.
    common.write_jsonl(os.path.join(run_dir, "manifest.jsonl"), entries)
    say(f"import: run {name}: {len(entries)} albums ({meta['track_count']} tracks) of "
        f"{args.dataset}/{args.variant}, mode {mode}, server {server.base_url}, "
        f"musicbrainz.ratelimit {ratelimit}/s"
        f"{', full speed (localbrainz plugin)' if args.full_speed else ''}, "
        f"{jobs} beets process{'es' if jobs > 1 else ''}")

    # --- preflight ------------------------------------------------------------
    if not args.no_preflight:
        probe_entry = next((e for e in entries if e["has_ground_truth"]), entries[0])
        results = mbserver.probe_album(server, probe_entry)
        for r in results:
            say(f"import: preflight {mbserver.describe(r)}")
        meta["preflight"] = results
        if not all(r["ok"] for r in results):
            meta.update(status="preflight-failed", exit_code=EXIT_SERVER,
                        finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            common.write_json(run_json, meta)
            say(f"import: FAILED: {server.base_url} did not pass the preflight check; beets was "
                f"not started (run directory: {common.host_path(run_dir)}). Use --no-preflight "
                "to run anyway.")
            return EXIT_SERVER

    # --- beets ----------------------------------------------------------------
    arg_max = os.sysconf("SC_ARG_MAX")
    commands = []
    for shard_dir, chunk in zip(shard_dirs, shard_entries):
        os.makedirs(shard_dir, exist_ok=True)
        cfg = beets_config(shard_dir, server, ratelimit, mode, sets, args.full_speed)
        meta["musicbrainz_config"] = cfg["musicbrainz"]
        header = ("# Generated by beets/harness import. Paths are container paths:\n"
                  f"# /data is {os.environ.get('HARNESS_HOST_DATA', 'var/beets')}, "
                  "/harness is beets/lib.\n")
        common.write_text(os.path.join(shard_dir, "config.yaml"),
                          header + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))
        cmd = beet_argv + [cfg["import"]["log"]] + [os.path.join(source_root, e["path"]) for e in chunk]
        if sum(len(os.fsencode(a)) + 1 for a in cmd) > arg_max - 200_000:
            common.die("too many album paths for one beet command line; use --jobs to split them")
        commands.append((shard_dir, cmd))

    procs = []
    for shard_dir, cmd in commands:
        log = open(os.path.join(shard_dir, "beet-verbose.log"), "wb")
        env = {**os.environ, "BEETSDIR": shard_dir}
        if mode == "full":
            # beets imports a module called `reflink` for import.reflink; the
            # harness brings a minimal one (see shims/reflink.py).
            env["PYTHONPATH"] = "/harness/shims"
        procs.append((subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT, env=env, cwd=shard_dir), log))

    t0 = last = time.monotonic()
    ends = [None] * len(procs)
    try:
        while any(e is None for e in ends):
            time.sleep(0.2)
            now = time.monotonic()
            for i, (proc, _log) in enumerate(procs):
                if ends[i] is None and proc.poll() is not None:
                    ends[i] = now
            if now - last >= 30:
                last = now
                decided, imported = count_events(shard_dirs)
                say(f"  {common.human_seconds(now - t0)}: {decided}/{len(entries)} albums decided, "
                    f"{imported} imported")
    except BaseException:
        for proc, _log in procs:
            proc.terminate()
        meta.update(status="interrupted", wall_seconds=round(time.monotonic() - t0, 2),
                    finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        common.write_json(run_json, meta)
        raise
    wall = max(ends) - t0
    for (proc, log), shard, end in zip(procs, meta["shards"], ends):
        log.close()
        shard.update(exit_code=proc.returncode, wall_seconds=round(end - t0, 2))
    meta.update(wall_seconds=round(wall, 2),
                finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    # --- library dump -----------------------------------------------------------
    rows = []
    for index, shard_dir in enumerate(shard_dirs):
        if not os.path.exists(os.path.join(shard_dir, "library.db")):
            continue
        env = {**os.environ, "BEETSDIR": shard_dir}
        dump = os.path.join(shard_dir, "albums.jsonl" if jobs > 1 else "albums.jsonl.tmp")
        res = subprocess.run([sys.executable, "/harness/dump_library.py", source_root, str(index),
                              dump, str(common.DATASET_DEPTH[args.dataset])],
                             env=env, capture_output=True, text=True)
        if res.returncode != 0:
            say(f"import: WARNING: library dump failed for {shard_dir}: {res.stderr.strip()[-500:]}")
            meta.setdefault("dump_errors", []).append(res.stderr.strip()[-2000:])
        elif os.path.exists(dump):
            rows += common.read_jsonl(dump)
            if jobs == 1:
                os.unlink(dump)
        # The same library through beets' own CLI, for people.
        with open(os.path.join(shard_dir, "beet-ls-albums.tsv"), "wb") as out:
            out.write(LS_FORMAT.replace("$", "").encode() + b"\n")
            out.flush()
            subprocess.run(["beet", "-c", "/harness/ls-config.yaml", "ls", "-a", "-f", LS_FORMAT],
                           env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL)
    common.write_jsonl(os.path.join(run_dir, "albums.jsonl"), rows)

    if mode == "full":
        files = size = 0
        tagged, untagged = check_copies(rows)
        for shard_dir in shard_dirs:
            lib_dir = os.path.join(shard_dir, "library")
            if os.path.isdir(lib_dir):
                f, s = tree_size(lib_dir)
                files, size = files + f, size + s
                if not args.keep_library:
                    common.remove_tree(lib_dir, common.RUNS)
        meta["library_copy"] = {
            "files": files, "bytes": size, "kept": bool(args.keep_library),
            # Read back from the copies with beets' tag reader, before deleting them.
            "files_with_musicbrainz_ids": tagged,
            "files_without_musicbrainz_ids": untagged,
        }
        if args.dataset == "incoming":
            # Same check as before the import: sizes and modification times.
            meta["library_copy"]["sources_changed_during_run"] = [
                e["path"] for e in entries if not unchanged(source_root, e)]

    # --- verdict ------------------------------------------------------------------
    meta["status"] = "completed"
    common.write_json(run_json, meta)
    run = rundata.Run(name)
    outcomes = run.outcomes()
    counts = {s: sum(1 for o in outcomes.values() if o["status"] == s)
              for s in ("imported", "partial", "skipped", "errored")}
    if mode == "full":
        ends = [ev.get("reflink") or {} for ev in run.tasks if ev.get("event") == "end"]
        meta["library_copy"]["reflinked_files"] = sum(e.get("cloned", 0) for e in ends)
        meta["library_copy"]["copied_files"] = sum(e.get("copied_instead", 0) for e in ends)
    http = run.http_summary()
    problems = rundata.problems(run, outcomes)
    if args.full_speed:
        # The observer records the request spacing of every adapter beets ended
        # up with: the plugin worked if the mirror has its own, shorter one.
        spacings = [b.get("musicbrainz", {}).get("adapter_min_interval", {}).get(server.base_url + "/")
                    for b in run.begins()]
        meta["full_speed_effective"] = bool(spacings) and all(
            s is not None and s < 0.25 for s in spacings)
        if not meta["full_speed_effective"]:
            problems.append("--full-speed was requested but the localbrainz plugin did not "
                            "change the request spacing (see the start of beet-verbose.log)")
    if mode == "full" and meta["library_copy"].get("sources_changed_during_run"):
        problems.append(f"{len(meta['library_copy']['sources_changed_during_run'])} source "
                        "releases changed while the import ran")
    meta.update(
        status="completed-with-problems" if problems else "completed",
        counts={**counts, "http_requests": http["requests"], "http_failures": http["failures"]},
        albums_per_minute=round(len(entries) / wall * 60, 2) if wall > 0 else None,
        problems=problems,
        exit_code=EXIT_PROBLEMS if problems else 0,
    )
    common.write_json(run_json, meta)

    say(f"import: run {name} finished in {common.human_seconds(wall)} "
        f"({meta['albums_per_minute']} albums/minute): {counts['imported']} imported, "
        + (f"{counts['partial']} partly imported, " if counts["partial"] else "")
        + f"{counts['skipped']} skipped, {counts['errored']} errored; "
        f"{http['requests']} HTTP requests, {http['failures']} failed")
    if mode == "full":
        lc = meta["library_copy"]
        say(f"import: library copy: {lc['files']} files, {common.human_bytes(lc['bytes'])}, "
            f"{lc['reflinked_files']} as reflinks and {lc['copied_files']} as plain copies; "
            f"{lc['files_with_musicbrainz_ids']} carry MusicBrainz IDs in their tags, "
            f"{lc['files_without_musicbrainz_ids']} do not; "
            + ("kept" if lc["kept"] else "removed again"))
    for p in problems:
        say(f"import: PROBLEM: {p}")
    say(f"import: run directory {common.host_path(run_dir)}")
    say(f"import: next: beets/harness report {name}")
    return EXIT_PROBLEMS if problems else 0
