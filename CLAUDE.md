# CLAUDE.md

Guidance for coding agents working in this repository.

## What this is

A local MusicBrainz mirror for beets, run with rootless podman. Upstream's
compose project lives in the `musicbrainz-docker/` submodule; this repository
adds the wrapper (`./mb`), compose overrides and documentation. Read
`README.md` first, then `docs/decisions.md` for the reasoning behind the
non-obvious choices.

## Rules

- Never edit files inside `musicbrainz-docker/`. Change behaviour with
  `compose/*.yml` overrides and variables in `conf/defaults.env`.
- Always run compose through `./mb compose ...`. Plain `podman-compose` in the
  submodule directory uses a different project name and none of the overrides.
- `./mb` may be executing for hours (import, downloads). Bash reads scripts
  incrementally, so never rewrite `mb` in place while one is running: write
  `mb.new`, then `mv mb.new mb`.
- Do not answer MetaBrainz's commercial/non-commercial data-use question on
  the user's behalf (no `.for-non-commercial-use` marker, no piped answers).
  See decision 6.
- Machine-local settings go in `local.env`, secrets in `secrets/`, runtime
  data in `var/`. All three are gitignored.
- Document decisions in `docs/decisions.md` when you make one.

## Checking your work

- Shell syntax: `bash -n mb`. Lint (no shellcheck on the host):
  `podman run --rm -v "$PWD:/mnt:ro" docker.io/koalaman/shellcheck:stable -x mb container/*.sh`
- Rendered compose configuration: `./mb compose config`
