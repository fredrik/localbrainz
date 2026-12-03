# beets test harness

Runs [beets](https://beets.io/) in a throwaway podman container against a
MusicBrainz server of your choice (the local mirror on `127.0.0.1:5000`, or
musicbrainz.org) and measures how well it tags real music: how many albums it
imports, how many it skips, whether it picks the right release, and how long
it takes. "Right" is judged against the MusicBrainz IDs an already tagged
library carries, or, for new music that beets has never seen, against the
edition named in an `origin.yaml` file next to the music.

Nothing is installed on the host. beets, its Python dependencies and the
harness' own Python code all run inside the image `localhost/localbrainz-beets`.
The music is only ever mounted read-only.

`plugins/localbrainz.py` is a small beets plugin for everyday use with a
private mirror: it removes the one speed limit beets has no setting for. See
[The localbrainz plugin](#the-localbrainz-plugin).

- [Quick start](#quick-start)
- [Commands](#commands)
- [Datasets](#datasets)
- [Run directories and reports](#run-directories-and-reports)
- [How beets 2.14.1 talks to MusicBrainz](#how-beets-2141-talks-to-musicbrainz)
- [Pointing your own beets at the mirror](#pointing-your-own-beets-at-the-mirror)
- [The localbrainz plugin](#the-localbrainz-plugin)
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

# New music that beets has never seen, used where it is (read-only).
echo 'BEETS_HARNESS_INCOMING=~/music/incoming' >> beets/local.env   # once; or pass --source DIR
beets/harness prepare-incoming
beets/harness import --dataset incoming --server 127.0.0.1:5000 --full-speed --run-name incoming
beets/harness report incoming
```

## Commands

`beets/harness <command> --help` prints the options of every command. All
commands are non-interactive.

| Command | What it does |
|---|---|
| `build [podman build args]` | Builds `localhost/localbrainz-beets` from `Containerfile`. Any other command builds the image first if it is missing. |
| `prepare-sample [--albums N] [--seed S] [--max-gb G]` | Copies N albums (default 24, at most 12 GB) in full to `var/beets/sample/`. |
| `prepare-stubs [--limit N] [--seed S] [--workers W] [--verify-originals N] [--force]` | Writes metadata-only FLAC stubs for the whole library, or for N albums, to `var/beets/stubs/`. |
| `prepare-incoming [--source DIR] [--settle-minutes N]` | Takes stock of a directory of new releases and writes a manifest to `var/beets/incoming/`. Copies nothing. |
| `import --dataset sample\|stubs --variant ids\|noids --server HOST[:PORT] [options]` | Runs `beet -vv import -q` against the server and records everything in `var/beets/runs/<run>/`. |
| `import --dataset incoming [--source DIR] --server HOST[:PORT] [options]` | The same for the complete releases of the incoming directory, read where they are. |
| `check-server --server HOST[:PORT] [--https] [--dataset D] [--count N]` | Sends the lookup and the search beets would send for N albums (default 3) and shows status, time and size. Starts no import. |
| `report <run> [--brief]` | Compares a run with the ground truth; writes `report.json` and `report.md`, prints the Markdown. |
| `compare <runA> <runB> [--all]` | Per-album comparison of two runs over the same dataset, with timing ratios; writes `compare-<runB>.md` and `.json` into run A's directory. |

Options of `import`:

| Option | Meaning |
|---|---|
| `--server HOST[:PORT]` | Goes into `musicbrainz.host`. For the public server it has to be exactly `musicbrainz.org`. |
| `--https` | `musicbrainz.https: yes`. Always on for musicbrainz.org. |
| `--ratelimit N` | `musicbrainz.ratelimit` (integer requests per second). Default 100; forced to 1 for musicbrainz.org. beets never exceeds 4 requests per second per process, [whatever N is](#rate-limiting), unless `--full-speed` is given. |
| `--full-speed` | Loads [the localbrainz plugin](#the-localbrainz-plugin), which removes beets' fixed 0.25 s between requests to a private mirror. Refused for musicbrainz.org. `run.json` records that it was used and whether it took effect. |
| `--limit N`, `--seed S` | Only a deterministic pseudo-random subset of N albums. The same seed selects the same albums in every run of a dataset, and the first N are always contained in the first N+1. |
| `--only GLOB` | Only albums whose path in the dataset (`Artist/Album`, or the release directory for incoming) equals or matches the pattern (repeatable), e.g. `--only 'Burial/*'`. |
| `--mode tagonly\|full` | `tagonly` (default for stubs and incoming): `copy: no`, `write: no`, nothing is touched. `full` (default for sample): beets copies into `<run>/library` and writes tags there, the real workflow. The copies are reflinks where the file system can make them (`import.reflink: auto`). |
| `--max-copy-gb G` | `full` mode refuses to copy more than G GB (default 20); narrow the selection with `--limit` or `--only`, or raise it. |
| `--source DIR` | incoming: the directory the manifest was prepared from, if it is not `BEETS_HARNESS_INCOMING`. |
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
`BEETS_HARNESS_INCOMING` (directory of new releases, no default),
`BEETS_HARNESS_VAR` (data directory, default `<repository>/var/beets`),
`BEETS_HARNESS_IMAGE` (image name). The same `KEY=VALUE` lines can go into the
untracked file `beets/local.env`, which the harness reads on every start; a
variable set in the environment wins over the file.

## Datasets

There are three datasets. Two are made from a library that beets has tagged
before (`sample`, `stubs`), and they exist in two tag variants:

| Variant | Tags | What beets does |
|---|---|---|
| `ids` | Exactly as in the library. | Looks the release up by the MBID in the tags; searches only if that fails or is not convincing. |
| `noids` | Every `MUSICBRAINZ_*` Vorbis comment and `ACOUSTID_ID` / `ACOUSTID_FINGERPRINT` removed, everything else untouched. | Has to search by artist and album and choose among the candidates. |

Note that `noids` removes identifiers, not knowledge: label, catalogue number,
country and media tags written by an earlier beets run remain, and beets uses
them when it scores candidates. It is the right test for re-tagging this
library, and an optimistic one for music beets has never seen. That is what
the third dataset, [`incoming`](#incoming-new-music-used-where-it-is), is for:
new releases, read where they are, with the tags they came with.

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

### incoming: new music, used where it is

The library above was tagged by beets before, which makes it a friendly test.
The `incoming` dataset is a directory of new releases that beets has never
seen, one release per subdirectory:

```
~/music/incoming/Some Artist - Some Album (2024) [FLAC]/01 - First Track.flac
~/music/incoming/Some Artist - Some Album (2024) [FLAC]/origin.yaml
~/music/incoming/Another Artist - Double Album/Disc 1/01 - Opening.flac
~/music/incoming/Another Artist - Double Album/Disc 2/01 - Reprise.flac
```

Nothing is copied or stubbed. The directory is mounted read-only into the
container and beets reads the real files in place, so `prepare-incoming` and
`import --dataset incoming` are safe to run while the directory is still being
filled, and cannot change it. There is no built-in location: name the directory
with `--source DIR`, or set `BEETS_HARNESS_INCOMING` in the environment or in
`beets/local.env`. The dataset has one variant, `asis` (the tags as they are),
which `import` assumes when `--variant` is left out.

A release directory may contain an optional `origin.yaml` sidecar file listing
the edition (label, catalogue number, year, media) and the expected files with
their sizes. The harness uses it for two things.

**Completeness.** Only complete releases are imported. `prepare-incoming`
decides:

| Situation | Verdict |
|---|---|
| `origin.yaml` lists the files | Complete when every listed audio file is there with exactly the listed size. A file that is shorter is still arriving, or was cut off. |
| `origin.yaml` is missing, or cannot be trusted (it does not parse, or lists fewer files than it announces) | Complete when no file in the directory was modified in the last 10 minutes (`--settle-minutes`). |
| No audio file at all | "Without audio yet": not imported. |

Listed files that are not audio (cover images, logs, cue sheets) do not decide
anything, although the manifest notes when they are missing or differ: beets
does not read them, and their listed sizes are not reliable (for 32 of 426
complete releases a cover image was larger on disk than in the list).
`import` checks again, right before it starts beets, that every file of a
release still has the size and modification time the manifest recorded, and
leaves out releases that changed in between.

**Reference.** New music has no MusicBrainz IDs to check beets' choice against.
The edition in `origin.yaml` is the yardstick instead: see
[the report](#the-report-for-incoming).

The unit handed to `beet import` is the release directory, so beets does its
own multi-disc handling inside it, exactly as it would for you. It usually
makes one album out of a directory (also out of `Disc 1`, `Disc 2`, ...), but
it may find several; the harness records every one of them under the release
directory it came from.

`manifest.jsonl` has one entry per release directory, complete or not: `state`
(`complete`, `incomplete`, `no_audio`), `completeness` (`origin` or `mtime`),
`problems` and `notes` in words, the `origin` fields, and for complete releases
the same tag summary as the other datasets plus `formats`, `audio_dirs`,
`audio_bytes` and `tags_have_mbids`.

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

`report` puts every attempted album into exactly one of these states:

| State | Meaning |
|---|---|
| imported | beets applied a match and the album is in the library. |
| skipped | Quiet mode found no strong recommendation (or no candidate at all) and skipped the album. |
| partly imported | Only for incoming: beets made several albums out of one release directory and imported some of them. |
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

### The report for incoming

A release directory of the incoming dataset has no MusicBrainz IDs to compare
with, so its report is built around `origin.yaml` instead:

- **Outcome** per release directory: imported, skipped, errored, and "partly
  imported" when beets found several albums in one directory and skipped some
  of them. A table by year (the original year in `origin.yaml`) shows whether
  recent releases fare worse; a release newer than the server's data cannot be
  found.
- **Agreement with origin.yaml** for the imported albums: does the release
  beets chose have the label, catalogue number, edition year, original year and
  media that `origin.yaml` names? Each comparison is "agree", "differ" or "not
  comparable" (one side has no value), and the totals are given as "agree where
  comparable".
- **Imported**: one row per album with the directory, the edition according to
  `origin.yaml`, the release beets chose, its distance, the four yes/NO/-
  answers and the MBID.
- **Skipped**: one row per album with the year, the best candidate's distance
  and largest penalties, and how that candidate compares with `origin.yaml`;
  then every skipped album in detail with all candidates. This is what an
  interactive import would have put in front of you.

The comparison is forgiving about spelling and strict about substance
(`lib/origin.py`):

| Attribute | Agrees when |
|---|---|
| label | One of the release's labels equals one of the labels `origin.yaml` names (it may name several, separated by `/`), ignoring case, punctuation and words like "Records", or one contains the other. "Self-released" and `[no label]` are no value. |
| catalogue number | One of the release's catalogue numbers equals one that `origin.yaml` names, ignoring case, spaces and punctuation. A bare number that equals the release's barcode counts as well. |
| edition year | The release's year equals the edition year. |
| original year | The first release year of the release group equals the original year. |
| media | `WEB` matches "Digital Media"; `CD` matches every format containing "CD" (so also "Enhanced CD" or "Hybrid SACD"); `Vinyl`, `SACD`, `Cassette`, `DVD`, `Blu-Ray` and `DAT` likewise. |

beets itself only keeps the first label and catalogue number of a release;
the observer plugin records all of them for this comparison.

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
   (`beetsplug/_utils/requests.py:89`, `106-137`). There is no option for it;
   [the localbrainz plugin](#the-localbrainz-plugin) replaces it for a private
   mirror.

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

Seen in the full runs against the mirror (110 times in 13 922 requests), not
against musicbrainz.org:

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
  search terms are alternatives, not conditions, so the album can still be
  found by its title, but it is found less often: in the full `noids` run on
  the mirror, 96 albums by a single artist were searched this way and 24 of
  them (25%) were skipped, against 11% of all other albums. `ids` runs are not
  affected.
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
| `ratelimit: 100` | **Required for speed.** Setting `host` alone keeps the default of one request per second, as if the mirror were the public server. Any value from 4 up is equivalent, because beets has a second, built-in limit of 4 requests per second that cannot be configured ([the localbrainz plugin](#the-localbrainz-plugin) lifts it). Must be an integer. |
| `ratelimit_interval: 1` | The default, written out for clarity. |

What changes and what does not:

- A search-based album match costs 6 requests: 1.5 s on the mirror (measured;
  the ceiling of 4 requests per second accounts for 1.2 s of it), or 0.3 s with
  the localbrainz plugin, against 6 s or more on musicbrainz.org. An album whose
  tags already hold the release MBID costs one request.
- To go faster than 4 requests per second, add
  [the localbrainz plugin](#the-localbrainz-plugin) of this repository.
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

## The localbrainz plugin

`plugins/localbrainz.py` lifts the ceiling of 4 requests per second for a
private mirror. It is meant for your everyday beets configuration, and it is
what `import --full-speed` loads.

```yaml
pluginpath: /path/to/localbrainz/beets/plugins
plugins: [musicbrainz, localbrainz]

musicbrainz:
  host: 127.0.0.1:5000
  https: no
  ratelimit: 100          # still applies: the plugin does not touch this limit

localbrainz:
  min_interval: 0             # seconds between requests to the mirror (default 0)
  allow_public_address: no    # yes if your own mirror has a public address
```

What it does depends on `musicbrainz.host`:

| `musicbrainz.host` | Effect |
|---|---|
| A loopback or private address, or a name that resolves only to such addresses | Requests to that server are `min_interval` apart instead of 0.25 s. |
| `musicbrainz.org` in any spelling, with or without port, or a subdomain of it | Nothing. |
| Any other address that is reachable from the internet | Nothing, with a warning, unless `allow_public_address: yes`. |

Requests to every other host (cover art, lyrics, ...) keep beets' own spacing.
`musicbrainz.ratelimit` keeps its meaning: left at its default of 1 it would
still hold beets to one request per second, and the plugin says so when it
loads.

How it works: beets enforces the spacing in an HTTP adapter class that takes
the interval as a constructor argument. Once all plugins are loaded, the plugin
mounts a second instance of that class, with `min_interval`, for URLs that
start with the mirror's address, on the session beets uses for MusicBrainz. No
beets code is replaced. It relies on two beets internals
(`beetsplug._utils.musicbrainz.MusicBrainzAPI` and
`beetsplug._utils.requests.RateLimitAdapter`, as of 2.14.1); if a beets version
does not have them in that shape, or `min_interval` is not a number, the
plugin logs a warning and beets runs at its normal speed. `beet -vv version`
shows what it did.

Measured against the mirror, same albums with and without the plugin:

| | without | with | |
|---|---:|---:|---|
| 100 albums, `noids`, one process: wall time | 150.7 s | 31.8 s | 4.7 times faster |
| ... lookup time per album, median | 1.50 s | 0.27 s | |
| ... time waiting in beets' rate limiters | 119.1 s | 0.2 s | |
| ... time in requests | 25.3 s | 25.1 s | the mirror is now what takes the time |
| 2320 albums, `noids`, `--jobs 8`: wall time | 442 s | 126 s | 3.5 times faster |
| ... requests per second, average | 31 | 110 | |
| ... request time, median / 95th percentile | 0.047 s / 0.099 s | 0.052 s / 0.111 s | |
| ... failed requests | 0 | 0 | of 13 922 each |

In both pairs every album ended the same way with and without the plugin: the
same release where one was chosen, the same skips, identical candidate lists.

## Design decisions

- **Explicit album directories.** `beet import` is given every album directory
  (for incoming: every release directory) as its own argument rather than the
  dataset root. beets otherwise merges neighbouring directories whose names
  look like parts of a multi-disc set (`... CD 1`, `BCD-2`), and one directory
  would no longer be one result. Inside a release directory beets is left to
  its own devices.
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
- **`full` mode copies as reflinks and deletes the copy afterwards.** The
  generated configuration has `import.reflink: auto`, so on btrfs or XFS the
  library copy shares its data with the source and beets only rewrites the
  tags; elsewhere beets falls back to ordinary copies. beets needs a Python
  module called `reflink` for this, which does not install without a compiler,
  so the harness brings a minimal one (`lib/shims/reflink.py`, one `ioctl`).
  Before the copy is deleted (unless `--keep-library`), the harness reads the
  tags of every copied file back and counts those that carry MusicBrainz IDs;
  for incoming it also checks that no source file changed size or modification
  time during the run. Both go into `run.json`.
- **Incoming releases are judged complete by their audio files only**, and the
  check is repeated right before the import. See
  [the dataset](#incoming-new-music-used-where-it-is).
- **One release directory is one unit, whatever beets makes of it.** Every
  record of the observer plugin carries the directory that was handed to
  `beet import`, so several albums found in one directory, or several disc
  directories merged into one album, are all reported under that directory.
- **No built-in location for incoming.** Where new music lives is a matter of
  the machine, so it comes from `--source`, the environment or the untracked
  `beets/local.env`, never from the repository.
- **Process pool for stubs.** Reading is I/O-bound but verification with
  mediafile is CPU-bound, so `prepare-stubs` uses worker processes, each
  reading one album at a time; the number of workers is the number of
  concurrent NFS readers.

## Running at scale

Measured against the mirror on 127.0.0.1 (10 server processes), stubs dataset,
2320 albums of which 2219 have ground truth:

| Run | Requests | Wall time | Albums per minute |
|---|---:|---:|---:|
| `noids`, `--jobs 8` | 13 922 | 7 min 22 s | 315 |
| `noids`, `--jobs 8 --full-speed` | 13 922 | 2 min 6 s | 1100 |
| `ids`, `--jobs 8` | 3 632 | 2 min 9 s | 1078 |
| `noids`, 100 albums, one process | 599 | 2 min 31 s | 40 |
| `noids`, 100 albums, one process, `--full-speed` | 599 | 32 s | 189 |

No request failed in any of them, and none needed a retry.

- Without `--full-speed` a beets process spends most of its time waiting for
  its own limiter: 1.5 s per `noids` album, of which 0.25 s is the mirror. One
  process then needs about an hour for the whole `noids` set; `--jobs N`
  divides that, because each process has its own limiter.
- With `--full-speed` the mirror sets the pace: a release lookup takes 0.044 s
  (median) with one process and 0.058 s with eight, a search 0.011 s. Eight
  processes made 110 requests per second on average; the 95th percentile of
  the request time rose from 0.08 s to 0.11 s and the slowest request took
  1.1 s, far from beets' 10 s timeout.
- Each beets process is sequential (beets' `threaded` option runs the pipeline
  stages in threads, but looks albums up one after another), so the number of
  processes is the number of concurrent requests. More than
  `MUSICBRAINZ_SERVER_PROCESSES` (10 in `conf/defaults.env`) has not been
  tried.
- Against musicbrainz.org expect 7 s per album in `noids` (measured: 22 s for
  3 albums, 94 s for 12) and 1 to 2 s in `ids`. 25 albums are about 150
  requests.
- A `noids` run directory grows by about 25 KB per album (`beet-verbose.log`
  and `tasks.jsonl` 8 KB each, the rest less): some 60 MB for the whole
  library.
- `--limit` subsets are nested, so a small run is a prefix of a larger one and
  `compare` can use whatever both runs have in common.

## Limitations

- The harness tests album imports in quiet mode with default matching
  settings. An interactive user who picks among candidates would get more
  albums tagged than "imported" shows.
- The sample and stubs datasets are FLAC only; albums of the library in other
  formats are left out. The incoming dataset takes whatever beets can read.
- For incoming, agreement with `origin.yaml` says whether beets picked the
  edition the file names, not whether `origin.yaml` is right, and a release
  can be the right one while differing in an attribute (a digital edition of a
  CD has no catalogue number). Read "differ" as "look at this one".
- Requests are attributed to the album whose lookup is in progress. This is
  exact because beets looks albums up one at a time; it would not be for a
  plugin that makes requests in a later pipeline stage.
- Stubs have a bitrate of 0 and no pictures.
- The 10 s request timeout and the 4 requests per second ceiling are properties
  of beets 2.14.1. Re-check this document when `BEETS_VERSION` is bumped;
  `constraints.txt` says how to refresh the dependency pins.

## What was verified

On 2026-12-03:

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
- Against the mirror on `127.0.0.1:5000`, later the same day: the full stubs
  set in both variants and the speed comparisons, with the figures given under
  [Running at scale](#running-at-scale) and
  [The localbrainz plugin](#the-localbrainz-plugin). `noids`: 2051 of 2320
  imported; of the 2219 with ground truth 1717 the same release (77.4%), 296
  another release of the same group, 3 another group, 203 skipped. `ids`: 2112
  imported, 2085 of 2219 the same release, 134 skipped. On 12 albums run
  against both servers, 9 got the same release, 2 were skipped by both and 1
  got another release of the same group.
- The incoming dataset, on a directory of 472 release directories: 426
  complete (4975 tracks, 127 GiB; FLAC, MP3 and AAC), 46 without audio.
  `import --dataset incoming --full-speed`, one process, tagonly: 2 min 24 s,
  2526 requests, none failed; 345 releases imported (81.0%), 81 skipped, none
  errored. For the 337 imported albums with an `origin.yaml`, the chosen
  release agreed on the label for 91.4%, the catalogue number for 65.5%, the
  edition year for 89.2%, the original year for 97.9% and the media for 74.1%
  of those where both sides have a value; for 205 nothing contradicted
  `origin.yaml`. The commonest difference is a CD for which beets chose the
  digital release of the same album. Of the 84 skipped albums, 33 had a
  candidate carrying the catalogue number `origin.yaml` names. beets split 2
  directories into several albums (disc directories it does not recognise as
  one set) and skipped them.
- `--mode full` on 8 incoming releases: 58 files copied as reflinks, all 58
  carry MusicBrainz IDs afterwards (checked with mutagen as well), and 16
  source files had the same SHA-256, size and modification time before and
  after.
- The localbrainz plugin against eleven `musicbrainz.host` settings without
  network (public names in several spellings, public and private addresses,
  a bad `min_interval`), and in imports as described above.
