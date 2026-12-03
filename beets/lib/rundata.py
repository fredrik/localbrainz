"""Reading a run directory back: what happened to every album.

Sources, in order of authority:

    run.json              what the harness asked beets to do
    tasks.jsonl           the importer's decisions and the albums that reached
                          the library, recorded by the lbtrace plugin
    http.jsonl            every HTTP request, recorded by the lbtrace plugin
    albums.jsonl          dump of the beets library after the import
    import.log            beets' own import log (skip / duplicate-* lines)

With --jobs N>1 the per-process files live in shard-NN/ subdirectories.
"""

from __future__ import annotations

import os
import re
import statistics
from collections import Counter, defaultdict
from urllib.parse import parse_qsl, urlsplit

import common

MBID_IN_PATH = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def resolve_run(name: str) -> str:
    """Directory of a run given its name (or a path ending in its name)."""
    name = name.rstrip("/").rsplit("/", 1)[-1]
    path = os.path.join(common.RUNS, name)
    if not name or not os.path.isfile(os.path.join(path, "run.json")):
        known = sorted(d for d in os.listdir(common.RUNS)
                       if os.path.isfile(os.path.join(common.RUNS, d, "run.json"))
                       ) if os.path.isdir(common.RUNS) else []
        common.die(f"no run named {name!r} in {common.host_path(common.RUNS)}"
                   + (f"; known runs: {', '.join(known[-15:])}" if known else ""))
    return path


def is_http_failure(rec: dict) -> bool:
    """A request whose outcome makes the album's result untrustworthy.
    404 is a valid answer (the MBID does not exist on that server)."""
    if rec.get("error") is not None:
        return True
    status = rec.get("status") or 0
    return status >= 400 and status != 404


def endpoint(rec: dict) -> str:
    """Request shape with the variable parts masked, e.g.
    "GET /ws/2/release/<mbid>?inc=artists+media+...&fmt=json"."""
    parts = urlsplit(rec.get("url") or "")
    path = MBID_IN_PATH.sub("<mbid>", parts.path)
    params = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "query":
            # keep the field names of the Lucene query, mask the terms
            value = re.sub(r"\((?:\\.|[^)\\])*\)", "(...)", value)
        elif MBID_IN_PATH.fullmatch(value):
            value = "<mbid>"
        elif key == "offset":
            value = "<n>"
        params.append(f"{key}={value.replace(' ', '+')}")
    return f"{rec.get('method', 'GET')} {path}" + (f"?{'&'.join(params)}" if params else "")


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def latency_stats(seconds: list[float]) -> dict:
    if not seconds:
        return {"count": 0}
    return {
        "count": len(seconds),
        "mean": round(statistics.fmean(seconds), 4),
        "median": round(statistics.median(seconds), 4),
        "p95": round(quantile(seconds, 0.95), 4),
        "max": round(max(seconds), 4),
        "total": round(sum(seconds), 2),
    }


