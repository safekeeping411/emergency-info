#!/usr/bin/env python3
"""Tests for usb/self_test.py. Never touches a real disk.

The file checks run on a fake drive folder in a temp directory (no root needed). The drive-layout checks
use sparse image files on loop devices and only run as root with gdisk and exfatprogs installed; they
skip otherwise.

Run from the repo root:
    python3 -m unittest discover -s tests -v                              # no root: layout tests skip
    sudo venv/bin/python -m unittest discover -s tests -p 'test_self_test.py' -v  # also the loop-device tests
"""
import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "usb"))
sys.dont_write_bytecode = True
import self_test  # noqa: E402  pylint: disable=wrong-import-position

GB = 1000 ** 3
FOLDERS = ["00-apps", "01-medical", "02-maps", "03-repair", "04-food", "05-wikipedia"]
PDF_SRC = REPO / "usb" / "start-here" / "START-HERE.pdf"
PROFILES_SRC = REPO / "usb" / "profiles" / "PROFILES.pdf"
PERMISSIONS_TEXT = "ABOUT PERMISSIONS\n\nIntro.\n\n* A copyrighted book\n  Where:   01-medical/\n"


def snapshot(root):
    """Every path under root with its size, mtime and hash, to prove nothing was written."""
    snap = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        digest = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "dir"
        snap[p.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns, digest)
    return snap


