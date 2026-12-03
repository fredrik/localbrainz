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
| `logging: json-file` with `max-size`/`max-file` | podman accepts the options (`json-file` is its `k8s-file` driver) | unchanged |
| Container names `musicbrainz-docker-db-1` | podman-compose uses underscores and puts the stack in a pod | names are `localbrainz_<service>_1`, pod `pod_localbrainz` |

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
