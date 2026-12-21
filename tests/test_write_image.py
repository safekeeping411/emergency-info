#!/usr/bin/env python3
"""Tests for usb/write_image.py (writing a finished drive image to a drive in one pass).

Most tests use plain sparse files with a GPT made by sgdisk (no root): which byte ranges are copied,
zeroed and skipped, the write and the read-back compare, and the refusals. With root, the command itself
writes to a loop device. Never touches a real disk.

    python3 -m unittest discover -s tests -p 'test_write_image.py' -v
"""
import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("write_image", REPO / "usb" / "write_image.py")
wi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wi)

MIB = 1024 ** 2
SIZE = 200 * MIB
P1 = (1 * MIB, 101 * MIB)              # info_partition
P2 = (101 * MIB, 121 * MIB)            # prepper_boot
GARBAGE = b"\xa5" * MIB


def make_image(path):
    """A sparse 200 MiB image: GPT, info_partition with one 1 MiB file at 50 MiB, prepper_boot with
    1 MiB of data at its start (the rest of it a hole), nothing after it."""
    with open(path, "wb") as f:
        f.truncate(SIZE)
    subprocess.run(["sgdisk", "-n", f"1:{P1[0] // 512}:{P1[1] // 512 - 1}", "-c", "1:info_partition",
                    "-n", f"2:{P2[0] // 512}:{P2[1] // 512 - 1}", "-c", "2:prepper_boot", str(path)],
                   check=True, capture_output=True)
    with open(path, "r+b") as f:
        f.seek(50 * MIB)
        f.write(os.urandom(MIB))
        f.seek(P2[0])
        f.write(os.urandom(MIB))


