# Operations

Everything goes through `./mb` in the repository root; `./mb help` lists the
commands. The stack is five containers in the pod `pod_localbrainz`:

| Service | Container | Role |
| --- | --- | --- |
| `db` | `localbrainz_db_1` | PostgreSQL 18 with the MusicBrainz database |
| `musicbrainz` | `localbrainz_musicbrainz_1` | MusicBrainz Server: website and web service on port 5000; runs the replication cron job |
| `search` | `localbrainz_search_1` | Solr 9 (SolrCloud, one node) with the search indexes |
| `indexer` | `localbrainz_indexer_1` | SIR: keeps the search indexes in step with the database |
| `valkey` | `localbrainz_valkey_1` | Cache and sessions for the server |

Only the web server is reachable from outside the pod: `http://127.0.0.1:5000`
and `http://[::1]:5000`, so `http://localhost:5000` works either way.

## Everyday use

```bash
./mb status        # what is running, how fresh the data is, index sizes
./mb up            # create/start everything; also applies configuration changes
./mb stop          # stop the containers (under 2 seconds, clean)
./mb down          # stop and remove the containers; data volumes stay
./mb logs -f musicbrainz
./mb smoke         # the requests beets sends, checked end to end
./mb psql          # psql in the database
./mb exec search bash   # a shell in a service's container
```

After `./mb up` the web service and search answer within about 10 seconds.
Idle, the stack holds about 7.5 GB of memory (Solr 3.8, PostgreSQL 2.3, the
server 1.1) and no CPU.

`./mb status` shows, among other things:

- `data as of`: the time of the last applied replication packet, or of the
  dump if replication never ran.
