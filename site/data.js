// localbrainz: every figure the overview page (index.html) shows, and where it comes from.
//
// tools/build-site reads this file, refreshes what it can and bakes the values into the
// HTML; the pages themselves do not load it.
//   [auto]    read from the named source on every build. If the source is missing (var/ is
//             not in git, the mirror may be stopped) the value below is kept.
//   [manual]  quoted by hand from the named document. Edit the value here, then rebuild.
//   [derived] computed from other figures in this file.
// Format: one JSON object; whole-line // comments are the only extension.
window.LOCALBRAINZ_FIGURES = {

  // ── The mirror, as ./mb status reported it ────────────────────────────────
  // [auto] date ./mb status last gave different figures
  "status.read_on": "2026-12-03",
  // [auto] ./mb status → database, "data as of"
  "status.data_as_of": "2026-12-03 18:01 UTC",
  // [auto] ./mb status → database, replication packet
  "status.packet": 190978,
  // [auto] ./mb status → database, schema
  "status.schema": 31,
  // [auto] ./mb status → database, size
  "status.db_size": "71 GB",
  // [auto] ./mb status → index queue, pending
  "status.pending": 649536,
  // [auto] ./mb status → index queue, failing
  "status.failing": 0,
  // [auto] ./mb status → replication, token (none or present)
  "status.token": "present",
  // [auto] ./mb status → search: documents per Solr collection
  "status.search": {"annotation": 1408157, "area": 120171, "artist": 3058245, "cdstub": 269529, "editor": 0, "event": 131201, "instrument": 1064, "label": 357913, "place": 85198, "recording": 41213140, "release": 5977734, "release-group": 4681930, "series": 38846, "tag": 239660, "url": 23438912, "work": 2920737},

  // ── First setup: tables of docs/setup-log.md ──────────────────────────────
  // [auto] docs/setup-log.md → Versions
  "setup.versions": {"musicbrainz-docker": "`v-2026-09-21.0` (MusicBrainz Server v-2026-09-21.0, database schema 31)", "PostgreSQL": "18.3", "Solr": "9.7.0 (mb-solr 4.1.0), SolrCloud with embedded ZooKeeper", "Search indexer (SIR)": "5.0.0-rc.3 (identical to 5.0.0)", "Valkey": "9", "podman / podman-compose": "6.2.1 / 1.6.0, rootless, cgroup v2, btrfs", "beets (test harness)": "2.14.1", "Host": "32 threads, 60 GB RAM, NVMe"},
  // [auto] docs/setup-log.md → Data
  "setup.data": {"Database dump": "`20261202-002233` (replication sequence 190935, data as of 2026-12-02 00:22 UTC)", "Search index archives": "`20261202-041005`", "Artists / release groups / releases / recordings": "3 058 617 / 4 681 825 / 5 977 613 / 41 212 734", "Database size": "70 GB (87 GB volume including WAL)", "Search indexes": "106 GB; recording 41.2 M documents in four shards, release 6.0 M, url 23.4 M", "Downloads": "8.1 GB database dump, 69 GB index archives"},
  // [auto] docs/setup-log.md → Timeline (time, step, duration)
  "setup.timeline": [["15:25", "Images pulled and built (server image is 3.8 GB)", "about 3 min"], ["15:37", "`./mb fetch db`: 7 files, SHA-256 verified", "3 min"], ["15:37", "`./mb fetch search`: 15 archives, SHA-256 verified. 75 MB/s for the first 60 GB, then 6 MB/s on the remote side", "38 min"], ["15:40", "`./mb import-db`", "27 min in total"], ["", "unpack `mbdump.tar.bz2` (single-threaded bzip2)", "8 min"], ["", "load 190 tables", "8 min"], ["", "primary keys", "76 s"], ["", "indexes (2 GB sort memory, 4 parallel workers)", "2 min 39 s"], ["", "mirror indexes, views, triggers, replication setup, vacuum", "2 min 30 s"], ["", "materialized tables", "4 min"], ["16:08", "`./mb sir-setup`", "1 s"], ["16:10", "Web server started for the first time; lookups answering", ""], ["16:16", "`./mb load-search`: all 15 collections restored", "3 min 42 s"], ["16:21", "`./mb smoke` passes", ""]],
  // [auto] docs/setup-log.md → Load (request, concurrency, requests/s, median, p95)
  "setup.load": [["Release lookup", "1", "18", "43 ms", "107 ms"], ["Release lookup", "8", "137", "46 ms", "104 ms"], ["Release lookup", "16", "166", "83 ms", "156 ms"], ["Release search", "1", "87", "9 ms", "14 ms"], ["Release search", "8", "604", "9 ms", "19 ms"]],

  // ── Configuration: conf/defaults.env ──────────────────────────────────────
  // [auto] conf/defaults.env → MUSICBRAINZ_SERVER_PROCESSES
  "conf.server_processes": 10,
  // [auto] conf/defaults.env → MUSICBRAINZ_WEB_SERVER_PORT
  "conf.port": 5000,
  // [auto] conf/defaults.env → SOLR_HEAP
  "conf.solr_heap": "2g",

  // ── Quoted by hand from the documentation ─────────────────────────────────
  // [manual] docs/operations.md, Everyday use: "Idle, the stack holds about 7.5 GB of memory"
  "ops.idle_gb": 7.5,
  // [manual] docs/operations.md, Everyday use: Solr
  "ops.idle_solr_gb": 3.8,
  // [manual] docs/operations.md, Everyday use: PostgreSQL
  "ops.idle_postgres_gb": 2.3,
  // [manual] docs/operations.md, Everyday use: the server
  "ops.idle_server_gb": 1.1,
  // [manual] docs/operations.md, Everyday use: "answer within about 10 seconds"
  "ops.ready_s": 10,
  // [manual] docs/operations.md, Everyday use: "./mb stop ... (under 2 seconds, clean)"
  "ops.stop_s": 2,
  // [manual] docs/operations.md, Disk space: database
  "ops.disk_db_gb": 87,
  // [manual] docs/operations.md, Disk space: search indexes
  "ops.disk_search_gb": 106,
  // [manual] docs/operations.md, Refresh from a new dump / Disk space: downloads
  "ops.downloads_gb": 77,
  // [manual] docs/operations.md, Search indexes: "polls it every five seconds"
  "ops.poll_s": 5,
  // [manual] docs/operations.md, Search indexes: "searchable within ten seconds"
  "ops.searchable_s": 10,
  // [manual] docs/operations.md, Upgrade: Solr 10 and SIR 6 announced for this date
  "ops.solr10_date": "2026-12-15",
  // [manual] README.md, Set up from scratch: "about 70 minutes"
  "readme.setup_min": 70,
  // [manual] README.md, Set up from scratch: disk during setup
  "readme.disk_setup_gb": 280,
  // [manual] README.md, Set up from scratch: disk afterwards
  "readme.disk_after_gb": 200,
  // [manual] README.md, Set up from scratch: free memory
  "readme.memory_gb": 8,
  // [manual] README.md: the public server's one-request-per-second limit
  "public.rps": 1,
  // [manual] beets/README.md, Rate limiting: beets' built-in limit per process
  "beets.ceiling_rps": 4,
  // [manual] beets/README.md, Rate limiting: RateLimitAdapter(rate_limit=0.25)
  "beets.spacing_s": 0.25,
  // [manual] beets/README.md: one search plus one lookup per result (search_limit 5)
  "beets.per_search_album": 6,

  // ── beets run 'search': whole library, identifiers stripped: beets has to search ────
  // [manual] name of the run directory under var/beets/runs/ (null: no such run yet). The figures below are read from its report.json; without one, fill them in by hand
  "beets.search.run": "mirror-noids-full",
  // [auto] var/beets/runs/mirror-noids-full/report.json → started
  "beets.search.started": "2026-12-03T16:35:13Z",
  // [auto] var/beets/runs/mirror-noids-full/report.json → jobs
  "beets.search.jobs": 8,
  // [auto] var/beets/runs/mirror-noids-full/report.json → dataset
  "beets.search.dataset": "stubs",
  // [auto] var/beets/runs/mirror-noids-full/report.json → variant
  "beets.search.variant": "noids",
  // [auto] var/beets/runs/mirror-noids-full/report.json → mode
  "beets.search.mode": "tagonly",
  // [auto] var/beets/runs/mirror-noids-full/report.json → beets_version
  "beets.search.beets_version": "2.14.1",
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.attempted
  "beets.search.summary.attempted": 2320,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.tracks
  "beets.search.summary.tracks": 25456,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.imported
  "beets.search.summary.imported": 2051,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.skipped
  "beets.search.summary.skipped": 269,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.errored
  "beets.search.summary.errored": 0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.attempted
  "beets.search.summary.with_ground_truth.attempted": 2219,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.same_release
  "beets.search.summary.with_ground_truth.same_release": 1717,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.same_release_group
  "beets.search.summary.with_ground_truth.same_release_group": 296,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.different_release_group
  "beets.search.summary.with_ground_truth.different_release_group": 3,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.skipped
  "beets.search.summary.with_ground_truth.skipped": 203,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.errored
  "beets.search.summary.with_ground_truth.errored": 0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.recordings_same
  "beets.search.summary.with_ground_truth.recordings_same": 21057,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.with_ground_truth.recordings_compared
  "beets.search.summary.with_ground_truth.recordings_compared": 21712,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.without_ground_truth.attempted
  "beets.search.summary.without_ground_truth.attempted": 101,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.without_ground_truth.imported
  "beets.search.summary.without_ground_truth.imported": 35,
  // [auto] var/beets/runs/mirror-noids-full/report.json → summary.resolved_by_id_lookup_alone
  "beets.search.summary.resolved_by_id_lookup_alone": 0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → timing.wall_seconds
  "beets.search.timing.wall_seconds": 442.47,
  // [auto] var/beets/runs/mirror-noids-full/report.json → timing.albums_per_minute
  "beets.search.timing.albums_per_minute": 314.6,
  // [auto] var/beets/runs/mirror-noids-full/report.json → timing.lookup_seconds.median
  "beets.search.timing.lookup_seconds.median": 1.5019,
  // [auto] var/beets/runs/mirror-noids-full/report.json → timing.lookup_seconds.total
  "beets.search.timing.lookup_seconds.total": 3504.09,
  // [auto] var/beets/runs/mirror-noids-full/report.json → timing.requests_per_album
  "beets.search.timing.requests_per_album": 6.0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.requests
  "beets.search.http.requests": 13922,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.failures
  "beets.search.http.failures": 0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.not_found
  "beets.search.http.not_found": 0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.retried
  "beets.search.http.retried": 0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.latency.median
  "beets.search.http.latency.median": 0.0466,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.latency.p95
  "beets.search.http.latency.p95": 0.0985,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.latency.total
  "beets.search.http.latency.total": 717.22,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.rate_limit_wait_seconds
  "beets.search.http.rate_limit_wait_seconds": 2625.0,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.endpoints, the release lookup request with most calls: count
  "beets.search.endpoint.lookup.count": 11602,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.endpoints, the release lookup request with most calls: median
  "beets.search.endpoint.lookup.median": 0.0504,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.endpoints, the release lookup request with most calls: p95
  "beets.search.endpoint.lookup.p95": 0.1031,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.endpoints, the release search request with most calls: count
  "beets.search.endpoint.search.count": 2210,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.endpoints, the release search request with most calls: median
  "beets.search.endpoint.search.median": 0.016,
  // [auto] var/beets/runs/mirror-noids-full/report.json → http.endpoints, the release search request with most calls: p95
  "beets.search.endpoint.search.p95": 0.0509,

  // ── beets run 'lookup': whole library, MBIDs in the tags: beets looks releases up ────
  // [manual] name of the run directory under var/beets/runs/ (null: no such run yet). The figures below are read from its report.json; without one, fill them in by hand
  "beets.lookup.run": "mirror-ids-full",
  // [auto] var/beets/runs/mirror-ids-full/report.json → started
  "beets.lookup.started": "2026-12-03T16:43:03Z",
  // [auto] var/beets/runs/mirror-ids-full/report.json → jobs
  "beets.lookup.jobs": 8,
  // [auto] var/beets/runs/mirror-ids-full/report.json → dataset
  "beets.lookup.dataset": "stubs",
  // [auto] var/beets/runs/mirror-ids-full/report.json → variant
  "beets.lookup.variant": "ids",
  // [auto] var/beets/runs/mirror-ids-full/report.json → mode
  "beets.lookup.mode": "tagonly",
  // [auto] var/beets/runs/mirror-ids-full/report.json → beets_version
  "beets.lookup.beets_version": "2.14.1",
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.attempted
  "beets.lookup.summary.attempted": 2320,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.tracks
  "beets.lookup.summary.tracks": 25456,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.imported
  "beets.lookup.summary.imported": 2112,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.skipped
  "beets.lookup.summary.skipped": 208,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.errored
  "beets.lookup.summary.errored": 0,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.attempted
  "beets.lookup.summary.with_ground_truth.attempted": 2219,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.same_release
  "beets.lookup.summary.with_ground_truth.same_release": 2085,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.same_release_group
  "beets.lookup.summary.with_ground_truth.same_release_group": 0,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.different_release_group
  "beets.lookup.summary.with_ground_truth.different_release_group": 0,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.skipped
  "beets.lookup.summary.with_ground_truth.skipped": 134,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.errored
  "beets.lookup.summary.with_ground_truth.errored": 0,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.recordings_same
  "beets.lookup.summary.with_ground_truth.recordings_same": 22673,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.with_ground_truth.recordings_compared
  "beets.lookup.summary.with_ground_truth.recordings_compared": 22742,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.without_ground_truth.attempted
  "beets.lookup.summary.without_ground_truth.attempted": 101,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.without_ground_truth.imported
  "beets.lookup.summary.without_ground_truth.imported": 27,
  // [auto] var/beets/runs/mirror-ids-full/report.json → summary.resolved_by_id_lookup_alone
  "beets.lookup.summary.resolved_by_id_lookup_alone": 2085,
  // [auto] var/beets/runs/mirror-ids-full/report.json → timing.wall_seconds
  "beets.lookup.timing.wall_seconds": 129.07,
  // [auto] var/beets/runs/mirror-ids-full/report.json → timing.albums_per_minute
  "beets.lookup.timing.albums_per_minute": 1078.48,
  // [auto] var/beets/runs/mirror-ids-full/report.json → timing.lookup_seconds.median
  "beets.lookup.timing.lookup_seconds.median": 0.2563,
  // [auto] var/beets/runs/mirror-ids-full/report.json → timing.lookup_seconds.total
  "beets.lookup.timing.lookup_seconds.total": 928.44,
  // [auto] var/beets/runs/mirror-ids-full/report.json → timing.requests_per_album
  "beets.lookup.timing.requests_per_album": 1.57,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.requests
  "beets.lookup.http.requests": 3632,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.failures
  "beets.lookup.http.failures": 0,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.not_found
  "beets.lookup.http.not_found": 2,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.retried
  "beets.lookup.http.retried": 0,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.latency.median
  "beets.lookup.http.latency.median": 0.0465,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.latency.p95
  "beets.lookup.http.latency.p95": 0.1023,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.latency.total
  "beets.lookup.http.latency.total": 199.09,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.rate_limit_wait_seconds
  "beets.lookup.http.rate_limit_wait_seconds": 671.2,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.endpoints, the release lookup request with most calls: count
  "beets.lookup.endpoint.lookup.count": 3381,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.endpoints, the release lookup request with most calls: median
  "beets.lookup.endpoint.lookup.median": 0.048,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.endpoints, the release lookup request with most calls: p95
  "beets.lookup.endpoint.lookup.p95": 0.1015,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.endpoints, the release search request with most calls: count
  "beets.lookup.endpoint.search.count": 218,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.endpoints, the release search request with most calls: median
  "beets.lookup.endpoint.search.median": 0.0088,
  // [auto] var/beets/runs/mirror-ids-full/report.json → http.endpoints, the release search request with most calls: p95
  "beets.lookup.endpoint.search.p95": 0.0124,

  // ── beets run 'sample': full workflow on complete albums: copy and write tags ────
  // [manual] name of the run directory under var/beets/runs/ (null: no such run yet). The figures below are read from its report.json; without one, fill them in by hand
  "beets.sample.run": "mirror-sample-noids",
  // [auto] var/beets/runs/mirror-sample-noids/report.json → started
  "beets.sample.started": "2026-12-03T16:45:31Z",
  // [auto] var/beets/runs/mirror-sample-noids/report.json → jobs
  "beets.sample.jobs": 1,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → dataset
  "beets.sample.dataset": "sample",
  // [auto] var/beets/runs/mirror-sample-noids/report.json → variant
  "beets.sample.variant": "noids",
  // [auto] var/beets/runs/mirror-sample-noids/report.json → mode
  "beets.sample.mode": "full",
  // [auto] var/beets/runs/mirror-sample-noids/report.json → beets_version
  "beets.sample.beets_version": "2.14.1",
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.attempted
  "beets.sample.summary.attempted": 24,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.tracks
  "beets.sample.summary.tracks": 228,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.imported
  "beets.sample.summary.imported": 24,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.skipped
  "beets.sample.summary.skipped": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.errored
  "beets.sample.summary.errored": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.attempted
  "beets.sample.summary.with_ground_truth.attempted": 24,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.same_release
  "beets.sample.summary.with_ground_truth.same_release": 19,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.same_release_group
  "beets.sample.summary.with_ground_truth.same_release_group": 5,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.different_release_group
  "beets.sample.summary.with_ground_truth.different_release_group": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.skipped
  "beets.sample.summary.with_ground_truth.skipped": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.errored
  "beets.sample.summary.with_ground_truth.errored": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.recordings_same
  "beets.sample.summary.with_ground_truth.recordings_same": 223,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.with_ground_truth.recordings_compared
  "beets.sample.summary.with_ground_truth.recordings_compared": 228,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.without_ground_truth.attempted
  "beets.sample.summary.without_ground_truth.attempted": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.without_ground_truth.imported
  "beets.sample.summary.without_ground_truth.imported": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → summary.resolved_by_id_lookup_alone
  "beets.sample.summary.resolved_by_id_lookup_alone": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → timing.wall_seconds
  "beets.sample.timing.wall_seconds": 37.22,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → timing.albums_per_minute
  "beets.sample.timing.albums_per_minute": 38.69,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → timing.lookup_seconds.median
  "beets.sample.timing.lookup_seconds.median": 1.4977,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → timing.lookup_seconds.total
  "beets.sample.timing.lookup_seconds.total": 35.86,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → timing.requests_per_album
  "beets.sample.timing.requests_per_album": 6.0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.requests
  "beets.sample.http.requests": 144,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.failures
  "beets.sample.http.failures": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.not_found
  "beets.sample.http.not_found": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.retried
  "beets.sample.http.retried": 0,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.latency.median
  "beets.sample.http.latency.median": 0.0462,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.latency.p95
  "beets.sample.http.latency.p95": 0.0744,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.latency.total
  "beets.sample.http.latency.total": 6.31,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.rate_limit_wait_seconds
  "beets.sample.http.rate_limit_wait_seconds": 28.2,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.endpoints, the release lookup request with most calls: count
  "beets.sample.endpoint.lookup.count": 120,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.endpoints, the release lookup request with most calls: median
  "beets.sample.endpoint.lookup.median": 0.0489,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.endpoints, the release lookup request with most calls: p95
  "beets.sample.endpoint.lookup.p95": 0.0793,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.endpoints, the release search request with most calls: count
  "beets.sample.endpoint.search.count": 24,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.endpoints, the release search request with most calls: median
  "beets.sample.endpoint.search.median": 0.0092,
  // [auto] var/beets/runs/mirror-sample-noids/report.json → http.endpoints, the release search request with most calls: p95
  "beets.sample.endpoint.search.p95": 0.0111,

  // ── beets run 'fresh': fresh, untagged downloads: not run yet ─────────────
  // [manual] name of the run directory under var/beets/runs/ (null: no such run yet). The figures below are read from its report.json; without one, fill them in by hand
  "beets.fresh.run": "incoming-final",
  // [auto] var/beets/runs/incoming-final/report.json → started
  "beets.fresh.started": "2026-12-03T18:01:00Z",
  // [auto] var/beets/runs/incoming-final/report.json → jobs
  "beets.fresh.jobs": 1,
  // [auto] var/beets/runs/incoming-final/report.json → dataset
  "beets.fresh.dataset": "incoming",
  // [auto] var/beets/runs/incoming-final/report.json → variant
  "beets.fresh.variant": "asis",
  // [auto] var/beets/runs/incoming-final/report.json → mode
  "beets.fresh.mode": "tagonly",
  // [auto] var/beets/runs/incoming-final/report.json → beets_version
  "beets.fresh.beets_version": "2.14.1",
  // [auto] var/beets/runs/incoming-final/report.json → summary.attempted
  "beets.fresh.summary.attempted": 426,
  // [auto] var/beets/runs/incoming-final/report.json → summary.tracks
  "beets.fresh.summary.tracks": 4975,
  // [auto] var/beets/runs/incoming-final/report.json → summary.imported
  "beets.fresh.summary.imported": 345,
  // [auto] var/beets/runs/incoming-final/report.json → summary.skipped
  "beets.fresh.summary.skipped": 81,
  // [auto] var/beets/runs/incoming-final/report.json → summary.errored
  "beets.fresh.summary.errored": 0,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.attempted
  "beets.fresh.summary.with_ground_truth.attempted": 16,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.same_release
  "beets.fresh.summary.with_ground_truth.same_release": 11,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.same_release_group
  "beets.fresh.summary.with_ground_truth.same_release_group": 0,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.different_release_group
  "beets.fresh.summary.with_ground_truth.different_release_group": 0,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.skipped
  "beets.fresh.summary.with_ground_truth.skipped": 5,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.errored
  "beets.fresh.summary.with_ground_truth.errored": 0,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.recordings_same
  "beets.fresh.summary.with_ground_truth.recordings_same": 121,
  // [auto] var/beets/runs/incoming-final/report.json → summary.with_ground_truth.recordings_compared
  "beets.fresh.summary.with_ground_truth.recordings_compared": 121,
  // [auto] var/beets/runs/incoming-final/report.json → summary.without_ground_truth.attempted
  "beets.fresh.summary.without_ground_truth.attempted": 410,
  // [auto] var/beets/runs/incoming-final/report.json → summary.without_ground_truth.imported
  "beets.fresh.summary.without_ground_truth.imported": 334,
  // [auto] var/beets/runs/incoming-final/report.json → summary.resolved_by_id_lookup_alone
  "beets.fresh.summary.resolved_by_id_lookup_alone": 11,
  // [auto] var/beets/runs/incoming-final/report.json → timing.wall_seconds
  "beets.fresh.timing.wall_seconds": 144.46,
  // [auto] var/beets/runs/incoming-final/report.json → timing.albums_per_minute
  "beets.fresh.timing.albums_per_minute": 176.93,
  // [auto] var/beets/runs/incoming-final/report.json → timing.lookup_seconds.median
  "beets.fresh.timing.lookup_seconds.median": 0.2637,
  // [auto] var/beets/runs/incoming-final/report.json → timing.lookup_seconds.total
  "beets.fresh.timing.lookup_seconds.total": 144.19,
  // [auto] var/beets/runs/incoming-final/report.json → timing.requests_per_album
  "beets.fresh.timing.requests_per_album": 5.93,
  // [auto] var/beets/runs/incoming-final/report.json → http.requests
  "beets.fresh.http.requests": 2526,
  // [auto] var/beets/runs/incoming-final/report.json → http.failures
  "beets.fresh.http.failures": 0,
  // [auto] var/beets/runs/incoming-final/report.json → http.not_found
  "beets.fresh.http.not_found": 0,
  // [auto] var/beets/runs/incoming-final/report.json → http.retried
  "beets.fresh.http.retried": 0,
  // [auto] var/beets/runs/incoming-final/report.json → http.latency.median
  "beets.fresh.http.latency.median": 0.0385,
  // [auto] var/beets/runs/incoming-final/report.json → http.latency.p95
  "beets.fresh.http.latency.p95": 0.0798,
  // [auto] var/beets/runs/incoming-final/report.json → http.latency.total
  "beets.fresh.http.latency.total": 108.08,
  // [auto] var/beets/runs/incoming-final/report.json → http.rate_limit_wait_seconds
  "beets.fresh.http.rate_limit_wait_seconds": 0.8,
  // [auto] var/beets/runs/incoming-final/report.json → http.endpoints, the release lookup request with most calls: count
  "beets.fresh.endpoint.lookup.count": 2108,
  // [auto] var/beets/runs/incoming-final/report.json → http.endpoints, the release lookup request with most calls: median
  "beets.fresh.endpoint.lookup.median": 0.0416,
  // [auto] var/beets/runs/incoming-final/report.json → http.endpoints, the release lookup request with most calls: p95
  "beets.fresh.endpoint.lookup.p95": 0.0817,
  // [auto] var/beets/runs/incoming-final/report.json → http.endpoints, the release search request with most calls: count
  "beets.fresh.endpoint.search.count": 381,
  // [auto] var/beets/runs/incoming-final/report.json → http.endpoints, the release search request with most calls: median
  "beets.fresh.endpoint.search.median": 0.0095,
  // [auto] var/beets/runs/incoming-final/report.json → http.endpoints, the release search request with most calls: p95
  "beets.fresh.endpoint.search.p95": 0.0243,

  // ── beets: the same albums against the mirror (a) and musicbrainz.org (b) ────
  // [manual] written by `beets/harness compare`; figures below are read from it
  "compare.file": "var/beets/runs/mirror-noids-20/compare-public-noids-12.json",
  // [auto] compare JSON → albums_in_both
  "compare.albums_in_both": 12,
  // [auto] compare JSON → agreeing
  "compare.agreeing": 11,
  // [auto] compare JSON → comparable
  "compare.comparable": 12,
  // [auto] compare JSON → counts.same_release
  "compare.counts.same_release": 9,
  // [auto] compare JSON → counts.both_skipped
  "compare.counts.both_skipped": 2,
  // [auto] compare JSON → counts.same_release_group
  "compare.counts.same_release_group": 1,
  // [auto] compare JSON → candidate_lists.identical
  "compare.candidate_lists.identical": 10,
  // [auto] compare JSON → a.wall_seconds
  "compare.a.wall_seconds": 30.82,
  // [auto] compare JSON → a.albums_per_minute
  "compare.a.albums_per_minute": 38.94,
  // [auto] compare JSON → a.lookup_median
  "compare.a.lookup_median": 1.4776,
  // [auto] compare JSON → a.request_median
  "compare.a.request_median": 0.0426,
  // [auto] compare JSON → a.request_p95
  "compare.a.request_p95": 0.0774,
  // [auto] compare JSON → a.http_requests
  "compare.a.http_requests": 120,
  // [auto] compare JSON → a.jobs
  "compare.a.jobs": 1,
  // [auto] compare JSON → b.wall_seconds
  "compare.b.wall_seconds": 94.04,
  // [auto] compare JSON → b.albums_per_minute
  "compare.b.albums_per_minute": 7.66,
  // [auto] compare JSON → b.lookup_median
  "compare.b.lookup_median": 6.958,
  // [auto] compare JSON → b.request_median
  "compare.b.request_median": 0.2819,
  // [auto] compare JSON → b.request_p95
  "compare.b.request_p95": 3.1491,
  // [auto] compare JSON → b.http_requests
  "compare.b.http_requests": 72,
  // [auto] compare JSON → b.started
  "compare.b.started": "2026-12-03T16:52:24Z",
  // [auto] compare JSON → endpoints[0].a_median
  "compare.endpoint.lookup.a_median": 0.0461,
  // [auto] compare JSON → endpoints[0].b_median
  "compare.endpoint.lookup.b_median": 0.3253,
  // [auto] compare JSON → endpoints[1].a_median
  "compare.endpoint.search.a_median": 0.0092,
  // [auto] compare JSON → endpoints[1].b_median
  "compare.endpoint.search.b_median": 0.0777,

  // ── Derived ───────────────────────────────────────────────────────────────
  // [derived] beets.search.http.requests / public.rps: the least time the same requests take at the public limit
  "derived.public_seconds": 13922.0,
  // [derived] beets.search: timing.lookup_seconds.total - http.latency.total - http.rate_limit_wait_seconds
  "derived.search_other_seconds": 161.87,
  // [derived] sum of status.search
  "derived.search_documents": 83942437,
  // [derived] date of beets.search.started: the day this installation was measured
  "derived.measured_on": "2026-12-03"
};
