"""The MusicBrainz server a run talks to: argument parsing, the beets
configuration for it, and probe requests that mirror what beets sends.

Everything about beets' behaviour encoded here was read from the installed
beets (beetsplug/_utils/musicbrainz.py, beetsplug/_utils/requests.py); see
README.md, "How beets 2.14.1 talks to MusicBrainz".
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import requests

import common

PUBLIC_HOST = "musicbrainz.org"

# beets retries a failed request 6 times with exponential backoff and gives
# every attempt 10 seconds (TimeoutAndRetrySession). A probe makes one attempt.
BEETS_TIMEOUT = 10
PROBE_TIMEOUT = (5, 30)
PROBE_ATTEMPTS = 3
TRANSIENT_STATUSES = (429, 500, 502, 503, 504)  # beets' own retry list


@dataclass(frozen=True)
class Server:
    host: str  # "host" or "host:port", exactly what goes into musicbrainz.host
    https: bool
    public: bool

    @property
    def base_url(self) -> str:
        return f"http{'s' if self.https else ''}://{self.host}"

    @property
    def label(self) -> str:
        """File-name friendly form, e.g. 127.0.0.1-5000."""
        return "".join(c if c.isalnum() or c in ".-" else "-" for c in self.host).strip("-")


def parse_server(value: str, https: bool) -> Server:
    host = value.strip()
    if "://" in host:
        scheme, host = host.split("://", 1)
        if scheme not in ("http", "https"):
            common.die(f"unsupported scheme in --server {value!r}")
        https = https or scheme == "https"
    host = host.split("/", 1)[0]
    if not host or any(c.isspace() for c in host):
        common.die(f"cannot parse --server {value!r}; expected HOST or HOST:PORT")
    name = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.split(":")[0]
    name = name.lower().rstrip(".")
    public = name == PUBLIC_HOST or name.endswith("." + PUBLIC_HOST)
    if public:
        # beets hard-codes https and 1 request/second only for the exact host
        # name "musicbrainz.org"; any other spelling of the public server
        # would be treated as a private mirror and could be hammered.
        if host.lower() != PUBLIC_HOST:
            common.die(f"for the public server use exactly `--server {PUBLIC_HOST}`")
        https = True
    return Server(host=host, https=https, public=public)


def beets_user_agent() -> str:
    """The User-Agent beets sends (beetsplug/_utils/requests.py)."""
    import beets

    return f"beets/{beets.__version__} https://beets.io/"


def release_includes() -> list[str]:
    from beetsplug._utils.musicbrainz import RELEASE_INCLUDES

    return list(RELEASE_INCLUDES)


def search_query(artist: str | None, album: str | None, va: bool = False) -> str:
    """The Lucene query beets builds for an album search with default
    settings (MusicBrainzPlugin.get_album_criteria + MusicBrainzAPI.search)."""
    from beetsplug._utils.musicbrainz import MusicBrainzAPI
    from beetsplug.musicbrainz import VARIOUS_ARTISTS_ID

    criteria = {"release": album or ""}
    criteria.update({"arid": VARIOUS_ARTISTS_ID} if va else {"artist": artist or ""})
    return " ".join(filter(None, (MusicBrainzAPI.format_search_term(k, v.lower().strip())
                                  for k, v in criteria.items())))


def probe(server: Server, kind: str, *, mbid: str | None = None, artist: str | None = None,
          album: str | None = None, session: requests.Session | None = None) -> dict:
    """Send one request the way beets would and describe the outcome.

    kind "lookup": GET /ws/2/release/<mbid>?inc=...&fmt=json
    kind "search": GET /ws/2/release?query=...&limit=5&fmt=json
    """
    session = session or requests.Session()
    session.headers["User-Agent"] = beets_user_agent()
    if kind == "lookup":
        url = f"{server.base_url}/ws/2/release/{mbid}"
        params = {"inc": "+".join(release_includes()), "fmt": "json"}
    else:
        # Same parameter order as beets, so that the URL is identical.
        url = f"{server.base_url}/ws/2/release"
        params = {"limit": 5, "query": search_query(artist, album), "fmt": "json"}
    out = {"kind": kind, "url": url, "params": params, "ok": False, "status": None,
           "seconds": None, "bytes": None, "attempts": 0, "note": ""}
    # "Busy" answers are routine on the public server, and beets itself
    # retries them (up to 6 times): give the server three chances.
    for attempt in range(PROBE_ATTEMPTS):
        if attempt:
            time.sleep(2.0 * attempt)
        out["attempts"] += 1
        t0 = time.monotonic()
        try:
            resp = session.get(url, params=params, timeout=PROBE_TIMEOUT)
        except requests.RequestException as exc:
            out["seconds"] = round(time.monotonic() - t0, 3)
            out["note"] = f"{type(exc).__name__}: {exc}"[:300]
            return out
        if resp.status_code not in TRANSIENT_STATUSES:
            break
    out.update(status=resp.status_code, seconds=round(time.monotonic() - t0, 3),
               bytes=len(resp.content), url=resp.url)
    if resp.status_code != 200:
        out["note"] = resp.text[:200].replace("\n", " ")
        # A release that no longer exists is a valid answer from a working server.
        out["ok"] = kind == "lookup" and resp.status_code == 404
        if out["ok"]:
            out["note"] = "release not found (404): the server answers, the MBID is gone"
        return out
    try:
        data = resp.json()
    except ValueError:
        out["note"] = "response is not JSON"
        return out
    if kind == "lookup":
        missing = [k for k in ("id", "media", "release-group", "artist-credit") if k not in data]
        if missing:
            out["note"] = f"JSON lacks {', '.join(missing)}"
            return out
        tracks = sum(len(m.get("tracks") or ()) for m in data["media"])
        out["note"] = f"{data.get('title')!r}, {tracks} tracks"
        if data["id"] != mbid:
            out["note"] += f"; redirected to {data['id']} (merged release)"
    else:
        if not isinstance(data.get("releases"), list):
            out["note"] = "JSON lacks a releases list"
            return out
        ids = [r.get("id") for r in data["releases"]]
        out["note"] = f"{len(ids)} results (of {data.get('count')})"
        if mbid:
            out["note"] += (f"; expected release is result #{ids.index(mbid) + 1}"
                            if mbid in ids else "; expected release not among them")
        out["result_ids"] = ids
    out["ok"] = True
    if out["attempts"] > 1:
        out["note"] += f"; answered on attempt {out['attempts']}"
    if out["seconds"] > BEETS_TIMEOUT:
        out["note"] += f"; slower than beets' {BEETS_TIMEOUT}s request timeout"
    return out


def probe_album(server: Server, entry: dict) -> list[dict]:
    """Lookup (if the album has a release MBID) and search for one manifest
    entry. For the public server the two requests are spaced out to respect
    its limit of one request per second."""
    session = requests.Session()
    results = []
    if entry.get("mb_albumid"):
        results.append(probe(server, "lookup", mbid=entry["mb_albumid"], session=session))
        if server.public:
            time.sleep(1.1)
    results.append(probe(server, "search", mbid=entry.get("mb_albumid"),
                         artist=entry.get("albumartist"), album=entry.get("album"),
                         session=session))
    if server.public:
        time.sleep(1.1)
    for r in results:
        r["album"] = entry["path"]
    return results


def describe(result: dict) -> str:
    status = result["status"] if result["status"] is not None else "no response"
    size = common.human_bytes(result["bytes"]) if result["bytes"] is not None else "-"
    return (f"{'ok  ' if result['ok'] else 'FAIL'} {result['kind']:6} {status!s:>11} "
            f"{result['seconds']:7.3f}s {size:>10}  {result['note']}")
