"""Markdown pieces shared by the reports."""

from __future__ import annotations

import common


def pct(n: int, total: int) -> str:
    return f"{100 * n / total:.1f}%" if total else ""


def code(value) -> str:
    return f"`{value}`" if value else "(none)"


def secs(value) -> str:
    return "-" if value is None else f"{value:.3f}s"


def cell(text) -> str:
    """Text made safe for a Markdown table cell."""
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def release_line(artist, album, when, country=None, media=None, label=None, catalognum=None,
                 disambig=None) -> str:
    extra = ", ".join(str(x) for x in (when, country, media, label, catalognum, disambig) if x)
    return f"{artist or '?'} – {album or '?'}" + (f" ({extra})" if extra else "")


def penalties(values: dict | None, limit: int = 0) -> str:
    """ "tracks 0.076, media 0.029": the largest penalties first."""
    items = sorted((values or {}).items(), key=lambda kv: -kv[1])
    if limit:
        items = items[:limit]
    return ", ".join(f"{k} {v:.3f}" for k, v in items)


def head(rep: dict) -> list[str]:
    """Title, the table saying what was run, and the problems if there are any."""
    resolved = rep["beets_resolved"] or {}
    spacing = (resolved.get("adapter_min_interval") or {}).get(f"{rep['server']}/")
    out = [f"# beets run `{rep['run']}`", "", "| | |", "|---|---|",
           f"| dataset | {rep['dataset']} / {rep['variant']}, mode {rep['mode']} |",
           f"| server | {rep['server']} |",
           f"| beets | {rep['beets_version']}, API root as beets resolved it: "
           f"{resolved.get('api_root', 'unknown')}, "
           f"{resolved.get('requests_per_second', '?')} requests/second configured"
           + (f", localbrainz plugin: requests at least {spacing:g} s apart instead of 0.25 s"
              if spacing is not None else "") + " |",
           f"| started | {rep['started']} ({rep['jobs']} beets process"
           f"{'es' if rep['jobs'] != 1 else ''}) |",
           f"| status | {rep['status']} |", ""]
    if rep["problems"]:
        out += ["## Problems", "",
                "The numbers below are not trustworthy until these are understood:", ""]
        out += [f"- {p}" for p in rep["problems"]] + [""]
    return out


def timing(rep: dict, unit: str = "album") -> list[str]:
    """The Timing and Requests sections."""
    t, h = rep["timing"], rep["http"]
    lat = h["latency"]
    out = ["## Timing", "", "| | |", "|---|---|",
           f"| wall time | {common.human_seconds(t['wall_seconds'])} |",
           f"| {unit}s per minute | {t['albums_per_minute']} |",
           f"| lookup time per {unit} (median / p95 / max) | "
           f"{secs(t['lookup_seconds'].get('median'))} / {secs(t['lookup_seconds'].get('p95'))} / "
           f"{secs(t['lookup_seconds'].get('max'))} |",
           f"| HTTP requests | {h['requests']} ({t['requests_per_album']} per {unit}), "
           f"{h['failures']} failed, {h['not_found']} answered 404, {h['retried']} needed retries |",
           f"| request time (median / p95 / max) | {secs(lat.get('median'))} / "
           f"{secs(lat.get('p95'))} / {secs(lat.get('max'))} |",
           f"| total time in requests | {common.human_seconds(lat.get('total') or 0)} |",
           f"| total time waiting in beets' rate limiters | "
           f"{common.human_seconds(h['rate_limit_wait_seconds'])} |",
           f"| response bytes | {common.human_bytes(h['bytes'])} |", ""]
    out += ["## Requests", "", f"Hosts contacted: {', '.join(h['hosts']) or 'none'}", "",
            "| requests | statuses | median | p95 | max | request |", "|---:|---|---:|---:|---:|---|"]
    for e in h["endpoints"]:
        statuses = ", ".join(f"{k}: {v}" for k, v in sorted(e["statuses"].items()))
        out.append(f"| {e['count']} | {statuses} | {secs(e.get('median'))} | {secs(e.get('p95'))} "
                   f"| {secs(e.get('max'))} | `{e['endpoint']}` |")
    out.append("")
    return out


def errors(messages: list[str]) -> list[str]:
    out = [f"  - error: {err[:300]}{'…' if len(err) > 300 else ''}" for err in messages[:3]]
    if len(messages) > 3:
        out.append(f"  - and {len(messages) - 3} more errors (see report.json)")
    return out
