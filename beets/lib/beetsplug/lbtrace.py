"""lbtrace: passive observer plugin for the localbrainz beets harness.

Loaded only by harness-generated configurations. It never changes what beets
does and makes no network requests of its own; it records, as JSON Lines in
the directory given by `lbtrace.dir`:

    tasks.jsonl   one "choice" record per album the importer decided on
                  (source directory, recommendation, candidates and their
                  distances, chosen match), one "imported" record per album
                  that reached the library (source directory -> library
                  album id), "log" records for every warning/error beets
                  logged, plus "begin"/"end" markers.
    http.jsonl    one record per HTTP request made through `requests`
                  (URL, status or exception, timing, size), attributed to
                  the album whose lookup was in progress.

The HTTP records come from wrapping requests.Session.request and
requests.adapters.HTTPAdapter.send; both wrappers only measure and then
call the original.

Every record carries `toppath`, the directory that was given to `beet import`
and that the task was found in, so that a result can be traced back to its
dataset entry even when beets splits one directory into several albums or
merges several disc directories into one. For each MusicBrainz release beets
parses, all labels, catalogue numbers and medium formats are kept as well,
because beets' own candidate only holds the first label.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from urllib.parse import urlencode

import requests
from requests.adapters import HTTPAdapter

import beets
from beets import logging as beets_logging
from beets import plugins
from beets.plugins import BeetsPlugin

MAX_CANDIDATES = 8


def _path(p) -> str:
    return os.fsdecode(p) if isinstance(p, bytes) else str(p)


class _LogTap(logging.Handler):
    """Forward WARNING and ERROR records of the beets logger to the plugin."""

    def __init__(self, plugin: "LBTracePlugin") -> None:
        super().__init__(level=logging.WARNING)
        self.plugin = plugin

    def emit(self, record) -> None:
        try:
            self.plugin._on_log(record)
        except Exception:
            pass


class LBTracePlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.config.add({"dir": None})
        self._lock = threading.Lock()
        self._local = threading.local()
        self._current: str | None = None  # album whose lookup is running
        self._current_top: str | None = None  # and the directory it was found in
        self._lookup_thread: int | None = None
        self._starts: dict[str, float] = {}
        self._releases: dict[str, dict] = {}  # release MBID -> facts beets drops
        self._counts = {"choice": 0, "imported": 0, "http": 0, "http_errors": 0, "log_errors": 0}
        self._tasks_fh = self._http_fh = None

        outdir = self.config["dir"].get()
        if not outdir:
            return  # not configured: stay inert
        outdir = str(outdir)
        self._tasks_fh = open(os.path.join(outdir, "tasks.jsonl"), "a", encoding="ascii")
        self._http_fh = open(os.path.join(outdir, "http.jsonl"), "a", encoding="ascii")
        self._install_http_hooks()
        # beets keeps its loggers in its own logging manager.
        beets_logging.getLogger("beets").addHandler(_LogTap(self))

        self.register_listener("import_begin", self.on_import_begin)
        self.register_listener("import_task_start", self.on_task_start)
        self.register_listener("import_task_choice", self.on_task_choice)
        self.register_listener("import_task_files", self.on_task_files)
        self.register_listener("import", self.on_import_end)
        self.register_listener("mb_album_extract", self.on_album_extract)

    # --- output ------------------------------------------------------------

    def _write(self, fh, record: dict) -> None:
        # ensure_ascii keeps undecodable path bytes (surrogate escapes) intact.
        line = json.dumps(record, ensure_ascii=True, default=str)
        with self._lock:
            fh.write(line + "\n")
            fh.flush()

    def _event(self, record: dict) -> None:
        self._write(self._tasks_fh, {"ts": round(time.time(), 3), **record})

    def _guard(self, what: str, func, *args) -> None:
        """Run a listener body; an exception in here must never reach beets."""
        try:
            func(*args)
        except Exception as exc:  # pragma: no cover - defensive
            try:
                self._event({"event": "observer_error", "where": what,
                             "error": f"{type(exc).__name__}: {exc}"})
            except Exception:
                pass

    # --- HTTP --------------------------------------------------------------

    def _install_http_hooks(self) -> None:
        plugin = self
        orig_request = requests.Session.request
        orig_send = HTTPAdapter.send

        def request(session, method, url, *args, **kwargs):
            rec = {
                "ts": round(time.time(), 3),
                "task": plugin._current,
                "toppath": plugin._current_top,
                "method": str(method).upper(),
                "url": None,
                "status": None,
                "error": None,
                "sends": 0,
            }
            state = {"t_net": None, "ttfb": None}
            plugin._local.rec, plugin._local.state = rec, state
            t0 = time.monotonic()
            try:
                resp = orig_request(session, method, url, *args, **kwargs)
            except BaseException as exc:
                rec["error"] = f"{type(exc).__name__}: {exc}"[:600]
                raise
            else:
                try:
                    rec["status"] = resp.status_code
                    rec["url"] = resp.url or rec["url"]
                    rec["bytes"] = len(resp.content) if resp._content_consumed else None
                    history = getattr(getattr(resp.raw, "retries", None), "history", ()) or ()
                    rec["retries"] = len(history)
                    if history:
                        rec["retry_causes"] = [
                            h.status if h.status is not None else type(h.error).__name__
                            for h in history
                        ]
                    if resp.history:
                        rec["redirects"] = [r.status_code for r in resp.history]
                except Exception:
                    pass
                return resp
            finally:
                t1 = time.monotonic()
                plugin._local.rec = plugin._local.state = None
                try:
                    if rec["url"] is None:  # never reached an adapter
                        params = kwargs.get("params")
                        rec["url"] = f"{url}?{urlencode(params)}" if params else str(url)
                    rec["seconds"] = round(t1 - t0, 4)
                    if state["t_net"] is not None:
                        # time spent waiting in beets' rate limiters
                        rec["wait"] = round(state["t_net"] - t0, 4)
                        # first byte sent -> body fully read (incl. urllib3 retries)
                        rec["net"] = round(t1 - state["t_net"], 4)
                        rec["ttfb"] = state["ttfb"]
                    plugin._record_http(rec)
                except Exception:
                    pass

        def send(adapter, request_, *args, **kwargs):
            rec = getattr(plugin._local, "rec", None)
            state = getattr(plugin._local, "state", None)
            t = time.monotonic()
            if rec is not None and state is not None:
                rec["sends"] += 1
                if state["t_net"] is None:
                    state["t_net"] = t
                    rec["url"] = request_.url
            resp = orig_send(adapter, request_, *args, **kwargs)
            if state is not None and state["ttfb"] is None:
                state["ttfb"] = round(time.monotonic() - t, 4)
            return resp

        requests.Session.request = request
        HTTPAdapter.send = send

    def _record_http(self, rec: dict) -> None:
        failed = rec["error"] is not None or (rec["status"] or 0) >= 400
        self._counts["http"] += 1
        if failed and rec["status"] != 404:
            self._counts["http_errors"] += 1
        self._write(self._http_fh, rec)
        outcome = rec["error"] if rec["error"] is not None else rec["status"]
        self._log.debug("{} {} -> {} ({}s net, {}s rate-limit wait, {} bytes)",
                        rec["method"], rec["url"], outcome, rec.get("net"),
                        rec.get("wait"), rec.get("bytes"))

    # --- logging tap -------------------------------------------------------

    def _on_log(self, record) -> None:
        thread = threading.current_thread()
        # Lookups run on the importer's lookup thread and on the short-lived
        # worker threads it starts for the metadata source plugins. Messages
        # from any other pipeline stage cannot be attributed to an album.
        during_lookup = (thread.ident == self._lookup_thread
                         or thread.name.startswith("ThreadPoolExecutor"))
        if record.levelno >= logging.ERROR:
            self._counts["log_errors"] += 1
        self._event({
            "event": "log",
            "level": record.levelname,
            "logger": record.name,
            "task": self._current if during_lookup else None,
            "toppath": self._current_top if during_lookup else None,
            "thread": thread.name,
            "message": record.getMessage()[:2000],
        })

    # --- importer events ---------------------------------------------------

    @staticmethod
    def _key(task) -> str:
        return "; ".join(_path(p) for p in task.paths)

    @staticmethod
    def _top(task) -> str | None:
        top = getattr(task, "toppath", None)
        return _path(top) if top else None

    def on_album_extract(self, data) -> None:
        # beets sends this for every MusicBrainz release it turns into a
        # candidate, and merges whatever a listener returns into it: return
        # nothing.
        self._guard("mb_album_extract", self._album_extract, data)

    def _album_extract(self, release) -> None:
        infos = release.get("label_info") or []
        self._releases[release["id"]] = {
            "labels": [i["label"]["name"] for i in infos if i.get("label")],
            "catalognums": [i["catalog_number"] for i in infos if i.get("catalog_number")],
            "barcode": release.get("barcode") or None,
            "formats": [m.get("format") for m in release.get("media") or [] if m.get("format")],
        }

    def _candidate(self, match) -> dict:
        info, dist = match.info, match.distance
        out = {
            "album_id": info.get("album_id"),
            "releasegroup_id": info.get("releasegroup_id"),
            "artist": info.get("artist"),
            "album": info.get("album"),
            "year": info.get("year"),
            "original_year": info.get("original_year"),
            "country": info.get("country"),
            "media": info.get("media"),
            "mediums": info.get("mediums"),
            "label": info.get("label"),
            "catalognum": info.get("catalognum"),
            "albumdisambig": info.get("albumdisambig"),
            "albumstatus": info.get("albumstatus"),
            "albumtype": info.get("albumtype"),
            "data_source": info.get("data_source"),
            "tracks": len(info.get("tracks") or ()),
            "distance": round(float(dist), 6),
            "penalties": {k: round(float(v), 6) for k, v in dist.items()},
        }
        out.update(self._releases.get(info.get("album_id"), {}))
        mapping = getattr(match, "mapping", None)
        if mapping is not None:
            out["matched_items"] = len(mapping)
            out["extra_items"] = len(match.extra_items)
            out["extra_tracks"] = len(match.extra_tracks)
        return out

    def on_import_begin(self, session) -> None:
        self._guard("import_begin", self._import_begin, session)

    def _import_begin(self, session) -> None:
        record = {
            "event": "begin",
            "beets_version": beets.__version__,
            "paths": len(session.paths),
            "plugins": sorted(p.name for p in plugins.find_plugins()),
        }
        for plugin in plugins.find_plugins():
            api = getattr(plugin, "mb_api", None) if plugin.name == "musicbrainz" else None
            if api is not None:
                # What beets itself resolved from the configuration.
                record["musicbrainz"] = {
                    "api_root": api.api_root,
                    "requests_per_second": api.rate_limit,
                    "user_agent": api.session.headers.get("User-Agent"),
                    "adapter_min_interval": {
                        prefix: getattr(adapter, "rate_limit", None)
                        for prefix, adapter in api.session.adapters.items()
                    },
                }
        self._event(record)

    def on_task_start(self, session, task) -> None:
        self._guard("import_task_start", self._task_start, task)

    def _task_start(self, task) -> None:
        key = self._key(task)
        self._lookup_thread = threading.get_ident()
        self._starts[key] = time.monotonic()
        self._current, self._current_top = key, self._top(task)

    def on_task_choice(self, session, task) -> None:
        self._guard("import_task_choice", self._task_choice, task)

    def _task_choice(self, task) -> None:
        key = self._key(task)
        started = self._starts.pop(key, None)
        source = task.source
        candidates = list(task.candidates or [])
        self._counts["choice"] += 1
        self._event({
            "event": "choice",
            "task": key,
            "toppath": self._top(task),
            "paths": [_path(p) for p in task.paths],
            "is_album": bool(task.is_album),
            "n_items": len(task.items),
            "choice": getattr(task.choice_flag, "name", str(task.choice_flag)),
            "rec": getattr(task.rec, "name", None),
            "lookup_seconds": round(time.monotonic() - started, 4) if started else None,
            "source": {
                "artist": source.artist,
                "album": source.name,
                "mb_albumid": source.id or None,
                "id_consensus": bool(source.id_consensus),
                "va_likely": bool(source.va_likely),
            },
            "n_candidates": len(candidates),
            "candidates": [self._candidate(c) for c in candidates[:MAX_CANDIDATES]],
            "match": self._candidate(task.match) if task.match is not None else None,
        })

    def on_task_files(self, session, task) -> None:
        self._guard("import_task_files", self._task_files, task)

    def _task_files(self, task) -> None:
        items = task.imported_items()
        old_paths = list(getattr(task, "old_paths", []) or [])
        record = {
            "event": "imported",
            "task": self._key(task),
            "toppath": self._top(task),
            "paths": [_path(p) for p in task.paths],
            "is_album": bool(task.is_album),
            "choice": getattr(task.choice_flag, "name", str(task.choice_flag)),
            "n_items": len(items),
            "items": [
                {
                    "src": _path(old_paths[i]) if i < len(old_paths) else None,
                    "dst": _path(item.path),
                    "disc": item.disc,
                    "track": item.track,
                    "title": item.title,
                    "mb_trackid": item.mb_trackid or None,
                    "mb_releasetrackid": item.mb_releasetrackid or None,
                }
                for i, item in enumerate(items)
            ],
        }
        album = getattr(task, "album", None) if task.is_album else None
        if album is not None:
            record.update(
                album_id=album.id,
                mb_albumid=album.mb_albumid or None,
                mb_releasegroupid=album.mb_releasegroupid or None,
                albumartist=album.albumartist,
                album=album.album,
                year=album.year,
            )
        self._counts["imported"] += 1
        self._event(record)

    def on_import_end(self, lib, paths) -> None:
        self._guard("import", self._import_end)

    def _import_end(self) -> None:
        record = {"event": "end", **self._counts}
        # With import.reflink the harness' stand-in for the `reflink` package
        # counts how many files were cloned and how many beets had to copy.
        shim = sys.modules.get("reflink")
        if shim is not None and hasattr(shim, "cloned"):
            record["reflink"] = {"cloned": shim.cloned, "copied_instead": shim.failed}
        self._event(record)
