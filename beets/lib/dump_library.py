"""Dump the beets library of one import process as JSON Lines.

Usage (inside the container, BEETSDIR pointing at the directory that holds
the run's config.yaml and library.db):

    python /harness/dump_library.py <source-root> <shard-index> <output.jsonl> <depth>

One object per album: the fields of `beet ls -a` the harness cares about, the
number of items, and every item with its path and MusicBrainz IDs. `source`
is the dataset entry the items came from (the first <depth> path components
below <source-root>: "Artist/Album", or one release directory) when that can
be read off the item paths, which is the case when beets did not copy them.
"""

from __future__ import annotations

import json
import os
import sys


def main(argv: list[str]) -> int:
    source_root, shard, output = argv[0].rstrip("/") + "/", int(argv[1]), argv[2]
    depth = int(argv[3]) if len(argv) > 3 else 2

    from beets import config
    from beets.library import Library

    config.read()
    lib = Library(config["library"].as_filename(), config["directory"].as_filename())

    rows = []
    for album in lib.albums():
        items = sorted(album.items(), key=lambda i: (i.disc or 0, i.track or 0, i.path))
        paths = [os.fsdecode(i.path) for i in items]
        sources = {"/".join(p[len(source_root):].split("/")[:depth])
                   for p in paths if p.startswith(source_root)}
        rows.append({
            "shard": shard,
            "id": album.id,
            "path": os.fsdecode(album.item_dir()) if items else None,
            "source": sources.pop() if len(sources) == 1 and all(
                p.startswith(source_root) for p in paths) else None,
            "albumartist": album.albumartist,
            "album": album.album,
            "year": album.year,
            "mb_albumid": album.mb_albumid or None,
            "mb_releasegroupid": album.mb_releasegroupid or None,
            "mb_albumartistid": album.mb_albumartistid or None,
            "albumtype": album.albumtype or None,
            "albumstatus": album.albumstatus or None,
            "country": album.country or None,
            "label": album.label or None,
            "catalognum": album.catalognum or None,
            "albumdisambig": album.albumdisambig or None,
            "item_count": len(items),
            "items": [
                {
                    "path": p,
                    "disc": i.disc,
                    "track": i.track,
                    "title": i.title,
                    "length": round(i.length or 0.0, 3),
                    "mb_trackid": i.mb_trackid or None,
                    "mb_releasetrackid": i.mb_releasetrackid or None,
                }
                for i, p in zip(items, paths)
            ],
        })
    rows.sort(key=lambda r: r["id"])
    with open(output, "w", encoding="ascii") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")
    print(f"{len(rows)} albums, {sum(r['item_count'] for r in rows)} items")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
