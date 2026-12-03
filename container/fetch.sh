#!/usr/bin/env bash
#
# Download MusicBrainz data dumps and verify them. Runs INSIDE a container
# (./mb fetch starts it); it only needs bash, wget and sha256sum.
#
#   fetch.sh db <fullexport timestamp>      -> /media/dbdump
#   fetch.sh search <solr-backup timestamp> -> /var/cache/musicbrainz/solr-backups
#
# Differences from upstream's fetch-dump.sh / fetch-backup-archives:
#   * no interactive data-use question and no answer recorded on anyone's
#     behalf (./mb fetch prints MetaBrainz's notice instead);
#   * SHA-256 instead of MD5 verification;
#   * the snapshot to fetch is chosen by the caller, so that the database dump
#     and the search indexes always come from the same day.
#
# The directory layout and the LATEST* marker files match upstream's scripts,
# so createdb.sh, load-backup-archives and remove-backup-archives work on the
# result unchanged.

set -euo pipefail

BASE_URL=${MUSICBRAINZ_BASE_DOWNLOAD_URL:-https://data.metabrainz.org/pub/musicbrainz}

die() { echo "fetch.sh: $*" >&2; exit 1; }
log() { echo "fetch.sh: $(date -u +%H:%M:%S) $*"; }

[[ $# -eq 2 ]] || die "usage: fetch.sh db|search <timestamp>"
target=$1
timestamp=$2
[[ $timestamp =~ ^[0-9]{8}-[0-9]{6}$ ]] || die "bad timestamp '$timestamp'"

case "$target" in
  db)
    dir=/media/dbdump
    remote=$BASE_URL/data/fullexport/$timestamp
    marker=LATEST-WITH-SEARCH-INDEXES
    # The replicated tables of a mirror; same list as upstream's createdb.sh.
    files=(
      mbdump.tar.bz2
      mbdump-cdstubs.tar.bz2
      mbdump-cover-art-archive.tar.bz2
      mbdump-event-art-archive.tar.bz2
      mbdump-derived.tar.bz2
      mbdump-stats.tar.bz2
      mbdump-wikidocs.tar.bz2
    )
    ;;
  search)
    dir=/var/cache/musicbrainz/solr-backups
    remote=$BASE_URL/data/solr-backups/$timestamp
    marker=LATEST
    files=() # every *.tar.zst listed in SHA256SUMS, filled in below
    ;;
  *) die "unknown target '$target'" ;;
esac

[[ -d $dir && -w $dir ]] || die "$dir is not a writable directory"
cd "$dir"

# Drop files of another snapshot, keeping upstream's data-use markers.
previous=
for m in LATEST LATEST-WITH-SEARCH-INDEXES; do
  [[ -f $m ]] && previous=$(<"$m")
done
if [[ -n $previous && $previous != "$timestamp" ]]; then
  log "removing files of previous snapshot $previous"
  find . -mindepth 1 \
    ! -name .for-commercial-use ! -name .for-non-commercial-use \
    -delete
fi
rm -f LATEST LATEST-WITH-SEARCH-INDEXES

wget -q -O SHA256SUMS "$remote/SHA256SUMS" || die "cannot download $remote/SHA256SUMS"

if [[ $target == search ]]; then
  mapfile -t files < <(awk '{print $2}' SHA256SUMS | sed 's/^\*//' | grep '\.tar\.zst$')
  [[ ${#files[@]} -gt 0 ]] || die "no archives listed in SHA256SUMS"
fi

for f in "${files[@]}"; do
  grep -Eq "[ *]$f\$" SHA256SUMS || die "$f is not listed in SHA256SUMS"
done

verify() {
  # sha256sum -c exits non-zero on a mismatch or a missing file.
  grep -E "[ *]$1\$" SHA256SUMS | sha256sum -c --quiet - >/dev/null 2>&1
}

for f in "${files[@]}"; do
  if [[ -f $f ]] && verify "$f"; then
    log "$f: already downloaded, checksum OK"
    continue
  fi
  log "$f: downloading"
  # -c resumes a partial file; a corrupt complete file is refetched below.
  wget -c -nv --tries=10 --waitretry=10 "$remote/$f" || die "$f: download failed"
  if ! verify "$f"; then
    log "$f: checksum mismatch, downloading again from scratch"
    rm -f "$f"
    wget -nv --tries=10 --waitretry=10 "$remote/$f" || die "$f: download failed"
    verify "$f" || die "$f: checksum mismatch after a clean download"
  fi
  log "$f: checksum OK ($(du -h "$f" | cut -f1))"
done

echo "$timestamp" > "$marker"
log "done: ${#files[@]} files of snapshot $timestamp in $dir ($(du -sh . | cut -f1))"
