# CLAUDE.md

Guidance for coding agents working in this repository.

## What this is

A local MusicBrainz mirror for beets, run with rootless podman on this
machine. Upstream's compose project lives in the `musicbrainz-docker/`
submodule and is never edited; this repository adds the wrapper (`./mb`),
compose overrides, a beets test harness and documentation.

Read `README.md` first. `docs/decisions.md` explains every non-obvious choice;
check it before "fixing" something that looks odd. `docs/podman.md` lists
where podman behaves differently from the Docker that upstream documents.

## Commands

```bash
./mb status                    # state of the stack and the data
./mb smoke                     # the requests beets sends, checked end to end
./mb compose config            # the merged compose configuration
tools/test-live-indexing.sh    # database change -> Solr, without replication
tools/bench.sh -n 500 -c 8     # load test: lookups and searches
beets/harness help             # beets in a throwaway container (beets/README.md)
```

Lint (there is no shellcheck on the host):

```bash
bash -n mb
podman run --rm -v "$PWD:/mnt:ro" -w /mnt docker.io/koalaman/shellcheck:stable \
  -x mb container/*.sh tools/*.sh beets/harness
```

## Rules

- Never edit files inside `musicbrainz-docker/`. Change behaviour with
  `compose/localbrainz.yml` and variables in `conf/defaults.env`.
- Always run compose through `./mb compose ...`. Plain `podman-compose` in the
  submodule directory uses another project name and none of the overrides, and
  podman-compose ignores `COMPOSE_FILE` written to a `.env` file.
- `./mb` and `beets/harness` can run for a long time, and bash reads scripts
  while executing them. Never rewrite either in place while one is running:
  write `mb.new`, lint it, then `mv mb.new mb`.
- A plain `./mb up` recreates every container whose configuration changed,
  including the database. Do not run it while an import, a restore or someone
  else's test is using the stack.
- Do not answer MetaBrainz's commercial/non-commercial data-use question on
  the user's behalf (no `.for-non-commercial-use` marker, no piped answers),
  and do not send made-up tokens to metabrainz.org. See decisions 6 and 9.
- Do not install or enable the systemd unit, change firewall rules or enable
  lingering without being asked: those are the user's calls (decision 15).
- The user's music directories (the library and the incoming downloads; see
  `CLAUDE.local.md` on the machine) are read-only, always. Mount them `:ro`;
  test output goes to `var/`.
- Nothing large goes to `/tmp`, which may be a RAM-backed tmpfs; use `var/`
  (gitignored).
- This repository is public. Machine-specific facts (host names, addresses,
  local paths outside the repository, names of the user's files) belong in
  untracked files (`CLAUDE.local.md`, `local.env`, `var/`), not in tracked
  ones.
- Machine-local settings go in `local.env`, secrets in `secrets/`, runtime
  data in `var/`. All three are gitignored.
- When you decide something, add it to `docs/decisions.md`. When you measure
  something the docs quote, update the number.

## Things that are easy to get wrong

- Solr: `/solr/<collection>/select` is a dismax handler here. Use `/advanced`
  for Lucene syntax (`q=*:*`, `q=mbid:...`), and CSV output if you need
  `_version_` exactly (jq rounds 64-bit integers).
- The search container's command must stay in exec form and the web server
  needs `init: true`, or stops take minutes and Solr is killed (decision 11).
- Restoring search archives twice leaves about 100 GB of dead files, which is
  why `load-search` and `import-db` refuse to run on existing data. Replacing
  data is `./mb bootstrap --recreate` (decision 13).
- Podman re-owns an empty named volume to the next container user that mounts
  it; `load-search` repairs the archive volume's owner for that reason.
- beets has a built-in limit of four requests per second per process that no
  setting changes; throughput numbers in `docs/beets.md` depend on whether
  `beets/plugins/localbrainz.py` was loaded.
- MetaBrainz has announced Solr 10 for 15 December 2026; read
  `docs/operations.md#upgrade` before refreshing the data after that date.
