"""compare: per-album comparison of two runs over the same dataset, e.g. the
local mirror against musicbrainz.org.

Prints Markdown and writes compare-<runB>.md / .json into run A's directory.
"""

from __future__ import annotations

import argparse
import os
import statistics
import time

import common
import rundata
from reportlib import code, pct, release_line

VERDICTS = (
    ("same_release", "both imported, same release"),
    ("both_skipped", "both skipped"),
    ("same_release_group", "both imported, same release group but different releases"),
    ("different_release_group", "both imported, different release groups"),
    ("imported_only_in_a", "imported in A, skipped in B"),
    ("imported_only_in_b", "skipped in A, imported in B"),
    ("errored", "errored in at least one run"),
)


def verdict(a: dict, b: dict) -> str:
    if "errored" in (a["status"], b["status"]):
        return "errored"
    # The comparison is about the largest album beets found in the directory;
    # that one was imported if a release was chosen for it.
    got_a, got_b = bool(a["chosen"]), bool(b["chosen"])
    if not got_a and not got_b:
        return "both_skipped"
    if got_a and not got_b:
        return "imported_only_in_a"
    if got_b and not got_a:
        return "imported_only_in_b"
    ca, cb = a["chosen"], b["chosen"]
    if ca["mb_albumid"] == cb["mb_albumid"]:
        return "same_release"
    if ca["mb_releasegroupid"] and ca["mb_releasegroupid"] == cb["mb_releasegroupid"]:
        return "same_release_group"
    return "different_release_group"


def candidate_parity(a: dict, b: dict) -> str:
    ia = [c["album_id"] for c in a["candidates"]]
    ib = [c["album_id"] for c in b["candidates"]]
    if ia == ib:
        return "identical"
    return "same_set_other_order" if sorted(ia) == sorted(ib) else "different"


def ratio(x, y) -> float | None:
    return round(x / y, 3) if x is not None and y else None


def describe(o: dict) -> str:
    if not o["chosen"]:
        text = f"{o['status']}" + (f": {o['detail']}" if o["detail"] else "")
        if o["candidates"]:
            best = o["candidates"][0]
            text += (f"; best candidate {release_line(best['artist'], best['album'], best['year'], best['country'], best['media'])}"
                     f" {code(best['album_id'])}, distance {best['distance']:.3f}")
        return text
    c = o["chosen"]
    dist = f", distance {c['distance']:.3f}" if c["distance"] is not None else ""
    return (release_line(c["albumartist"], c["album"], c["year"], c["country"], c["media"],
                         c["label"], c["catalognum"], c["albumdisambig"])
            + f", release {code(c['mb_albumid'])}, group {code(c['mb_releasegroupid'])}{dist}")


def run_facts(run: rundata.Run, outcomes: dict, common_paths: list[str]) -> dict:
    http = run.http_summary()
    lookups = [outcomes[p]["lookup_seconds"] for p in common_paths
               if outcomes[p]["lookup_seconds"] is not None]
    return {
        "run": run.name,
        "server": run.meta.get("server", {}).get("base_url"),
        "variant": run.variant,
        "mode": run.meta.get("mode"),
        "jobs": run.meta.get("jobs", 1),
        "beets_version": run.meta.get("beets_version"),
        "ratelimit": run.meta.get("musicbrainz_config", {}).get("ratelimit"),
        "started": run.meta.get("started"),
        "albums": len(outcomes),
        "wall_seconds": run.meta.get("wall_seconds"),
        "albums_per_minute": run.meta.get("albums_per_minute"),
        "lookup_median": round(statistics.median(lookups), 4) if lookups else None,
        "lookup_total": round(sum(lookups), 2) if lookups else None,
        "http_requests": http["requests"],
        "http_failures": http["failures"],
        "request_median": http["latency"].get("median"),
        "request_p95": http["latency"].get("p95"),
        "request_total": http["latency"].get("total"),
        "rate_limit_wait": http["rate_limit_wait_seconds"],
        "endpoints": {e["endpoint"]: e for e in http["endpoints"]},
        "problems": rundata.problems(run, outcomes),
    }


