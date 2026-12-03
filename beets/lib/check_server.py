"""check-server: send a MusicBrainz server the requests beets would send for
a few albums of a dataset (release lookup by MBID with beets' `inc` list, and
a release search) and show status, timing and size. Starts no import.

Exit status: 0 every request was answered properly, 4 otherwise.
"""

from __future__ import annotations

import argparse
import os
import statistics

import common
import mbserver
from common import say


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="harness check-server", description=__doc__.split("\n\n")[0])
    ap.add_argument("--server", required=True, metavar="HOST[:PORT]")
    ap.add_argument("--https", action="store_true")
    ap.add_argument("--dataset", choices=("stubs", "sample"),
                    help="where to take test albums from (default: stubs, else sample)")
    ap.add_argument("--count", type=int, default=3, metavar="N",
                    help="number of albums to try (default: 3; at most 3 for musicbrainz.org)")
    ap.add_argument("--seed", default="1", metavar="S")
    args = ap.parse_args(argv)

    server = mbserver.parse_server(args.server, args.https)
    dataset = args.dataset or next(
        (d for d in ("stubs", "sample") if os.path.exists(common.manifest_path(d))), None)
    if dataset is None or not os.path.exists(common.manifest_path(dataset)):
        common.die("no dataset prepared yet; run prepare-stubs or prepare-sample first")
    entries = {e["path"]: e for e in common.read_jsonl(common.manifest_path(dataset))
               if e["has_ground_truth"]}
    count = min(args.count, 3) if server.public else args.count
    chosen = [entries[p] for p in common.seeded_order(entries, args.seed)[:max(1, count)]]

    say(f"check-server: {server.base_url}, {len(chosen)} albums from the {dataset} manifest, "
        f"User-Agent {mbserver.beets_user_agent()!r}")
    results = []
    for entry in chosen:
        say(f"  {entry['path']}")
        for r in mbserver.probe_album(server, entry):
            results.append(r)
            say(f"    {mbserver.describe(r)}")
            say(f"         {r['url']}")
    failed = [r for r in results if not r["ok"]]
    for kind in ("lookup", "search"):
        times = [r["seconds"] for r in results if r["kind"] == kind and r["ok"]]
        if times:
            say(f"check-server: {kind}: {len(times)} ok, median {statistics.median(times):.3f}s, "
                f"max {max(times):.3f}s")
    found = [r for r in results if r["kind"] == "search" and r["ok"]]
    hits = sum(1 for r in found if "is result #" in r["note"])
    if found:
        say(f"check-server: the library's release was among the top 5 search results for "
            f"{hits} of {len(found)} albums")
    if failed:
        say(f"check-server: FAILED: {len(failed)} of {len(results)} requests were not answered properly")
        return 4
    say("check-server: all requests answered")
    return 0
