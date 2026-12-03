"""Shared helpers for the localbrainz beets harness (runs inside the container).

Container paths (see ../harness for the bind mounts):

    /harness   beets/lib of the repository, read-only
    /music     the real music library, read-only (prepare-sample, prepare-stubs)
    /incoming  a directory of new releases, read-only (the incoming dataset)
    /data      var/beets of the repository: datasets and runs
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sys
import time
from collections import Counter
from collections.abc import Iterable, Iterator

MUSIC = "/music"
INCOMING = "/incoming"
DATA = "/data"
RUNS = os.path.join(DATA, "runs")

DATASETS = ("sample", "stubs", "incoming")
VARIANTS = ("ids", "noids", "asis")

# Tag variants each dataset exists in. `incoming` is used in place and
# read-only, so it only has its tags as they are.
DATASET_VARIANTS = {
    "sample": ("ids", "noids"),
    "stubs": ("ids", "noids"),
    "incoming": ("asis",),
}

# Directory (below /data/<dataset>) that holds each tag variant. The sample's
# `ids` variant is the untouched full copy, hence "orig".
VARIANT_DIRS = {
    "sample": {"ids": "orig", "noids": "noids"},
    "stubs": {"ids": "ids", "noids": "noids"},
}

# Number of path components that name one unit of a dataset: "Artist/Album"
# in the library's layout, one release directory in `incoming`.
DATASET_DEPTH = {"sample": 2, "stubs": 2, "incoming": 1}

AUDIO_EXTS = (".flac", ".mp3", ".m4a", ".mp4", ".ogg", ".opus", ".wav", ".aiff", ".aif",
              ".ape", ".wv", ".mpc", ".wma", ".dsf", ".alac")

# Bump when the on-disk format of a dataset changes in a way that makes
# previously generated data stale; prepare-* then rebuilds everything.
STUB_FORMAT = 1
SAMPLE_FORMAT = 1


def say(msg: str = "") -> None:
    print(msg, file=sys.stderr, flush=True)


def die(msg: str, code: int = 1) -> None:
    say(f"harness: error: {msg}")
    sys.exit(code)


def host_path(path: str) -> str:
    """The host's name for a container path, for messages meant for people."""
    for prefix, env in ((DATA, "HARNESS_HOST_DATA"), (MUSIC, "HARNESS_HOST_MUSIC"),
                        (INCOMING, "HARNESS_HOST_INCOMING")):
        host = os.environ.get(env)
        if host and (path == prefix or path.startswith(prefix + os.sep)):
            return host + path[len(prefix):]
    return path


def variant_root(dataset: str, variant: str) -> str:
    if dataset == "incoming":
        return INCOMING
    return os.path.join(DATA, dataset, VARIANT_DIRS[dataset][variant])


def manifest_path(dataset: str) -> str:
    return os.path.join(DATA, dataset, "manifest.jsonl")


def summary_path(dataset: str) -> str:
    return os.path.join(DATA, dataset, "summary.json")


# --- JSON files -------------------------------------------------------------
# File names in a music library are not guaranteed to be valid UTF-8; Python
# carries undecodable bytes as surrogate escapes, which a strict UTF-8 encoder
# rejects. "surrogateescape" round-trips them instead of crashing.

def _open(path: str, mode: str):
    return open(path, mode, encoding="utf-8", errors="surrogateescape", newline="\n")


def write_json(path: str, obj) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    with _open(tmp, "w") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def read_json(path: str):
    with _open(path, "r") as fh:
        return json.load(fh)


def write_jsonl(path: str, rows: Iterable[dict]) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    with _open(tmp, "w") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False))
            fh.write("\n")
    os.replace(tmp, path)


def read_jsonl(path: str) -> list[dict]:
    """Rows of a JSON Lines file. A truncated last line (a process that died
    mid-write) is ignored rather than fatal."""
    rows = []
    with _open(path, "r") as fh:
        lines = fh.read().split("\n")
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            if i >= len(lines) - 2:
                continue
            raise
    return rows


def write_text(path: str, text: str) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    with _open(tmp, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)


# --- library layout ---------------------------------------------------------

def is_audio(name: str) -> bool:
    return name.lower().endswith(AUDIO_EXTS)


def is_flac(name: str) -> bool:
    return name.lower().endswith(".flac")


