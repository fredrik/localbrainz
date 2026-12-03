# Architecture

```
                beets (or any MusicBrainz client)
                              |
              http://127.0.0.1:5000  /  http://[::1]:5000
                              |
+---------------------------- | ------------------ pod_localbrainz ------+
|                             v                                          |
|   +-------------+   +-----------------+   +--------+                   |
|   |   valkey    |<--|   musicbrainz   |-->| search |  Solr 9: one      |
|   |   (cache)   |   | MusicBrainz     |   | (Solr) |  collection per   |
|   +-------------+   | Server, port    |   +--------+  entity type      |
|                     | 5000; cron for  |        ^                       |
|                     | replication     |        | index updates         |
|                     +--------+--------+   +----+----+                  |
|                              |            | indexer |  SIR, polls      |
|                              v            |  (SIR)  |  sir.pending_data|
|                        +-----------+      +----+----+                  |
|                        |    db     |<----------+                       |
|                        | PostgreSQL|                                   |
|                        +-----------+                                   |
+------------------------------------------------------------------------+
        ^                                              ^
        | hourly replication packets (token)           | dumps and index archives
   metabrainz.org                               data.metabrainz.org
```

## What answers a beets request

beets talks to the MusicBrainz web service, version 2 (`/ws/2/`):

- **Lookup by MBID** (`/ws/2/release/<mbid>?inc=...`): answered by the
  server from PostgreSQL, with Valkey as an entity cache.
- **Search** (`/ws/2/release?query=...`, `/ws/2/recording?query=...`): the
  server forwards the Lucene query to Solr and returns Solr's stored
  documents. No database access.

The public server limits clients to about one request per second. A mirror
has no rate limiter configured; the only limit is what the hardware can
serve.

## How the data stays current

1. **Initial load.** `./mb bootstrap` imports a full database dump and
   restores the search indexes MetaBrainz built from that same dump.
2. **Replication** (needs a token). Every hour a cron job in the
   `musicbrainz` container downloads the next replication packets from
   metabrainz.org and applies them to PostgreSQL.
3. **Live indexing.** Applying a packet inserts its rows into
   `dbmirror2.pending_data`. A trigger installed by `./mb sir-setup` copies
   them to `sir.pending_data`; the `indexer` container polls that table every
   few seconds, works out which Solr documents are affected, rebuilds them
   from the database and deletes the processed rows.

Without a token, steps 2 and 3 never fire and the mirror stays at the dump.

## Where the state is

| Volume | Mounted in | Content |
| --- | --- | --- |
| `localbrainz_pgdata` | db | The PostgreSQL cluster |
| `localbrainz_solrdata` | search | Solr home: indexes, embedded ZooKeeper state |
| `localbrainz_dbdump` | musicbrainz, search (ro) | Downloaded database dumps; safe to prune |
| `localbrainz_solrdump` | search, musicbrainz (ro) | Downloaded index archives; safe to prune |

All four are podman named volumes under
`~/.local/share/containers/storage/volumes/`. Nothing in them is unique:
everything can be recreated from MetaBrainz's servers with
`./mb bootstrap --recreate`, so there is nothing to back up.

Configuration is entirely in this repository (plus the untracked `local.env`
and `secrets/`). Containers are disposable.
