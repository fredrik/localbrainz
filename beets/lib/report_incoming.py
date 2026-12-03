"""The report for runs over the `incoming` dataset.

New music has no MusicBrainz IDs to check beets' choice against. What it may
have is an origin.yaml naming the edition, so the report shows, for every
release, what beets chose (or would have offered) next to that edition: label,
catalogue number, year and media.
"""

from __future__ import annotations

from collections import Counter

import common
import origin
from reportlib import cell, code, errors, head, pct, penalties, release_line, timing

MARK = {"yes": "yes", "no": "NO", None: "-"}
EDITION = ("label", "catalognum", "year", "media")  # what identifies an edition


def _release(c: dict | None, artist_key: str = "artist") -> str:
    if not c:
        return ""
    label = ", ".join(c.get("labels") or []) or c.get("label")
    number = ", ".join(c.get("catalognums") or []) or c.get("catalognum")
    return release_line(c.get(artist_key) or c.get("artist"), c.get("album"), c.get("year"),
                        c.get("country"), c.get("media"), label, number, c.get("albumdisambig"))


def year_bucket(year: int | None, run_year: int) -> str:
    if not year:
        return "unknown"
    if year >= run_year - 1:
        return str(year)
    if year >= 2020:
        return f"2020-{run_year - 2}"
    return f"{year // 10 * 10}s" if year >= 1960 else "before 1960"


def rows(outcome: dict, entry: dict) -> dict:
    """What `report.build` adds to the row of one release directory."""
    orig = entry.get("origin")
    albums = []
    for sub in outcome["tasks"]:
        imported = sub["status"] == "imported"
        pick = sub["chosen"] if imported else (sub["candidates"][0] if sub["candidates"] else None)
        album = {
            "paths": sub["paths"],
            "status": sub["status"],
            "detail": sub["detail"],
            "rec": sub["rec"],
            "files": sub["n_items"],
            "tags": sub["tags"],
            "n_candidates": sub["n_candidates"],
            "candidates": sub["candidates"][:5],
            "release": pick,  # the chosen release, or the best candidate if none was chosen
            "agreement": origin.compare(orig, pick),
            "better_by_origin": None,
        }
        if not imported and orig:
            # Is there a candidate further down that carries the catalogue
            # number origin.yaml names? That is the one a person would pick.
            for rank, cand in enumerate(sub["candidates"], 1):
                if origin.compare(orig, cand)["catalognum"] == "yes":
                    album["better_by_origin"] = rank
                    break
        albums.append(album)
    return {
        "origin": orig,
        "origin_year": (orig or {}).get("original_year") or (orig or {}).get("edition_year")
        or entry.get("year"),
        "tags_have_release_id": bool(entry.get("has_ground_truth")),
        "tagged": {k: entry.get(k) for k in ("albumartist", "album", "year", "track_count",
                                             "formats", "audio_dirs", "notes")},
        "albums": albums,
    }


def summary(report_rows: list[dict], run_year: int) -> dict:
    imported = [a for r in report_rows if r["origin"] for a in r["albums"]
                if a["status"] == "imported"]
    agreement = {}
    for attr in origin.ATTRIBUTES:
        values = Counter(a["agreement"][attr] for a in imported)
        agreement[attr] = {"agree": values["yes"], "differ": values["no"],
                           "not_comparable": values[None]}
    comparable = [a for a in imported if any(a["agreement"][k] for k in EDITION)]
    by_year: dict[str, Counter] = {}
    for r in report_rows:
        by_year.setdefault(year_bucket(r["origin_year"], run_year), Counter())[r["status"]] += 1
    skipped = [a for r in report_rows for a in r["albums"] if a["status"] == "skipped"]
    return {
        "albums_found": sum(len(r["albums"]) for r in report_rows),
        "directories_with_several_albums": sum(1 for r in report_rows if len(r["albums"]) > 1),
        "with_origin": sum(1 for r in report_rows if r["origin"]),
        "imported_albums_with_origin": len(imported),
        "agreement": agreement,
        "comparable": len(comparable),
        "all_edition_attributes_agree": sum(
            1 for a in comparable if all(a["agreement"][k] != "no" for k in EDITION)),
        "by_year": {k: dict(v) for k, v in sorted(by_year.items(), reverse=True)},
        "tags_have_release_id": sum(1 for r in report_rows if r["tags_have_release_id"]),
        "skipped_albums": len(skipped),
        "skipped_without_candidates": sum(1 for a in skipped if not a["n_candidates"]),
        "skipped_with_catalognum_among_candidates": sum(
            1 for a in skipped if a["better_by_origin"]),
        "skipped_best_candidate_matches_edition": sum(
            1 for a in skipped if a["release"] and any(a["agreement"][k] for k in EDITION)
            and all(a["agreement"][k] != "no" for k in EDITION)),
    }


