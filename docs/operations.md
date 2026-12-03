# Operations

Everything goes through `./mb` in the repository root (`./mb help` lists the
commands). The stack is five containers in the pod `pod_localbrainz`:

| Service | Container | Role |
| --- | --- | --- |
| `db` | `localbrainz_db_1` | PostgreSQL 18 with the MusicBrainz database |
| `musicbrainz` | `localbrainz_musicbrainz_1` | MusicBrainz Server: website and web service on port 5000; runs the replication cron job |
| `search` | `localbrainz_search_1` | Solr 9 (SolrCloud, one node) with the search indexes |
| `indexer` | `localbrainz_indexer_1` | SIR: keeps the search indexes in step with the database |
| `valkey` | `localbrainz_valkey_1` | Cache and sessions for the server |

Only the web server is reachable from outside the pod, on
`http://127.0.0.1:5000` and `http://[::1]:5000`.

## Everyday use

```bash
./mb status        # what is running, how fresh the data is, index sizes
./mb up            # create/start everything; also applies configuration changes
./mb stop          # stop the containers (clean database shutdown)
./mb down          # stop and remove the containers; data volumes stay
./mb logs -f musicbrainz
./mb smoke         # the kinds of requests beets makes, checked
```

After `up`, the web service needs a moment before it answers.

## Start automatically

```bash
./mb service install     # systemd user unit, enabled: starts the stack at login
./mb service uninstall
```

The unit is `localbrainz.service` (`systemctl --user status localbrainz`).
It runs `./mb up` at login and `./mb stop` at logout or shutdown.

To have it running from boot, before anyone logs in, enable lingering for
your user. This is a system-wide setting that also starts your other enabled
user units at boot, so it is left for you to decide:

```bash
loginctl enable-linger "$USER"
```

## Replication

Without replication the mirror is a snapshot of the day the dump was made.
Replication applies MetaBrainz's hourly change packets and needs a personal
access token:

1. Create an account at <https://metabrainz.org> (choose the account type that
   matches your use; non-commercial use is free) and generate an access token
   on your profile page.
2. Save it. The token is stored in `secrets/metabrainz_access_token`
   (mode 600, gitignored):

   ```bash
   ./mb token        # prompts without echo; or: ./mb token < file
   ```

3. Apply it and catch up:

   ```bash
   ./mb up           # recreates the server container with the token and the cron job
   ./mb replicate    # applies every outstanding packet now
   ```

From then on the cron job in the `musicbrainz` container replicates every
hour at a quarter past (`conf/replication.cron`). `./mb status` shows how old
the data is. The log is `mirror.log` in the container:

```bash
./mb compose exec musicbrainz tail -n 50 mirror.log
```

To stop replicating, delete `secrets/metabrainz_access_token` and run
`./mb up`.

Packets are applied in order, so after the machine has been off the next run
simply takes longer. If the mirror falls so far behind that packets are no
longer available, or a schema change was released in the meantime, refresh
from a new dump (below).

## Search indexes

The indexes were restored from MetaBrainz's archives, which are built from the
same dump as the database. From then on the `indexer` service keeps them
current: a trigger copies every replicated change into the table
`sir.pending_data`, and the indexer polls it and updates Solr. `./mb status`
shows the queue ("index queue"); it should return to zero shortly after each
replication run.

Upstream calls live indexing on mirrors experimental. If search results look
stale or the queue shows failing rows, rebuild from the database:

```bash
./mb reindex                  # all entity types; several hours
./mb reindex release recording   # only what beets searches
```

## Refresh from a new dump

MetaBrainz publishes full dumps twice a week. To replace the whole mirror
with the newest one (no token needed):

```bash
./mb bootstrap --recreate
```

This downloads the newest search index archives and the matching database
dump, drops and re-imports the database, restores the indexes, and brings the
stack back up. The web service is unavailable while it runs.

## Expose the mirror on the LAN

By default only this machine can reach the mirror. To let another host use it
(for example beets running next to the music library), create `local.env`:

```bash
# local.env
MUSICBRAINZ_DOCKER_HOST_IPADDRCOL=10.9.8.198:   # this machine's LAN address, or empty for all IPv4 interfaces
```

then `./mb up`, and allow the port through the firewall for the clients that
need it, for example:

```bash
sudo ufw allow from 10.9.8.0/24 to any port 5000 proto tcp
```

The web service works as is. Only if you also want to *browse* the mirror from
another machine, set `MUSICBRAINZ_WEB_SERVER_HOST` to the name or address
those browsers use: the server builds its links and static resource URLs from
it (and rebuilds the resources once, which takes a few minutes).

The mirror has no authentication and was not hardened for untrusted networks;
do not expose it to the internet.

## Configuration

Defaults live in `conf/defaults.env`, each with a comment. Override any of
them in `local.env` (same syntax, untracked) and run `./mb up`; containers
whose configuration changed are recreated.

## Upgrade

Upstream publishes releases as git tags, with instructions at
<https://github.com/metabrainz/musicbrainz-docker/releases>.

```bash
git -C musicbrainz-docker fetch --tags
git -C musicbrainz-docker checkout <new tag>
./mb build
./mb up
git add musicbrainz-docker && git commit -m "Upgrade musicbrainz-docker to <new tag>"
```

Read the release notes first. Where they say `docker compose ...`, use
`./mb compose ...`; where they say `admin/configure add ...`, nothing is
needed (see [podman.md](podman.md)).

Releases that change the database schema (typically twice a year) come with a
migration procedure built on upstream's `admin/` scripts, which do not run
under podman-compose. For a pure mirror the simple and reliable route is to
move the pin, `./mb build`, and `./mb bootstrap --recreate`: nothing in the
database is local, so a fresh import loses nothing.

## Disk space

- `./mb prune-dumps` deletes the downloaded dumps and index archives once the
  mirror works.
- Old images accumulate with upgrades: `podman image prune`.
- Volumes: `podman volume ls --filter name=localbrainz`. Sizes:
  `podman system df -v`.

## Remove everything

```bash
./mb service uninstall
./mb compose down --volumes        # containers, pod, network and all data
podman image rm localhost/localbrainz_musicbrainz localhost/localbrainz_indexer \
  localhost/musicbrainz-docker_db:18 localhost/musicbrainz-docker_search:4.1.0
```
