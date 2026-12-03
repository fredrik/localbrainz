#!/usr/bin/env bash
#
# End-to-end check of live search indexing that needs no replication token.
#
# Replication loads change records into dbmirror2.pending_data; a trigger
# copies them to sir.pending_data; the indexer polls that table and rewrites
# the affected Solr documents. This script queues one synthetic "this artist
# was updated" record at the very start of that chain and watches the artist's
# Solr document being rewritten (its _version_ changes).
#
# No MusicBrainz data is modified: the record describes a change, it does not
# make one, and it is removed from dbmirror2.pending_data in the same
# transaction, so a later replication run never sees it.
#
#   tools/test-live-indexing.sh [artist MBID]

set -euo pipefail

ROOT=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/.." && pwd)
mb() { "$ROOT/mb" "$@"; }

gid=${1:-b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d} # The Beatles
[[ $gid =~ ^[0-9a-f-]{36}$ ]] || { echo "not an MBID: $gid" >&2; exit 64; }
seqid=-1 # real sequence numbers are positive, so this cannot collide

# The document's version as Solr searches see it. /advanced is the plain
# Lucene handler (/select is dismax and would not treat this as an ID query);
# CSV output keeps the 64-bit number exact, which jq would round.
solr_version() {
  mb exec search curl -fsS \
    "http://localhost:8983/solr/artist/advanced?q=mbid:$gid&fl=_version_&wt=csv&csv.header=false"
}

queued() {
  mb psql -Atc "SELECT count(*) FROM sir.pending_data WHERE seqid = $seqid"
}

before=$(solr_version)
[[ -n $before ]] || { echo "FAIL: artist $gid is not in the search index" >&2; exit 1; }
echo "artist $gid: Solr document version $before"

mb psql -v ON_ERROR_STOP=1 -q <<SQL
BEGIN;
DELETE FROM sir.pending_data WHERE seqid = $seqid;
INSERT INTO dbmirror2.pending_data (seqid, tablename, op, xid, olddata, newdata)
SELECT $seqid, '"musicbrainz"."artist"', 'u', 0,
       (to_jsonb(a) || jsonb_build_object('name', a.name || ' (before)'))::json,
       to_json(a)
  FROM musicbrainz.artist a
 WHERE a.gid = '$gid';
DELETE FROM dbmirror2.pending_data WHERE seqid = $seqid;
COMMIT;
SQL

[[ $(queued) == 1 ]] || {
  echo "FAIL: the trigger did not copy the record to sir.pending_data (./mb sir-setup?)" >&2
  exit 1
}
echo "queued a synthetic update in sir.pending_data; waiting for the indexer"

# The indexer polls every 5 s and Solr makes updates searchable within 10 s.
for ((i = 0; i < 60; i++)); do
  sleep 2
  after=$(solr_version)
  if [[ $(queued) == 0 && -n $after && $after != "$before" ]]; then
    echo "PASS: the indexer consumed the record and rewrote the document (version $after) after about $((2 * (i + 1))) s"
    exit 0
  fi
done

echo "FAIL: after 120 s the record is $([[ $(queued) == 0 ]] && echo consumed || echo 'still queued') and the document version is ${after:-missing}" >&2
mb psql -c "SELECT seqid, attempts, last_attempted, failure_reason FROM sir.pending_data WHERE seqid = $seqid" >&2
mb psql -q -c "DELETE FROM sir.pending_data WHERE seqid = $seqid" >&2
exit 1
