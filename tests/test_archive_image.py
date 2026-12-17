"""usb/archive_image.py and usb/restore_image.py (DEV 2026-12-15: archive drive images in checked chunks).

Small sparse images in temp folders: pack, verify (chunks and --full), restore into a sparse .img, the
by-hand steps in README.txt, damaged and missing chunks, the refusals, and the restore.py copy running
alone from another folder. With root, --write on loop devices (a bigger "stick" gets the backup GPT moved to
its end; a smaller one, or one the fake-stick check fails, is refused before anything is unpacked). Needs zstd (skipped without).
"""
import fcntl
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "usb"))
sys.path.insert(0, str(REPO / "content"))
import archive_image as ai  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position

_spec = importlib.util.spec_from_file_location("make_stick_for_archive", REPO / "make-stick.py")
ms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ms)

MB = 1000 ** 2
HAVE_ZSTD = shutil.which("zstd") is not None


def run(*argv, cwd=None, stdin=""):
    out = subprocess.run([sys.executable, *map(str, argv)], capture_output=True, text=True, cwd=cwd, input=stdin,
                         timeout=300, check=False)
    return out.returncode, out.stdout + out.stderr


class StandardSizes(unittest.TestCase):
    def test_every_profile_has_one_in_its_class_that_its_content_fits(self):
        self.assertEqual(set(ai.STANDARD_BYTES), set(ms.PROFILES))
        self.assertEqual(ai.NOMINAL_GB, ms.NOMINAL_GB)
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        for prof, std in ai.STANDARD_BYTES.items():
            with self.subTest(profile=prof):
                nominal = ms.NOMINAL_GB[prof] * ms.GB
                self.assertLess(std, nominal)
                self.assertGreaterEqual(std, 0.93 * nominal)
                self.assertEqual(stage.phase2_reserve_gb(std // ms.GB), stage.phase2_reserve_gb(nominal // ms.GB))
                self.assertEqual(ms.reserve_gb(std // ms.GB), ms.reserve_gb(nominal // ms.GB))
                need = int(sum(it["size_mb"] for it in stage.select_items(data, prof, None)) * 1e6)
                drive = {"dev": "x", "name": "x", "size": std, "usb": True, "removable": True, "mounts": []}
                _good, skipped = ms.candidates([drive], need, ())
                self.assertEqual(skipped, [], f"{prof} does not fit its standard size")

    def test_fits_text(self):
        self.assertIn('fits any "512 GB" stick', ai.fits_text("usb512", 480 * ai.GB))
        self.assertIn("--practice --size standard", ai.fits_text("usb512", 512 * ai.GB))


@unittest.skipUnless(HAVE_ZSTD, "needs zstd")
class PackAndRestore(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.out = self.tmp / "out"
        (self.out / "work" / "make-stick").mkdir(parents=True)
        self.img = self.out / "work" / "make-stick" / "practice-usb64.img"
        with open(self.img, "wb") as f:                        # 64 MB, mostly holes, 9 MB of random data
            f.truncate(64 * MB)
            for off in (0, 20 * MB, 50 * MB):
                f.seek(off)
                f.write(os.urandom(3 * MB))
        self.img.with_suffix(".json").write_text('{"formatted": true}\n')
        self.arch = self.tmp / "archive"
        self.arch.mkdir()

    def pack(self, *extra):
        rc, out = run(REPO / "usb" / "archive_image.py", "pack", self.img, "--to", self.arch, "--chunk-size", "2M",
                      *extra)
        folders = [p for p in self.arch.iterdir()]
        return rc, out, folders

    def packed(self):
        rc, out, folders = self.pack()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(folders), 1)
        return folders[0], json.loads((folders[0] / "MANIFEST.json").read_text())

    def test_pack_verify_restore_round_trip(self):
        folder, m = self.packed()
        self.assertRegex(folder.name, r"^usb64-64000000-\d{8}-\d{4}$")
        self.assertEqual(m["image_bytes"], 64 * MB)
        self.assertEqual(m["image_sha256"], ai.ri.sha256_file(self.img))
        self.assertGreater(len(m["chunks"]), 3)
        self.assertTrue(all(c["bytes"] == 2 * MB for c in m["chunks"][:-1]))
        self.assertEqual(sum(c["bytes"] for c in m["chunks"]), m["compressed_bytes"])
        self.assertLess(m["compressed_bytes"], 12 * MB)          # holes compress to almost nothing
        self.assertIn('fits any "64 GB" stick', m["fits"])
        for name in ("restore.py", "README.txt", "SHA256SUMS", "probe_drive.py", "write_image.py"):
            self.assertTrue((folder / name).exists(), name)
        self.assertEqual((folder / "restore.py").read_bytes(), (REPO / "usb" / "restore_image.py").read_bytes())
        rc, out = run(folder / "restore.py", "verify")
        self.assertEqual(rc, 0, out)
        rc, out = run(folder / "restore.py", "verify", "--full")
        self.assertEqual(rc, 0, out)
        self.assertIn("unpack to the image", out)
        dest = self.tmp / "back.img"
        rc, out = run(folder / "restore.py", "restore", "--img", dest)
        self.assertEqual(rc, 0, out)
        self.assertEqual(dest.read_bytes(), self.img.read_bytes())
        self.assertLess(dest.stat().st_blocks * 512, 32 * MB)   # sparse (holes in 4 MiB blocks)
        self.assertIn(f"sudo dd if={dest} of=/dev/sdX", out)
        self.assertIn("lsblk -d -o NAME,SIZE,TRAN,MODEL,SERIAL", out)
        self.assertIn("sudo sgdisk -e /dev/sdX", out)
        rc, out = run(folder / "restore.py", "restore", "--img", dest)  # exists: checked, not unpacked again
        self.assertEqual(rc, 0, out)
        self.assertIn("not unpacked again", out)
        rc, out = run(REPO / "usb" / "archive_image.py", "verify", "--archive", folder)
        self.assertEqual(rc, 0, out)

    def test_by_hand_steps_in_readme(self):
        folder, m = self.packed()
        readme = (folder / "README.txt").read_text()
        self.assertIn("sha256sum -c SHA256SUMS", readme)
        self.assertIn(m["image_sha256"], readme)
        out = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=folder, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        dest = self.tmp / "hand.img"
        subprocess.run(f"cat {m['image_name']}.zst.??? | zstd -q -d --sparse -o {dest}", shell=True, cwd=folder,
                       check=True)
        self.assertEqual(dest.read_bytes(), self.img.read_bytes())

    def test_restore_py_alone_in_another_folder(self):
        folder, _ = self.packed()
        copy = self.tmp / "elsewhere" / folder.name
        shutil.copytree(folder, copy)
        out = subprocess.run([sys.executable, "-I", str(copy / "restore.py"), "restore", "--img",
                              str(self.tmp / "alone.img")], capture_output=True, text=True, cwd="/")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual((self.tmp / "alone.img").read_bytes(), self.img.read_bytes())

    def test_damaged_and_missing_chunks_are_named(self):
        folder, m = self.packed()
        bad = folder / m["chunks"][1]["name"]
        data = bytearray(bad.read_bytes())
        data[100] ^= 1
        bad.write_bytes(bytes(data))
        rc, out = run(folder / "restore.py", "verify")
        self.assertEqual(rc, 1, out)
        self.assertIn(f"damaged", out)
        self.assertIn(bad.name, out)
        self.assertIn(f"python3 {folder / 'restore.py'} verify", out)      # the full retry command
        dest = self.tmp / "x.img"
        rc, out = run(folder / "restore.py", "restore", "--img", dest)
        self.assertEqual(rc, 1, out)
        self.assertIn(bad.name, out)
        self.assertFalse(dest.exists())
        self.assertFalse(Path(str(dest) + ".partial").exists())
        (folder / m["chunks"][-1]["name"]).unlink()
        rc, out = run(folder / "restore.py", "verify")
        self.assertEqual(rc, 1, out)
        self.assertIn(f"{m['chunks'][-1]['name']}: missing", out)

    def test_existing_other_file_is_not_overwritten(self):
        folder, _ = self.packed()
        dest = self.tmp / "other.img"
        dest.write_bytes(b"something else")
        rc, out = run(folder / "restore.py", "restore", "--img", dest)
        self.assertEqual(rc, 2, out)
        self.assertEqual(dest.read_bytes(), b"something else")

    def test_pack_refusals(self):
        lock = self.out / "work" / "make-stick" / "run.lock"     # a make-stick run on this output folder
        fd = os.open(lock, os.O_RDWR | os.O_CREAT)
        os.write(fd, b"process 42, started 2026-12-15 20:00\n")
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            rc, out, folders = self.pack()
        finally:
            os.close(fd)
        self.assertEqual(rc, 2, out)
        self.assertIn("a make-stick run is using", out)
        self.assertIn("process 42", out)
        self.assertEqual(folders, [])
        rc, out = run(REPO / "usb" / "archive_image.py", "pack", self.img, "--to", self.tmp / "nowhere")
        self.assertEqual(rc, 2, out)
        self.assertIn("mkdir -p", out)
        odd = self.tmp / "mine.img"
        shutil.copyfile(self.img, odd)
        rc, out = run(REPO / "usb" / "archive_image.py", "pack", odd, "--to", self.arch)
        self.assertEqual(rc, 2, out)
        self.assertIn("--profile", out)
        self.assertEqual(list(self.arch.iterdir()), [])
        rc, out = run(REPO / "usb" / "archive_image.py", "pack", odd, "--to", self.arch, "--profile", "usb64",
                      "--chunk-size", "3M", "--no-check")
        self.assertEqual(rc, 0, out)
        self.assertIn("mine.json is missing", out)                 # not made by make-stick: a warning

    @unittest.skipUnless(all(shutil.which(t) for t in ("sgdisk", "mkfs.vfat", "mcopy", "mtype")),
                         "needs gdisk, dosfstools, mtools")
    def test_pack_refuses_pretend_wifi_boot_menu(self):
        """DEV's real laptop 2026-12-17: the stick came from an image booted with --boot, whose boot menu still
        loaded the VM's pretend WiFi chip; the hotspot went to it and phones saw no network."""
        env = {**os.environ, "MTOOLS_SKIP_CHECK": "1"}
        img = self.img
        with open(img, "r+b") as f:
            f.truncate(64 * MB)
        subprocess.run(["sgdisk", "-Z", "-n", "1:2048:+8M", "-c", "1:info_partition", "-n", "2:0:+16M",
                        "-t", "2:EF00", "-c", "2:prepper_boot", str(img)], check=True, capture_output=True)
        first = int(re.search(r"First sector: (\d+)", subprocess.run(["sgdisk", "-i", "2", str(img)],
                    check=True, capture_output=True, text=True).stdout).group(1))
        fat = self.tmp / "p2.fat"
        with open(fat, "wb") as f:
            f.truncate(16 * MB)
        subprocess.run(["mkfs.vfat", str(fat)], check=True, capture_output=True)
        subprocess.run(["mmd", "-i", str(fat), "::/boot", "::/boot/grub"], check=True, env=env)
        cfg = self.tmp / "grub.cfg"
        cfg.write_text("menuentry a {\n    linux /casper/vmlinuz boot=casper quiet splash "
                       "modules-load=mac80211_hwsim ---\n}\n")
        subprocess.run(["mcopy", "-i", str(fat), str(cfg), "::/boot/grub/grub.cfg"], check=True, env=env)
        with open(img, "r+b") as f:
            f.seek(first * 512)
            f.write(fat.read_bytes())
        rc, out, folders = self.pack()
        self.assertEqual(rc, 2, out)
        self.assertIn("pretend WiFi chip", out)
        self.assertIn("--remove-wifi", out)
        self.assertEqual(folders, [])
        r = subprocess.run(["bash", str(REPO / "phase2" / "vm-test.sh"), "--image", str(img), "--remove-wifi"],
                           capture_output=True, text=True, check=False, env={**os.environ, "TMPDIR": str(self.tmp)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, out, folders = self.pack()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(folders), 1)

    def test_parse_size(self):
        self.assertEqual(ai.parse_size("4G"), 4 * 1000 ** 3)
        self.assertEqual(ai.parse_size("500M"), 500 * MB)
        self.assertEqual(ai.parse_size("2000000"), 2 * MB)
        for bad in ("big", "10k"):
            with self.assertRaises(Exception):
                ai.parse_size(bad)

    @unittest.skipUnless(os.geteuid() == 0 and shutil.which("losetup") and shutil.which("sgdisk"),
                         "needs root, losetup and sgdisk")
    def test_write_to_bigger_and_smaller_loop_sticks(self):
        subprocess.run(["sgdisk", "-n1:2048:+30M", "-c1:info_partition", str(self.img)], check=True,
                       capture_output=True)
        folder, m = self.packed()
        dest = self.tmp / "w.img"

        def loop(size):
            f = self.tmp / f"stick-{size}-{len(list(self.tmp.glob('stick-*')))}"
            with open(f, "wb") as fh:
                fh.truncate(size)
            dev = subprocess.run(["losetup", "-f", "--show", str(f)], capture_output=True, text=True,
                                 check=True).stdout.strip()
            self.addCleanup(subprocess.run, ["losetup", "-d", dev], check=False)
            return dev

        small = loop(32 * MB)
        rc, out = run(folder / "restore.py", "restore", "--img", dest, "--write", small, "--allow-loop")
        self.assertEqual(rc, 2, out)
        self.assertIn("smaller than the image", out)
        self.assertFalse(dest.exists())                            # refused before the unpack
        big = loop(96 * MB)
        rc, out = run(folder / "restore.py", "restore", "--img", dest, "--write", big)
        self.assertEqual(rc, 2, out)                               # loop devices only with --allow-loop
        fake = self.tmp / "fake" / folder.name                     # a probe that finds a fake stick
        shutil.copytree(folder, fake)
        (fake / "probe_drive.py").write_text("import sys\nsys.exit(1)\n")
        rc, out = run(fake / "restore.py", "restore", "--img", dest, "--write", big, "--allow-loop",
                      stdin=big + "\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("fake (smaller than it says)", out)
        self.assertFalse(dest.exists())                            # refused before the unpack
        rc, out = run(folder / "restore.py", "restore", "--img", dest, "--write", big, "--allow-loop",
                      stdin="/dev/nope\n")
        self.assertEqual(rc, 2, out)
        self.assertIn("nothing was written", out.replace("Stopped; nothing was written", "nothing was written"))
        rc, out = run(folder / "restore.py", "restore", "--img", dest, "--write", big, "--allow-loop",
                      stdin=big + "\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("really holds what it says", out)                # the fake-stick check ran first
        self.assertIn("The stick holds exactly the image", out)
        self.assertIn("sgdisk -e", out)
        stream = loop(96 * MB)                                     # --write without --img: no .img file
        rc, out = run(folder / "restore.py", "restore", "--write", stream, "--allow-loop", stdin=stream + "\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("straight onto", out)
        self.assertIn("The stick holds exactly the image", out)
        self.assertEqual(sorted(p.name for p in self.tmp.glob("*.img*")), ["w.img"])   # only the --img one
        with open(stream, "rb") as f:
            f.seek(1024 * 1024)
            self.assertEqual(f.read(40 * MB), self.img.read_bytes()[1024 * 1024:1024 * 1024 + 40 * MB])
        bad = self.tmp / "bad" / folder.name                       # a damaged chunk while streaming
        shutil.copytree(folder, bad)
        c = bad / m["chunks"][1]["name"]
        data = bytearray(c.read_bytes())
        data[50] ^= 1
        c.write_bytes(bytes(data))
        rc, out = run(bad / "restore.py", "restore", "--write", stream, "--allow-loop", stdin=stream + "\n")
        self.assertEqual(rc, 1, out)
        self.assertIn(m["chunks"][1]["name"], out)
        self.assertIn("only partly written", out)
        rc, out = run(folder / "restore.py", "restore")
        self.assertEqual(rc, 2, out)
        self.assertIn("give --img", out)
        v = subprocess.run(["sgdisk", "-v", big], capture_output=True, text=True)
        self.assertIn("No problems found", v.stdout)
        p = subprocess.run(["sgdisk", "-i", "1", big], capture_output=True, text=True).stdout
        self.assertIn("info_partition", p)
        with open(big, "rb") as f:                                 # after the partition table, the same bytes
            f.seek(1024 * 1024)
            self.assertEqual(f.read(40 * MB), self.img.read_bytes()[1024 * 1024:1024 * 1024 + 40 * MB])


if __name__ == "__main__":
    unittest.main()