- `index queue`: change records waiting for the indexer. `pending` should
  drop to zero shortly after each replication run; `failing` rows need
  attention (see [Search indexes](#search-indexes)).
- `search`: documents per Solr collection. `editor` is always empty on a
  mirror.

## Start automatically

Nothing starts by itself until you ask for it:

```bash
./mb service install     # systemd user unit, enabled: starts the stack at login
./mb service uninstall
```

The unit is `localbrainz.service` (`systemctl --user status localbrainz`). It
runs `./mb up` at login and `./mb stop` at logout or shutdown.

To have it running from boot, before anyone logs in, also enable lingering for
your user. That is a system setting which starts all your enabled user units at
boot, so it is yours to choose:

```bash
loginctl enable-linger "$USER"
```

## Replication

Without replication the mirror is a snapshot of the day the dump was made.
Replication applies MetaBrainz's hourly change packets and needs a personal
access token.

1. Sign in at <https://metabrainz.org> (since July 2026 this is the same
   account as on musicbrainz.org; the e-mail address must be verified).
2. Open <https://metabrainz.org/supporters/account-type> and pick the tier
   that fits your use. "Non-commercial" is free and active at once; commercial
   tiers wait for approval.
3. On <https://metabrainz.org/profile>, under "Live Data Feed Access Token",
   press "Generate New Token". It is 40 letters and digits. Generating another
   one revokes it.
4. Save it; it goes to `secrets/metabrainz_access_token` (mode 600,
   gitignored) and nowhere else:

   ```bash
   ./mb token        # prompts without echo; or: ./mb token < file
   ```

5. Apply it and catch up:

   ```bash
   ./mb up           # recreates the server container with the token and the cron job
   ./mb replicate    # applies every outstanding packet now, and shows the log
   ```

From then on the cron job in the `musicbrainz` container replicates every hour
at a quarter past (`conf/replication.cron`, times in UTC). The log is
`mirror.log` in that container:

```bash
./mb exec musicbrainz tail -n 50 mirror.log
```

To stop replicating, delete `secrets/metabrainz_access_token` and run
`./mb up`.

Things to know:

- Packets are applied in order. After the machine has been off, the next run
  takes longer; MetaBrainz keeps old packets for a long time, so a few weeks
  are not a problem.
- A database schema change (about twice a year, announced on
  <https://blog.metabrainz.org>) stops replication until the mirror is
  upgraded; see [Upgrade](#upgrade).
- Whether MetaBrainz is producing packets:
  <https://metabrainz.org/api/musicbrainz/replication-check>.
- The first replication run also evens out the small difference between the
  database dump and the search archives (decision 14).

What was tested here: on 3 December 2026 `./mb replicate` applied 43 packets
(190936 to 190978, 42 hours of changes) in about 13 minutes, some 18 seconds a
packet, and left about 650 000 rows in the index queue for the indexer to work
through. A run that is interrupted in the middle of a packet is picked up by
the next one. Without a token `./mb replicate` refuses clearly.

## Search indexes

The indexes were restored from MetaBrainz's archives. From then on the
`indexer` service keeps them current: a trigger copies every replicated change
into the table `sir.pending_data`, and the indexer polls it every five seconds
and updates Solr, where changes become searchable within ten seconds.

Check that chain at any time, without a token and without changing data:

```bash
tools/test-live-indexing.sh
```

Upstream calls live indexing on mirrors experimental. What can go wrong and
what to do:

| Symptom | Cause | Remedy |
| --- | --- | --- |
| `index queue` shows `failing` rows | A row failed four times and is now skipped, typically "Index limit exceeded" after a change that touches several hundred thousand documents | Look: `./mb psql -c "SELECT seqid, tablename, attempts, failure_reason FROM sir.pending_data WHERE attempts > 0"`. Retry: `./mb psql -c "UPDATE sir.pending_data SET attempts = 0, last_attempted = NULL WHERE attempts > 0"`. Or rebuild that entity type |
| `pending` keeps growing | The indexer is not running or cannot reach Solr | `./mb logs indexer`, `./mb up` |
| Search misses things the database has | Drift: a change the indexer lost, or one of the few documents missing from MetaBrainz's own index | Rebuild from the database |

Rebuilding from the database is always safe, takes hours for everything and
can be limited to entity types:

```bash
./mb reindex                              # everything
./mb reindex release release-group recording artist   # what beets and people search most
```

Entity types: `annotation area artist cdstub editor event instrument label
place recording release release-group series tag url work`.

## Refresh from a new dump

MetaBrainz publishes a full dump and matching search archives on Wednesdays
and Saturdays. To replace the whole mirror with the newest pair (no token
needed):

```bash
./mb bootstrap --recreate
```

It downloads and verifies about 77 GB first, and only then removes the
database and the indexes and rebuilds both; the mirror is down for roughly
half an hour of the total. Timings from the first setup on this machine:
download 38 minutes (limited by the remote side), import 27 minutes, index
restore 4 minutes.

## Expose the mirror on the LAN

By default only this machine can reach the mirror. To let another host use it
(for example beets running next to the music library), create `local.env`:

```bash
# local.env
MUSICBRAINZ_DOCKER_HOST_IPADDRCOL=       # empty: all IPv4 interfaces; or one address followed by a colon, e.g. 192.168.1.10:
```

then `./mb up`, and allow the port through the host firewall for the clients
that need it, for example with ufw:

```bash
sudo ufw allow from 192.168.1.0/24 to any port 5000 proto tcp
```

beets on the other host then uses `host: <this machine>:5000`.

The web service works as is. Only if you also want to *browse* the mirror from
another machine, set `MUSICBRAINZ_WEB_SERVER_HOST` to the name or address
those browsers use: the server builds its links and static resource URLs from
it.

The mirror has no authentication and was not hardened for untrusted networks.
Do not expose it to the internet.

## Configuration

Defaults live in `conf/defaults.env`, each with a comment. Override any of
them in `local.env` (same syntax, untracked) and run `./mb up`; containers
whose configuration changed are recreated.

## Upgrade

Upstream publishes releases as git tags, with notes at
<https://github.com/metabrainz/musicbrainz-docker/releases>. A routine upgrade:

```bash
git -C musicbrainz-docker fetch --tags
git -C musicbrainz-docker checkout <new tag>
./mb build
./mb up
./mb smoke
git add musicbrainz-docker && git commit -m "Upgrade musicbrainz-docker to <new tag>"
```

Read the release notes first. Where they say `docker compose ...`, use
`./mb compose ...`; where they say `admin/configure add ...`, nothing is
needed (see [podman.md](podman.md)).

Two kinds of release need more than that:

- **Database schema change.** Upstream's procedure uses its `admin/` scripts,
  which do not run under podman-compose. For a pure mirror the simple, reliable
  route is: move the pin, `./mb build`, `./mb bootstrap --recreate`. Nothing in
  the database is local, so a fresh import loses nothing. The next schema
  change is announced for the first half of 2027.
- **Search server change.** MetaBrainz has announced Solr 10 and SIR 6 for
  **15 December 2026**, and that mirrors need a complete reindex afterwards.
  Replication is not affected and the mirror keeps working on the current
  versions. But from that date `./mb bootstrap --recreate` may download search
  archives the pinned Solr 9 cannot load. Before refreshing after 15 December:
  move the pin to the release that brings Solr 10 and `./mb build` first. If
  that is not possible, import only the database and build the indexes locally
  (hours):

  ```bash
  ./mb fetch db
  ./mb compose down
  podman volume rm localbrainz_pgdata localbrainz_solrdata
  ./mb import-db
  ./mb sir-setup
  ./mb up
  ./mb reindex
  ```

## Disk space

On this machine: database 87 GB, search indexes 106 GB, downloads 77 GB,
images 6 GB.

- `./mb prune-dumps` deletes the downloads once the mirror works.
- Old images accumulate with upgrades: `podman image prune`.
- Volumes: `podman volume ls --filter name=localbrainz`; sizes:
  `podman system df -v`.

## Remove everything

```bash
./mb service uninstall             # if it was installed
./mb compose down --volumes        # containers, pod, network and all four volumes
podman image rm localhost/localbrainz_musicbrainz localhost/localbrainz_indexer \
  localhost/musicbrainz-docker_db:18 localhost/musicbrainz-docker_search:4.1.0 \
  localhost/localbrainz-beets
```

## Troubleshooting

| Symptom | Look at |
| --- | --- |
| beets: connection refused | `./mb status`; the stack is not started automatically unless `./mb service install` was run |
| Web service answers, searches return nothing or error | `./mb logs search`; Solr needs a few seconds after start |
| `mb: submodule missing` | `git submodule update --init` |
| A command says a short image name cannot be resolved | Run it through `./mb compose ...`, which sets the registry configuration |
| Replication stopped | `./mb exec musicbrainz tail mirror.log`; a schema change needs an [upgrade](#upgrade) |
| `mirror.log` says `Temporary failure in name resolution`, while `db` and `search` still resolve | The host's `/etc/resolv.conf` was replaced while the stack was up (NetworkManager does that on a network change), and podman's DNS forwarder fell back to an address it cannot reach; see [podman.md](podman.md#dns). Remedy: `podman network update localbrainz_default --dns-add 169.254.1.1`, then `./mb replicate` |
| Something else | `./mb logs <service>`, upstream's `musicbrainz-docker/TROUBLESHOOTING.md` |
