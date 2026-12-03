"""Stand-in for the PyPI package `reflink`, which beets imports when
`import.reflink` is set.

The real package needs a C compiler to install. The only thing beets 2.14.1
uses of it is `reflink.reflink(src, dst)`, which this module implements with
the FICLONE ioctl (btrfs, XFS, bcachefs, ...). It raises OSError when the file
system cannot clone; with `import.reflink: auto` beets then copies the file.

The harness puts this directory, and nothing else, on PYTHONPATH of the beets
process for `--mode full`. The counters let the lbtrace plugin report whether
files were really cloned or copied after all.
"""

import fcntl
import os

FICLONE = 0x40049409

cloned = 0
failed = 0


def reflink(oldpath, newpath):
    """Create `newpath` as a copy-on-write clone of `oldpath`."""
    global cloned, failed
    with open(oldpath, "rb") as src:
        fd = os.open(newpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            fcntl.ioctl(fd, FICLONE, src.fileno())
        except OSError:
            os.unlink(newpath)  # beets' fallback copy refuses an existing file
            failed += 1
            raise
        finally:
            os.close(fd)
    cloned += 1
