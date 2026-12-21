#!/usr/bin/env python3
"""write_image.py: write a finished drive image (made by make-stick.py) to a USB drive in one pass.

    sudo venv/bin/python usb/write_image.py IMAGE /dev/sdX          # dry run: shows what it would write
    sudo venv/bin/python usb/write_image.py --yes IMAGE /dev/sdX    # write it (asks you to type /dev/sdX)

The image is a sparse file exactly as big as the drive (make-stick.py, steps 7 to 9). Only the parts that
hold data are written, so a 128 GB drive with 75 GB of content gets about 83 GB written, not 128 GB:
  - inside info_partition (exFAT), only the image's data ranges: free space there is skipped (its old
    bytes on the drive do not matter, exFAT's allocation bitmap says which clusters are in use);
  - every byte of every other partition (the boot system: about 7.5 GB), because a file system made on a
    loop device may leave holes where it counts on reading zeros: their data is copied and their holes are
    zeroed on the drive (BLKZEROOUT, which on a USB stick writes zeros);
  - the first and the last MiB of the drive in full (partition tables; this also wipes old signatures,
    for example of an installer stick, that would otherwise stay in the gap before partition 1);
  - unallocated space (the rest of the Phase 2 tail) is skipped.
Then it reads every written range back from the drive (bypassing the cache where it can) and compares it
with what it wrote, chunk by chunk (SHA-256). A drive that does not keep what was written (damaged, or a
fake one that is smaller than it says) fails here.

--compare (make-stick.py uses it on a drive that was written from this image before; DEV A1 2026-12-11):
each chunk is first read from the drive and written only if it differs from the image; only the chunks
written are read back. A drive that already holds most of the image (a test, change, re-test cycle) then
costs one read of the drive instead of a full write, and every chunk is still proven equal to the image
(read and equal, or written and read back). On a drive that holds something else it is slower than a plain
write (one extra read), so it is not the default.

Safety: dry run unless --yes, and then you must type the device path. Refuses anything that is not a whole
USB or removable drive (loop devices only with --allow-loop, for tests and practice), a drive that is
mounted or in use, and a drive whose size in bytes is not exactly the image's size.
Exit code: 0 written and verified, 1 failed (write or read-back), 2 refused or usage error.
"""
import argparse
import errno
import fcntl
import hashlib
import mmap
import os
import stat
import struct
import sys
import time

sys.dont_write_bytecode = True
MIB = 1024 ** 2
GB = 1000 ** 3
SECTOR = 512                       # make-usb.sh and write-tail.sh lay out the image with 512-byte sectors
CHUNK = 8 * MIB                    # write and compare unit
SYNC_EVERY = 256 * MIB             # flush to the drive this often, so the speed shown is the drive's
INFO_NAME = "info_partition"       # GPT name of partition 1 (usb/make-usb.sh); its free space is skipped
BLKFLSBUF = 0x1261                 # linux/fs.h: flush the block device's buffer cache
BLKRRPART = 0x125F                 # linux/fs.h: re-read the partition table
BLKZEROOUT = 0x127F                # linux/fs.h: zero a byte range of the block device
ZERO_DIGEST = None                 # marks a zeroed chunk in the digest list (compared against zeros)
SAME = b"same"                     # marks a chunk --compare found already equal (read, not written)
SEEK_DATA = getattr(os, "SEEK_DATA", 3)
SEEK_HOLE = getattr(os, "SEEK_HOLE", 4)


class Refused(Exception):
    """Not written: the message says why."""


class Mismatch(Exception):
    """The drive does not hold what was written."""


def human(n):
    return f"{n / GB:.1f} GB" if n >= GB else f"{n / 1e6:.0f} MB"


# ---- what to write -----------------------------------------------------------------------------


def read_gpt(fd):
    """Partitions of the image's GPT as [(first byte, end byte (exclusive), name)]. Refused if none."""
    head = os.pread(fd, SECTOR, SECTOR)
    if len(head) < 92 or head[:8] != b"EFI PART":
        raise Refused("the image has no GPT partition table (it is not a finished make-stick.py image).")
    entries_lba, count, size = struct.unpack_from("<QII", head, 72)
    if not 128 <= size <= 4096 or count > 1024:
        raise Refused("the image's GPT looks damaged.")
    raw = os.pread(fd, count * size, entries_lba * SECTOR)
    parts = []
    for i in range(count):
        e = raw[i * size:(i + 1) * size]
        if len(e) < 128 or e[:16] == bytes(16):
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        name = e[56:128].decode("utf-16-le", "replace").split("\x00")[0]
        parts.append((first * SECTOR, (last + 1) * SECTOR, name))
    return parts


