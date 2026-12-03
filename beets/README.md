# beets test harness

Runs [beets](https://beets.io/) in a throwaway podman container against a
MusicBrainz server of your choice (the local mirror on `127.0.0.1:5000`, or
musicbrainz.org) and measures how well it tags real albums from the music
library: how many albums it imports, how many it skips, whether it picks the
release the library already knows to be right, and how long it takes.

Nothing is installed on the host. beets, its Python dependencies and the
harness' own Python code all run inside the image `localhost/localbrainz-beets`.
The music library is only ever mounted read-only.

- [Quick start](#quick-start)
- [Commands](#commands)
- [Datasets](#datasets)
- [Run directories and reports](#run-directories-and-reports)
- [How beets 2.14.1 talks to MusicBrainz](#how-beets-2141-talks-to-musicbrainz)
- [Pointing your own beets at the mirror](#pointing-your-own-beets-at-the-mirror)
- [Design decisions](#design-decisions)
- [Running at scale](#running-at-scale)
- [Limitations](#limitations)
- [What was verified](#what-was-verified)

## Quick start

```sh
beets/harness build                 # image with beets 2.14.1 (seconds once the base image is pulled)
beets/harness prepare-stubs         # metadata-only stubs of the whole library (about 1 min)
beets/harness prepare-sample        # 24 albums copied in full (about 1 min, 5.9 GiB)

# Is the server answering the requests beets will send?
beets/harness check-server --server 127.0.0.1:5000

# The whole library, tags stripped of MusicBrainz IDs, so beets has to search.
beets/harness import --dataset stubs --variant noids --server 127.0.0.1:5000 --jobs 8 --run-name mirror-noids
beets/harness report mirror-noids

# Parity with the public server on a small subset (one request per second).
beets/harness import --dataset stubs --variant noids --limit 25 --server 127.0.0.1:5000 --run-name mirror-noids-25
beets/harness import --dataset stubs --variant noids --limit 25 --server musicbrainz.org --https --run-name public-noids-25
beets/harness compare mirror-noids-25 public-noids-25
```

## Commands

`beets/harness <command> --help` prints the options of every command. All
commands are non-interactive.

| Command | What it does |
|---|---|
| `build [podman build args]` | Builds `localhost/localbrainz-beets` from `Containerfile`. Any other command builds the image first if it is missing. |
| `prepare-sample [--albums N] [--seed S] [--max-gb G]` | Copies N albums (default 24, at most 12 GB) in full to `var/beets/sample/`. |
| `prepare-stubs [--limit N] [--seed S] [--workers W] [--verify-originals N] [--force]` | Writes metadata-only FLAC stubs for the whole library, or for N albums, to `var/beets/stubs/`. |
| `import --dataset sample\|stubs --variant ids\|noids --server HOST[:PORT] [options]` | Runs `beet -vv import -q` against the server and records everything in `var/beets/runs/<run>/`. |
| `check-server --server HOST[:PORT] [--https] [--dataset D] [--count N]` | Sends the lookup and the search beets would send for N albums (default 3) and shows status, time and size. Starts no import. |
| `report <run> [--brief]` | Compares a run with the ground truth; writes `report.json` and `report.md`, prints the Markdown. |
| `compare <runA> <runB> [--all]` | Per-album comparison of two runs over the same dataset, with timing ratios; writes `compare-<runB>.md` and `.json` into run A's directory. |

Options of `import`:

| Option | Meaning |
|---|---|
| `--server HOST[:PORT]` | Goes into `musicbrainz.host`. For the public server it has to be exactly `musicbrainz.org`. |
| `--https` | `musicbrainz.https: yes`. Always on for musicbrainz.org. |
| `--ratelimit N` | `musicbrainz.ratelimit` (integer requests per second). Default 100; forced to 1 for musicbrainz.org. beets never exceeds 4 requests per second per process, [whatever N is](#rate-limiting). |
| `--limit N`, `--seed S` | Only a deterministic pseudo-random subset of N albums. The same seed selects the same albums in every run of a dataset, and the first N are always contained in the first N+1. |
| `--only GLOB` | Only albums whose `Artist/Album` path matches (repeatable), e.g. `--only 'Burial/*'`. |
| `--mode tagonly\|full` | `tagonly` (default for stubs): `copy: no`, `write: no`, nothing is touched. `full` (default for sample): beets copies into `<run>/library` and writes tags, the real workflow. |
| `--jobs N` | Splits the albums over N concurrent beets processes, each with its own library. Not allowed for musicbrainz.org. |
| `--run-name NAME` | Directory below `var/beets/runs/`. Default `<timestamp>-<dataset>-<variant>-<server>`. An existing run is only replaced with `--force`. |
| `--set KEY=VALUE` | Any other beets setting, dotted key and YAML value, e.g. `--set musicbrainz.search_limit=10` or `--set 'match.preferred.countries=[SE, XE]'` (repeatable). |
| `--keep-library` | `full` mode: keep the copied music after the run. By default only its size is recorded. |
| `--no-preflight` | Start beets even if the server fails a test lookup and search. |
| `--public-ok` | Allow more than 50 albums against musicbrainz.org. |

Exit status:

| Command | Status |
|---|---|
| `import` | 0 clean run. 3 beets ran but the result cannot be trusted: failed HTTP requests, albums beets never decided on, a crash, requests to an unexpected host. 4 the server failed the preflight check and beets was not started. 1 or 2 usage error. |
| `report` | 0, or 3 if the run has the problems listed above. |
| `check-server` | 0 all requests answered properly, 4 otherwise. |
| `prepare-*` | 0, or 1 if any file failed verification. |

Environment variables: `BEETS_HARNESS_MUSIC` (library, default `/mnt/music`),
`BEETS_HARNESS_VAR` (data directory, default `<repository>/var/beets`),
`BEETS_HARNESS_IMAGE` (image name).

## Datasets

Both datasets exist in two tag variants:

| Variant | Tags | What beets does |
|---|---|---|
| `ids` | Exactly as in the library. | Looks the release up by the MBID in the tags; searches only if that fails or is not convincing. |
| `noids` | Every `MUSICBRAINZ_*` Vorbis comment and `ACOUSTID_ID` / `ACOUSTID_FINGERPRINT` removed, everything else untouched. | Has to search by artist and album and choose among the candidates. |

Note that `noids` removes identifiers, not knowledge: label, catalogue number,
country and media tags written by an earlier beets run remain, and beets uses
them when it scores candidates. It is the right test for re-tagging this
library, and an optimistic one for freshly ripped music.

### sample: full copies

`prepare-sample` walks the library in a seeded pseudo-random order and takes
the first N albums in which every audio file is FLAC and carries the same
`MUSICBRAINZ_ALBUMID`, one album per artist while unused artists remain, and
skips albums that would push the total over the size cap.

```
var/beets/sample/orig/Artist/YYYY - Album/...    full copy (FLAC, cover, origin.yaml); the `ids` variant
var/beets/sample/noids/Artist/YYYY - Album/...   same files, identifiers removed with mutagen
var/beets/sample/manifest.jsonl                  ground truth
var/beets/sample/summary.json                    selection parameters and statistics
```

`noids` files are reflinks of `orig` files whose tag block mutagen rewrote in
place, so on btrfs the second tree costs megabytes, not gigabytes. `orig` is
never modified: a file is only copied when its size or mtime differs from the
library's.

### stubs: metadata only

A stub is `fLaC` + the original STREAMINFO block + the original VORBIS_COMMENT
block, flagged as the last metadata block. There are no PICTURE, SEEKTABLE,
PADDING, APPLICATION or CUESHEET blocks and no audio frames. mutagen, and
therefore beets, reads the right length (from the STREAMINFO sample count),
sample rate, bit depth, channels and tags from it; only the bitrate is 0.
Nothing that decodes audio (chroma, replaygain) can work on a stub.

```
var/beets/stubs/ids/Artist/YYYY - Album/NN Title.flac     comment block byte-identical to the original's
var/beets/stubs/noids/Artist/YYYY - Album/NN Title.flac   identifier comments dropped, the rest byte-identical
var/beets/stubs/manifest.jsonl
var/beets/stubs/summary.json                              statistics, skipped albums, failures
```

Only the first 32 KiB of each source file is read (one read for 99% of the
files; blocks that are not needed are seeked over), by at most 16 concurrent
readers (default 12 worker processes). The whole library, 25 456 tracks, takes
about a minute and 210 MB of disk.

Every stub is verified when it is written: mediafile must read it, length,
sample rate, bit depth and channels must equal the source's STREAMINFO, the
`noids` stub must differ from the `ids` stub by the identifier comments only
and mediafile must see no identifier in it. In addition 50 random stubs per run
(`--verify-originals`) are compared with what mutagen reads from the original
file over NFS. A file that fails is reported as `FAIL <path>: <reason>`, drops
its album from the manifest, and makes the command exit 1.

Albums without any FLAC file are skipped and listed in `summary.json`
(7 albums in mp3/m4a at the time of writing).

Both `prepare-` commands are idempotent: a second run takes a second or two,
reads only directory listings and a few file headers from the library, and
leaves every file as it is. They make the dataset match the selection exactly,
so album directories that are no longer selected (smaller `--limit`, albums
deleted from the library) are removed from `var/beets/`.

### Manifest format

One JSON object per album directory, in `manifest.jsonl`. Values are read with
beets' own tag reader (mediafile) from the `ids` variant.

| Field | Meaning |
|---|---|
| `path` | `Artist/YYYY - Album`, relative to the variant directory. |
| `albumartist`, `album`, `year`, `date`, `original_year` | Most common value over the tracks. |
| `track_count`, `disc_count`, `length` | Number of tracks, discs, total seconds. |
| `has_ground_truth` | `true` if every track has the same valid release MBID. This is also the condition under which beets looks the release up by ID. |
| `flags` | Why not, or what else is odd: `mb_albumid_missing`, `mb_albumid_missing_on_some_tracks`, `mb_albumid_disagree`, `mb_albumid_invalid` (the tag holds something that is not an MBID, e.g. a Discogs ID from an earlier non-MusicBrainz match), `mb_releasegroupid_missing`, `mb_releasegroupid_disagree`, `mb_trackid_missing`, `mb_trackid_missing_on_some_tracks`, `non_flac_tracks_omitted`. |
| `mb_albumid`, `mb_releasegroupid`, `mb_albumartistid` | Release, release group and album artist MBID. The first two are `null` unless all tracks that have one agree; `mb_albumid_values` then lists the competing release MBIDs. |
| `mb_trackids`, `mb_releasetrackids` | Recording and track MBIDs, one per track in file name order. |
| `label`, `catalognum`, `country`, `media`, `albumtype`, `albumstatus`, `albumdisambig` | Release details from the tags, to tell editions apart when eyeballing a mismatch. |
| `tracks` | Per file: `file`, `disc`, `track`, `title`, `artist`, `length`, `mb_trackid`, `mb_releasetrackid`, and size and mtime of the source file. |

Albums without ground truth stay in the stubs dataset. They cannot be scored,
but they show how often beets finds something for music it has never matched.

## Run directories and reports

```
var/beets/runs/<run>/
  run.json             what was asked, versions, server, timing, exit codes, verdict
  manifest.jsonl       ground truth of the attempted albums, as it was when the run started
  config.yaml          the generated beets configuration (container paths)
  beet-verbose.log     stdout and stderr of `beet -vv import -q`
  import.log           beets' own import log (`-l`): skip and duplicate lines
  tasks.jsonl          decisions, candidates and imports, recorded by the lbtrace plugin
  http.jsonl           every HTTP request beets made, recorded by the lbtrace plugin
  albums.jsonl         dump of the beets library after the import, with all items
  beet-ls-albums.tsv   the same from `beet ls -a`: id, item count, year, MBIDs, artist, album, path
  library.db           the beets library
  report.json, report.md, compare-<other>.md   written by `report` and `compare`
```

With `--jobs N` the per-process files are in `shard-01/` ... `shard-NN/`;
`run.json`, `manifest.jsonl` and the merged `albums.jsonl` stay at the top.
Paths inside these files are container paths: `/data` is `var/beets`.

`report` puts every attempted album into exactly one of three states:

| State | Meaning |
|---|---|
| imported | beets applied a match and the album is in the library. |
| skipped | Quiet mode found no strong recommendation (or no candidate at all) and skipped the album. |
| errored | A request for this album failed (exception, or a status of 400 or above other than 404), beets logged an error during its lookup, or beets never reached a decision. This wins over the other two states: beets itself treats a failed request as "no candidates" and carries on, and such a result says nothing about tagging quality. |

Imported albums with ground truth are then classed as same release, same
release group but another release, or different release group, and the
recording MBID of every imported track is compared with the library's. The
report lists every mismatch, skip and error with the library's release, the
release beets chose, its distance and penalties, and the candidates; it also
has the wall time, albums per minute, and a table of the request shapes with
status counts and latencies.

A `report` or `import` that ends with a Problems section or exit status 3 is
telling you not to read the outcome table as a tagging result.

## How beets 2.14.1 talks to MusicBrainz

The image pins **beets 2.14.1**, the latest stable release on PyPI on
2026-12-03 (released 2026-09-17), on `docker.io/library/python:3.13-slim`.
Its dependencies are pinned in `constraints.txt` (mediafile 0.17.0, mutagen
1.48.1, requests 2.34.2, requests-ratelimiter 0.10.0, pyrate-limiter 4.6.0,
urllib3 2.8.0, ...).

Everything in this section was read in the installed sources (file and line
given) and, unless marked otherwise, confirmed by running it.

### Plugin

MusicBrainz is a plugin, `musicbrainz`, and python-musicbrainzngs is gone:
beets has its own client built on `requests`.

- The default configuration is `plugins: [musicbrainz]`
  (`beets/config_default.yaml:11`), so with no `plugins:` line of your own the
  plugin is loaded, including when the configuration has a `musicbrainz:`
  section and nothing else.
- A `plugins:` line of your own replaces the default list. If `musicbrainz` is
  not in it, beets has no metadata source at all (`beets/plugins.py:485`).
  `beet version` lists the loaded plugins.
- `musicbrainz: {enabled: yes}` still adds the plugin, with a deprecation
  warning announcing its removal in 3.0.0 (`beets/plugins.py:489-500`).

### Options

`musicbrainz:` section, defaults in brackets:

| Option | Meaning |
|---|---|
| `host` [`musicbrainz.org`] | `host` or `host:port`, without scheme or path. beets appends `/ws/2`. |
| `https` [`no`] | Scheme for a custom host. |
| `ratelimit` [`1`] | Requests per `ratelimit_interval`. Read as an integer: `2.5` becomes 2, a quoted `"8"` is a configuration error. |
| `ratelimit_interval` [`1`] | Seconds, may be fractional. |
| `search_limit` [`5`] | Results taken from a search. Each one costs a release lookup. |
| `extra_tags` [`[]`] | Extra search criteria from the tags (`barcode`, `catalognum`, `country`, `label`, `media`, `year`, `tracks`, `alias`). |
| `genres` [`no`], `genres_tag` [`genre`], `external_ids`, `aliases_as_credits` [`no`], `search_query_ascii` [`no`], `data_source_mismatch_penalty` [`0.5`] | Do not affect which server is used. |

How `host` is interpreted (`beetsplug/_utils/musicbrainz.py:593-613`):

- If `host` is exactly `musicbrainz.org`, beets uses `https://musicbrainz.org`
  and one request per second, and **ignores `https`, `ratelimit` and
  `ratelimit_interval`**.
- Any other value, including `MusicBrainz.org` or `musicbrainz.org:443`, is a
  custom host: `http://` unless `https: yes`, and `ratelimit /
  ratelimit_interval` requests per second. **The default of one request per
  second therefore also applies to a mirror** unless `ratelimit` is raised.

### Rate limiting

Two limiters are stacked, and only the first is configurable:

1. `LimiterTimeoutSession(per_second=ratelimit / ratelimit_interval)`, a
   sliding one-second window from requests-ratelimiter
   (`beetsplug/_utils/musicbrainz.py:619`).
2. `RateLimitAdapter(rate_limit=0.25)`, mounted on the session for `http://`
   and `https://`: at least 0.25 s between the starts of two requests
   (`beetsplug/_utils/requests.py:89`, `106-137`). There is no option for it.

Measured against a server on loopback that answers in a millisecond:

| Configuration | Gap between the starts of consecutive requests | Requests per second |
|---|---|---|
| `host` only | 1.05 s | 0.95 |
| `ratelimit: 3` | 0.25 s, 0.25 s, 0.55 s, repeating | 3 |
| `ratelimit: 100` | 0.250 s | 4 |
| `ratelimit: 1`, `ratelimit_interval: 0.1` | 0.250 s | 4 |

A real `beet import` with `ratelimit: 100` showed the same 0.250 s gaps. So
**one beets process sends at most 4 requests per second to a mirror**, and any
`ratelimit` of 4 or more gives that maximum. The limit is per process:
`--jobs N` multiplies it.

### Timeouts, retries, errors

- Every request has a 10 s timeout (`beetsplug/_utils/requests.py:99`); there is
  no option for it.
- urllib3 retries up to 6 times on connection errors and on HTTP 429, 500,
  502, 503 and 504, with exponential backoff (`requests.py:78-88`). Retries
  bypass both rate limiters, and the first one is immediate. A server that is
  down, or that keeps answering 502, costs 31 s per request before beets gives
  up (measured).
- musicbrainz.org answers 503 "busy" now and then even at one request per
  second: 6 of the 25 requests of the validation runs needed one retry.
- After the retries beets logs `Error searching MusicBrainz: ...` (observed;
  for a failed lookup by ID the source has `Error in 'MusicBrainz.<method>':
  ...`), treats the album as having no candidates, **skips it in quiet mode and
  exits 0** (`beets/metadata_plugins.py:62-76`, `405-436`; `raise_on_error: no`
  is the default). The same happens for a server that is unreachable from the
  start. That is why the harness counts failed requests itself.
- A 404 on a lookup is not an error for beets ("release not found").
- The User-Agent is `beets/2.14.1 https://beets.io/`.

### Requests

Seen in `http.jsonl` and in `beet-verbose.log` of the validation runs. All are
`GET`, and beets appends `fmt=json` to each.

| When | Request |
|---|---|
| Lookup by ID: the MBID in the tags (`ids`), and once per search result | `/ws/2/release/<mbid>?inc=artists+media+recordings+release-groups+labels+artist-credits+aliases+recording-level-rels+work-rels+work-level-rels+artist-rels+isrcs+url-rels+release-rels+genres+tags&fmt=json` |
| Album search | `/ws/2/release?limit=5&query=release:(<album>) artist:(<artist>)&fmt=json` |

On the wire the `+` of `inc` are sent as `%2B` and the query is URL-encoded,
for example
`/ws/2/release?limit=5&query=release%3A%28capacity%29+artist%3A%28big+thief%29&fmt=json`.
Search terms are lower-cased and Lucene special characters are escaped with a
backslash.

Sent by beets in a test run, but to a port where nothing listened, so no
server has answered it yet:

| When | Request |
|---|---|
| Album whose tracks do not all have the same artist tag, or with `comp` set | `/ws/2/release?limit=5&query=release:(<album>) arid:(89ad4ac3\-39f7\-470e\-963a\-56509c546377)&fmt=json`. The `arid` is the Various Artists MBID with its hyphens backslash-escaped; on the wire `...+arid%3A%2889ad4ac3%5C-39f7%5C-470e%5C-963a%5C-56509c546377%29`. |

Read in the source, not triggered by any run:

| When | Request |
|---|---|
| Release with more than 500 tracks (none in this library; the largest album has 154) | `/ws/2/recording?release=<mbid>&limit=100&offset=<n>&inc=artist-credits+aliases+work-rels+artist-rels+recording-rels+release-rels&fmt=json`, in steps of 100 |
| Pseudo-release with a `transl-tracklisting` relation | A second release lookup, for the actual release |
| Singleton imports (`beet import -s`), not used by the harness | `/ws/2/recording/<mbid>?inc=artists+aliases+isrcs+work-level-rels+artist-rels&fmt=json` and `/ws/2/recording?limit=5&query=artist:(...) recording:(...) alias:(...)&fmt=json` |

How many requests an album costs (`beets/autotag/match.py:383-451`):

- Tags with one release MBID on every track: one lookup. If the match is
  strong (distance below `match.strong_rec_thresh`, 0.04), that is all.
- Otherwise one search plus one lookup per result: 6 requests with the default
  `search_limit`.

### Four things to know before reading results

- **An album with a guest artist on one track is searched as a compilation.**
  If the tracks of an album do not all carry the same `artist` tag (say
  "Aesop Rock" on twelve tracks and "Aesop Rock w/ Illogic" on one), beets
  2.14.1 considers it a likely Various Artists release and replaces the artist
  in the search by the Various Artists MBID
  (`beets/autotag/source.py:27-30`, `beetsplug/musicbrainz.py:714-719`). The
  search then only covers compilations. 110 of the 2320 albums in the stubs
  dataset (4.7%) have mixed track artists and only 14 of them are compilations,
  so expect roughly a hundred `noids` albums to be skipped for this reason, on
  any server. `ids` runs are not affected. (The query was observed; that the
  albums end up skipped is inferred.)
- **Search results are not stable on musicbrainz.org.** The same query
  returned two different sets of five releases twelve minutes apart: the
  release group has many releases, and which five make the cut varies. beets
  then chose a different release of the same group. Two runs against the
  public server can therefore disagree with each other, and a mirror run can
  disagree with a public run for reasons that have nothing to do with the
  mirror. `compare` counts "same release group but different releases"
  separately for this reason, and says whether the candidate lists were
  identical. In the smoke test the mirror returned the first of those two sets,
  so it differed from the public run made with the second.
- **A release the server does not know is usually skipped in an `ids` run.**
  The lookup answers 404, beets falls back to a search, and every candidate
  then carries an `album_id` penalty of about 0.15 because the tags still name
  another release. That is above the threshold for a strong recommendation.
  This will happen on a mirror for releases added to MusicBrainz after its
  data was dumped (simulated by answering 404 for one release).
- **A merged release changes its MBID.** MusicBrainz answers the lookup of the
  old MBID with the surviving release. `report` recognises this (lookup of the
  library's MBID, no search, another MBID in the result) and counts it as an
  MBID redirect. None of the three validation albums is such a case, so this
  path has not been seen working.

## Pointing your own beets at the mirror

For beets 2.14.1, in `~/.config/beets/config.yaml`:

```yaml
# Only if you already have a `plugins:` line: it replaces beets' default list
# (`plugins: [musicbrainz]`), so `musicbrainz` has to be in yours.
plugins: [musicbrainz, fetchart, lastgenre]

musicbrainz:
  host: 127.0.0.1:5000    # the mirror; host:port only, no http:// and no path
  https: no               # the mirror speaks plain HTTP
  ratelimit: 100          # requests per ratelimit_interval; the default is 1
  ratelimit_interval: 1   # seconds
```

| Line | Why |
|---|---|
| `plugins` | Without a `plugins:` line of your own, nothing is needed: `musicbrainz` is loaded by default. With one, a list that lacks `musicbrainz` leaves beets without any metadata source, and every import ends in "no candidates". Check with `beet version`. |
| `host` | Selects the server. The value is used as is, so `http://127.0.0.1:5000` would become `http://http://127.0.0.1:5000`. Use `127.0.0.1`, not `localhost`, when beets runs in a container with host networking. |
| `https: no` | This is the default; it is written out because it only has an effect for a custom host. |
| `ratelimit: 100` | **Required for speed.** Setting `host` alone keeps the default of one request per second, as if the mirror were the public server. Any value from 4 up is equivalent, because beets has a second, built-in limit of 4 requests per second that cannot be configured. Must be an integer. |
| `ratelimit_interval: 1` | The default, written out for clarity. |

What changes and what does not:

- A search-based album match costs 6 requests: at best 1.5 s on the mirror,
  given the ceiling of 4 requests per second, against 6 s or more on
  musicbrainz.org. An album whose tags already hold the release MBID costs one
  request.
- To go back to the public server, delete `host` (or the whole section). With
  `host: musicbrainz.org` the other three lines are ignored.
- The mirror is as fresh as its last dump or replication packet. A release
  added to MusicBrainz after that does not exist there: its lookup answers
  404, and a re-import of files tagged with that MBID is usually skipped (see
  above).
- beets gives every request 10 s. Check with `beets/harness check-server
  --server 127.0.0.1:5000` that the mirror answers a full release lookup well
  within that.
- `mbsync`, `missing`, `parentwork`, `mbpseudo` and `mbcollection` use the same
  client and follow `musicbrainz.host`. `mbcollection` edits collections on
  musicbrainz.org and cannot work against a mirror. `fetchart` talks to
  coverartarchive.org regardless. (Read in the source, not run.)
- MBIDs and the `musicbrainz.org` URLs beets stores are the same whichever
  server answered.

## Design decisions

- **Explicit album directories.** `beet import` is given every album directory
  as its own argument rather than the dataset root. beets otherwise merges
  neighbouring directories whose names look like parts of a multi-disc set
  (`... CD 1`, `BCD-2`), and one directory would no longer be one result.
- **`duplicate_action: keep`.** By default quiet mode silently skips an album
  whose artist and album name are already in the library, which would count
  the second of two editions as a skip. With `keep` both are imported and the
  report says how many releases were chosen for more than one directory.
- **A passive observer plugin, `lbtrace`** (`lib/beetsplug/lbtrace.py`), is the
  only plugin besides `musicbrainz`. It listens to importer events and wraps
  `requests.Session.request` and `HTTPAdapter.send` to time them; it changes no
  decision and sends nothing. It exists because beets alone cannot say which
  source directory an album came from once files are copied (`full` mode), does
  not log request URLs, and reports a dead server as a skip. In `tagonly` mode
  its source mapping is cross-checked against the item paths in the library
  dump; a disagreement is an error in the report.
- **Errored wins over imported and skipped**, as explained above.
- **Preflight.** Before beets starts, the harness sends one lookup and one
  search for the first album, with beets' own User-Agent, `inc` list and query
  syntax, up to three attempts each. A dead server fails in a second instead of
  after 31 s per album.
- **Datasets are mounted read-only during imports**, and only
  `var/beets/runs` is writable, so no beets setting passed with `--set` can
  alter a dataset. The library itself is not mounted at all for `import`.
- **Deterministic selection by hash.** Albums are ordered by
  `sha256(seed, path)`. Adding or removing albums in the library does not
  reshuffle the rest, and `--limit 10` is contained in `--limit 20`. The sample
  is drawn in the same order, so with seed 1 its first three albums are also
  the three albums of `import --dataset stubs --limit 3`.
- **Ground truth is snapshotted into the run** (`manifest.jsonl`), so a report
  does not change when the dataset is prepared again.
- **Politeness.** For musicbrainz.org the rate limit is fixed at beets' own
  one request per second, `--jobs` is refused, other spellings of the host
  name are refused (beets would treat them as a private mirror), and more than
  50 albums need `--public-ok`.
- **`full` mode deletes its library copy** after dumping it, unless
  `--keep-library` is given: beets makes real copies, one sample-sized
  directory per run.
- **Process pool for stubs.** Reading is I/O-bound but verification with
  mediafile is CPU-bound, so `prepare-stubs` uses worker processes, each
  reading one album at a time; the number of workers is the number of
  concurrent NFS readers.

## Running at scale

The whole stubs dataset is 2320 albums, 2219 of them with ground truth.

| Run | Requests | One process | `--jobs 8` |
|---|---|---|---|
| `ids` | About 1 per album with ground truth, 6 for the rest: roughly 2800 | 12 minutes or more | 2 minutes or more |
| `noids` | About 6 per album: roughly 14 000 | 58 minutes or more | 8 minutes or more |

These are lower bounds from beets' ceiling of 4 requests per second per
process; they hold while the mirror answers a release lookup in well under
0.25 s and are otherwise set by the mirror. The only measurement so far is a
3-album smoke test against the mirror: release lookups took 0.06 s (median),
searches 0.01 s, and a `noids` album 1.48 s, of which 1.1 s were spent waiting
in beets' own rate limiter. That fits the table; how the mirror behaves under
`--jobs 8` is untested.

- `--jobs N` is the knob. Each beets process is sequential (beets' `threaded`
  option runs the pipeline stages in threads, but looks albums up one after
  another), so N processes send up to 4 N requests per second. The mirror runs
  `MUSICBRAINZ_SERVER_PROCESSES` server processes (10 in `conf/defaults.env`).
- Against musicbrainz.org expect 7 s per album in `noids` (measured: 22 s for
  3 albums) and 1 to 2 s in `ids`. 25 albums are about 150 requests.
- A `noids` run directory grows by about 25 KB per album (`beet-verbose.log`
  and `tasks.jsonl` 8 KB each, the rest less): some 60 MB for the whole
  library.
- `--limit` subsets are nested, so a small run is a prefix of a larger one and
  `compare` can use whatever both runs have in common.

## Limitations

- The harness tests album imports in quiet mode with default matching
  settings. An interactive user who picks among candidates would get more
  albums tagged than "imported" shows.
- FLAC only. Albums in other formats are left out of both datasets.
- Requests are attributed to the album whose lookup is in progress. This is
  exact because beets looks albums up one at a time; it would not be for a
  plugin that makes requests in a later pipeline stage.
- Stubs have a bitrate of 0 and no pictures.
- The 10 s request timeout and the 4 requests per second ceiling are properties
  of beets 2.14.1. Re-check this document when `BEETS_VERSION` is bumped;
  `constraints.txt` says how to refresh the dependency pins.

## What was verified

On 2026-12-03. The mirror only came up at the very end, so everything but the
last item was done without it:

- `build` from a clean state (image removed, `--no-cache`), and the automatic
  build when the image is missing.
- `prepare-sample --albums 3` and the default 24 albums: 228 tracks, 5.9 GiB,
  copied at 116 MB/s (55 s in total over the two runs), 0 failures; audio
  frames of all `noids` files byte-identical to `orig`.
  `prepare-stubs --limit 40` and the whole library: 2320 albums,
  25 456 tracks, 63 s, 0 failures, 7 albums skipped for having no FLAC. Second
  runs changed nothing.
- Stub lengths, sample rates and tags against the originals, with mediafile on
  14 files including the longest and the shortest track, and with mutagen on
  50 random files per run.
- `import` and `report` against musicbrainz.org, 3 albums each: `noids` 3
  imported, 2 the same release and 1 another release of the same group, 18
  requests in 22 s; `ids` 3 imported, all the same release, 3 requests in 3 s.
  Requests were at least 1.05 s apart.
- `--server 127.0.0.1:5999` with nothing listening: exit 4 within a second;
  with `--no-preflight` beets skipped all three albums after 94 s and exited 0,
  the harness reported 3 errored albums and exited 3.
- Against a local replay of recorded musicbrainz.org responses: `full` mode on
  the sample (tags written to the copies, sources untouched), `--jobs 2`,
  injected 503 responses (retried, run clean), a server answering 502 (errored
  after 31 s), a release answering 404, `--set`, and `compare`.
- `shellcheck` on `harness`: clean.
- A smoke test against the mirror on `127.0.0.1:5000`, the same 3 albums:
  `check-server` passed; `noids` 3 imported, all the same release, 18 requests
  in 5.2 s; `ids` 3 imported, 3 requests in 2.0 s; no failed request.
  `compare` with the public `noids` run: 2 of 3 albums the same release, the
  third another release of the same group because the public search had
  returned a different set of five. Nothing larger has been run.
