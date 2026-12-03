# localbrainz

A local [MusicBrainz](https://musicbrainz.org) mirror (database, web service
and search) on rootless podman, so that [beets](https://beets.io) can tag
music without the public server's one-request-per-second limit and its
"server busy" refusals.

It is the official
[musicbrainz-docker](https://github.com/metabrainz/musicbrainz-docker) stack,
pinned as a git submodule and left untouched, plus the configuration and
tooling needed to run it with podman on this machine. Everything goes through
one script, `./mb`.

Overview with the architecture diagram and measurements:
<https://fredrik.github.io/localbrainz/> (generated from this repository by
`tools/build-site`, sources in `site/`).

## Use it with beets

The mirror listens on `http://127.0.0.1:5000` (and `http://localhost:5000`).
In `~/.config/beets/config.yaml`:

```yaml
musicbrainz:
  host: 127.0.0.1:5000
  https: no
  ratelimit: 100      # without this beets still waits 1 s between requests
```

If you have a `plugins:` line, it must include `musicbrainz`. That is all;
[docs/beets.md](docs/beets.md) has the details, the test results, and an
optional plugin that lifts beets' own remaining limit of four requests per
second.

## Everyday

```bash
./mb status     # what is running, how fresh the data is
./mb up         # start (also applies configuration changes)
./mb stop       # stop
./mb smoke      # send the requests beets sends and check the answers
./mb help       # everything else
```

The stack does not start by itself. `./mb service install` sets that up
(systemd user unit, at login); see
[docs/operations.md](docs/operations.md#start-automatically).

## Keeping the data current

The mirror holds MusicBrainz as of the dump it was loaded from
(`./mb status` shows the date). Two ways to move it forward:

- **Replication** (hourly, automatic) needs a free MetaBrainz access token that
  only you can create. Three commands once you have it:
  [docs/operations.md](docs/operations.md#replication).
- **Refresh** from the newest dump, no token needed:
  `./mb bootstrap --recreate` (about 77 GB of downloads, an hour or so).

MetaBrainz asks everyone who downloads its data to say whether the use is
commercial, and to sign up either way; `./mb fetch` prints that notice but
does not answer for you. See [decision 6](docs/decisions.md).

## Set up from scratch

Needs podman, podman-compose, curl, jq, about 280 GB of disk during setup
(200 GB afterwards) and 8 GB of free memory.

```bash
git clone --recurse-submodules https://github.com/fredrik/localbrainz && cd localbrainz
./mb bootstrap          # build, download, import, restore indexes, start, test
./mb prune-dumps        # afterwards: delete the 77 GB of downloads
```

On this machine that took about 70 minutes, most of it download. What each
step does, and how to run them one at a time, is in `./mb help`.

## What is where

| Path | What |
| --- | --- |
| `mb` | The command-line entry point |
| `conf/` | Default settings (`defaults.env`), replication schedule, podman registry configuration |
| `compose/` | Compose overrides layered on upstream's `docker-compose.yml` |
| `container/` | Scripts that run inside containers |
| `musicbrainz-docker/` | Upstream, pinned (git submodule, never edited) |
| `beets/` | beets in a throwaway container: test harness, optional plugin |
| `tools/` | Load test, live-indexing test |
| `systemd/` | User unit template |
| `docs/` | See below |
| `local.env`, `secrets/`, `var/` | Untracked: your overrides, the replication token, test data and logs |

The data itself lives in four podman volumes (`localbrainz_*`), not in this
directory.

## Documentation

- [docs/operations.md](docs/operations.md): running it: replication, search
  indexes, refresh, LAN access, upgrades, removal, troubleshooting
- [docs/beets.md](docs/beets.md): beets configuration, what was tested and how
  it went
- [docs/architecture.md](docs/architecture.md): the parts and how data flows
- [docs/decisions.md](docs/decisions.md): what was decided and why
- [docs/podman.md](docs/podman.md): how this differs from upstream's Docker
  instructions
- [docs/setup-log.md](docs/setup-log.md): what the first setup on this machine
  actually did, with timings
- [beets/README.md](beets/README.md): the test harness
