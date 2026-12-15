#!/usr/bin/env python3
"""probe_drive.py: check in seconds that a USB drive really holds as much as it says (a fake-drive check).

    sudo venv/bin/python usb/probe_drive.py /dev/sdX          # dry run: shows the spots it would test
    sudo venv/bin/python usb/probe_drive.py --yes /dev/sdX    # test it (asks you to type /dev/sdX)

A fake USB drive reports more space than it has (a "2 TB" stick with 64 GB of real memory inside). Writing to
it seems to work, but what goes past its real size is lost, or lands on top of what was written earlier
("wraps around"). make-stick.py would only find out at step 10's read-back, after hours of building and
writing. make-stick.py runs this check right after you pick the drive (DEV A33 2026-12-13), so a fake
drive is refused before the downloads and the build.

How: about 1 MiB is tested at each of a few dozen spots spread over the whole drive: the first and last MiB,
every sixteenth of the drive (start, middle, end) and every power of two from 1 GiB up (a fake that wraps
around at 64 GiB puts what was written at 64 GiB on top of the drive's start). Every 512-byte sector
written carries this run's random mark and its own position. The steps:
  1. read and keep what is at every spot now;
  2. write the marked data to every spot, lowest first, and flush it to the drive;
  3. read every spot back from the drive itself (O_DIRECT: not from memory) and compare;
  4. write the kept data back to every spot (highest first) and flush it: the drive ends as it was.
About 30 MB is written and read twice: a few seconds, nothing on the drive changes.
A spot that reads back wrong (another spot's data, zeros, anything else) or a read or write error means the
drive is fake or damaged: do not use it. Limits: a fake that wraps at a size that is not a power of two can
slip through if no other spot lands where its data goes; step 10's full read-back still catches it later.

Safety: dry run unless --yes, and then you must type the device path. Refuses anything that is not a whole
USB or removable drive (loop devices only with --allow-loop, for tests) and a drive that is mounted or in use
(the same refusals as usb/write_image.py).
Exit code: 0 the drive kept every spot, 1 it did not (fake or damaged) or an I/O error, 2 refused or usage.
"""
import argparse
import importlib.util
import mmap
import os
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("write_image", Path(__file__).resolve().parent / "write_image.py")
write_image = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(write_image)

MIB = 1024 ** 2
GIB = 1024 ** 3
GB = 1000 ** 3
SPOT = MIB                         # bytes tested at each spot
SECTOR = 512
ALIGN = 4096                       # spots start on 4 KiB boundaries (O_DIRECT, 4K flash pages)
PARTS = 16                         # plus every 1/16 of the drive
MARK = 16                          # bytes of this run's random mark at the start of every sector


class Refused(Exception):
    """Not tested: the message says why."""


class Fake(Exception):
    """The drive did not keep what was written: the message says where and how."""


def gb(n):
    return f"{n / GB:.1f} GB"