def data_ranges(fd, size):
    """[(start, end)] of the file's data (SEEK_DATA/SEEK_HOLE), widened to whole sectors.
    A file system without hole support reports one range: the whole file."""
    out, pos = [], 0
    while pos < size:
        try:
            start = os.lseek(fd, pos, SEEK_DATA)
        except OSError as e:
            if e.errno == errno.ENXIO:          # no data after pos
                break
            return [(0, size)]                  # SEEK_DATA not supported: everything is data
        end = os.lseek(fd, start, SEEK_HOLE)
        out.append((start // SECTOR * SECTOR, min(size, -(-end // SECTOR) * SECTOR)))
        pos = end
    return out


def merge(ranges):
    out = []
    for s, e in sorted(r for r in ranges if r[1] > r[0]):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def subtract(ranges, cut):
    """ranges minus cut (both merged lists)."""
    out = []
    for s, e in ranges:
        pos = s
        for cs, ce in cut:
            if ce <= pos or cs >= e:
                continue
            if cs > pos:
                out.append((pos, cs))
            pos = max(pos, ce)
        if pos < e:
            out.append((pos, e))
    return out


def plan(fd, size):
    """(ranges to copy from the image, ranges to zero on the drive, the image's partitions); see the module
    docstring. Copied: the image's data and the first and last MiB. Zeroed: holes in partitions other than
    info_partition."""
    parts = read_gpt(fd)
    if not any(p[2] == INFO_NAME for p in parts):
        raise Refused(f"the image has no {INFO_NAME} partition.")
    copy = merge(data_ranges(fd, size) + [(0, min(MIB, size)), (max(0, size - MIB), size)])
    full = merge([(s, min(e, size)) for s, e, name in parts if name != INFO_NAME])
    return copy, subtract(full, copy), parts


# ---- the drive ----------------------------------------------------------------------------------


def check_device(dev, allow_loop):
    """Refuse anything but a whole, unmounted USB/removable drive (or a loop device with allow_loop)."""
    try:
        st = os.stat(dev)
    except OSError as e:
        raise Refused(f"{dev}: {e.strerror}.") from e
    if not stat.S_ISBLK(st.st_mode):
        raise Refused(f"{dev} is not a drive (block device).")
    name = os.path.basename(os.path.realpath(dev))
    sysdir = f"/sys/class/block/{name}"
    if os.path.exists(f"{sysdir}/partition"):
        raise Refused(f"{dev} is a partition. Give the whole drive (for example /dev/sdb, not /dev/sdb1).")
    if name.startswith("loop"):
        if not allow_loop:
            raise Refused(f"{dev} is a loop device; add --allow-loop for a practice or test image.")
    else:
        try:
            with open(f"{sysdir}/removable") as f:
                removable = f.read().strip() == "1"
        except OSError:
            removable = False
        usb = "/usb" in os.path.realpath(f"{sysdir}/device")
        if not (removable or usb):
            raise Refused(f"{dev} is not a USB or removable drive. Internal disks are never written.")
    with open("/proc/self/mounts") as f:
        for line in f:
            src = line.split()[0]
            base = os.path.basename(src)
            if src.startswith("/dev/") and (base == name or (base.startswith(name) and
                                                              base[len(name):].lstrip("p").isdigit())):
                raise Refused(f"{src} is mounted at {line.split()[1]}. Unmount it without ejecting the stick "
                              f"(Eject powers it off, and it is gone until you plug it in again): "
                              f"udisksctl unmount -b {src}, then try again.")
    return name


def drop_cache(fd):
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except (OSError, AttributeError):
        pass
    try:
        fcntl.ioctl(fd, BLKFLSBUF)
    except OSError:
        pass


class Progress:
    def __init__(self, what, total, out=None):
        self.what, self.total, self.out = what, total, out or sys.stdout
        self.done = 0
        self.start = self.last = time.monotonic()
        self.tty = self.out.isatty()

    def add(self, n, force=False):
        self.done += n
        now = time.monotonic()
        if not force and now - self.last < (1 if self.tty else 30):
            return
        self.last = now
        rate = self.done / max(now - self.start, 1e-6)
        left = (self.total - self.done) / rate if rate > 0 else 0
        pct = 100 * self.done / self.total if self.total else 100
        line = (f"  {self.what}: {human(self.done)} of {human(self.total)} ({pct:.0f}%), "
                f"{rate / 1e6:.0f} MB/s, about {left / 60:.0f} min left")
        print(("\r" + line.ljust(90)) if self.tty else line, end="" if self.tty else "\n", file=self.out,
              flush=True)

    def end(self):
        self.add(0, force=True)
        took = time.monotonic() - self.start
        print(("\n" if self.tty else "") + f"  {self.what}: done in {took / 60:.1f} min.", file=self.out, flush=True)


def chunks(ranges):
    for s, e in ranges:
        for off in range(s, e, CHUNK):
            yield off, min(CHUNK, e - off)


def jobs(copy, zero):
    """Every chunk to write, in drive order: (offset, length, True to copy / False to zero)."""
    out = [(o, n, True) for o, n in chunks(copy)] + [(o, n, False) for o, n in chunks(zero)]
    return sorted(out)


def zero_out(fd, off, n):
    """Zero n bytes at off: BLKZEROOUT on a drive, else (a plain file) write zeros."""
    try:
        fcntl.ioctl(fd, BLKZEROOUT, struct.pack("QQ", off, n))
        return
    except OSError:
        pass
    pwrite_all(fd, bytes(n), off)


def pwrite_all(fd, buf, off):
    mv, pos = memoryview(buf), 0
    while pos < len(buf):
        pos += os.pwrite(fd, mv[pos:], off + pos)


def read_chunk(fd, buf, off, n):
    """n bytes at off from a reader made by open_for_reading (buf: its O_DIRECT buffer, or None)."""
    if buf is not None:
        got = os.preadv(fd, [memoryview(buf)[:n]], off)
        return buf[:got]
    return os.pread(fd, n, off)


def write_ranges(src_fd, dst_fd, copy, zero, total, out=None, compare=None, reader=None):
    """Copy the copy ranges from src to dst and zero the zero ranges on dst; returns, per chunk in drive
    order, the SHA-256 of what was written (ZERO_DIGEST for a zeroed chunk).
    compare (the drive's path): read each chunk from the drive first and leave it alone when it already
    matches (SAME in the list: nothing to read back). reader: an open_for_reading result to compare with
    (left open), instead of opening compare."""
    digests, since_sync, written = [], 0, 0
    prog = Progress("Comparing and writing" if compare else "Writing", total, out)
    own = bool(compare) and reader is None
    rfd, rbuf = open_for_reading(compare) if own else (reader if compare else (None, None))
    try:
        for off, n, is_copy in jobs(copy, zero):
            if is_copy:
                buf = os.pread(src_fd, n, off)
                if len(buf) != n:
                    raise OSError(errno.EIO, f"short read from the image at byte {off}")
                want = hashlib.sha256(buf).digest()
            else:
                buf, want = None, hashlib.sha256(bytes(n)).digest()
            if rfd is not None and hashlib.sha256(read_chunk(rfd, rbuf, off, n)).digest() == want:
                digests.append(SAME)
                prog.add(n)
                continue
            if is_copy:
                pwrite_all(dst_fd, buf, off)
                digests.append(want)
            else:
                zero_out(dst_fd, off, n)
                digests.append(ZERO_DIGEST)
            written += n
            since_sync += n
            if since_sync >= SYNC_EVERY:
                os.fsync(dst_fd)
                since_sync = 0
            prog.add(n)
    finally:
        if own:
            os.close(rfd)
            if rbuf is not None:
                rbuf.close()
    os.fsync(dst_fd)
    prog.end()
    if compare:
        print(f"  {human(written)} of {human(total)} differed and was written; the rest already matched.",
              file=out or sys.stdout, flush=True)
    return digests


def open_for_reading(path):
    """O_DIRECT where it works (reads really come from the drive), else a normal read after a cache drop."""
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECT", 0))
        buf = mmap.mmap(-1, CHUNK)                    # page-aligned, as O_DIRECT needs
        os.preadv(fd, [memoryview(buf)[:SECTOR]], 0)
        return fd, buf
    except OSError:
        if fd is not None:
            os.close(fd)
    fd = os.open(path, os.O_RDONLY)
    drop_cache(fd)
    return fd, None


def verify_ranges(path, copy, zero, digests, total=None, out=None, reader=None):
    """Read every written range back from path and compare; Mismatch names the first bad byte range.
    Chunks marked SAME (--compare found them equal) were read already and are skipped.
    reader: an open_for_reading result opened before the write (left open), instead of opening path again."""
    todo = [(job, want) for job, want in zip(jobs(copy, zero), digests) if want is not SAME]
    total = sum(job[1] for job, _w in todo)
    if reader is None:
        fd, buf = open_for_reading(path)
    else:
        fd, buf = reader
        if buf is None:
            drop_cache(fd)                            # no O_DIRECT: make the reads come from the drive
    prog = Progress("Reading back", total, out)
    zeros = hashlib.sha256(bytes(CHUNK)).digest()
    try:
        for (off, n, _c), want in todo:
            if want is ZERO_DIGEST:
                want = zeros if n == CHUNK else hashlib.sha256(bytes(n)).digest()
            data = read_chunk(fd, buf, off, n)
            if len(data) != n or hashlib.sha256(data).digest() != want:
                raise Mismatch(f"bytes {off} to {off + n} ({off / GB:.2f} GB into the drive) read back "
                               "different from what was written.")
            prog.add(n)
    finally:
        if reader is None:
            os.close(fd)
            if buf is not None:
                buf.close()
    prog.end()


# ---- command line -------------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("image", help="the drive image (make-stick.py: <out>/images/<profile>-<bytes>.img)")
    ap.add_argument("device", help="the whole USB drive, for example /dev/sdb")
    ap.add_argument("--yes", action="store_true", help="really write (you are asked to type the device path)")
    ap.add_argument("--allow-loop", action="store_true", help="allow a loop device as the drive (tests, practice)")
    ap.add_argument("--compare", action="store_true",
                    help="read the drive first and write only chunks that differ (a drive written from this "
                         "image before)")
    args = ap.parse_args(argv)
    try:
        isize = os.stat(args.image).st_size
        name = check_device(args.device, args.allow_loop)
        with open(args.device, "rb") as f:
            dsize = f.seek(0, os.SEEK_END)
        if dsize != isize:
            raise Refused(f"{args.device} is {dsize:,} bytes but the image is {isize:,} bytes. An image is made "
                          "for one drive size: run make-stick.py with this drive plugged in to make its image.")
        src = os.open(args.image, os.O_RDONLY)
        try:
            copy, zero, parts = plan(src, isize)
            ncopy, nzero = sum(e - s for s, e in copy), sum(e - s for s, e in zero)
            total = ncopy + nzero
            print(f"Image {args.image}: {human(isize)}, partitions "
                  + ", ".join(f"{n} ({human(e - s)})" for s, e, n in parts))
            print(f"To write to {args.device} ({name}): {human(ncopy)} copied in {len(copy)} pieces and "
                  f"{human(nzero)} of empty space in the boot partitions zeroed; {human(isize - total)} of "
                  "free or unused space is skipped. Then everything written is read back and compared.")
            if args.compare:
                print("--compare: each piece is read from the drive first and written only if it differs.")
            if not args.yes:
                print("Dry run: nothing written. Add --yes to write (everything on the drive is replaced).")
                return 0
            print(f"!!! EVERYTHING ON {args.device} WILL BE REPLACED BY THE IMAGE. !!!")
            print(f"Type the device path ({args.device}) to write it: ", end="", flush=True)
            if sys.stdin.readline().strip() != args.device:
                raise Refused("cancelled. Nothing was written.")
            try:
                dst = os.open(args.device, os.O_WRONLY | os.O_EXCL)   # EBUSY if mounted or in use
            except OSError as e:
                raise Refused(f"cannot open {args.device} for writing: {e.strerror} (is it mounted or in use?)") \
                    from e
            # The reader is opened now, not after the write: a desktop session that became inactive during
            # a long write (a locked screen) may have lost its access to the drive by then (DEV 2026-12-20:
            # "Permission denied: '/dev/sdf'" after 137.7 min of writing, make-stick.py --container).
            reader = open_for_reading(args.device)
            try:
                digests = write_ranges(src, dst, copy, zero, total,
                                       compare=args.device if args.compare else None, reader=reader)
                drop_cache(dst)
                # Keep the O_EXCL hold through the read-back: the desktop cannot mount a partition while it
                # is held (DEV 2026-12-20: it mounted the fresh prepper_live, ext4 wrote its mount time into
                # the superblock, and the read-back failed on 23 bytes at the start of that partition).
                verify_ranges(args.device, copy, zero, digests, reader=reader)
            finally:
                os.close(reader[0])
                if reader[1] is not None:
                    reader[1].close()
                os.close(dst)
        finally:
            os.close(src)
        try:
            fd = os.open(args.device, os.O_RDONLY)
            try:
                fcntl.ioctl(fd, BLKRRPART)
            finally:
                os.close(fd)
        except OSError:
            pass                                     # make-stick.py and udev re-read it too (partx -u)
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    except Mismatch as e:
        print(f"FAIL: {e}\nThe drive did not keep what was written: it may be damaged or fake (smaller than it "
              "says). Do not use it.", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1
    how = "every piece read from the drive and matched" if args.compare else "every written byte read back and matched"
    print(f"OK: {args.device} holds the image ({how}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