def build(a: rundata.Run, b: rundata.Run) -> dict:
    oa, ob = a.outcomes(), b.outcomes()
    both = sorted(set(oa) & set(ob))
    rows = []
    for path in both:
        v = verdict(oa[path], ob[path])
        rows.append({
            "path": path,
            "verdict": v,
            "candidates": candidate_parity(oa[path], ob[path]),
            "a": {k: oa[path][k] for k in ("status", "detail", "rec", "chosen", "lookup_seconds",
                                           "http_requests", "errors")},
            "b": {k: ob[path][k] for k in ("status", "detail", "rec", "chosen", "lookup_seconds",
                                           "http_requests", "errors")},
            "a_text": describe(oa[path]),
            "b_text": describe(ob[path]),
        })
    fa, fb = run_facts(a, oa, both), run_facts(b, ob, both)
    counts = {key: sum(1 for r in rows if r["verdict"] == key) for key, _ in VERDICTS}
    clean = [r for r in rows if r["verdict"] != "errored"]
    endpoints = []
    for shape in sorted(set(fa["endpoints"]) | set(fb["endpoints"])):
        ea, eb = fa["endpoints"].get(shape, {}), fb["endpoints"].get(shape, {})
        endpoints.append({"endpoint": shape, "a_count": ea.get("count", 0), "b_count": eb.get("count", 0),
                          "a_median": ea.get("median"), "b_median": eb.get("median"),
                          "ratio": ratio(ea.get("median"), eb.get("median"))})
    return {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset": a.dataset,
        "a": {k: v for k, v in fa.items() if k != "endpoints"},
        "b": {k: v for k, v in fb.items() if k != "endpoints"},
        "albums_in_both": len(both),
        "only_in_a": sorted(set(oa) - set(ob)),
        "only_in_b": sorted(set(ob) - set(oa)),
        "counts": counts,
        "agreeing": counts["same_release"] + counts["both_skipped"],
        "comparable": len(clean),
        "candidate_lists": {key: sum(1 for r in clean if r["candidates"] == key)
                            for key in ("identical", "same_set_other_order", "different")},
        "timing_ratio_a_over_b": {
            "wall_seconds": ratio(fa["wall_seconds"], fb["wall_seconds"]),
            "lookup_median": ratio(fa["lookup_median"], fb["lookup_median"]),
            "lookup_total": ratio(fa["lookup_total"], fb["lookup_total"]),
            "request_median": ratio(fa["request_median"], fb["request_median"]),
            "request_total": ratio(fa["request_total"], fb["request_total"]),
        },
        "endpoints": endpoints,
        "albums": rows,
    }