def spots(size):
    """Start offsets of the spots to test on a drive of size bytes (SPOT bytes each, no overlaps)."""
    if size < 2 * SPOT:
        raise Refused(f"the drive is only {size:,} bytes; too small to test.")
    last = (size - SPOT) // ALIGN * ALIGN
    want = {0, last}
    want.update((size * k // PARTS) // MIB * MIB for k in range(1, PARTS))
    p = GIB
    while p <= last:
        want.add(p)
        p *= 2
    out = []
    for off in sorted(want):
        off = min(off, last)
        if not out or off >= out[-1] + SPOT:
            out.append(off)
    return out


def pattern(mark, off, filler):
    """SPOT bytes for the spot at off: every sector starts with mark and its own byte position."""
    return b"".join(mark + struct.pack("<Q", off + i) + filler for i in range(0, SPOT, SECTOR))


def explain(mark, got, off, want):
    """Why the spot at off read back wrong, in words, for the first sector that differs."""
    for i in range(0, SPOT, SECTOR):
        if got[i:i + SECTOR] == want[i:i + SECTOR]:
            continue
        sec = got[i:i + SECTOR]
        if sec[:MARK] == mark:
            src = struct.unpack_from("<Q", sec, MARK)[0]
            return (f"what was written at {gb(src)} ({src:,} bytes) came back at {gb(off + i)} ({off + i:,}): "
                    "it wraps around, so its real size is smaller than it says")
        what = "zeros" if not any(sec) else ("0xFF bytes" if sec == b"\xff" * SECTOR else "other data")
        return f"what was written at {gb(off + i)} ({off + i:,} bytes) read back as {what}: it was not kept"
    return f"the spot at {gb(off)} read back short"


def probe(dev, size, out=None):
    """Test dev (an object with read(off, n), write(off, data) and sync()) of size bytes; puts back what was
    there. Raises Fake (or OSError from the drive) when it does not keep what was written. Returns the
    number of spots tested."""
    out = out or sys.stdout
    where = spots(size)
    mark = b"EMERGENCYPROBE" + os.urandom(MARK - 14)
    filler = os.urandom(SECTOR - MARK - 8)
    print(f"  Testing {len(where)} spots of 1 MiB from the start ({gb(0)}) to the end ({gb(size)}) ...",
          file=out, flush=True)
    kept = {}
    for off in where:
        try:
            kept[off] = dev.read(off, SPOT)
        except OSError as e:
            raise Fake(f"reading {gb(off)} ({off:,} bytes) into the drive failed: {e.strerror}") from e
        if len(kept[off]) != SPOT:
            raise Fake(f"reading {gb(off)} ({off:,} bytes) into the drive gave only {len(kept[off])} bytes")
    trouble = None
    try:
        try:
            for off in where:
                dev.write(off, pattern(mark, off, filler))
            dev.sync()
        except OSError as e:
            raise Fake(f"writing near {gb(off)} ({off:,} bytes) into the drive failed: {e.strerror}") from e
        for off in where:
            want = pattern(mark, off, filler)
            try:
                got = dev.read(off, SPOT)
            except OSError as e:
                raise Fake(f"reading {gb(off)} ({off:,} bytes) back failed: {e.strerror}") from e
            if got != want:
                raise Fake(explain(mark, got, off, want))
    except Fake as e:
        trouble = e
    try:
        for off in reversed(where):            # highest first: on a wrapping fake the low spots end up right
            dev.write(off, kept[off])
        dev.sync()
    except OSError as e:
        if trouble is None:
            raise Fake(f"putting the old data back failed: {e.strerror}") from e
    if trouble is not None:
        raise trouble
    return len(where)


class BlockDevice:
    """read/write/sync on a drive, bypassing the page cache (O_DIRECT) where it can."""

    def __init__(self, path):
        self.buf = mmap.mmap(-1, SPOT)          # page-aligned, as O_DIRECT needs
        self.direct = True
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_EXCL | getattr(os, "O_DIRECT", 0))
            os.preadv(self.fd, [memoryview(self.buf)[:SECTOR]], 0)
        except OSError:
            if getattr(self, "fd", None) is not None:
                os.close(self.fd)
            self.direct = False
            self.fd = os.open(path, os.O_RDWR | os.O_EXCL)   # EBUSY if mounted or in use

    def read(self, off, n):
        if not self.direct:
            write_image.drop_cache(self.fd)
            return os.pread(self.fd, n, off)
        got = os.preadv(self.fd, [memoryview(self.buf)[:n]], off)
        return bytes(self.buf[:got])

    def write(self, off, data):
        if not self.direct:
            write_image.pwrite_all(self.fd, data, off)
            return
        self.buf[:len(data)] = data
        mv, pos = memoryview(self.buf)[:len(data)], 0
        while pos < len(data):
            pos += os.pwritev(self.fd, [mv[pos:]], off + pos)

    def sync(self):
        os.fsync(self.fd)
        write_image.drop_cache(self.fd)

    def close(self):
        os.close(self.fd)
        self.buf.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("device", help="the whole USB drive, for example /dev/sdb")
    ap.add_argument("--yes", action="store_true", help="really test (you are asked to type the device path)")
    ap.add_argument("--allow-loop", action="store_true", help="allow a loop device as the drive (tests)")
    args = ap.parse_args(argv)
    try:
        try:
            name = write_image.check_device(args.device, args.allow_loop)
        except write_image.Refused as e:
            raise Refused(str(e)) from e
        with open(args.device, "rb") as f:
            size = f.seek(0, os.SEEK_END)
        where = spots(size)
        print(f"Fake-drive check of {args.device} ({name}, says {gb(size)}, {size:,} bytes): {len(where)} spots "
              "of 1 MiB are read, written, read back and put back as they were.")
        if not args.yes:
            print("Dry run: nothing read or written. Add --yes to test it.")
            return 0
        print(f"Type the device path ({args.device}) to test it: ", end="", flush=True)
        if sys.stdin.readline().strip() != args.device:
            raise Refused("cancelled. Nothing was written.")
        try:
            dev = BlockDevice(args.device)
        except OSError as e:
            raise Refused(f"cannot open {args.device}: {e.strerror} (is it mounted or in use?)") from e
        try:
            n = probe(dev, size)
        finally:
            dev.close()
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    except Fake as e:
        print(f"FAIL: {args.device} {e}.\nThis drive is fake (smaller than it says) or damaged: do not use it. "
              "What was on it was put back where the drive allowed.", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"FAIL: {args.device}: {e}", file=sys.stderr)
        return 1
    print(f"OK: {args.device} kept all {n} test spots, from the start to its last MiB; its old data is back.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
