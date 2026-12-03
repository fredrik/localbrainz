"""Minimal FLAC metadata reader / stub writer for the localbrainz beets harness.

Reads only the metadata section at the start of a FLAC file (the STREAMINFO
and VORBIS_COMMENT blocks; everything else is skipped by seeking, never
read), which is what makes scanning a 700 GB library over NFS cheap. It can
also build a "metadata-only stub": a FLAC file without a single audio frame
for which tag readers (mutagen, and therefore beets' mediafile) still report
the right length, sample rate and tags.

No third-party imports.
"""

from __future__ import annotations

import contextlib
import os
import struct
from dataclasses import dataclass, field

# Metadata block types (https://xiph.org/flac/format.html#metadata_block_header)
STREAMINFO = 0
PADDING = 1
APPLICATION = 2
SEEKTABLE = 3
VORBIS_COMMENT = 4
CUESHEET = 5
PICTURE = 6
BLOCK_NAMES = {
    0: "STREAMINFO", 1: "PADDING", 2: "APPLICATION", 3: "SEEKTABLE",
    4: "VORBIS_COMMENT", 5: "CUESHEET", 6: "PICTURE",
}

# One read of this size covers STREAMINFO + SEEKTABLE + VORBIS_COMMENT for
# ~99% of real files. Blocks that are not needed (PICTURE can be megabytes)
# are never read, only seeked over.
FIRST_READ = 32 * 1024

# Vorbis comment keys that identify the release/recording in MusicBrainz or
# AcoustID. The `noids` variants have exactly these removed.
ID_KEY_PREFIXES = ("MUSICBRAINZ_",)
ID_KEYS = ("ACOUSTID_ID", "ACOUSTID_FINGERPRINT")


class FlacError(Exception):
    """The file is not a FLAC file this module can parse."""


def is_id_key(key: str) -> bool:
    """True for Vorbis comment keys that the `noids` variant must not have."""
    k = key.upper()
    return k.startswith(ID_KEY_PREFIXES) or k in ID_KEYS


def _comment_key(raw: bytes) -> str:
    return raw.partition(b"=")[0].decode("ascii", "replace")


@dataclass
class FlacMeta:
    path: str
    file_size: int
    streaminfo: bytes = b""  # raw 34-byte STREAMINFO block body
    vc_body: bytes | None = None  # raw VORBIS_COMMENT block body, if any
    vendor: bytes = b""
    raw_comments: list[bytes] = field(default_factory=list)  # b"KEY=value", file order
    blocks: list[tuple[int, int]] = field(default_factory=list)  # (type, length) seen
    bytes_read: int = 0
    reads: int = 0
    id3_offset: int = 0  # size of a (non-standard) ID3v2 tag in front of "fLaC"

    # --- STREAMINFO fields -------------------------------------------------

    @property
    def _packed(self) -> int:
        return int.from_bytes(self.streaminfo[10:18], "big")

    @property
    def sample_rate(self) -> int:
        return self._packed >> 44

    @property
    def channels(self) -> int:
        return ((self._packed >> 41) & 0x7) + 1

    @property
    def bits_per_sample(self) -> int:
        return ((self._packed >> 36) & 0x1F) + 1

    @property
    def total_samples(self) -> int:
        return self._packed & 0xFFFFFFFFF

    @property
    def length(self) -> float:
        """Duration in seconds, computed the way mutagen does."""
        return self.total_samples / self.sample_rate if self.sample_rate else 0.0

    # --- tags --------------------------------------------------------------

    @property
    def comments(self) -> list[tuple[str, str]]:
        """Decoded (key, value) pairs in file order; entries without "=" are
        dropped."""
        out = []
        for raw in self.raw_comments:
            key, sep, value = raw.partition(b"=")
            if sep:
                out.append((key.decode("ascii", "replace"), value.decode("utf-8", "replace")))
        return out

    def first(self, key: str) -> str | None:
        """First non-empty value of `key` (case-insensitive), or None."""
        key = key.upper()
        for k, value in self.comments:
            if k.upper() == key and value != "":
                return value
        return None


class _Head:
    """Access to the first bytes of a file with as few, and as small, reads
    as possible: unbuffered pread, page-cache readahead disabled."""

    def __init__(self, path: str):
        self.fd = os.open(path, os.O_RDONLY)
        with contextlib.suppress(AttributeError, OSError):
            os.posix_fadvise(self.fd, 0, 0, os.POSIX_FADV_RANDOM)
        self.buf = b""
        self.buf_off = 0  # file offset of buf[0]
        self.bytes_read = 0
        self.reads = 0

    def close(self) -> None:
        os.close(self.fd)

    def get(self, offset: int, size: int) -> bytes:
        """Exactly `size` bytes at `offset`; FlacError if the file is shorter."""
        lo = offset - self.buf_off
        if lo < 0 or lo + size > len(self.buf):
            want = max(size, FIRST_READ)
            data = b""
            while len(data) < size:
                chunk = os.pread(self.fd, want - len(data), offset + len(data))
                self.reads += 1
                if not chunk:
                    break
                data += chunk
            self.bytes_read += len(data)
            self.buf, self.buf_off, lo = data, offset, 0
            if len(data) < size:
                raise FlacError(f"truncated file (wanted {size} bytes at offset {offset})")
        return self.buf[lo:lo + size]