def garbage_drive(path):
    """A pretend used drive: garbage in every MiB (an old installer stick, say)."""
    with open(path, "wb") as f:
        for _ in range(SIZE // MIB):
            f.write(GARBAGE)


@unittest.skipUnless(shutil.which("sgdisk"), "needs sgdisk (gdisk)")
class Plan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.img = self.tmp / "drive.img"
        make_image(self.img)

    def plan(self):
        fd = os.open(self.img, os.O_RDONLY)
        try:
            return wi.plan(fd, SIZE)
        finally:
            os.close(fd)

    def test_ranges(self):
        copy, zero, parts = self.plan()
        self.assertEqual([p[2] for p in parts], ["info_partition", "prepper_boot"])
        self.assertEqual((parts[0][0], parts[0][1]), P1)

        def covered(ranges, a, b):
            return any(s <= a and b <= e for s, e in ranges)

        def touched(ranges, a, b):
            return any(s < b and a < e for s, e in ranges)
        self.assertTrue(covered(copy, 0, MIB))                       # first MiB: GPT, old signatures wiped
        self.assertTrue(covered(copy, SIZE - MIB, SIZE))             # last MiB: backup GPT
        self.assertTrue(covered(copy, 50 * MIB, 51 * MIB))           # a file in info_partition
        self.assertFalse(touched(copy + zero, 10 * MIB, 49 * MIB))   # free space in info_partition: skipped
        self.assertTrue(covered(copy, P2[0], P2[0] + MIB))           # boot partition data: copied
        self.assertTrue(covered(zero, P2[0] + MIB, P2[1]))           # boot partition holes: zeroed
        self.assertFalse(touched(copy + zero, P2[1], SIZE - MIB))    # unallocated tail: skipped
        self.assertFalse(touched(copy, P2[0] + MIB, P2[1]))
        self.assertFalse(touched(zero, 0, P2[0] + MIB))

    def test_no_gpt_is_refused(self):
        plain = self.tmp / "plain.img"
        with open(plain, "wb") as f:
            f.truncate(SIZE)
        fd = os.open(plain, os.O_RDONLY)
        try:
            with self.assertRaises(wi.Refused):
                wi.plan(fd, SIZE)
        finally:
            os.close(fd)

    def write(self, drive):
        copy, zero, _parts = self.plan()
        total = sum(e - s for s, e in copy + zero)
        src, dst = os.open(self.img, os.O_RDONLY), os.open(drive, os.O_WRONLY)
        try:
            digests = wi.write_ranges(src, dst, copy, zero, total, out=io.StringIO())
        finally:
            os.close(src)
            os.close(dst)
        return copy, zero, digests, total

    def test_write_then_read_back(self):
        """On a used drive: what the image holds is written, holes in the boot partition read as zeros,
        and free or unallocated space keeps its old bytes (it is never read)."""
        drive = self.tmp / "drive.bin"
        garbage_drive(drive)
        copy, zero, digests, total = self.write(drive)
        wi.verify_ranges(str(drive), copy, zero, digests, total, out=io.StringIO())
        img, got = self.img.read_bytes(), drive.read_bytes()
        self.assertEqual(got[:MIB], img[:MIB])
        self.assertEqual(got[-MIB:], img[-MIB:])
        self.assertEqual(got[50 * MIB:51 * MIB], img[50 * MIB:51 * MIB])
        self.assertEqual(got[P2[0]:P2[1]], img[P2[0]:P2[1]])         # incl. zeros where the image has a hole
        self.assertEqual(got[P2[1] - MIB:P2[1]], bytes(MIB))
        self.assertEqual(got[20 * MIB:21 * MIB], GARBAGE)            # skipped
        self.assertEqual(got[150 * MIB:151 * MIB], GARBAGE)          # skipped

    def test_read_back_finds_a_bad_byte(self):
        """A drive that does not keep what was written (damaged or fake) fails the read-back."""
        drive = self.tmp / "drive.bin"
        garbage_drive(drive)
        copy, zero, digests, total = self.write(drive)
        for where in (50 * MIB + 12345, P2[1] - 10):                 # in a copied range, in a zeroed one
            with open(drive, "r+b") as f:
                f.seek(where)
                old = f.read(1)
                f.seek(where)
                f.write(bytes([old[0] ^ 0xFF]))
            with self.assertRaises(wi.Mismatch) as cm:
                wi.verify_ranges(str(drive), copy, zero, digests, total, out=io.StringIO())
            self.assertIn("GB into the drive", str(cm.exception))
            with open(drive, "r+b") as f:
                f.seek(where)
                f.write(old)

    def test_compare_writes_only_what_differs(self):
        """--compare (DEV A1 2026-12-11): a drive that already holds the image gets only the changed chunks
        written and read back; every other chunk is read once and found equal. Plain writes rewrite all."""
        drive = self.tmp / "drive.bin"
        garbage_drive(drive)
        # The byte to change is random (make_image). This test used to write b"Z" over it, which changed
        # nothing 1 time in 256 (CI on PR #127, 2026-12-13): put a "Z" there first, so that case is always
        # tested, and change it by flipping its bits.
        with open(self.img, "r+b") as f:
            f.seek(50 * MIB + 7)
            f.write(b"Z")
        copy, zero, _d, total = self.write(drive)                    # first write: the whole image
        with open(self.img, "r+b") as f:                             # change one byte of the file in p1
            f.seek(50 * MIB + 7)
            old = f.read(1)
            f.seek(50 * MIB + 7)
            f.write(bytes([old[0] ^ 0xFF]))
        with open(drive, "r+b") as f:                                # and spoil one byte of a zeroed range
            f.seek(P2[1] - 10)
            f.write(b"Q")
        n_jobs = len(wi.jobs(copy, zero))
        src, dst = os.open(self.img, os.O_RDONLY), os.open(drive, os.O_WRONLY)
        out = io.StringIO()
        try:
            digests = wi.write_ranges(src, dst, copy, zero, total, out=out, compare=str(drive))
        finally:
            os.close(src)
            os.close(dst)
        written = [job for job, d in zip(wi.jobs(copy, zero), digests) if d is not wi.SAME]
        self.assertEqual(len(digests), n_jobs)
        self.assertEqual(len(written), 2, written)                   # only the two changed chunks
        (o1, n1, c1), (o2, n2, c2) = written
        self.assertTrue(c1 and o1 <= 50 * MIB + 7 < o1 + n1)
        self.assertTrue(not c2 and o2 <= P2[1] - 10 < o2 + n2)
        self.assertIn("differed and was written; the rest already matched", out.getvalue())
        back = io.StringIO()
        wi.verify_ranges(str(drive), copy, zero, digests, out=back)
        self.assertIn(f"of {wi.human(sum(j[1] for j in written))}", back.getvalue())   # reads back only those
        img, got = self.img.read_bytes(), drive.read_bytes()
        self.assertEqual(got[50 * MIB:51 * MIB], img[50 * MIB:51 * MIB])
        self.assertEqual(got[P2[0]:P2[1]], img[P2[0]:P2[1]])
        self.assertEqual(got[20 * MIB:21 * MIB], GARBAGE)            # free space still skipped

    def test_data_ranges_without_holes_is_one_range(self):
        dense = self.tmp / "dense.bin"
        dense.write_bytes(os.urandom(3 * MIB))
        fd = os.open(dense, os.O_RDONLY)
        try:
            self.assertEqual(wi.data_ranges(fd, 3 * MIB), [(0, 3 * MIB)])
        finally:
            os.close(fd)

    def test_subtract_and_merge(self):
        self.assertEqual(wi.merge([(5, 9), (0, 3), (2, 6), (10, 10)]), [(0, 9)])
        self.assertEqual(wi.subtract([(0, 10), (20, 30)], [(2, 4), (8, 22)]), [(0, 2), (4, 8), (22, 30)])


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_main(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = wi.main(list(argv))
        finally:
            sys.stdin = old
        return rc, out.getvalue() + err.getvalue()

    def test_plain_file_is_refused(self):
        img, target = self.tmp / "a.img", self.tmp / "b.bin"
        img.write_bytes(bytes(MIB))
        target.write_bytes(bytes(MIB))
        rc, out = self.run_main("--yes", str(img), str(target), stdin=f"{target}\n")
        self.assertEqual(rc, 2)
        self.assertIn("is not a drive (block device)", out)
        self.assertEqual(target.read_bytes(), bytes(MIB))

    def test_mounted_message_says_unmount_not_eject(self):
        """DEV 2026-12-20: "eject it in the file manager" powered the stick off, so /dev/sdf was gone. The refusal
        names the udisksctl unmount command for the mounted partition and warns that Eject removes the stick."""
        from unittest import mock
        real_open = open
        fake_stat = os.stat_result((0o060660, 0, 0, 1, 0, 0, 0, 0, 0, 0))

        def fake_open(path, *a, **k):
            if path == "/proc/self/mounts":
                return io.StringIO("/dev/loop7p3 /media/u/prepper_live ext4 rw 0 0\n")
            return real_open(path, *a, **k)
        with mock.patch.object(wi.os, "stat", return_value=fake_stat), \
                mock.patch.object(wi.os.path, "realpath", side_effect=lambda p: p), \
                mock.patch.object(wi.os.path, "exists", return_value=False), \
                mock.patch("builtins.open", side_effect=fake_open):
            with self.assertRaises(wi.Refused) as cm:
                wi.check_device("/dev/loop7", allow_loop=True)
        msg = str(cm.exception)
        self.assertIn("udisksctl unmount -b /dev/loop7p3", msg)
        self.assertIn("without ejecting", msg)
        self.assertNotIn("eject it in the file manager", msg)

    @unittest.skipUnless(shutil.which("sgdisk"), "needs sgdisk (gdisk)")
    def test_drive_stays_held_exclusively_through_the_read_back(self):
        """DEV 2026-12-20: the drive was closed after the write, the desktop mounted the fresh prepper_live and
        ext4 wrote its mount time into the superblock, so the read-back failed. The O_EXCL write handle (which
        stops any mount of the drive's partitions) must still be open while the read-back runs."""
        from unittest import mock
        img, drive = self.tmp / "a.img", self.tmp / "drive.bin"
        make_image(img)
        garbage_drive(drive)
        held, seen = {}, []
        real_open, real_close = os.open, os.close

        def fake_open(path, flags, *a):
            fd = real_open(path, flags, *a)
            if str(path) == str(drive) and flags & os.O_EXCL:
                held[fd] = True
            return fd

        def fake_close(fd):
            held.pop(fd, None)
            return real_close(fd)

        def fake_verify(path, *a, **k):
            seen.append(bool(held))
        with mock.patch.object(wi, "check_device", return_value="test drive"), \
                mock.patch.object(wi, "verify_ranges", side_effect=fake_verify), \
                mock.patch.object(wi.os, "open", side_effect=fake_open), \
                mock.patch.object(wi.os, "close", side_effect=fake_close):
            rc, out = self.run_main("--yes", str(img), str(drive), stdin=f"{drive}\n")
        self.assertEqual(rc, 0, out)
        self.assertEqual(seen, [True])
        self.assertEqual(held, {})                       # and it is let go afterwards

    @unittest.skipUnless(shutil.which("sgdisk"), "needs sgdisk (gdisk)")
    def test_read_back_needs_no_new_open_after_the_write(self):
        """DEV 2026-12-20: after 137.7 min of writing, the read-back's own open failed with "Permission
        denied: '/dev/sdf'" (make-stick.py --container: the desktop session's access to the drive had gone
        meanwhile). Everything the read-back needs is opened before the write starts."""
        from unittest import mock
        img, drive = self.tmp / "a.img", self.tmp / "drive.bin"
        make_image(img)
        garbage_drive(drive)
        denied = []
        real_open, real_write = os.open, wi.write_ranges

        def fake_open(path, flags, *a):
            if denied and str(path) == str(drive):
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, flags, *a)

        def fake_write(*a, **k):
            denied.append(True)                       # from here on the drive cannot be opened again
            return real_write(*a, **k)
        with mock.patch.object(wi, "check_device", return_value="test drive"), \
                mock.patch.object(wi, "write_ranges", side_effect=fake_write), \
                mock.patch.object(wi.os, "open", side_effect=fake_open):
            rc, out = self.run_main("--yes", str(img), str(drive), stdin=f"{drive}\n")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Permission denied", out)
        img_b, got = img.read_bytes(), drive.read_bytes()
        self.assertEqual(got[P2[0]:P2[1]], img_b[P2[0]:P2[1]])

    def test_partition_and_internal_disk_rules(self):
        """check_device refuses partitions and internal disks (of whatever this machine has)."""
        checked = 0
        for name in sorted(os.listdir("/sys/class/block")):
            dev, sysdir = f"/dev/{name}", f"/sys/class/block/{name}"
            if not os.path.exists(dev) or name.startswith(("loop", "ram", "zram", "sr")):
                continue
            removable = Path(f"{sysdir}/removable").exists() and \
                Path(f"{sysdir}/removable").read_text().strip() == "1"
            if removable or "/usb" in os.path.realpath(f"{sysdir}/device"):
                continue                                   # a real USB drive here: never touched by tests
            with self.assertRaises(wi.Refused, msg=dev) as cm:
                wi.check_device(dev, allow_loop=True)
            self.assertRegex(str(cm.exception), "is a partition|not a USB or removable drive|is mounted")
            checked += 1
        if not checked:
            self.skipTest("no internal disks visible here")


def loop_tools():
    return all(shutil.which(t) for t in ("losetup", "sgdisk"))


@unittest.skipUnless(os.geteuid() == 0 and loop_tools(), "needs root, losetup and sgdisk")
class OnALoopDevice(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.img = self.tmp / "drive.img"
        make_image(self.img)
        self.drive_file = self.tmp / "stick.bin"
        garbage_drive(self.drive_file)
        self.loop = subprocess.run(["losetup", "-f", "--show", str(self.drive_file)], capture_output=True,
                                   text=True, check=True).stdout.strip()
        self.addCleanup(subprocess.run, ["losetup", "-d", self.loop], check=False)

    def run_main(self, *argv, stdin=""):
        return Command.run_main(self, *argv, stdin=stdin)

    def test_loop_needs_allow_loop_and_dry_run_writes_nothing(self):
        rc, out = self.run_main("--yes", str(self.img), self.loop, stdin=f"{self.loop}\n")
        self.assertEqual(rc, 2)
        self.assertIn("add --allow-loop", out)
        rc, out = self.run_main("--allow-loop", str(self.img), self.loop)
        self.assertEqual(rc, 0, out)
        self.assertIn("Dry run: nothing written", out)
        rc, out = self.run_main("--yes", "--allow-loop", str(self.img), self.loop, stdin="/dev/other\n")
        self.assertEqual(rc, 2)
        self.assertIn("cancelled", out)
        with open(self.drive_file, "rb") as f:
            self.assertEqual(f.read(MIB), GARBAGE)

    def test_size_must_match(self):
        small = self.tmp / "small.img"
        shutil.copy(self.img, small)
        os.truncate(small, SIZE - MIB)
        rc, out = self.run_main("--yes", "--allow-loop", str(small), self.loop, stdin=f"{self.loop}\n")
        self.assertEqual(rc, 2)
        self.assertIn("An image is made for one drive size", out)

    def test_writes_and_reads_back(self):
        rc, out = self.run_main("--yes", "--allow-loop", str(self.img), self.loop, stdin=f"{self.loop}\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("OK: ", out)
        self.assertIn("Reading back", out)
        subprocess.run(["losetup", "-d", self.loop], check=False)
        img, got = self.img.read_bytes(), self.drive_file.read_bytes()
        self.assertEqual(got[:MIB], img[:MIB])
        self.assertEqual(got[P2[0]:P2[1]], img[P2[0]:P2[1]])
        self.assertEqual(got[20 * MIB:21 * MIB], GARBAGE)
        out = subprocess.run(["sgdisk", "-p", str(self.drive_file)], capture_output=True, text=True,
                             check=False).stdout
        self.assertIn("info_partition", out)
        self.assertIn("prepper_boot", out)

    def test_compare_on_the_same_drive_writes_nothing_new(self):
        rc, out = self.run_main("--yes", "--allow-loop", str(self.img), self.loop, stdin=f"{self.loop}\n")
        self.assertEqual(rc, 0, out)
        rc, out = self.run_main("--yes", "--allow-loop", "--compare", str(self.img), self.loop,
                                stdin=f"{self.loop}\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("0 MB of ", out)                               # nothing differed
        self.assertIn("every piece read from the drive and matched", out)
        subprocess.run(["losetup", "-d", self.loop], check=False)
        img, got = self.img.read_bytes(), self.drive_file.read_bytes()
        self.assertEqual(got[P2[0]:P2[1]], img[P2[0]:P2[1]])

    def test_mounted_drive_is_refused(self):
        """A drive in use (here: held open exclusively) is not written."""
        fd = os.open(self.loop, os.O_RDONLY | os.O_EXCL)
        try:
            rc, out = self.run_main("--yes", "--allow-loop", str(self.img), self.loop, stdin=f"{self.loop}\n")
        finally:
            os.close(fd)
        self.assertEqual(rc, 2)
        self.assertIn("is it mounted or in use", out)


if __name__ == "__main__":
    unittest.main()