class FakeDrive(unittest.TestCase):
    """File checks on a folder laid out like a finished drive."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="selftest-"))
        self.root = self.tmp / "EMERGENCY"
        self.root.mkdir()
        for f in FOLDERS:
            (self.root / f).mkdir()
            (self.root / f / "item.txt").write_text(f"content of {f}\n")
        shutil.copy(PDF_SRC, self.root / "START-HERE.pdf")
        shutil.copy(PROFILES_SRC, self.root / "PROFILES.pdf")
        (self.root / "PERMISSIONS.txt").write_text(PERMISSIONS_TEXT)
        self.write_checksums(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    @staticmethod
    def write_checksums(root):
        lines = []
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root).as_posix()
            if p.is_file() and rel != "CHECKSUMS.sha256":
                lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {rel}\n")
        (root / "CHECKSUMS.sha256").write_text("".join(lines))

    def run_test(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = self_test.main([*args, str(self.root)])
        return rc, out.getvalue()

    def test_good_drive_passes_and_writes_nothing(self):
        before = snapshot(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 0, out)
        self.assertIn("SKIP  Drive layout: not checked", out)   # a temp folder is not a mounted drive
        self.assertIn("PASS  Folders: all 6 there", out)
        self.assertIn("PASS  START-HERE.pdf: there and opens as a PDF", out)
        self.assertIn("PASS  PROFILES.pdf: there and opens as a PDF", out)
        self.assertIn("PASS  PERMISSIONS.txt: there", out)
        self.assertIn("1 items need permission to share", out)
        self.assertIn("PASS  Checksums: all 9 files match", out)
        self.assertIn("RESULT: PASS", out)
        self.assertEqual(snapshot(self.root), before, "the self-test changed the drive")

    def test_not_a_folder_is_usage_error(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = self_test.main([str(self.tmp / "missing")])
        self.assertEqual(rc, 2)
        self.assertIn("not a folder", out.getvalue())

    def test_missing_folder_fails(self):
        shutil.rmtree(self.root / "02-maps")
        self.write_checksums(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Folders: 1 missing", out)
        self.assertIn("Missing: 02-maps", out)
        self.assertIn("RESULT: FAIL", out)

    def test_empty_folder_warns(self):
        (self.root / "04-food" / "item.txt").unlink()
        self.write_checksums(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 0, out)
        self.assertIn("WARN  Folders: all 6 there, 1 empty", out)

    def test_missing_profiles_pdf_fails(self):
        # 2026-12-09: every drive carries PROFILES.pdf (DEV confirmed the self-test checks it, A16).
        (self.root / "PROFILES.pdf").unlink()
        self.write_checksums(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  PROFILES.pdf: missing", out)
        self.assertIn("usb/profiles/PROFILES.pdf", out)

    def test_missing_start_here_fails(self):
        (self.root / "START-HERE.pdf").unlink()
        self.write_checksums(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  START-HERE.pdf: missing", out)

    def test_missing_permissions_fails(self):
        # DEV's first real stick (2026-12-06) had no PERMISSIONS.txt and the self-test still passed.
        (self.root / "PERMISSIONS.txt").unlink()
        self.write_checksums(self.root)
        rc, out = self.run_test("--quick")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  PERMISSIONS.txt: missing", out)
        self.assertIn("stage.py link --profile", out)

    def test_wrong_permissions_file_fails(self):
        (self.root / "PERMISSIONS.txt").write_text("something else\n")
        self.write_checksums(self.root)
        rc, out = self.run_test("--quick")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  PERMISSIONS.txt: not the permissions list", out)

    def test_damaged_start_here_fails(self):
        (self.root / "START-HERE.pdf").write_bytes(b"<html>not a pdf</html>")
        self.write_checksums(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  START-HERE.pdf: damaged", out)

    def test_truncated_start_here_fails(self):
        data = PDF_SRC.read_bytes()
        (self.root / "START-HERE.pdf").write_bytes(data[: len(data) // 2])
        self.write_checksums(self.root)
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  START-HERE.pdf", out)

    def test_corrupt_file_fails_checksums(self):
        (self.root / "01-medical" / "item.txt").write_text("changed\n")
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Checksums: 1 of 9 files are missing or damaged", out)
        self.assertIn("checksum mismatch: 01-medical/item.txt", out)

    def test_missing_listed_file_fails(self):
        (self.root / "03-repair" / "item.txt").unlink()
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("missing: 03-repair/item.txt", out)

    def test_missing_checksums_file_fails(self):
        (self.root / "CHECKSUMS.sha256").unlink()
        rc, out = self.run_test()
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Checksums: CHECKSUMS.sha256 is missing", out)

    def test_extra_file_is_noted_not_failed(self):
        (self.root / "05-wikipedia" / "extra.txt").write_text("not listed\n")
        rc, out = self.run_test()
        self.assertEqual(rc, 0, out)
        self.assertIn("Not in the list (not checked): 1 file(s)", out)

    def test_quick_skips_checksums(self):
        (self.root / "01-medical" / "item.txt").write_text("changed\n")
        rc, out = self.run_test("--quick")
        self.assertEqual(rc, 0, out)
        self.assertIn("SKIP  Checksums: not checked (--quick)", out)

    def only_copied_log(self, *lines):
        log = self.tmp / "copied.log"           # as rsync --log-file --log-file-format="%i %n" writes it
        log.write_text("2026/12/09 14:00:00 [7] building file list\n" + "".join(
            f"2026/12/09 14:00:01 [7] {ln}\n" for ln in lines) + "2026/12/09 14:00:02 [7] sent 9 bytes\n")
        return str(log)

    def test_only_copied_reads_only_the_copied_files(self):
        """make-stick --practice on a kept image (DEV A1 2026-12-09): a damaged file rsync did not copy is not
        read; a damaged copied file, or any missing file, still fails."""
        (self.root / "02-maps" / "item.txt").write_text("damaged, not copied\n")
        log = self.only_copied_log(">f+++++++++ 01-medical/item.txt", "cd+++++++++ 01-medical/",
                                   ">f.st...... CHECKSUMS.sha256")
        rc, out = self.run_test("--only-copied", log)
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS  Checksums: the 1 copied file(s) match, all 9 files are there", out)
        self.assertIn("Checking only the 2 file(s) copied", out)
        (self.root / "01-medical" / "item.txt").write_text("damaged and copied\n")
        rc, out = self.run_test("--only-copied", log)
        self.assertEqual(rc, 1, out)
        self.assertIn("checksum mismatch: 01-medical/item.txt", out)
        self.assertNotIn("02-maps", out.split("FAIL  Checksums")[1].split("\n\n")[0])
        (self.root / "01-medical" / "item.txt").write_text("content of 01-medical\n")
        (self.root / "03-repair" / "item.txt").unlink()
        rc, out = self.run_test("--only-copied", log)
        self.assertEqual(rc, 1, out)
        self.assertIn("missing: 03-repair/item.txt", out)

    def test_only_copied_with_all_line_checks_every_file(self):
        (self.root / "02-maps" / "item.txt").write_text("damaged\n")
        log = self.tmp / "copied.log"
        log.write_text("ALL\n2026/12/09 14:00:01 [7] >f+++++++++ 01-medical/item.txt\n")
        rc, out = self.run_test("--only-copied", str(log))
        self.assertEqual(rc, 1, out)
        self.assertIn("checksum mismatch: 02-maps/item.txt", out)
        self.assertIn("Checking every file", out)

    def test_copied_files_reads_rsync_escapes(self):
        log = self.only_copied_log(r">f+++++++++ 04-food/caf\#303\#251 menu.pdf", "*deleting   old.pdf")
        self.assertEqual(self_test.copied_files(log), {"04-food/caf\u00e9 menu.pdf"})

    def test_staging_match_and_mismatch(self):
        staging = self.tmp / "staging"
        shutil.copytree(self.root, staging / "info_partition")
        rc, out = self.run_test("--quick", "--staging", str(staging))
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS  Same as staging copy", out)

        (staging / "info_partition" / "01-medical" / "new.txt").write_text("new\n")
        self.write_checksums(staging / "info_partition")
        rc, out = self.run_test("--quick", "--staging", str(staging))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Same as staging copy: the drive is out of date", out)

    def test_staging_of_symlinks_matches(self):
        # stage.py builds staging folders out of symlinks into the shared store; the comparison
        # and stage.verify_folder must follow them.
        sys.path.insert(0, str(REPO / "content"))
        import stage  # pylint: disable=import-outside-toplevel
        content = self.tmp / "build" / "staging" / "usb128" / "info_partition"
        for p in sorted(self.root.rglob("*")):
            rel = p.relative_to(self.root)
            if p.is_file() and rel.as_posix() != "CHECKSUMS.sha256":
                (content / rel).parent.mkdir(parents=True, exist_ok=True)
                os.symlink(os.path.relpath(p, (content / rel).parent), content / rel)
        shutil.copy(self.root / "CHECKSUMS.sha256", content / "CHECKSUMS.sha256")
        count, bad, extra = stage.verify_folder(content, progress=False)
        self.assertEqual((count, bad, extra), (9, [], []))   # 6 items + START-HERE.pdf + PROFILES.pdf + PERMISSIONS.txt
        rc, out = self.run_test("--quick", "--staging", str(content.parent))
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS  Same as staging copy", out)
        rc, out = self.run_test("--quick", "--staging", str(self.tmp / "build"))   # build folder, not a profile
        self.assertEqual(rc, 1, out)
        self.assertIn("looks like the build folder", out)

    def test_low_free_space_warns(self):
        usage = namedtuple("usage", "total used free")(100 * GB, 95 * GB, 5 * GB)
        with mock.patch.object(self_test.shutil, "disk_usage", return_value=usage):
            rc, out = self.run_test("--quick")
        self.assertEqual(rc, 0, out)
        self.assertIn("WARN  Free space: low, 5% free", out)

    def test_bad_device_fails_layout(self):
        rc, out = self.run_test("--quick", "--device", "/dev/no-such-disk")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Drive layout: cannot read the drive", out)


def image_tools_missing():
    for tool in ("sgdisk", "mkfs.exfat", "blkid", "truncate"):
        if not shutil.which(tool):
            return f"{tool} is not installed"
    return None


@unittest.skipIf(image_tools_missing(), str(image_tools_missing()))
class ImageFile(unittest.TestCase):
    """--image: the layout read from a drive image file (rootless build; no root, no loop device)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="selftest-image-"))
        self.folder = self.tmp / "files"         # stands in for partition 1 mounted through exfat-fuse
        self.folder.mkdir()
        for f in FOLDERS:
            (self.folder / f).mkdir()
            (self.folder / f / "item.txt").write_text("x\n")
        shutil.copy(PDF_SRC, self.folder / "START-HERE.pdf")
        shutil.copy(PROFILES_SRC, self.folder / "PROFILES.pdf")
        (self.folder / "PERMISSIONS.txt").write_text(PERMISSIONS_TEXT)
        FakeDrive.write_checksums(self.folder)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def make_image(self, size):
        img = self.tmp / "drive.img"
        with open(img, "wb") as f:
            f.truncate(size)
        subprocess.run(["bash", str(REPO / "usb" / "make-usb.sh"), "--yes", "--image", str(img)],
                       input=f"{img.resolve()}\n", text=True, capture_output=True, check=True)
        return img

    def run_test(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = self_test.main(["--quick", *args, str(self.folder)])
        return rc, out.getvalue()

    def test_make_usb_image_passes_and_is_unchanged(self):
        img = self.make_image(128 * GB)
        before = hashlib.sha256(open(img, "rb").read(4 * 1024 * 1024)).hexdigest()
        rc, out = self.run_test("--image", str(img))
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS  Drive layout: GPT, info_partition, exFAT, label EMERGENCY, 32.0 GB kept", out)
        self.assertIn(f"on {img.resolve()}", out)
        self.assertEqual(hashlib.sha256(open(img, "rb").read(4 * 1024 * 1024)).hexdigest(), before)

    def test_64gb_image_keeps_8gb(self):
        img = self.make_image(62 * GB)
        rc, out = self.run_test("--image", str(img))
        self.assertEqual(rc, 0, out)
        self.assertIn("8.0 GB kept for Phase 2", out)

    def test_wrong_name_and_label_fail(self):
        img = self.make_image(128 * GB)
        subprocess.run(["sgdisk", "-c", "1:my_stuff", str(img)], capture_output=True, check=True)
        rc, out = self.run_test("--image", str(img))
        self.assertEqual(rc, 1, out)
        self.assertIn("The partition name is 'my_stuff', but it should be info_partition.", out)

    def test_no_room_for_phase_2_fails(self):
        img = self.make_image(128 * GB)
        subprocess.run(["sgdisk", "-d", "1", "-n", "1:2048:-1G", "-t", "1:0700", "-c", "1:info_partition", str(img)],
                       capture_output=True, check=True)
        rc, out = self.run_test("--image", str(img))
        self.assertEqual(rc, 1, out)
        self.assertIn("Phase 2 needs 32 GB", out)

    def test_blank_image_fails(self):
        img = self.tmp / "blank.img"
        with open(img, "wb") as f:
            f.truncate(64 * GB)
        rc, out = self.run_test("--image", str(img))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Drive layout: cannot read the image", out)
        self.assertIn("has no GPT partitions", out)

    def test_missing_image_and_both_options(self):
        rc, out = self.run_test("--image", str(self.tmp / "nope.img"))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL  Drive layout: cannot read the image", out)
        rc, out = self.run_test("--image", str(self.tmp / "nope.img"), "--device", "/dev/sdz")
        self.assertEqual(rc, 2, out)


def loop_tools_missing():
    if os.geteuid() != 0:
        return "needs root (run with sudo)"
    for tool in ("losetup", "sgdisk", "mkfs.exfat", "blkid"):
        if not shutil.which(tool):
            return f"{tool} is not installed"
    return None


class DeviceProps(unittest.TestCase):
    """device_props: what blkid -p reads from the device itself wins over lsblk's (udev's) copy."""

    def fake_run(self, lsblk, blkid):
        def run(cmd):
            return lsblk if cmd[0] == "lsblk" else blkid
        return mock.patch.object(self_test, "run", run)

    def test_blkid_wins_over_stale_lsblk(self):
        # CI 2026-12-03: a reused loop device still showed the previous test's name in lsblk
        stale = '{"blockdevices": [{"type": "part", "fstype": "exfat", "label": "EMERGENCY", ' \
                '"partlabel": "info_partition", "pttype": "gpt"}]}'
        fresh = "TYPE=exfat\nLABEL=EMERGENCY\nPART_ENTRY_SCHEME=gpt\nPART_ENTRY_NAME=my_stuff\n"
        with self.fake_run(stale, fresh):
            props = self_test.device_props("/dev/loop0p1")
        self.assertEqual(props["PARTLABEL"], "my_stuff")
        self.assertEqual(props["TYPE"], "part")                       # lsblk-only fields stay

    def test_lsblk_alone_without_root(self):
        only = '{"blockdevices": [{"type": "part", "fstype": "exfat", "partlabel": "info_partition"}]}'
        with self.fake_run(only, None):                               # blkid -p fails without root
            self.assertEqual(self_test.device_props("/dev/sdb1"),
                             {"TYPE": "part", "FSTYPE": "exfat", "PARTLABEL": "info_partition"})


@unittest.skipIf(loop_tools_missing(), f"loop-device tests: {loop_tools_missing()}")
class LoopDrive(unittest.TestCase):
    """Drive-layout checks on sparse image files attached as loop devices (never a real disk)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="selftest-loop-"))
        self.loops = []
        self.folder = self.tmp / "files"         # stands in for the mounted file system
        self.folder.mkdir()
        for f in FOLDERS:
            (self.folder / f).mkdir()
            (self.folder / f / "item.txt").write_text("x\n")
        shutil.copy(PDF_SRC, self.folder / "START-HERE.pdf")
        shutil.copy(PROFILES_SRC, self.folder / "PROFILES.pdf")
        (self.folder / "PERMISSIONS.txt").write_text(PERMISSIONS_TEXT)
        FakeDrive.write_checksums(self.folder)

    def tearDown(self):
        for dev in self.loops:
            subprocess.run(["losetup", "-d", dev], check=False)
        shutil.rmtree(self.tmp)

    def new_loop(self, size):
        img = self.tmp / f"disk{len(self.loops)}.img"
        with open(img, "wb") as f:
            f.truncate(size)
        res = subprocess.run(["losetup", "-fP", "--show", str(img)], capture_output=True, text=True, check=False)
        if res.returncode != 0:
            self.skipTest(f"could not set up a loop device here: {res.stderr.strip()}")
        dev = res.stdout.strip()
        self.loops.append(dev)
        return dev

    @staticmethod
    def part(dev):
        return f"{dev}p1"

    @staticmethod
    def sh(*cmd, stdin=None):
        subprocess.run(cmd, input=stdin, text=True, check=True, capture_output=True)

    def partition(self, dev, name="info_partition", label="EMERGENCY", end="-32G", table="gpt"):
        if table == "gpt":
            self.sh("sgdisk", "-n", f"1:2048:{end}", "-t", "1:0700", "-c", f"1:{name}", dev)
        else:
            self.sh("sfdisk", "-q", dev, stdin="2048,,7\n")
        self.sh("partx", "-u", dev)
        self.sh("mkfs.exfat", "-L", label, self.part(dev))

    def run_test(self, dev):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = self_test.main(["--quick", "--device", dev, str(self.folder)])
        return rc, out.getvalue()

    def test_make_usb_drive_passes_and_is_unchanged(self):
        dev = self.new_loop(128 * GB)
        subprocess.run(["bash", str(REPO / "usb" / "make-usb.sh"), "--allow-loop", "--yes", dev],
                       input=f"{dev}\n", text=True, capture_output=True, check=True)
        before = subprocess.run(["sgdisk", "-p", dev], capture_output=True, text=True, check=True).stdout
        with open(self.part(dev), "rb") as f:
            boot_sector = hashlib.sha256(f.read(1024 * 1024)).hexdigest()
        for target in (dev, self.part(dev)):            # whole drive or the partition itself
            rc, out = self.run_test(target)
            self.assertEqual(rc, 0, out)
            self.assertIn("PASS  Drive layout: GPT, info_partition, exFAT, label EMERGENCY, 32.0 GB kept", out)
        after = subprocess.run(["sgdisk", "-p", dev], capture_output=True, text=True, check=True).stdout
        self.assertEqual(before, after)
        with open(self.part(dev), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read(1024 * 1024)).hexdigest(), boot_sector)

    def test_wrong_partition_name_fails(self):
        dev = self.new_loop(40 * GB)
        self.partition(dev, name="my_stuff")
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 1, out)
        self.assertIn("The partition name is 'my_stuff', but it should be info_partition.", out)

    def test_wrong_label_fails(self):
        dev = self.new_loop(40 * GB)
        self.partition(dev, label="USBSTICK")
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 1, out)
        self.assertIn("The drive label is 'USBSTICK', but it should be EMERGENCY.", out)

    def test_no_room_for_phase_2_fails(self):
        dev = self.new_loop(40 * GB)
        self.partition(dev, end="0")                    # partition fills the whole drive
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 1, out)
        self.assertIn("after info_partition; Phase 2 needs 8 GB", out)     # under 115 GB: usb64 rule

    def test_no_room_for_phase_2_on_big_drive_fails(self):
        dev = self.new_loop(128 * GB)
        self.partition(dev, end="-16G")                 # 16 GiB tail: enough for usb64, not for usb128
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 1, out)
        self.assertIn("after info_partition; Phase 2 needs 32 GB", out)

    def test_no_room_for_phase_2_on_512gb_drive_fails(self):
        dev = self.new_loop(500 * GB)
        self.partition(dev, end="-40G")                 # 40 GiB tail: enough for usb256, not for usb512
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 1, out)
        self.assertIn("after info_partition; Phase 2 needs 64 GB", out)

    def test_make_usb_64gb_drive_keeps_8gb(self):
        dev = self.new_loop(62 * GB)                    # a "64 GB" stick is about 62 GB in real bytes
        subprocess.run(["bash", str(REPO / "usb" / "make-usb.sh"), "--allow-loop", "--yes", dev],
                       input=f"{dev}\n", text=True, capture_output=True, check=True)
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS  Drive layout: GPT, info_partition, exFAT, label EMERGENCY, 8.0 GB kept", out)

    @unittest.skipUnless(shutil.which("sfdisk"), "sfdisk is not installed")
    def test_mbr_table_fails(self):
        dev = self.new_loop(40 * GB)
        self.partition(dev, table="dos")
        rc, out = self.run_test(dev)
        self.assertEqual(rc, 1, out)
        self.assertIn("The partition table is 'dos', but it should be GPT.", out)


if __name__ == "__main__":
    unittest.main()