def render(cmp: dict, show_all: bool = False) -> str:
    a, b, r = cmp["a"], cmp["b"], cmp["timing_ratio_a_over_b"]

    def num(value, unit="") -> str:
        if value is None:
            return "-"
        if unit == "s":
            return f"{value:.3f}s"
        return f"{value:.2f}" if isinstance(value, float) else str(value)

    out = [f"# beets runs `{a['run']}` (A) and `{b['run']}` (B)", "",
           "| | A | B |", "|---|---|---|",
           f"| run | {a['run']} | {b['run']} |",
           f"| server | {a['server']} | {b['server']} |",
           f"| dataset / variant / mode | {cmp['dataset']} / {a['variant']} / {a['mode']} "
           f"| {cmp['dataset']} / {b['variant']} / {b['mode']} |",
           f"| beets | {a['beets_version']} | {b['beets_version']} |",
           f"| started | {a['started']} | {b['started']} |",
           f"| albums attempted | {a['albums']} | {b['albums']} |", ""]
    for label, facts in (("A", a), ("B", b)):
        if facts["problems"]:
            out += [f"**Run {label} has problems:** " + "; ".join(facts["problems"]), ""]
    if a["variant"] != b["variant"]:
        out += ["Note: the runs use different tag variants, so differences are expected.", ""]
    if cmp["only_in_a"] or cmp["only_in_b"]:
        out += [f"Only the {cmp['albums_in_both']} albums attempted in both runs are compared "
                f"({len(cmp['only_in_a'])} only in A, {len(cmp['only_in_b'])} only in B).", ""]

    n = cmp["albums_in_both"]
    out += ["## Agreement", "", "| | albums | share |", "|---|---:|---:|"]
    out += [f"| {label} | {cmp['counts'][key]} | {pct(cmp['counts'][key], n)} |" for key, label in VERDICTS]
    out += ["", f"**{cmp['agreeing']} of {cmp['comparable']} comparable albums "
                f"({pct(cmp['agreeing'], cmp['comparable'])}) ended the same way in both runs.**", ""]
    c = cmp["candidate_lists"]
    out += [f"Candidate lists (release MBIDs ordered by distance): identical for {c['identical']} "
            f"albums, same releases in another order for {c['same_set_other_order']}, "
            f"different for {c['different']}.", ""]

    out += ["## Timing", "", "| | A | B | A / B |", "|---|---:|---:|---:|",
            f"| wall time | {num(a['wall_seconds'], 's')} | {num(b['wall_seconds'], 's')} | {num(r['wall_seconds'])} |",
            f"| albums per minute | {num(a['albums_per_minute'])} | {num(b['albums_per_minute'])} | |",
            f"| lookup time per album, median | {num(a['lookup_median'], 's')} | {num(b['lookup_median'], 's')} | {num(r['lookup_median'])} |",
            f"| lookup time, albums in both, total | {num(a['lookup_total'], 's')} | {num(b['lookup_total'], 's')} | {num(r['lookup_total'])} |",
            f"| HTTP requests (failed) | {a['http_requests']} ({a['http_failures']}) | {b['http_requests']} ({b['http_failures']}) | |",
            f"| request time, median | {num(a['request_median'], 's')} | {num(b['request_median'], 's')} | {num(r['request_median'])} |",
            f"| request time, p95 | {num(a['request_p95'], 's')} | {num(b['request_p95'], 's')} | |",
            f"| request time, total | {num(a['request_total'], 's')} | {num(b['request_total'], 's')} | {num(r['request_total'])} |",
            f"| waiting in beets' rate limiters | {num(a['rate_limit_wait'], 's')} | {num(b['rate_limit_wait'], 's')} | |",
            f"| musicbrainz.ratelimit, processes | {a['ratelimit']}/s, {a['jobs']} | {b['ratelimit']}/s, {b['jobs']} | |",
            "", "| requests A | requests B | median A | median B | A / B | request |",
            "|---:|---:|---:|---:|---:|---|"]
    out += [f"| {e['a_count']} | {e['b_count']} | {num(e['a_median'], 's')} | {num(e['b_median'], 's')} "
            f"| {num(e['ratio'])} | `{e['endpoint']}` |" for e in cmp["endpoints"]]
    out.append("")

    for key, label in VERDICTS:
        rows = [row for row in cmp["albums"] if row["verdict"] == key]
        if not rows or (key in ("same_release", "both_skipped") and not show_all):
            continue
        out += [f"## {label[0].upper() + label[1:]} ({len(rows)})", ""]
        for row in rows:
            out += [f"- **{row['path']}** (candidate lists: {row['candidates'].replace('_', ' ')})",
                    f"  - A: {row['a_text']}", f"  - B: {row['b_text']}"]
            for side in ("a", "b"):
                out += [f"  - {side.upper()} error: {err[:300]}" for err in row[side]["errors"][:2]]
        out.append("")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="harness compare", description=__doc__.split("\n\n")[0])
    ap.add_argument("run_a", metavar="runA")
    ap.add_argument("run_b", metavar="runB")
    ap.add_argument("--all", action="store_true", help="also list the albums that agree")
    args = ap.parse_args(argv)

    a, b = rundata.Run(args.run_a), rundata.Run(args.run_b)
    if a.dataset != b.dataset:
        common.die(f"the runs are over different datasets ({a.dataset} and {b.dataset})")
    cmp = build(a, b)
    base = os.path.join(a.dir, f"compare-{b.name}")
    common.write_json(base + ".json", cmp)
    common.write_text(base + ".md", render(cmp, show_all=True) + "\n")
    print(render(cmp, show_all=args.all))
    common.say(f"compare: written to {common.host_path(base)}.md (and .json)")
    return 0