def scan_albums(root: str) -> list[str]:
    """Relative paths ("Artist/Album") of every album directory below `root`,
    sorted. The library is exactly two levels deep; hidden entries and stray
    files at the top two levels are ignored."""
    albums = []
    with os.scandir(root) as artists:
        artist_names = sorted(e.name for e in artists
                              if not e.name.startswith(".") and e.is_dir())
    for artist in artist_names:
        with os.scandir(os.path.join(root, artist)) as entries:
            for e in entries:
                if not e.name.startswith(".") and e.is_dir():
                    albums.append(f"{artist}/{e.name}")
    albums.sort()
    return albums


def list_album_files(album_dir: str) -> list[dict]:
    """Regular files directly inside an album directory with size and mtime,
    sorted by name."""
    files = []
    with os.scandir(album_dir) as entries:
        for e in entries:
            if e.name.startswith(".") or not e.is_file():
                continue
            st = e.stat()
            files.append({"name": e.name, "size": st.st_size, "mtime_ns": st.st_mtime_ns})
    files.sort(key=lambda f: f["name"])
    return files


def seeded_order(paths: Iterable[str], seed: int | str) -> list[str]:
    """`paths` in a pseudo-random order that depends only on (seed, path).

    Unlike shuffling a list, the relative order of two albums never changes
    when other albums come or go, and the first N are always a subset of the
    first N+1: `--limit 10` is contained in `--limit 20`.
    """
    def key(p: str) -> bytes:
        return hashlib.sha256(f"{seed}\0{p}".encode("utf-8", "surrogateescape")).digest()

    return sorted(paths, key=key)


def safe_rel(rel: str) -> str:
    """Validate an "Artist/Album" relative path before it is used to build a
    path that may be created or deleted."""
    parts = rel.split("/")
    if len(parts) != 2 or any(p in ("", ".", "..") or "\0" in p for p in parts):
        die(f"refusing suspicious album path {rel!r}")
    return rel


def remove_tree(path: str, must_be_under: str) -> None:
    """rm -rf with a guard: `path` has to be strictly below `must_be_under`,
    which in turn has to be below /data."""
    real, base = os.path.realpath(path), os.path.realpath(must_be_under)
    if not (base == DATA or base.startswith(DATA + os.sep)) or not real.startswith(base + os.sep):
        die(f"refusing to delete {path!r}: not below {must_be_under!r}")
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def prune_empty_dirs(root: str) -> None:
    """Remove empty artist directories left behind below `root`."""
    if not os.path.isdir(root):
        return
    with os.scandir(root) as entries:
        names = [e.name for e in entries if e.is_dir(follow_symlinks=False)]
    for name in names:
        with contextlib.suppress(OSError):  # not empty
            os.rmdir(os.path.join(root, name))


# --- small utilities --------------------------------------------------------

def plurality(values: Iterable) -> tuple[object, int]:
    """Most common non-empty value and its count ((None, 0) if there is none)."""
    counts = Counter(v for v in values if v not in (None, ""))
    if not counts:
        return None, 0
    return counts.most_common(1)[0]


def human_bytes(n: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or unit == "TiB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TiB"


def human_seconds(s: float) -> str:
    if s < 60:
        return f"{s:.1f}s"
    m, sec = divmod(int(round(s)), 60)
    if m < 60:
        return f"{m}m{sec:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m{sec:02d}s"


class Progress:
    """Occasional one-line progress reports on stderr (no terminal tricks, so
    the output stays readable in a log file)."""

    def __init__(self, total: int, what: str, every: float = 5.0):
        self.total, self.what, self.every = total, what, every
        self.done = 0
        self.t0 = self.last = time.monotonic()

    def tick(self, n: int = 1) -> None:
        self.done += n
        now = time.monotonic()
        if now - self.last >= self.every and self.done < self.total:
            self.last = now
            rate = self.done / max(now - self.t0, 1e-9)
            eta = (self.total - self.done) / rate if rate else 0
            say(f"  {self.done}/{self.total} {self.what} "
                f"({rate:.0f}/s, about {human_seconds(eta)} left)")

    def elapsed(self) -> float:
        return time.monotonic() - self.t0


def chunks(seq: list, n: int) -> Iterator[list]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
