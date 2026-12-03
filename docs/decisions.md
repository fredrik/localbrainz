# Decisions

Choices made while setting this up, with the reasoning, so they can be
revisited. Newest last. "Upstream" is
[metabrainz/musicbrainz-docker](https://github.com/metabrainz/musicbrainz-docker).

## 1. Build on upstream musicbrainz-docker, pinned as a submodule

MetaBrainz maintains the only supported way to run a mirror with search:
a compose project with PostgreSQL, the MusicBrainz Server, Solr, the search
indexer (SIR) and Valkey. Reimplementing that as hand-written podman units
would mean tracking every upstream change by hand.

`musicbrainz-docker/` is a git submodule pinned to a release tag. Nothing in
it is edited; all local configuration lives in this repository and is layered
on top with compose override files and environment variables. Upgrading is
moving the pin (see [operations.md](operations.md#upgrade)).

## 2. Drive podman-compose through a wrapper (`./mb`)

Upstream selects compose files by writing `COMPOSE_FILE=...` into a `.env`
file (`admin/configure`). podman-compose 1.6 reads `COMPOSE_FILE` only from
the process environment, so that mechanism silently does nothing here. Other
upstream admin scripts call `docker compose ps --status running -q <service>`,
which podman-compose does not implement either.

`./mb` therefore exports the compose file list and all settings itself and
calls `podman-compose` from inside the submodule directory. Details in
[podman.md](podman.md).

## 3. Resolve Docker Hub short names per project

Upstream refers to images as `metabrainz/mb-solr`, `valkey/valkey` and so on.
Podman on this host has no unqualified-search registry and refuses to guess.
Instead of changing the host-wide or user-wide podman configuration, `./mb`
sets `CONTAINERS_REGISTRIES_CONF=conf/registries.conf`, which names docker.io
as the only search registry, for this project's commands only.

## 4. Publish the web server on 127.0.0.1 only

Upstream publishes port 5000 on all interfaces. This machine has a LAN
address, a Wi-Fi address with a global IPv6 prefix and a Tailscale address;
the mirror is an unauthenticated web application and nothing in the request
said it should be reachable from elsewhere. The default is therefore
loopback-only (`MUSICBRAINZ_DOCKER_HOST_IPADDRCOL=127.0.0.1:`).
[operations.md](operations.md#expose-the-mirror-on-the-lan) describes how to
open it up, which is a one-line change.

## 5. Load pre-built search indexes instead of building them

beets finds releases through the search web service, so Solr indexes are
required. They can be built locally from the database (upstream: about 4½
hours on 16 threads) or restored from the archives MetaBrainz publishes
alongside each dump (about 70 GB). The download runs at roughly 75 MB/s
here, so restoring is several times faster and uses no CPU. `./mb fetch`
always takes the newest index archives and the database dump of the same day,
so the two are consistent.

Building locally remains available: `./mb reindex`.

## 6. Download the dumps directly; do not answer MetaBrainz's data-use question

Upstream's `fetch-dump.sh` and `fetch-backup-archives` ask interactively
whether the data will be used commercially and remember the answer in a
marker file. Pre-creating that marker, or piping an answer in, would be an
automated tool making a statement to MetaBrainz on the user's behalf. That is
not this tool's call (and the agent doing the setup was not permitted to do
it either).

`container/fetch.sh` therefore downloads the same public files from
`data.metabrainz.org` itself, verifies them (SHA-256, stronger than
upstream's MD5 check), and `./mb fetch` prints MetaBrainz's notice every time
instead of asking. **The question is still yours to answer**: commercial
users are required to sign up and support MetaBrainz; non-commercial users
are asked to sign up for free at
<https://metabrainz.org/supporters/account-type>. An account is needed for
the replication token anyway.

## 7. PostgreSQL settings

Upstream only sets `shared_buffers=2GB`. `compose/localbrainz.yml` keeps that
and adds settings that matter on this hardware (NVMe, 60 GB RAM, 32 threads);
each one is explained next to its default in `conf/defaults.env`. The import
is the main beneficiary: index builds get 2 GB of sort memory and four
parallel workers instead of 64 MB and two, and WAL may grow to 16 GB before a
checkpoint is forced.

## 8. Named volumes on btrfs, copy-on-write left on

The data lives in podman named volumes under
`~/.local/share/containers/storage/volumes/` (btrfs, zstd compression).
Disabling copy-on-write for the PostgreSQL volume would avoid some
fragmentation but also turns off btrfs checksums and compression. This
machine has a history of memory-induced corruption during large downloads,
so the checksums are worth more than the write pattern. PostgreSQL 18 also
has its own data checksums on by default.