class Run:
    def __init__(self, name: str):
        self.dir = resolve_run(name)
        self.name = os.path.basename(self.dir)
        self.meta = common.read_json(os.path.join(self.dir, "run.json"))
        self.dataset = self.meta["dataset"]
        self.variant = self.meta["variant"]
        self.source_root = common.variant_root(self.dataset, self.variant)
        self.shards = [os.path.normpath(os.path.join(self.dir, s["dir"]))
                       for s in self.meta.get("shards", [])] or [self.dir]
        self.tasks: list[dict] = []
        self.http: list[dict] = []
        self.import_log: dict[str, list[str]] = defaultdict(list)  # rel -> verbs
        for index, shard in enumerate(self.shards):
            for row in self._jsonl(shard, "tasks.jsonl"):
                row["shard"] = index
                self.tasks.append(row)
            for row in self._jsonl(shard, "http.jsonl"):
                row["shard"] = index
                self.http.append(row)
            self._read_import_log(os.path.join(shard, "import.log"))
        self.albums = self._jsonl(self.dir, "albums.jsonl")

    @staticmethod
    def _jsonl(directory: str, name: str) -> list[dict]:
        path = os.path.join(directory, name)
        return common.read_jsonl(path) if os.path.exists(path) else []

    def manifest(self) -> list[dict]:
        """Ground truth of the attempted albums: the snapshot taken when the
        run started, so that preparing the dataset again cannot change it."""
        return (self._jsonl(self.dir, "manifest.jsonl")
                or common.read_jsonl(common.manifest_path(self.dataset)))

    def rel(self, container_path: str | None) -> str | None:
        """ "/data/stubs/noids/Artist/Album[/file]" -> "Artist/Album"."""
        prefix = self.source_root + "/"
        if not container_path or not container_path.startswith(prefix):
            return None
        parts = container_path[len(prefix):].split("/")
        return "/".join(parts[:2]) if len(parts) >= 2 else None

    def _read_import_log(self, path: str) -> None:
        if not os.path.exists(path):
            return
        attempted = set(self.meta["albums"])
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            for line in fh:
                verb, _, rest = line.rstrip("\n").partition(" ")
                if verb in ("skip", "asis", "duplicate-keep", "duplicate-skip", "duplicate-replace"):
                    # beets joins several paths with "; ", which may also be
                    # part of a directory name: try the whole line first.
                    rel = self.rel(rest)
                    if rel not in attempted:
                        rel = self.rel(rest.split("; ")[0])
                    if rel:
                        self.import_log[rel].append(verb)

    # --- per-album outcomes --------------------------------------------------

    def outcomes(self) -> dict[str, dict]:
        """One outcome dict per attempted album, keyed by "Artist/Album"."""
        choices: dict[str, dict] = {}
        imported: dict[str, dict] = {}
        logs: dict[str, list[dict]] = defaultdict(list)
        for ev in self.tasks:
            kind = ev.get("event")
            if kind in ("choice", "imported"):
                rel = self.rel((ev.get("paths") or [None])[0])
                if rel is not None:
                    (choices if kind == "choice" else imported)[rel] = ev
            elif kind == "log" and ev.get("level") in ("ERROR", "CRITICAL"):
                rel = self.rel(ev.get("task"))
                if rel is not None:
                    logs[rel].append(ev)
        http: dict[str, list[dict]] = defaultdict(list)
        for rec in self.http:
            rel = self.rel(rec.get("task"))
            if rel is not None:
                http[rel].append(rec)
        library = {(row.get("shard", 0), row["id"]): row for row in self.albums}
        by_source = {row["source"]: row for row in self.albums if row.get("source")}

        out = {}
        for rel in self.meta["albums"]:
            choice, imp = choices.get(rel), imported.get(rel)
            if imp is None and rel in by_source:
                # The observer has no record, but the library holds items whose
                # paths are inside this directory: it was imported.
                row = by_source[rel]
                imp = {"shard": row.get("shard", 0), "album_id": row["id"], "items": [],
                       "n_items": row["item_count"], "from_dump_only": True}
            reqs = http.get(rel, [])
            failures = [r for r in reqs if is_http_failure(r)]
            searches = [r for r in reqs if urlsplit(r.get("url") or "").path.endswith("/ws/2/release")]
            lookups = [m.group(0) for r in reqs
                       for m in [MBID_IN_PATH.search(urlsplit(r.get("url") or "").path)] if m]
            o = {
                "path": rel,
                "status": None,
                "detail": "",
                "choice": choice.get("choice") if choice else None,
                "rec": choice.get("rec") if choice else None,
                "lookup_seconds": choice.get("lookup_seconds") if choice else None,
                "n_candidates": choice.get("n_candidates") if choice else None,
                "candidates": choice.get("candidates", []) if choice else [],
                "id_lookup": bool(choice and choice["source"].get("mb_albumid")
                                  and choice["source"].get("id_consensus")),
                "chosen": None,
                "items": imp.get("items", []) if imp else [],
                "http_requests": len(reqs),
                "http_failures": len(failures),
                "http_seconds": round(sum(r.get("net") or 0 for r in reqs), 3),
                "searches": len(searches),
                "lookups": lookups,
                "errors": [f"{r.get('method')} {r.get('url')} -> "
                           f"{r.get('error') or 'HTTP ' + str(r.get('status'))}"
                           for r in failures] + [ev["message"] for ev in logs.get(rel, [])],
                "import_log": self.import_log.get(rel, []),
            }
            if imp:
                row = library.get((imp.get("shard", 0), imp.get("album_id"))) or {}
                match = (choice or {}).get("match") or {}
                o["chosen"] = {
                    "mb_albumid": row.get("mb_albumid") or imp.get("mb_albumid"),
                    "mb_releasegroupid": row.get("mb_releasegroupid") or imp.get("mb_releasegroupid"),
                    "albumartist": row.get("albumartist") or imp.get("albumartist"),
                    "album": row.get("album") or imp.get("album"),
                    "year": row.get("year") or imp.get("year"),
                    "item_count": row.get("item_count", imp.get("n_items")),
                    "country": match.get("country"),
                    "media": match.get("media"),
                    "label": match.get("label"),
                    "catalognum": match.get("catalognum"),
                    "albumdisambig": match.get("albumdisambig"),
                    "distance": match.get("distance"),
                    "penalties": match.get("penalties"),
                    "release_tracks": match.get("tracks"),
                    "in_library_dump": bool(row),
                }
                # Second opinion on where the album came from: in tagonly mode
                # the library stores the source paths themselves.
                dumped = by_source.get(rel)
                if dumped is not None and (dumped["id"], dumped.get("shard", 0)) != (
                        imp.get("album_id"), imp.get("shard", 0)):
                    o["errors"].append("observer and library dump disagree about the source "
                                       "directory of this album")
                elif self.meta.get("mode") == "tagonly" and dumped is None:
                    o["errors"].append("the observer saw this album imported but the library "
                                       "dump has no album with items from this directory")

            if choice is None and imp is None:
                o["status"] = "errored"
                o["detail"] = "beets never reached a decision for this directory"
                # e.g. "No files imported from <directory>"
                album_dir = os.path.join(self.source_root, rel)
                o["errors"] += [ev["message"] for ev in self.tasks
                                if ev.get("event") == "log" and album_dir in ev.get("message", "")][:3]
            elif o["errors"]:
                o["status"] = "errored"
                o["detail"] = (f"{len(failures)} of {len(reqs)} HTTP requests failed" if failures
                               else "beets logged an error while looking this album up")
                if imp is not None:
                    o["detail"] += "; beets imported it anyway"
                elif o["choice"] == "SKIP":
                    o["detail"] += "; beets skipped it"
                o["imported_despite_errors"] = imp is not None
            elif imp is not None:
                o["status"] = "imported"
                o["detail"] = "as-is, no match applied" if o["choice"] == "ASIS" else ""
            elif o["choice"] == "SKIP" or "duplicate-skip" in o["import_log"]:
                o["status"] = "skipped"
                if "duplicate-skip" in o["import_log"]:
                    o["detail"] = "duplicate of an album imported earlier in the run"
                elif not o["n_candidates"]:
                    o["detail"] = "no candidates found"
                else:
                    best = o["candidates"][0]
                    o["detail"] = (f"no strong recommendation (rec={o['rec']}, "
                                   f"best distance {best['distance']:.3f})")
            else:
                o["status"] = "errored"
                o["detail"] = f"decision was {o['choice']} but the album never reached the library"
            out[rel] = o
        return out

    # --- run-level facts -----------------------------------------------------

    def begin(self) -> dict:
        return next((ev for ev in self.tasks if ev.get("event") == "begin"), {})

    def unattributed_errors(self) -> list[str]:
        return [ev["message"] for ev in self.tasks
                if ev.get("event") == "log" and ev.get("level") in ("ERROR", "CRITICAL")
                and self.rel(ev.get("task")) is None]

    def observer_errors(self) -> list[str]:
        return [f"{ev.get('where')}: {ev.get('error')}" for ev in self.tasks
                if ev.get("event") == "observer_error"]

    def http_summary(self) -> dict:
        ok = [r for r in self.http if not is_http_failure(r)]
        groups: dict[str, list[dict]] = defaultdict(list)
        for rec in self.http:
            groups[endpoint(rec)].append(rec)
        endpoints = []
        for shape, recs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            statuses = Counter(str(r["status"]) if r.get("status") is not None else "exception"
                               for r in recs)
            endpoints.append({
                "endpoint": shape,
                "statuses": dict(statuses),
                **latency_stats([r["net"] for r in recs if r.get("net") is not None]),
                "count": len(recs),
            })
        return {
            "requests": len(self.http),
            "failures": sum(1 for r in self.http if is_http_failure(r)),
            "not_found": sum(1 for r in self.http if r.get("status") == 404),
            "retried": sum(1 for r in self.http if r.get("retries")),
            "hosts": sorted({urlsplit(r.get("url") or "").scheme + "://"
                             + urlsplit(r.get("url") or "").netloc for r in self.http}),
            "latency": latency_stats([r["net"] for r in ok if r.get("net") is not None]),
            "rate_limit_wait_seconds": round(sum(r.get("wait") or 0 for r in self.http), 1),
            "bytes": sum(r.get("bytes") or 0 for r in self.http),
            "endpoints": endpoints,
        }