# --- Markdown ----------------------------------------------------------------------

def _origin_cell(o: dict | None) -> str:
    if not o:
        return "(no origin.yaml)"
    return ", ".join(str(x) for x in (o.get("media"), o.get("label"), o.get("catalognum"),
                                      o.get("edition_year")) if x)


def _years(o: dict | None, fallback) -> str:
    if not o:
        return str(fallback or "")
    a, b = o.get("original_year"), o.get("edition_year")
    return f"{a or '?'} / {b}" if b and b != a else str(a or "")


def _agree_cells(agreement: dict) -> str:
    return " | ".join(MARK[agreement[k]] for k in EDITION)


def _dist(value) -> str:
    return "" if value is None else f"{value:.3f}"


def _where(r: dict, album: dict) -> str:
    """The release directory, plus the subdirectories if beets made more than
    one album of it."""
    if len(r["albums"]) == 1:
        return r["path"]
    prefix = f"{common.INCOMING}/{r['path']}/"
    parts = [p[len(prefix):] if p.startswith(prefix) else "." for p in album["paths"]]
    return f"{r['path']} [{', '.join(parts) or '.'}]"


def _details(r: dict, album: dict) -> list[str]:
    lines = [f"- **{_where(r, album)}**: {album['detail'] or album['status']}",
             f"  - origin.yaml: {origin.describe(r['origin'])}",
             f"  - tags: {album['tags'].get('artist') or '?'} – {album['tags'].get('album') or '?'}"
             f", {album['files']} files"
             + (", carrying a MusicBrainz release ID" if album["tags"].get("mb_albumid") else "")]
    for rank, c in enumerate(album["candidates"], 1):
        agreement = origin.compare(r["origin"], c)
        marks = ", ".join(f"{origin.TITLES[k].split(' vs ')[0]} {MARK[agreement[k]]}"
                          for k in EDITION if agreement[k])
        lines.append(f"  - candidate {rank}: {_release(c)}, {c['tracks']} tracks, "
                     f"{code(c['album_id'])}, distance {c['distance']:.3f}"
                     + (f" ({penalties(c['penalties'])})" if c["penalties"] else "")
                     + (f"; against origin.yaml: {marks}" if marks else ""))
    if not album["candidates"]:
        lines.append("  - no candidates")
    return lines


