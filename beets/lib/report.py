"""report: compare a run with the ground truth of its dataset.

Writes report.json and report.md into the run directory and prints the
Markdown. Exit status: 0, or 3 if the run has problems that make its numbers
untrustworthy (failed requests, albums beets never decided on, a crash).
"""

from __future__ import annotations

import argparse
import os
import time
from collections import Counter

import common
import rundata

RESULTS = (
    ("same_release", "imported, same release"),
    ("same_release_group", "imported, same release group but another release"),
    ("different_release_group", "imported, different release group"),
    ("different_release_unknown_group", "imported, another release (library has no release group ID)"),
)


def pct(n: int, total: int) -> str:
    return f"{100 * n / total:.1f}%" if total else ""


def code(value) -> str:
    return f"`{value}`" if value else "(none)"


def release_line(artist, album, when, country=None, media=None, label=None, catalognum=None,
                 disambig=None) -> str:
    extra = ", ".join(str(x) for x in (when, country, media, label, catalognum, disambig) if x)
    return f"{artist or '?'} – {album or '?'}" + (f" ({extra})" if extra else "")


def classify(chosen: dict, gt: dict) -> str:
    if chosen["mb_albumid"] == gt["mb_albumid"]:
        return "same_release"
    if not gt["mb_releasegroupid"] or not chosen["mb_releasegroupid"]:
        return "different_release_unknown_group"
    if chosen["mb_releasegroupid"] == gt["mb_releasegroupid"]:
        return "same_release_group"
    return "different_release_group"


def recording_agreement(outcome: dict, gt: dict) -> tuple[int, int]:
    """(tracks with the library's recording MBID, tracks compared)."""
    truth = {t["file"]: t["mb_trackid"] for t in gt["tracks"] if t.get("mb_trackid")}
    same = compared = 0
    for item in outcome["items"]:
        name = os.path.basename(item["src"]) if item.get("src") else None
        if name in truth and item.get("mb_trackid"):
            compared += 1
            same += item["mb_trackid"] == truth[name]
    return same, compared