def _parse_vorbis_comment(body: bytes) -> tuple[bytes, list[bytes]]:
    """Split a VORBIS_COMMENT block body into (vendor, raw comment entries)."""
    pos = 0

    def take(n: int) -> bytes:
        nonlocal pos
        if n < 0 or pos + n > len(body):
            raise FlacError("corrupt VORBIS_COMMENT block")
        chunk = body[pos:pos + n]
        pos += n
        return chunk

    def u32() -> int:
        return struct.unpack("<I", take(4))[0]

    vendor = take(u32())
    entries = [take(u32()) for _ in range(u32())]
    return vendor, entries


def read_flac_meta(path: str) -> FlacMeta:
    """Parse STREAMINFO and VORBIS_COMMENT from the FLAC file at `path`.

    Stops reading as soon as both blocks have been seen.
    """
    file_size = os.stat(path).st_size
    head = _Head(path)
    try:
        pos = 0
        magic = head.get(0, 4) if file_size >= 4 else b""
        if magic[:3] == b"ID3":
            # Some taggers put an ID3v2 tag in front of the FLAC stream.
            hdr = head.get(0, 10)
            size = (hdr[6] << 21) | (hdr[7] << 14) | (hdr[8] << 7) | hdr[9]
            pos = 10 + size + (10 if hdr[5] & 0x10 else 0)
            magic = head.get(pos, 4)
        if magic != b"fLaC":
            raise FlacError("not a FLAC file (no fLaC marker)")
        meta = FlacMeta(path=path, file_size=file_size, id3_offset=pos)
        pos += 4

        last = False
        while not last:
            header = head.get(pos, 4)
            last = bool(header[0] & 0x80)
            btype = header[0] & 0x7F
            length = int.from_bytes(header[1:4], "big")
            pos += 4
            if btype == 127:
                raise FlacError("invalid metadata block type 127")
            if pos + length > file_size:
                raise FlacError("metadata block runs past the end of the file")
            if not meta.blocks and btype != STREAMINFO:
                raise FlacError("first metadata block is not STREAMINFO")
            meta.blocks.append((btype, length))
            if btype == STREAMINFO:
                if length != 34:
                    raise FlacError(f"STREAMINFO block has length {length}, expected 34")
                meta.streaminfo = head.get(pos, length)
            elif btype == VORBIS_COMMENT:
                meta.vc_body = head.get(pos, length)
                meta.vendor, meta.raw_comments = _parse_vorbis_comment(meta.vc_body)
                break  # STREAMINFO always comes first: we have all we need
            pos += length
        if not meta.streaminfo:
            raise FlacError("no STREAMINFO block")
        meta.bytes_read, meta.reads = head.bytes_read, head.reads
        return meta
    finally:
        head.close()


def _block(btype: int, body: bytes, last: bool) -> bytes:
    if len(body) >= 1 << 24:
        raise FlacError("metadata block too large")
    return bytes([(0x80 if last else 0) | btype]) + len(body).to_bytes(3, "big") + body


def build_stub(meta: FlacMeta, strip_ids: bool = False) -> bytes:
    """Bytes of a metadata-only FLAC file: "fLaC", the original STREAMINFO
    block and the VORBIS_COMMENT block, flagged as the last metadata block.
    No PICTURE/SEEKTABLE/PADDING/APPLICATION/CUESHEET blocks, no audio frames.

    Without strip_ids the comment block is the original one, byte for byte.
    With strip_ids every MusicBrainz/AcoustID identifier comment is dropped;
    the vendor string and all other comments keep their bytes and order.
    """
    if meta.vc_body is None:
        return b"fLaC" + _block(STREAMINFO, meta.streaminfo, last=True)
    body = meta.vc_body
    if strip_ids:
        kept = [raw for raw in meta.raw_comments if not is_id_key(_comment_key(raw))]
        parts = [struct.pack("<I", len(meta.vendor)), meta.vendor, struct.pack("<I", len(kept))]
        for raw in kept:
            parts += [struct.pack("<I", len(raw)), raw]
        body = b"".join(parts)
    return (b"fLaC" + _block(STREAMINFO, meta.streaminfo, last=False)
            + _block(VORBIS_COMMENT, body, last=True))