def render(rep: dict, brief: bool = False) -> str:
    s = rep["summary"]
    inc = s["incoming"]
    rows_ = rep["albums"]
    n = s["attempted"]
    out = head(rep)

    out += ["## Outcome", "", "| | releases | share |", "|---|---:|---:|",
            f"| attempted | {n} | |",
            f"| imported | {s['imported']} | {pct(s['imported'], n)} |"]
    if s["partial"]:
        out.append(f"| partly imported (beets found several albums and skipped some) "
                   f"| {s['partial']} | {pct(s['partial'], n)} |")
    out += [f"| skipped (quiet mode: no strong recommendation) | {s['skipped']} | {pct(s['skipped'], n)} |",
            f"| errored | {s['errored']} | {pct(s['errored'], n)} |", ""]
    if inc["albums_found"] != n:
        out += [f"beets made {inc['albums_found']} albums out of these {n} directories "
                f"({inc['directories_with_several_albums']} directories gave more than one).", ""]
    if inc["tags_have_release_id"]:
        out += [f"{inc['tags_have_release_id']} releases already carried a MusicBrainz release "
                f"ID on every track; beets looks those up by ID "
                f"({s['resolved_by_id_lookup_alone']} were settled by that lookup alone).", ""]

    out += ["### Outcome by year", "",
            "The year is origin.yaml's original year (else its edition year, else the year in "
            "the tags). A server whose data is older than a release cannot know it.", "",
            "| year | releases | imported | partly imported | skipped | errored |",
            "|---|---:|---:|---:|---:|---:|"]
    for bucket, counts in inc["by_year"].items():
        total = sum(counts.values())
        got = counts.get("imported", 0)
        out.append(f"| {bucket} | {total} | {got} ({pct(got, total)}) | {counts.get('partial', 0)} "
                   f"| {counts.get('skipped', 0)} | {counts.get('errored', 0)} |")
    out.append("")

    m = inc["imported_albums_with_origin"]
    out += ["## Agreement with origin.yaml", "",
            f"For the {m} imported albums whose directory has an origin.yaml: does the "
            "MusicBrainz release beets chose have the label, catalogue number, year and media "
            "that origin.yaml names? \"Not comparable\" means one of the two sides has no value.", "",
            "| | agree | differ | not comparable | agree where comparable |",
            "|---|---:|---:|---:|---:|"]
    for attr in origin.ATTRIBUTES:
        a = inc["agreement"][attr]
        out.append(f"| {origin.TITLES[attr]} | {a['agree']} | {a['differ']} | "
                   f"{a['not_comparable']} | {pct(a['agree'], a['agree'] + a['differ'])} |")
    out += ["", f"For {inc['all_edition_attributes_agree']} of the {inc['comparable']} albums "
                "with anything to compare, nothing contradicts origin.yaml (label, catalogue "
                "number, edition year and media all agree where both sides have a value).", ""]
    if inc["skipped_albums"]:
        out += [f"Of the {inc['skipped_albums']} skipped albums, "
                f"{inc['skipped_without_candidates']} had no candidate at all; for "
                f"{inc['skipped_best_candidate_matches_edition']} the best candidate does not "
                f"contradict origin.yaml, and for {inc['skipped_with_catalognum_among_candidates']} "
                "a candidate carries the catalogue number origin.yaml names.", ""]

    out += timing(rep, unit="release")
    if brief:
        return "\n".join(out)

    albums = [(r, a) for r in rows_ for a in r["albums"]]
    imported = [(r, a) for r, a in albums if a["status"] == "imported" and r["status"] != "errored"]
    if imported:
        out += [f"## Imported ({len(imported)})", "",
                "Columns label to media: does the chosen release agree with origin.yaml "
                "(yes, NO, or - when there is nothing to compare).", "",
                "| release directory | year (original / edition) | origin.yaml | beets chose "
                "| distance | label | cat. no. | year | media | MBID |",
                "|---|---|---|---|---:|---|---|---|---|---|"]
        for r, a in imported:
            rel = a["release"] or {}
            out.append(
                f"| {cell(_where(r, a))} | {_years(r['origin'], r['origin_year'])} "
                f"| {cell(_origin_cell(r['origin']))} | {cell(_release(rel, 'albumartist'))} "
                f"| {_dist(rel.get('distance'))} "
                f"| {_agree_cells(a['agreement'])} | {code(rel.get('mb_albumid'))} |")
        out.append("")

    skipped = [(r, a) for r, a in albums if a["status"] == "skipped" and r["status"] != "errored"]
    if skipped:
        out += [f"## Skipped ({len(skipped)})", "",
                "beets found no strong recommendation and, being in quiet mode, skipped these. "
                "The best candidate is what an interactive import would have offered first.", "",
                "| release directory | year (original / edition) | files | candidates | rec "
                "| best distance | main penalties | label | cat. no. | year | media |",
                "|---|---|---:|---:|---|---:|---|---|---|---|---|"]
        for r, a in skipped:
            best = a["release"] or {}
            out.append(
                f"| {cell(_where(r, a))} | {_years(r['origin'], r['origin_year'])} | {a['files']} "
                f"| {a['n_candidates'] or 0} | {a['rec'] or ''} "
                f"| {_dist(best.get('distance'))} | {cell(penalties(best.get('penalties'), 3))} "
                f"| {_agree_cells(a['agreement'])} |")
        out += ["", "### Skipped, in detail", ""]
        for r, a in skipped:
            out += _details(r, a)
        out.append("")

    bad = [r for r in rows_ if r["status"] == "errored"]
    if bad:
        out += [f"## Errored ({len(bad)})", ""]
        for r in bad:
            out += [f"- **{r['path']}**: {r['detail']}",
                    f"  - origin.yaml: {origin.describe(r['origin'])}"] + errors(r["errors"])
        out.append("")
    return "\n".join(out)
