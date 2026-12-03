#!/usr/bin/env bash
#
# Load-test the mirror's web service with the two requests beets 2.14 makes
# for an album: the release lookup by MBID and the search by artist and title.
# The releases are sampled at random from the mirror's own database, so the
# test needs no music files.
#
#   tools/bench.sh [-n requests] [-c concurrency] [-s seed] [lookup|search|both]
#
# Requires: curl, jq, awk, and the stack running (./mb up).

set -euo pipefail

ROOT=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/.." && pwd)

requests=500
concurrency=8
seed=0.42
while getopts "n:c:s:h" opt; do
  case "$opt" in
    n) requests=$OPTARG ;;
    c) concurrency=$OPTARG ;;
    s) seed=$OPTARG ;;
    *) sed -n '3,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 64 ;;
  esac
done
shift $((OPTIND - 1))
what=${1:-both}
[[ $what =~ ^(lookup|search|both)$ ]] || { echo "bench: unknown test '$what'" >&2; exit 64; }

# shellcheck source=conf/defaults.env
source "$ROOT/conf/defaults.env"
# shellcheck source=/dev/null
[[ -f $ROOT/local.env ]] && source "$ROOT/local.env"
addr=${MUSICBRAINZ_DOCKER_HOST_IPADDRCOL%:}
[[ -z $addr || $addr == 0.0.0.0 ]] && addr=127.0.0.1
base=http://$addr:$MUSICBRAINZ_WEB_SERVER_PORT

# The includes beets asks for when it looks a release up.
inc='artists+media+recordings+release-groups+labels+artist-credits+aliases+recording-level-rels+work-rels+work-level-rels+artist-rels+isrcs+url-rels+release-rels+genres+tags'

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# gid <TAB> release title <TAB> artist credit, for random official releases.
"$ROOT/mb" psql -At -F $'\t' -c "
  SELECT setseed($seed);
  SELECT r.gid, r.name, ac.name
    FROM release r
    JOIN artist_credit ac ON ac.id = r.artist_credit
   WHERE r.status = 1
   ORDER BY random()
   LIMIT $requests" | tail -n +2 > "$work/releases.tsv"

sampled=$(wc -l < "$work/releases.tsv")
[[ $sampled -gt 0 ]] || { echo "bench: could not sample releases from the database" >&2; exit 1; }

run() { # run <name> <url file>
  local name=$1 urls=$2 start end
  start=$(date +%s.%N)
  xargs -P "$concurrency" -I{} \
    curl -s -o /dev/null --max-time 120 -w '%{http_code} %{time_total}\n' '{}' \
    < "$urls" > "$work/$name.out"
  end=$(date +%s.%N)
  sort -k2 -n "$work/$name.out" | awk -v name="$name" -v start="$start" -v end="$end" -v c="$concurrency" '
    BEGIN { wall = end - start }
    { code[$1]++; t[NR] = $2; sum += $2 }
    END {
      printf "%s: %d requests, concurrency %d, %.1f s wall, %.1f requests/s\n", name, NR, c, wall, NR / wall
      printf "  latency  mean %.0f ms  p50 %.0f ms  p95 %.0f ms  p99 %.0f ms  max %.0f ms\n",
        1000 * sum / NR, 1000 * t[int(NR * 0.50) + (NR * 0.50 > int(NR * 0.50))],
        1000 * t[int(NR * 0.95) + (NR * 0.95 > int(NR * 0.95))],
        1000 * t[int(NR * 0.99) + (NR * 0.99 > int(NR * 0.99))], 1000 * t[NR]
      printf "  status  "
      for (k in code) printf " %s x%d", k, code[k]
      printf "\n"
    }'
}

echo "bench: $sampled random releases against $base"

if [[ $what != search ]]; then
  cut -f1 "$work/releases.tsv" |
    sed "s|.*|$base/ws/2/release/&?inc=$inc\&fmt=json|" > "$work/lookup.urls"
  run lookup "$work/lookup.urls"
fi

if [[ $what != lookup ]]; then
  # beets' album search: release:(<title>) artist:(<credit>), lower-cased,
  # Lucene special characters escaped, five results.
  jq -Rr --arg base "$base" '
    def esc: ascii_downcase | gsub("(?<c>[-+!(){}\\[\\]^\"~*?:\\\\/&|])"; "\\\(.c)");
    split("\t") as [$gid, $title, $artist]
    | "release:(\($title | esc)) artist:(\($artist | esc))"
    | "\($base)/ws/2/release?limit=5&query=\(@uri)&fmt=json"' \
    "$work/releases.tsv" > "$work/search.urls"
  run search "$work/search.urls"
fi