def build(run: rundata.Run) -> dict:
    manifest = {e["path"]: e for e in run.manifest()}
    outcomes = run.outcomes()
    albums = []
    for rel, o in outcomes.items():
        gt = manifest.get(rel)
        has_gt = bool(gt and gt["has_ground_truth"])
        row = {
            "path": rel,
            "status": o["status"],
            "detail": o["detail"],
            "choice": o["choice"],
            "rec": o["rec"],
            "n_candidates": o["n_candidates"],
            "lookup_seconds": o["lookup_seconds"],
            "http_requests": o["http_requests"],
            "http_failures": o["http_failures"],
            "searches": o["searches"],
            "has_ground_truth": has_gt,
            "ground_truth": None if gt is None else {
                k: gt.get(k) for k in ("albumartist", "album", "date", "track_count", "mb_albumid",
                                       "mb_releasegroupid", "country", "media", "label",
                                       "catalognum", "albumdisambig", "flags")},
            "chosen": o["chosen"],
            "result": None,
            "mbid_redirect": False,
            "recordings_same": None,
            "recordings_compared": None,
            "ground_truth_rank": None,
            "ground_truth_distance": None,
            "candidates": o["candidates"][:5],
            "errors": o["errors"],
            "import_log": o["import_log"],
        }
        if has_gt:
            for rank, cand in enumerate(o["candidates"], 1):
                if cand["album_id"] == gt["mb_albumid"]:
                    row["ground_truth_rank"], row["ground_truth_distance"] = rank, cand["distance"]
                    break
            if o["chosen"] and o["status"] != "skipped":
                row["result"] = classify(o["chosen"], gt)
                row["recordings_same"], row["recordings_compared"] = recording_agreement(o, gt)
                # beets looked the library's MBID up, did not search, and ended up
                # with another MBID: the server itself answered with that release.
                row["mbid_redirect"] = (row["result"] != "same_release" and o["id_lookup"]
                                        and o["searches"] == 0
                                        and gt["mb_albumid"] in o["lookups"])
        albums.append(row)

    def count(rows, **conds) -> int:
        return sum(1 for r in rows if all(r[k] == v for k, v in conds.items()))

    gt_rows = [r for r in albums if r["has_ground_truth"]]
    no_gt_rows = [r for r in albums if not r["has_ground_truth"]]
    # "errored" wins over "imported": such an album may carry a match, but a
    # failed request means the candidates it was chosen from were incomplete.
    clean = [r for r in gt_rows if r["status"] == "imported"]
    targets = Counter(r["chosen"]["mb_albumid"] for r in albums
                      if r["status"] == "imported" and r["chosen"] and r["chosen"]["mb_albumid"])
    wall = run.meta.get("wall_seconds") or 0
    http = run.http_summary()
    lookups = [r["lookup_seconds"] for r in albums if r["lookup_seconds"] is not None]
    begin = run.begin()

    return {
        "run": run.name,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset": run.dataset,
        "variant": run.variant,
        "mode": run.meta.get("mode"),
        "server": run.meta.get("server", {}).get("base_url"),
        "beets_resolved": begin.get("musicbrainz"),
        "beets_version": run.meta.get("beets_version"),
        "started": run.meta.get("started"),
        "jobs": run.meta.get("jobs", 1),
        "status": run.meta.get("status"),
        "summary": {
            "attempted": len(albums),
            "tracks": run.meta.get("track_count"),
            "imported": count(albums, status="imported"),
            "skipped": count(albums, status="skipped"),
            "errored": count(albums, status="errored"),
            "with_ground_truth": {
                "attempted": len(gt_rows),
                "imported": len(clean),
                "skipped": count(gt_rows, status="skipped"),
                "errored": count(gt_rows, status="errored"),
                **{key: count(clean, result=key) for key, _ in RESULTS},
                "mbid_redirects": sum(1 for r in clean if r["mbid_redirect"]),
                "skipped_with_library_release_as_best_candidate":
                    sum(1 for r in gt_rows if r["status"] == "skipped" and r["ground_truth_rank"] == 1),
                "recordings_same": sum(r["recordings_same"] or 0 for r in clean),
                "recordings_compared": sum(r["recordings_compared"] or 0 for r in clean),
            },
            "without_ground_truth": {
                "attempted": len(no_gt_rows),
                "imported": count(no_gt_rows, status="imported"),
                "skipped": count(no_gt_rows, status="skipped"),
                "errored": count(no_gt_rows, status="errored"),
            },
            "resolved_by_id_lookup_alone": sum(
                1 for r, o in zip(albums, outcomes.values())
                if r["status"] == "imported" and o["id_lookup"] and o["searches"] == 0),
            "releases_chosen_for_several_directories": sum(1 for n in targets.values() if n > 1),
        },
        "timing": {
            "wall_seconds": wall,
            "albums_per_minute": round(len(albums) / wall * 60, 2) if wall else None,
            "lookup_seconds": rundata.latency_stats(lookups),
            "requests_per_album": round(http["requests"] / len(albums), 2) if albums else None,
        },
        "http": http,
        "problems": rundata.problems(run, outcomes),
        "albums": albums,
    }


# --- Markdown ----------------------------------------------------------------------

def _secs(value) -> str:
    return "-" if value is None else f"{value:.3f}s"


