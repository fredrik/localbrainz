# beets and the mirror

## Configuration

For beets 2.14, in `~/.config/beets/config.yaml`:

```yaml
musicbrainz:
  host: 127.0.0.1:5000    # host:port only; no http://, no path
  https: no
  ratelimit: 100          # requests per second; beets' default is 1, also for a mirror
```

- If your configuration has a `plugins:` line, `musicbrainz` must be on it.
  A `plugins:` list replaces beets' default (`[musicbrainz]`); without the
  plugin beets has no metadata source and every import ends in "no
  candidates". `beet version` lists the loaded plugins.
- `ratelimit` matters. Setting only `host` leaves beets at one request per
  second, as if it were talking to the public server.
- To go back to musicbrainz.org, delete the three lines. With
  `host: musicbrainz.org` beets ignores the other two.
- From another machine, use this machine's address instead of `127.0.0.1`
  after [opening the mirror to the LAN](operations.md#expose-the-mirror-on-the-lan).

What does not change: MBIDs and tags are the same whichever server answered.
`fetchart` still talks to coverartarchive.org, `chroma` to acoustid.org.
`mbcollection` edits collections on musicbrainz.org and cannot work against a
mirror.

## What beets asks the server

Per album, beets 2.14 sends (traced with the harness):

- If the files carry a release MBID: one release lookup,
  `/ws/2/release/<mbid>?inc=artists+media+recordings+...+genres+tags`.
  PostgreSQL answers it in about 50 ms.
- Otherwise: one search,
  `/ws/2/release?limit=5&query=release:(<album>) artist:(<artist>)`, answered
  by Solr in about 15 ms, and then one lookup for each of the five results.
  Six requests in all.

`./mb smoke` sends exactly these (and the variants for compilations and
singletons) and checks the answers.

## beets' own speed limit

The mirror does not limit anything, but beets does, twice:

1. `musicbrainz.ratelimit`, default one request per second. Configurable; set
   it to 100.
2. A fixed spacing of 0.25 s between any two HTTP requests, built into beets
   2.14 with no setting: **four requests per second per beets process, at
   most.**

With the configuration above, a searched album therefore takes about 1.5 s
(six requests), of which about 0.3 s is the mirror working and the rest is
beets waiting for itself. Against musicbrainz.org the same album takes 7 s or
more.

`beets/plugins/localbrainz.py` removes the second limit, for requests to the
configured MusicBrainz host only and never for musicbrainz.org:

```yaml
pluginpath: ~/code/localbrainz/beets/plugins
plugins: [musicbrainz, localbrainz]
```

It patches beets internals and is therefore optional; if a future beets
changes them, it logs a warning and does nothing. Measured effect: see below.

## Test results

All runs: beets 2.14.1 in a throwaway container, quiet mode (`beet import -q`:
apply a match only when beets is confident, otherwise skip), default matching
settings, 3 December 2026, mirror data as of 2 December. The harness and its
method are described in [beets/README.md](../beets/README.md).

### The existing library (2320 albums)

`/mnt/music` was tagged by beets before, so its MusicBrainz IDs serve as the
answer key. Two runs over metadata-only copies of all 25 456 tracks, eight
beets processes:

| | IDs stripped: beets must search | IDs kept: beets looks them up |
| --- | --- | --- |
| Wall time | 7 min 22 s | 2 min 9 s |
| Requests (failed) | 13 922 (0) | 3 632 (0) |
| Imported | 88.4% | 91.0% |
| Same release as the library | 77.4% | 94.0% |
| Same album, another pressing | 13.3% | 0 |
| A different album | 0.1% (3 albums) | 0 |
| Skipped by quiet mode | 9.1% | 6.0% |
| Tracks with the library's recording MBID | 97.0% | 99.7% |

At one request per second the search run alone would take close to four hours
on musicbrainz.org.

This test is optimistic for new music: stripping the IDs leaves the label,
catalogue number and country that beets wrote earlier, and beets uses them to
pick the pressing.

### Real files, copy and write (24 albums)

24 complete albums (228 FLAC files, 5.9 GB) copied from the library with their
IDs stripped, imported into a throwaway beets library with `copy: yes` and
`write: yes`: all 24 imported in 37 s, 19 as the same release, 5 as another
pressing of the same album, none wrong. The copies carry the MusicBrainz IDs
afterwards and still pass `flac -t`; the sources are untouched.

### The mirror against musicbrainz.org (12 albums)

The same 12 albums, IDs stripped, once against each server:

| | Mirror | musicbrainz.org |
| --- | --- | --- |
| Time for the 12 albums | 17.8 s | 93 s |
| Median request time | 43 ms | 282 ms |
| Failed requests | 0 | 0 |

11 of 12 albums ended the same way (9 the same release, 2 skipped by both).
For the twelfth the two servers proposed different pressings of the same
album: the public search returned a different set of five candidates, and the
mirror's choice was the one the library has. Public search results are not
stable from one minute to the next, so small differences of this kind are
expected and are not mirror errors.

Getting that public run at all took five attempts: musicbrainz.org answered
"The MusicBrainz web server is currently busy" (HTTP 503) to the first four.

### Fresh downloads

The representative test: 426 complete, freshly downloaded releases (4975
tracks, 127 GiB; FLAC, MP3 and AAC) that beets had never seen, read in place
and read-only, tags exactly as downloaded. One beets process with the
`localbrainz` plugin:

| | |
| --- | --- |
| Imported by quiet mode | 345 of 426 (81.0%) |
| Skipped | 81 |
| Failed requests | 0 of 2526 |
| Wall time | 2 min 24 s |

There are no MusicBrainz IDs to check against, but most releases come with an
`origin.yaml` sidecar naming the edition. For the 337 imported releases that
have one, beets' choice agrees on the label for 91.4%, on the original year
for 97.9%, on the edition year for 89.2%, on the media for 74.1% and on the
catalogue number for 65.5%. In other words beets finds the right album and
often another edition of it: the tags carry no catalogue number or media, so
it cannot tell editions apart. The largest single group is a CD rip matched to
the digital release.

Of the skipped releases, every one had candidates and 31 had a best candidate
with a distance below 0.10, which an interactive user would probably accept.
Releases from 2026 were imported at 77.6%, those from 2025 at 91.0%: the
mirror's age (one day) is not what holds matches back.

A separate run with `copy` and `write` on eight releases confirmed the real
workflow from a read-only source: copies made as btrfs reflinks, MusicBrainz
IDs written to the copies, sources unchanged.

### Effect of the plugin

| | Without | With `localbrainz` |
| --- | --- | --- |
| 100 albums searched, one beets process | 150.7 s | 31.8 s (4.7 times faster) |
| Time per album, median | 1.50 s | 0.27 s |
| 2320 albums searched, eight processes | 442 s | 126 s |
| Failed requests | 0 | 0 |

Every album ended the same way with and without the plugin. Under the
eight-process load the mirror served 110 requests per second with a median of
52 ms.

## Limits of the mirror for tagging

- It knows MusicBrainz as of its last dump or replication packet
  (`./mb status`). A release added later is not there: files that name its
  MBID get a 404 and are usually skipped; searches cannot find it. This is the
  reason to set up [replication](operations.md#replication).
- Until the first replication run, searches can return a handful of releases
  that the database does not have yet ([decision 14](decisions.md)); beets
  ignores them.
- beets gives every request ten seconds. The slowest of the 17 000 requests in
  the runs above took 1.1 s.
