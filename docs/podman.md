# Running upstream's compose project on rootless podman

Upstream documents Docker with Docker Compose v2. This host has rootless
podman 6.2 and podman-compose 1.6 (`docker` is the `podman-docker` shim).
What differs, and how this repository deals with it:

| Upstream assumes | On podman here | What localbrainz does |
| --- | --- | --- |
| `COMPOSE_FILE` in `.env` selects the compose files (`admin/configure add ...`) | podman-compose reads `COMPOSE_FILE` from the process environment only; the `.env` entry is ignored without a warning | `./mb` builds the list and exports it |
| Admin scripts call `docker compose ps --status running -q <svc>` | `podman-compose ps` only knows `-q` | `./mb` checks containers with `podman inspect`; upstream's `admin/` scripts are not used |
| `admin/purge-message-queues` hard-codes `sudo docker compose` | no sudo, no docker | not used |
| Image short names resolve to Docker Hub | podman has no search registry configured and cannot prompt without a TTY | project-local `conf/registries.conf` via `CONTAINERS_REGISTRIES_CONF` |
| Port 5000 published on all interfaces, and Docker bypasses UFW | rootless podman forwards ports from user space, so the host firewall (ufw is active) applies | published on `127.0.0.1` only |
| `mem_swappiness: 1` on the search service | cgroup v2 has no per-container swappiness; podman-compose drops the key | nothing; noted here |
| Interactive data-use question in the download scripts | fails without a terminal | `./mb fetch` downloads directly and prints the notice (decision 6) |
| `logging: json-file` with `max-size`/`max-file` | podman accepts the options (`json-file` is its `k8s-file` driver) | unchanged |
| Container names `musicbrainz-docker-db-1` | podman-compose uses underscores and puts the stack in a pod | names are `localbrainz_<service>_1`, pod `pod_localbrainz` |

## DNS

Containers ask aardvark-dns, podman's resolver on the project network. It
answers for the service names itself and forwards everything else to the
name servers in `/etc/resolv.conf`, over which podman mounts a version that
works inside its rootless network namespace.

That mount is lost when something replaces the host's `/etc/resolv.conf`
while the stack is up; NetworkManager does so on every network change. Where
the host file names systemd-resolved's `127.0.0.53`, aardvark-dns then
forwards to an address nothing listens on in its namespace: `db` and `search`
still resolve, every outside name fails, and replication logs `Temporary
failure in name resolution` (seen on 3 December 2026 with podman 6.2.1 and
aardvark-dns 2.1.0; `journalctl --user` shows `dns request got empty
response`).

Naming a forwarder on the network itself takes `/etc/resolv.conf` out of the
picture. `169.254.1.1` is the address at which podman's pasta hands DNS
queries to the host's resolver:

```bash
podman network update localbrainz_default --dns-add 169.254.1.1
```

`compose/localbrainz.yml` sets this (`x-podman.dns`) for a network that is
being created, which happens on the first `./mb up` and after `./mb down`
(decision 17). A network that already exists takes the setting from the
command above, at once and without restarting containers; undo with
`--dns-drop`.

## Upstream behaviour that podman made visible

Not podman's fault, but found here and handled in `compose/localbrainz.yml`
or `./mb`:

- **Solr never received stop requests.** The image's `CMD` is in shell form,
  so `/bin/sh` is PID 1 and does not forward SIGTERM. Docker kills the
  container after 10 seconds; with a sensible grace period every stop took the
  whole period. Fixed with an exec-form `command`, which lets Solr's scripts
  run it under `tini`. The web server's `start.sh` has the same flaw; it gets
  `init: true`. (Decision 11.)
- **Empty named volumes change owner.** Podman hands an empty named volume to
  the user of whichever container mounts it next. The archive volume was
  created for Solr's user, then re-owned by the root container that downloads
  into it, and Solr could no longer read its own directory. `./mb load-search`
  gives it back before restoring.
- **Static resources are rebuilt at every start** of the web server (a stale
  file-name test in upstream's `start.sh`). Five seconds; left alone.
  (Decision 12.)
- **`/select` is not a general query endpoint.** MetaBrainz's Solr
  configuration makes it a dismax handler: `q=*:*` returns nothing and
  `q=mbid:...` matches the wrong documents. Use `/advanced` for Lucene syntax
  when poking at Solr directly.

## Things to know when using podman-compose directly

- Always go through `./mb compose ...`. Plain `podman-compose` in
  `musicbrainz-docker/` sees only upstream's base file and a different project
  name; it would try to create a second, unconfigured stack.
- `podman-compose --dry-run up` is not dry: it creates the named volumes and
  the network.
- Relative paths in every compose file are resolved against the directory of
  the *first* file (the submodule). Files that live in this repository are
  referenced through absolute paths that `./mb` exports.
- Root inside a container is the invoking user outside it. Files written to a
  bind mount are owned by you; the Solr volumes are owned by a sub-UID (use
  `podman unshare` to look inside them from the host).
- Reach the published port as `127.0.0.1:5000`. `localhost` may resolve to
  `::1` first, where nothing listens.
