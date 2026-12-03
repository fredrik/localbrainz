# Setup log

What the first setup on this machine (cyberdeck, 3 December 2026) actually
did. Times are UTC.

## Versions

| | |
| --- | --- |
| musicbrainz-docker | `v-2026-09-21.0` (MusicBrainz Server v-2026-09-21.0, database schema 31) |
| PostgreSQL | 18.3 |
| Solr | 9.7.0 (mb-solr 4.1.0), SolrCloud with embedded ZooKeeper |
| Search indexer (SIR) | 5.0.0-rc.3 (identical to 5.0.0) |
| Valkey | 9 |
| podman / podman-compose | 6.2.1 / 1.6.0, rootless, cgroup v2, btrfs |
| beets (test harness) | 2.14.1 |
| Host | 32 threads, 60 GB RAM, NVMe |

## Data

| | |
| --- | --- |
| Database dump | `20261202-002233` (replication sequence 190935, data as of 2026-12-02 00:22 UTC) |
| Search index archives | `20261202-041005` |
| Artists / release groups / releases / recordings | 3 058 617 / 4 681 825 / 5 977 613 / 41 212 734 |
| Database size | 70 GB (87 GB volume including WAL) |
| Search indexes | 106 GB; recording 41.2 M documents in four shards, release 6.0 M, url 23.4 M |
| Downloads | 8.1 GB database dump, 69 GB index archives |

## Timeline

| Time | Step | Duration |
| --- | --- | --- |
| 15:25 | Images pulled and built (server image is 3.8 GB) | about 3 min |
| 15:37 | `./mb fetch db`: 7 files, SHA-256 verified | 3 min |
| 15:37 | `./mb fetch search`: 15 archives, SHA-256 verified. 75 MB/s for the first 60 GB, then 6 MB/s on the remote side | 38 min |
| 15:40 | `./mb import-db` | 27 min in total |
| | unpack `mbdump.tar.bz2` (single-threaded bzip2) | 8 min |
| | load 190 tables | 8 min |
| | primary keys | 76 s |
| | indexes (2 GB sort memory, 4 parallel workers) | 2 min 39 s |
| | mirror indexes, views, triggers, replication setup, vacuum | 2 min 30 s |
| | materialized tables | 4 min |
| 16:08 | `./mb sir-setup` | 1 s |
| 16:10 | Web server started for the first time; lookups answering | |
| 16:16 | `./mb load-search`: all 15 collections restored | 3 min 42 s |
| 16:21 | `./mb smoke` passes | |

The download ran in parallel with the import. Run one after the other, as
`./mb bootstrap` does, the same steps take about 70 minutes.

## Problems met on the way

| Problem | Resolution |
| --- | --- |
| podman-compose ignores `COMPOSE_FILE` in `.env`; upstream's admin scripts need Docker | `./mb` (decision 2) |
| Short image names do not resolve | project-local `registries.conf` (decision 3) |
| The download scripts ask a data-use question the setup agent may not answer | own download step that prints the notice (decision 6) |
| `podman-compose --dry-run up` created volumes and a network | removed; noted in podman.md |
| Solr could not read the downloaded archives (volume re-owned by root) | `load-search` restores the owner |
| `/select?q=*:*` reported empty collections | `/advanced` is the Lucene handler |
| PostgreSQL needed two minutes to shut down after the import | explicit `CHECKPOINT` at the end of `import-db` |
| `./mb stop` took 134 s and Solr was killed every time | exec-form command and init process (decision 11) |
| The archives are four hours newer than the dump | documented; replication evens it out (decision 14) |

## Checks that passed

- `./mb smoke`: the six request shapes beets 2.14 sends, chained so that an
  MBID found through Solr must resolve in PostgreSQL.
- `tools/test-live-indexing.sh`: a synthetic change record travels from
  `dbmirror2.pending_data` through the trigger and the indexer into Solr and is
  searchable after 16 to 28 seconds.
- `./mb reindex instrument`: the collection is rebuilt from the database in a
  second (1064 documents).
- Stop and start: `./mb stop` 1.7 s with PostgreSQL and Solr shutting down
  cleanly; after `./mb up`, lookups and search answer within 9 s.
- Replication wiring with a dummy token in a one-off container: the server's
  configuration reads a well-formed token from `/run/secrets`, the crontab is
  mounted. No request was sent to MetaBrainz, and the dummy was removed.
  Applying a real packet remains untested until there is a token.
- `http://127.0.0.1:5000`, `http://[::1]:5000` and `http://localhost:5000` all
  answer.

## Load

`tools/bench.sh`, random official releases from the mirror's own database,
beets' request shapes:

| Request | Concurrency | Requests/s | Median | p95 |
| --- | --- | --- | --- | --- |
| Release lookup | 1 | 18 | 43 ms | 107 ms |
| Release lookup | 8 | 137 | 46 ms | 104 ms |
| Release lookup | 16 | 166 | 83 ms | 156 ms |
| Release search | 1 | 87 | 9 ms | 14 ms |
| Release search | 8 | 604 | 9 ms | 19 ms |

No request failed or was refused at any concurrency: the server has no rate
limiter (MusicBrainz removed it from the server code in 2016; the public site
limits at its gateways). The ten server processes saturate between 8 and 16
parallel lookups.

beets results are in [beets.md](beets.md).
