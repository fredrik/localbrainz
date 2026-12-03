# localbrainz

A local [MusicBrainz](https://musicbrainz.org) mirror (database, web service
and search) on rootless podman, so that [beets](https://beets.io) can tag
music without the public server's one-request-per-second rate limit.

It is the official
[musicbrainz-docker](https://github.com/metabrainz/musicbrainz-docker) stack,
pinned as a git submodule, plus the configuration and tooling needed to run
it with podman on this machine.

> Status: being set up. This file is filled in as the pieces are verified.

## Layout

| Path | What |
| --- | --- |
| `mb` | The command-line entry point; everything goes through it |
| `conf/` | Default settings, podman registry configuration |
| `compose/` | Compose overrides layered on upstream's `docker-compose.yml` |
| `container/` | Scripts that run inside containers |
| `musicbrainz-docker/` | Upstream, pinned (git submodule, never edited) |
| `beets/` | beets in a throwaway container: test harness |
| `docs/` | Decisions, podman notes, operations |
| `secrets/`, `local.env`, `var/` | Untracked: replication token, local overrides, runtime data |

## Documentation

- [docs/decisions.md](docs/decisions.md): what was decided and why
- [docs/podman.md](docs/podman.md): how this differs from upstream's Docker instructions
