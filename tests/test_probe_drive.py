#!/usr/bin/env python3
"""Tests for usb/probe_drive.py (the fake-drive check make-stick.py runs right after the drive is picked).

Pretend drives in memory (no root): an honest one, fakes that wrap around, drop writes or fail past their
real size. With root, the command itself tests a sparse loop device and puts its data back. Never touches
a real disk.

    python3 -m unittest discover -s tests -p 'test_probe_drive.py' -v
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
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("probe_drive", REPO / "usb" / "probe_drive.py")
pd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pd)

MIB = 1024 ** 2
GIB = 1024 ** 3
GB = 1000 ** 3


class Drive:
    """A pretend drive that says it holds `says` bytes but keeps `real` bytes (sparse, in a dict of MiB
    blocks). mode: "wrap" (byte n lands at n % real), "drop" (writes past real are lost, reads give zeros)
    or "error" (reads and writes past real fail). Old content: a byte pattern per MiB, so a put-back
    can be checked."""

    def __init__(self, says, real=None, mode="wrap"):
        self.says, self.real, self.mode = says, real or says, mode
        self.blocks = {}
        self.writes = 0

    def old(self, blk):
        return bytes([blk % 251]) * MIB

    def _io(self, off, n, data=None):
        out = bytearray()
        pos = off
        while pos < off + n:
            if pos >= self.real and self.mode == "error":
                raise OSError(5, "Input/output error")
            dropped = pos >= self.real and self.mode == "drop"
            phys = pos % self.real if self.mode == "wrap" else pos
            blk, inb = divmod(phys, MIB)
            take = min(MIB - inb, off + n - pos)
            if data is not None:
                if not dropped:
                    cur = bytearray(self.blocks.get(blk, self.old(blk)))
                    cur[inb:inb + take] = data[pos - off:pos - off + take]
                    self.blocks[blk] = bytes(cur)
            else:
                out += bytes(take) if dropped else self.blocks.get(blk, self.old(blk))[inb:inb + take]
            pos += take
        return bytes(out)

    def read(self, off, n):
        return self._io(off, n)

    def write(self, off, data):
        self.writes += 1
        self._io(off, len(data), data)

    def sync(self):
        pass

    def unchanged(self):
        return all(v == self.old(k) for k, v in self.blocks.items())


def probe(drive):
    out = io.StringIO()
    return pd.probe(drive, drive.says, out=out), out.getvalue()


class Spots(unittest.TestCase):
    def test_start_middle_end_and_powers_of_two(self):
        size = 128 * GB
        s = pd.spots(size)
        self.assertEqual(s[0], 0)
        self.assertEqual(s[-1], (size - MIB) // 4096 * 4096)          # the very last MiB
        self.assertIn(size // 2 // MIB * MIB, s)                      # the middle
        for p in (1, 2, 4, 8, 16, 32, 64):
            self.assertIn(p * GIB, s)
        self.assertTrue(all(b - a >= MIB for a, b in zip(s, s[1:])))  # no overlaps
        self.assertTrue(all(o % 4096 == 0 for o in s))
        self.assertLess(len(s) * MIB, 40 * MIB)                       # a few seconds of writing

    def test_every_size_from_tiny_to_huge(self):
        for size in (2 * MIB, 3 * MIB + 512, 8 * GB, 2000 * GB):
            s = pd.spots(size)
            self.assertLessEqual(s[-1] + MIB, size)
            self.assertGreaterEqual(s[-1] + MIB, size - 4096)
        with self.assertRaises(pd.Refused):
            pd.spots(MIB)


class Probe(unittest.TestCase):
    def test_honest_drive_passes_and_is_put_back(self):
        d = Drive(128 * GB)
        n, out = probe(d)
        self.assertEqual(n, len(pd.spots(128 * GB)))
        self.assertIn(f"Testing {n} spots", out)
        self.assertTrue(d.blocks and d.unchanged())

    def test_wraps_at_a_power_of_two(self):
        d = Drive(2000 * GB, real=64 * GIB, mode="wrap")              # a "2 TB" stick with 64 GiB inside
        with self.assertRaisesRegex(pd.Fake, r"wraps around, so its real size is smaller"):
            probe(d)
        self.assertTrue(d.unchanged())                                # the real part is put back

    def test_wraps_at_an_odd_size_seen_by_the_spread_spots(self):
        says = 128 * GB
        d = Drive(says, real=says // 16 * 3, mode="wrap")             # spot 6/16 lands on spot 0... 3/16 apart
        with self.assertRaises(pd.Fake):
            probe(d)

    def test_drops_writes_past_its_real_size(self):
        d = Drive(256 * GB, real=30 * GB, mode="drop")
        with self.assertRaisesRegex(pd.Fake, r"read back as zeros: it was not kept"):
            probe(d)

    def test_io_error_past_its_real_size(self):
        d = Drive(256 * GB, real=30 * GB, mode="error")
        with self.assertRaisesRegex(pd.Fake, r"(writing|reading) .* failed: Input/output error"):
            probe(d)

    def test_failed_put_back_after_a_good_test_is_a_failure(self):
        d = Drive(8 * GB)
        real_write = d.write
        n = len(pd.spots(8 * GB))

        def write(off, data):
            if d.writes >= n:                                         # the put-back writes
                raise OSError(5, "Input/output error")
            real_write(off, data)
        d.write = write
        with self.assertRaisesRegex(pd.Fake, "putting the old data back failed"):
            probe(d)


class Command(unittest.TestCase):
    def run_main(self, argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pd.main(argv)
        return rc, out.getvalue() + err.getvalue()

    def test_refuses_a_plain_file(self):
        with tempfile.NamedTemporaryFile() as f:
            rc, out = self.run_main(["--yes", f.name], f.name + "\n")
        self.assertEqual(rc, 2)
        self.assertIn("is not a drive", out)

    @unittest.skipUnless(os.geteuid() == 0 and shutil.which("losetup"), "needs root (loop device)")
    def test_loop_device_passes_and_keeps_its_data(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        img = tmp / "drive.img"
        with open(img, "wb") as f:
            f.truncate(3 * GIB)
            for off in (0, GIB, 2 * GIB, 3 * GIB - MIB):
                f.seek(off)
                f.write(os.urandom(MIB))
        before = img.read_bytes()
        loop = subprocess.run(["losetup", "-f", "--show", str(img)], check=True, capture_output=True,
                              text=True).stdout.strip()
        self.addCleanup(subprocess.run, ["losetup", "-d", loop], check=False, capture_output=True)
        rc, out = self.run_main([loop])
        self.assertEqual(rc, 2, out)                                   # a loop device needs --allow-loop
        rc, out = self.run_main(["--allow-loop", loop])
        self.assertEqual(rc, 0, out)
        self.assertIn("Dry run", out)
        rc, out = self.run_main(["--yes", "--allow-loop", loop], "/dev/other\n")
        self.assertEqual(rc, 2, out)                                   # wrong name typed
        rc, out = self.run_main(["--yes", "--allow-loop", loop], loop + "\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("OK: ", out)
        subprocess.run(["losetup", "-d", loop], check=True)
        self.assertEqual(img.read_bytes(), before)                     # every byte as it was


if __name__ == "__main__":
    unittest.main()