def _album_block(r: dict, show_candidates: bool) -> list[str]:
    gt, chosen = r["ground_truth"], r["chosen"]
    lines = [f"- **{r['path']}**" + (f": {r['detail']}" if r["detail"] else "")]
    if gt:
        lines.append("  - library: " + release_line(
            gt["albumartist"], gt["album"], gt["date"], gt["country"], gt["media"], gt["label"],
            gt["catalognum"], gt["albumdisambig"])
            + f", {gt['track_count']} tracks, release {code(gt['mb_albumid'])}, "
              f"group {code(gt['mb_releasegroupid'])}"
            + (f" [{', '.join(gt['flags'])}]" if gt["flags"] else ""))
    if chosen:
        penalties = ", ".join(f"{k} {v:.3f}" for k, v in (chosen["penalties"] or {}).items())
        dist = (f", distance {chosen['distance']:.3f}" + (f" ({penalties})" if penalties else "")
                if chosen["distance"] is not None else "")
        lines.append("  - beets:   " + release_line(
            chosen["albumartist"], chosen["album"], chosen["year"], chosen["country"],
            chosen["media"], chosen["label"], chosen["catalognum"], chosen["albumdisambig"])
            + f", {chosen['item_count']} files on {chosen['release_tracks']} tracks, "
              f"release {code(chosen['mb_albumid'])}, group {code(chosen['mb_releasegroupid'])}{dist}")
        notes = []
        if r["recordings_compared"]:
            notes.append(f"same recording MBID on {r['recordings_same']} of "
                         f"{r['recordings_compared']} tracks")
        if r["mbid_redirect"]:
            notes.append("the server answered the lookup of the library's MBID with this "
                         "release (merged in MusicBrainz)")
        elif r["ground_truth_rank"]:
            notes.append(f"the library's release was candidate #{r['ground_truth_rank']} "
                         f"with distance {r['ground_truth_distance']:.3f}")
        elif r["has_ground_truth"] and r["result"] != "same_release":
            notes.append("the library's release was not among the candidates")
        if notes:
            lines.append("  - " + "; ".join(notes))
    if show_candidates:
        if r["candidates"]:
            for i, c in enumerate(r["candidates"], 1):
                mark = " <- the library's release" if gt and c["album_id"] == gt["mb_albumid"] else ""
                penalties = ", ".join(f"{k} {v:.3f}" for k, v in c["penalties"].items())
                lines.append(f"  - candidate {i}: " + release_line(
                    c["artist"], c["album"], c["year"], c["country"], c["media"], c["label"],
                    c["catalognum"], c["albumdisambig"])
                    + f", {c['tracks']} tracks, {code(c['album_id'])}, distance {c['distance']:.3f}"
                    + (f" ({penalties})" if penalties else "") + mark)
        if r["has_ground_truth"] and not r["ground_truth_rank"] and r["candidates"]:
            lines.append("  - the library's release was not among the candidates")
    for err in r["errors"][:3]:
        lines.append(f"  - error: {err[:300]}{'…' if len(err) > 300 else ''}")
    if len(r["errors"]) > 3:
        lines.append(f"  - and {len(r['errors']) - 3} more errors (see report.json)")
    return lines


