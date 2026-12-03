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

Upstream publishes port 5000 on all interfaces. A desktop machine has several
of those, some of them reachable from far away; the mirror is an
unauthenticated web application and nothing in the request said it should be
reachable from elsewhere. The default is therefore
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
so the two belong together (decision 14 covers the small difference that
remains).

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
fragmentation but also turns off btrfs checksums and compression. With close
to 300 GB downloaded and stored, protection against silent corruption is
worth more than the write pattern. PostgreSQL 18 also
has its own data checksums on by default.

## 9. Replication switches itself on when a token exists

Replication needs a MetaBrainz access token, which only the account holder
can create. Everything else is in place: `./mb` adds upstream's
`replication-token.yml` and `replication-cron.yml` to the compose file list
when `secrets/metabrainz_access_token` exists, and leaves them out otherwise,
so there is no half-configured state in which a cron job fails every hour.

The schedule is hourly at a quarter past (`conf/replication.cron`) instead of
upstream's once a day: MetaBrainz publishes a packet every hour, shortly after
the hour, and beets users care about recent releases.

## 10. Live indexing is always on

Upstream treats keeping the search indexes current as a separate, optional
step ("live indexing", labelled experimental). Here the indexer always runs in
that mode and `./mb bootstrap` installs its schema and trigger right after the
import. Without replication it idles; with replication, search results follow
the database without anyone having to remember a second switch.

The known weak spots (rows that fail four times stay queued and are skipped;
very large cascades exceed `index_limit`) are visible in `./mb status` as
"failing" rows, and `./mb reindex` is the remedy. See
[operations.md](operations.md#search-indexes).

## 11. Make Solr and the web server stop when asked

Found by timing `./mb stop`, which took 134 seconds. Upstream's Solr image
declares its command in shell form, so `/bin/sh` is PID 1 and never forwards
SIGTERM: Solr was killed when the grace period expired, and then needed 37
seconds of recovery at the next start. `compose/localbrainz.yml` repeats the
command in exec form, which lets Solr's own scripts put `tini` in front of the
JVM. The web server's `start.sh` has the same flaw and gets an init process
(`init: true`).

Now: stop in under 2 seconds, everything answering 9 seconds after start.
Under Docker the same images are simply killed after 10 seconds, which is why
upstream does not notice.

## 12. Leave upstream's start-up resource rebuild alone

Upstream's `start.sh` rebuilds the website's static resources at every start,
because it tests for a file name the build no longer produces. Measured: 5
seconds, no network access needed. A shim to skip it was written and then
dropped: not worth a local divergence.

## 13. Replacing the mirror starts from fresh volumes

`./mb bootstrap --recreate` downloads and verifies the new dumps first, then
removes the database and Solr volumes and follows the first-time path. Solr
restores a collection into a new directory and keeps the old one (upstream PR
319), so restoring on top of loaded indexes would leave about 100 GB of dead
files; dropping and re-creating the database in place would leave the
indexer's schema and trigger behind. One code path, no leftovers.

For the same reason `import-db` and `load-search` refuse to run when data is
already present.

## 14. Accept that the search archives are slightly newer than the dump

MetaBrainz takes the index archives about four hours after the database dump,
from its live search servers, and says so in the archives' README: they are
meant for mirrors that replicate. Until the first replication run, search can
therefore return a few hundred entities the database does not have yet
(measured for artists: 100 of 3 058 245), and a lookup of such an MBID answers
404. beets treats a 404 candidate as "not found" and moves on.

Replication closes the gap by itself: the missing changes are in the first
packets, and applying them re-indexes the affected documents. Rebuilding all
indexes locally (`./mb reindex`, hours) is the way to get an exact match
without a token; it was not judged worth it.

## 15. Autostart is prepared, not enabled

`./mb service install` installs and enables a systemd user unit that starts
the stack at login. It has not been run: asked on 3 December 2026, the owner
chose to start the mirror by hand (`./mb up`) when it is wanted. The stack
therefore runs until the next logout or reboot.

## 16. Lifting beets' own request spacing is opt-in

beets 2.14 spaces all HTTP requests 0.25 s apart, with no setting to change
it. Against the mirror that spacing, not the server, is what limits an import.
`beets/plugins/localbrainz.py` removes it for requests to the configured
MusicBrainz host only, and never for musicbrainz.org. It patches beets
internals, so it is a separate plugin the user chooses to load, not something
the mirror depends on. Numbers in [beets.md](beets.md).

## 17. Name the DNS forwarder on the project network

The project network forwards outside names to `169.254.1.1`, the address at
which podman's pasta passes DNS queries to the host's resolver
(`x-podman.dns` in `compose/localbrainz.yml`). Left alone, aardvark-dns
forwards to the servers in `/etc/resolv.conf`, and loses podman's working
version of that file when the host replaces it; on 3 December 2026 that made
the first replication run fail with `Temporary failure in name resolution`
while the service names still resolved. Details in
[podman.md](podman.md#dns).

The setting is read when the network is created. A network that already
exists takes it with `podman network update localbrainz_default --dns-add
169.254.1.1`, without a restart. The address is podman's default and not
specific to this machine; a host that changes pasta's `--dns-forward` has to
change it here too.