def problems(run: Run, outcomes: dict[str, dict]) -> list[str]:
    """Reasons why the numbers of a run should not be trusted as they are."""
    meta, out = run.meta, []
    for shard in meta.get("shards", []):
        if shard.get("exit_code") not in (0, None):
            where = f" in {shard['dir']}" if shard["dir"] != "." else ""
            out.append(f"beet exited with status {shard['exit_code']}{where}; "
                       "see the end of beet-verbose.log")
    if meta.get("status") not in ("completed", "completed-with-problems"):
        out.append(f"run status is {meta.get('status')!r}")
    errored = [o for o in outcomes.values() if o["status"] == "errored"]
    if errored:
        out.append(f"{len(errored)} of {len(outcomes)} albums errored")
    failures = sum(1 for r in run.http if is_http_failure(r))
    if failures:
        out.append(f"{failures} of {len(run.http)} HTTP requests failed")
    if outcomes and not run.http:
        out.append("beets made no HTTP request at all")
    base = meta.get("server", {}).get("base_url")
    other = [h for h in run.http_summary()["hosts"] if h != base]
    if other:
        out.append(f"requests went to unexpected hosts: {', '.join(other)}")
    for msg in run.unattributed_errors()[:5]:
        out.append(f"beets logged an error: {msg[:300]}")
    for msg in run.observer_errors()[:5]:
        out.append(f"observer plugin error: {msg}")
    return out