def render(rep: dict, brief: bool = False) -> str:
    s, t, h = rep["summary"], rep["timing"], rep["http"]
    gt, nogt = s["with_ground_truth"], s["without_ground_truth"]
    resolved = rep["beets_resolved"] or {}
    out = [f"# beets run `{rep['run']}`", ""]
    out += ["| | |", "|---|---|",
            f"| dataset | {rep['dataset']} / {rep['variant']}, mode {rep['mode']} |",
            f"| server | {rep['server']} |",
            f"| beets | {rep['beets_version']}, API root as beets resolved it: "
            f"{resolved.get('api_root', 'unknown')}, "
            f"{resolved.get('requests_per_second', '?')} requests/second configured |",
            f"| started | {rep['started']} ({rep['jobs']} beets process"
            f"{'es' if rep['jobs'] != 1 else ''}) |",
            f"| status | {rep['status']} |", ""]

    if rep["problems"]:
        out += ["## Problems", "",
                "The numbers below are not trustworthy until these are understood:", ""]
        out += [f"- {p}" for p in rep["problems"]] + [""]

    n = s["attempted"]
    out += ["## Outcome", "", "| | albums | share |", "|---|---:|---:|",
            f"| attempted | {n} | |",
            f"| imported | {s['imported']} | {pct(s['imported'], n)} |",
            f"| skipped (quiet mode: no strong recommendation) | {s['skipped']} | {pct(s['skipped'], n)} |",
            f"| errored | {s['errored']} | {pct(s['errored'], n)} |", ""]
    g = gt["attempted"]
    out += [f"### Albums with ground truth ({g})", ""]
    if g:
        out += ["| | albums | share |", "|---|---:|---:|"]
        out += [f"| {label} | {gt[key]} | {pct(gt[key], g)} |" for key, label in RESULTS
                if key != "different_release_unknown_group" or gt[key]]
        out += [f"| skipped | {gt['skipped']} | {pct(gt['skipped'], g)} |",
                f"| errored | {gt['errored']} | {pct(gt['errored'], g)} |", ""]
        if gt["recordings_compared"]:
            out += [f"Of {gt['recordings_compared']} imported tracks, {gt['recordings_same']} "
                    f"({pct(gt['recordings_same'], gt['recordings_compared'])}) got the recording "
                    "MBID they have in the library.", ""]
        if gt["mbid_redirects"]:
            out += [f"{gt['mbid_redirects']} of the albums with another release are MBID "
                    "redirects: the server answered the lookup of the library's release ID "
                    "with a different ID (releases merged in MusicBrainz since the library "
                    "was tagged).", ""]
        if gt["skipped"]:
            out += [f"For {gt['skipped_with_library_release_as_best_candidate']} of the "
                    f"{gt['skipped']} skipped albums the library's release was the best "
                    "candidate, just not a strong enough one.", ""]
    else:
        out += ["None.", ""]
    out += [f"### Albums without ground truth ({nogt['attempted']})", "",
            f"{nogt['imported']} imported, {nogt['skipped']} skipped, {nogt['errored']} errored."
            if nogt["attempted"] else "None.", ""]
    if s["resolved_by_id_lookup_alone"]:
        out += [f"{s['resolved_by_id_lookup_alone']} albums were settled by the lookup of the "
                "MBID in their tags alone, without a search.", ""]
    if s["releases_chosen_for_several_directories"]:
        out += [f"{s['releases_chosen_for_several_directories']} releases were chosen for more "
                "than one directory.", ""]

    lat = h["latency"]
    out += ["## Timing", "", "| | |", "|---|---|",
            f"| wall time | {common.human_seconds(t['wall_seconds'])} |",
            f"| albums per minute | {t['albums_per_minute']} |",
            f"| lookup time per album (median / p95 / max) | "
            f"{_secs(t['lookup_seconds'].get('median'))} / {_secs(t['lookup_seconds'].get('p95'))} / "
            f"{_secs(t['lookup_seconds'].get('max'))} |",
            f"| HTTP requests | {h['requests']} ({t['requests_per_album']} per album), "
            f"{h['failures']} failed, {h['not_found']} answered 404, {h['retried']} needed retries |",
            f"| request time (median / p95 / max) | {_secs(lat.get('median'))} / "
            f"{_secs(lat.get('p95'))} / {_secs(lat.get('max'))} |",
            f"| total time in requests | {common.human_seconds(lat.get('total') or 0)} |",
            f"| total time waiting in beets' rate limiters | "
            f"{common.human_seconds(h['rate_limit_wait_seconds'])} |",
            f"| response bytes | {common.human_bytes(h['bytes'])} |", ""]
    out += ["## Requests", "", f"Hosts contacted: {', '.join(h['hosts']) or 'none'}", "",
            "| requests | statuses | median | p95 | max | request |", "|---:|---|---:|---:|---:|---|"]
    for e in h["endpoints"]:
        statuses = ", ".join(f"{k}: {v}" for k, v in sorted(e["statuses"].items()))
        out.append(f"| {e['count']} | {statuses} | {_secs(e.get('median'))} | {_secs(e.get('p95'))} "
                   f"| {_secs(e.get('max'))} | `{e['endpoint']}` |")
    out.append("")
    if brief:
        return "\n".join(out)

    def section(title: str, rows: list[dict], candidates: bool) -> None:
        if not rows:
            return
        out.extend([f"## {title} ({len(rows)})", ""])
        for r in rows:
            out.extend(_album_block(r, candidates))
        out.append("")

    rows = rep["albums"]
    section("Different release group",
            [r for r in rows if r["status"] == "imported" and r["result"] == "different_release_group"], False)
    section("Another release, release group unknown in the library",
            [r for r in rows if r["status"] == "imported"
             and r["result"] == "different_release_unknown_group"], False)
    section("Same release group, another release",
            [r for r in rows if r["status"] == "imported" and r["result"] == "same_release_group"], False)
    section("Skipped", [r for r in rows if r["status"] == "skipped"], True)
    section("Errored", [r for r in rows if r["status"] == "errored"], False)
    section("Imported without ground truth",
            [r for r in rows if r["status"] == "imported" and not r["has_ground_truth"]], False)
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="harness report", description=__doc__.split("\n\n")[0])
    ap.add_argument("run", help="run name (directory below var/beets/runs)")
    ap.add_argument("--brief", action="store_true",
                    help="print only the summary tables (report.md is always complete)")
    args = ap.parse_args(argv)

    run = rundata.Run(args.run)
    rep = build(run)
    common.write_json(os.path.join(run.dir, "report.json"), rep)
    common.write_text(os.path.join(run.dir, "report.md"), render(rep) + "\n")
    print(render(rep, brief=args.brief))
    common.say(f"report: written to {common.host_path(os.path.join(run.dir, 'report.md'))} "
               "(and report.json)")
    return 3 if rep["problems"] else 0
