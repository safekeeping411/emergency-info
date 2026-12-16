#!/usr/bin/env python3
"""restore.py: check an archived emergency-info drive image and turn it back into an .img or a USB stick.

This script is saved in every archive folder that usb/archive_image.py pack makes (as restore.py), so a
restore needs only this folder, Python 3 and the zstd program: not the emergency-info repository.

    python3 restore.py verify                          # are all the chunks here and undamaged?
    python3 restore.py verify --full                   # also unpack in memory and check the whole image
    python3 restore.py restore --img ~/usb512.img      # check, join, unpack, check the image, print dd steps
    sudo python3 restore.py restore --write /dev/sdX   # check and unpack straight onto the stick (no .img file)
    sudo python3 restore.py restore --img ~/usb512.img --write /dev/sdX   # make the .img, then write it

The archive folder holds:
  <name>.img.zst.001, .002, ...  one zstd stream of the drive image, cut into chunks (4 GB by default)
  MANIFEST.json                  each chunk's size and SHA-256, and the whole image's size and SHA-256
  SHA256SUMS                     the chunk checksums in `sha256sum -c` form
  restore.py                     this script
  probe_drive.py, write_image.py the fake-stick check that --write runs first (from the repository's usb/)
  README.txt                     the same steps by hand, without Python

verify and restore look in the folder this script is in, unless --archive names another one.
Exit code: 0 done and checked, 1 a check failed or something went wrong (the message says what to do),
2 usage error or refused (for example, the stick is too small or is in use).
Standard library only (Linux, Mac; --write: Linux only).
"""
import argparse
import hashlib
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

MANIFEST = "MANIFEST.json"
FORMAT = 1
BLOCK = 4 * 1024 * 1024
ZERO = bytes(BLOCK)
GB = 1000 ** 3
BLKFLSBUF = 0x1261                     # ioctl: drop the drive's cached pages, so the read-back reads the stick
NO_SPARSE_FS = {"vfat", "msdos", "exfat", "fuseblk", "ntfs", "ntfs3"}   # a file there takes its full size


class Problem(Exception):
    """Something to stop for; the message names the cause and what to do. code: the exit code."""

    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def retry_cmd():
    """This command as typed, ready to paste again (the script by its full path)."""
    script = str(Path(sys.argv[0]).resolve())
    prefix = ["sudo"] if os.geteuid() == 0 and os.environ.get("SUDO_USER") else []
    return shlex.join(prefix + ["python3", script] + sys.argv[1:])


def human(n):
    return f"{n / GB:.1f} GB" if n >= GB else f"{n / 1e6:.1f} MB"


class Progress:
    """A progress line every 10 seconds: done, total, speed, time left."""

    def __init__(self, what, total):
        self.what, self.total, self.done = what, total, 0
        self.start = self.last = time.monotonic()

    def add(self, n):
        self.done += n
        now = time.monotonic()
        if now - self.last >= 10:
            self.last = now
            rate = self.done / max(now - self.start, 0.001)
            left = (self.total - self.done) / rate if rate and self.total else 0
            print(f"  {self.what}: {human(self.done)} of {human(self.total)} ({rate / 1e6:.0f} MB/s, about "
                  f"{left / 60:.0f} min left)", flush=True)


# ------------------------------------------------------------------------------------------------
# The archive folder

def load_manifest(folder):
    path = Path(folder) / MANIFEST
    if not path.is_file():
        raise Problem(f"{folder} has no {MANIFEST}, so it is not a finished archive folder from "
                      "usb/archive_image.py pack (a folder ending in .partial is a pack that did not finish). "
                      f"Copy the whole archive folder again, or give the right one:  {retry_cmd()} "
                      "(with --archive FOLDER)", code=2)
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Problem(f"{path} cannot be read ({e}). Copy it again from the archive drive, then run again:  "
                      f"{retry_cmd()}") from None
    if m.get("format") != FORMAT:
        raise Problem(f"{path} is archive format {m.get('format')}, and this restore.py reads format {FORMAT}. "
                      "Use the restore.py saved in the same archive folder.", code=2)
    return m


def check_present(folder, m):
    """Every chunk is there with the right size (fast: no reading). Names every one that is not."""
    bad = []
    for c in m["chunks"]:
        p = Path(folder) / c["name"]
        if not p.is_file():
            bad.append(f"{c['name']}: missing")
        elif p.stat().st_size != c["bytes"]:
            bad.append(f"{c['name']}: {p.stat().st_size:,} bytes, should be {c['bytes']:,} (copy cut short?)")
    if bad:
        raise Problem(f"{len(bad)} of {len(m['chunks'])} chunks in {folder} are not complete:\n  "
                      + "\n  ".join(bad) + "\nCopy these again from the archive drive (or let the sync finish), "
                      f"then run again:  {retry_cmd()}")


def need_zstd():
    if not shutil.which("zstd"):
        raise Problem("the zstd program is not installed (it unpacks the chunks). Install it: "
                      "sudo apt install zstd (Debian, Ubuntu, Mint) or brew install zstd (Mac), then run again:  "
                      f"{retry_cmd()}")


def sha256_file(path, progress=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(BLOCK)
            if not b:
                return h.hexdigest()
            h.update(b)
            if progress:
                progress.add(len(b))


def verify_chunks(folder, m):
    """Reads every chunk and checks its SHA-256. Names every damaged one."""
    check_present(folder, m)
    prog = Progress("checking chunks", m["compressed_bytes"])
    bad = [c["name"] for c in m["chunks"] if sha256_file(Path(folder) / c["name"], prog) != c["sha256"]]
    if bad:
        raise Problem(f"{len(bad)} of {len(m['chunks'])} chunks are damaged (their SHA-256 does not match "
                      f"{MANIFEST}): {', '.join(bad)}. Copy these again from the archive drive, then run again:  "
                      f"{retry_cmd()}")
    print(f"All {len(m['chunks'])} chunks are complete and undamaged ({human(m['compressed_bytes'])}).")


def unpack(folder, m, sink):
    """Streams the chunks through zstd -d, checking each chunk's SHA-256 on the way; sink(block) gets the image
    in order. Returns the image's SHA-256 and size. Stops at the first damaged chunk."""
    need_zstd()
    check_present(folder, m)
    proc = subprocess.Popen(["zstd", "-d", "-q", "-c"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    bad = []

    def feed():
        try:
            for c in m["chunks"]:
                h = hashlib.sha256()
                with open(Path(folder) / c["name"], "rb") as f:
                    while True:
                        b = f.read(BLOCK)
                        if not b:
                            break
                        h.update(b)
                        proc.stdin.write(b)
                if h.hexdigest() != c["sha256"]:
                    bad.append(c["name"])
                    break
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass

    t = threading.Thread(target=feed, daemon=True)
    t.start()
    h, size = hashlib.sha256(), 0
    prog = Progress("unpacking", m["image_bytes"])
    try:
        while True:
            b = proc.stdout.read(BLOCK)
            if not b:
                break
            if bad:
                break
            h.update(b)
            size += len(b)
            sink(b)
            prog.add(len(b))
    finally:
        if bad:
            proc.kill()
        proc.stdout.close()
        rc = proc.wait()
        t.join()
    if bad:
        raise Problem(f"chunk {bad[0]} is damaged (its SHA-256 does not match {MANIFEST}). Copy it again from the "
                      f"archive drive (python3 restore.py verify names every damaged chunk), then run again:  "
                      f"{retry_cmd()}")
    if rc != 0:
        raise Problem(f"zstd stopped with exit code {rc} while unpacking (its message is above). The chunks "
                      f"matched {MANIFEST}, so the archive was damaged before it was packed, or zstd is too old "
                      f"(zstd --version; 1.4 or newer works). Run again after updating zstd:  {retry_cmd()}")
    return h.hexdigest(), size


def check_image_hash(m, digest, size, what):
    if size != m["image_bytes"] or digest != m["image_sha256"]:
        raise Problem(f"{what} does not match {MANIFEST}: {size:,} bytes, SHA-256 {digest}; it should be "
                      f"{m['image_bytes']:,} bytes, SHA-256 {m['image_sha256']}. Check the chunks with  "
                      f"python3 restore.py verify  and run again:  {retry_cmd()}")


# ------------------------------------------------------------------------------------------------
# The .img file

def fs_type(folder):
    try:
        out = subprocess.run(["findmnt", "-no", "FSTYPE", "--target", str(folder)], capture_output=True,
                             text=True, check=False).stdout.strip()
        return out.splitlines()[0] if out else ""
    except OSError:
        return ""


def check_room(img, m):
    folder = img.parent
    if not folder.is_dir():
        raise Problem(f"the folder {folder} does not exist. Make it (mkdir -p {shlex.quote(str(folder))}) or pick "
                      f"another --img, then run again:  {retry_cmd()}", code=2)
    fs = fs_type(folder)
    if fs in ("vfat", "msdos") and m["image_bytes"] >= 4 * 1024 ** 3:
        raise Problem(f"{folder} is on a FAT32 disk, which cannot hold a file over 4 GiB, and the image is "
                      f"{human(m['image_bytes'])}. Pick a folder on a Linux disk (ext4) for --img, then run again.",
                      code=2)
    need = m["image_bytes"] if fs in NO_SPARSE_FS else m.get("data_bytes", m["image_bytes"])
    free = shutil.disk_usage(folder).free
    if free < need + 100 * 1024 ** 2:
        why = (f"on {fs} the image file takes its full size" if fs in NO_SPARSE_FS
               else "the image is a sparse file: empty space in it takes no disk space")
        raise Problem(f"not enough free space in {folder}: {human(free)} free, the image needs {human(need)} "
                      f"({why}). Free some space or pick a folder on another disk for --img, then run again.",
                      code=2)


def write_sparse(folder, img, m):
    """Unpacks into img (all-zero blocks become holes), checks the SHA-256, then renames it into place."""
    tmp = img.with_name(img.name + ".partial")
    with open(tmp, "wb") as f:
        def sink(b):
            if (b == ZERO) if len(b) == BLOCK else not any(b):
                f.seek(len(b), os.SEEK_CUR)
            else:
                f.write(b)
        try:
            digest, size = unpack(folder, m, sink)
            f.truncate(size)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        check_image_hash(m, digest, size, f"the unpacked image {tmp}")
    except Problem:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, img)
    print(f"Image restored and checked (SHA-256 matches {MANIFEST}): {img} ({m['image_bytes']:,} bytes)")


def restore_img(folder, m, img):
    if img.exists():
        if img.stat().st_size != m["image_bytes"]:
            raise Problem(f"{img} already exists and is not this image ({img.stat().st_size:,} bytes, the image "
                          f"is {m['image_bytes']:,}). Delete it (rm {shlex.quote(str(img))}) or pick another --img, "
                          f"then run again:  {retry_cmd()}", code=2)
        print(f"{img} already exists; checking that it is this image (reads it once) ...", flush=True)
        check_image_hash(m, sha256_file(img, Progress("checking", m["image_bytes"])), m["image_bytes"],
                         str(img))
        print(f"It is (SHA-256 matches {MANIFEST}); not unpacked again.")
        return
    check_room(img, m)
    print(f"Unpacking {len(m['chunks'])} chunks into {img} (each chunk and the whole image are checked) ...",
          flush=True)
    write_sparse(folder, img, m)


def instructions(img, m):
    size = m["image_bytes"]
    q = shlex.quote(str(img))
    print(f"""
How to put this image on a USB stick (it erases the stick):
  The stick must be at least {size:,} bytes ({human(size)}): this image {m.get('fits', 'needs one that big')}.

  1. Unplug the stick, then list the drives:      lsblk -d -o NAME,SIZE,TRAN,MODEL,SERIAL
  2. Plug the stick in and list them again. The new line is the stick (TRAN usb, the size on its label).
     Its name is /dev/ plus NAME, for example /dev/sdb. Never pick a drive that was there before you
     plugged the stick in: that is a disk of this computer.
  3. Check its size in bytes is at least {size}:   lsblk -bdno SIZE /dev/sdX
  4. Unmount anything the computer opened on it:   sudo umount /dev/sdX?*   ("not mounted" is fine)
  5. Write the image (about an hour for 250 GB):
       sudo dd if={q} of=/dev/sdX bs=4M conv=fsync oflag=direct status=progress
  6. Check the stick holds exactly the image (prints SAME when it does; reads the whole stick):
       sudo cmp -n {size} {q} /dev/sdX && echo SAME
  7. Only if the stick is bigger than the image, move the partition table's backup copy to the stick's end
     (else some tools warn about it; after this, step 6 no longer prints SAME):   sudo sgdisk -e /dev/sdX

  Or let this script do steps 5 to 7 after step 4 (it refuses a drive that is not USB, is too small
  or is in use, and asks you to type the name):
       sudo python3 {shlex.quote(str(Path(sys.argv[0]).resolve()))} restore --img {q} --write /dev/sdX
  (Next time, leave out --img: --write alone unpacks the chunks straight onto the stick, no .img file.)

  On Windows or a Mac: write the .img with balenaEtcher (etcher.balena.io), or Rufus on Windows in "DD
  image" mode. They show the stick's name and size; pick the USB stick.""")


# ------------------------------------------------------------------------------------------------
# Writing to a stick (Linux)

def sysfs_disk(dev):
    """(name, /sys/block/<name>) for a whole disk; Problem for anything else."""
    try:
        st = os.stat(dev)
    except OSError as e:
        raise Problem(f"{dev}: {e.strerror}. Find the stick's name with  lsblk -d -o NAME,SIZE,TRAN,MODEL  "
                      f"and run again with it:  {retry_cmd()}", code=2) from None
    if not stat.S_ISBLK(st.st_mode):
        raise Problem(f"{dev} is not a drive (a block device). Give the stick's name, like /dev/sdb.", code=2)
    name = os.path.basename(os.path.realpath(dev))
    sysdir = Path("/sys/block") / name
    if not sysdir.exists():
        raise Problem(f"{dev} is a partition, not a whole drive. Give the drive, for example /dev/sdb, not "
                      "/dev/sdb1.", code=2)
    return name, sysdir


def in_use(name, sysdir):
    """Why the drive is in use, or ''."""
    parts = {name} | {p.name for p in sysdir.iterdir() if p.name.startswith(name)}
    with open("/proc/mounts", encoding="utf-8") as f:
        for line in f:
            src, mnt = line.split()[:2]
            if src.startswith("/dev/") and os.path.basename(os.path.realpath(src)) in parts:
                return f"{src} is mounted on {mnt}"
    for p in [sysdir] + [sysdir / n for n in parts - {name}]:
        holders = p / "holders"
        if holders.is_dir() and any(holders.iterdir()):
            return f"{p.name} is in use by {', '.join(h.name for h in holders.iterdir())}"
    return ""


def check_drive(m, dev, allow_loop):
    """Refusals before anything is unpacked or written. Returns (name, sysdir, size)."""
    if sys.platform != "linux":
        raise Problem("--write works on Linux only. On a Mac or Windows, write the .img with balenaEtcher.", code=2)
    name, sysdir = sysfs_disk(dev)
    size = int((sysdir / "size").read_text()) * 512
    removable = (sysdir / "removable").read_text().strip() == "1" if (sysdir / "removable").exists() else False
    usb = "/usb" in os.path.realpath(sysdir)
    if name.startswith("loop"):
        if not allow_loop:
            raise Problem(f"{dev} is a loop device; only --allow-loop (tests) writes to one.", code=2)
    elif not (usb or removable):
        raise Problem(f"{dev} is not a USB or removable drive, so it is probably a disk of this computer. "
                      "Find the stick with  lsblk -d -o NAME,SIZE,TRAN,MODEL  (TRAN usb).", code=2)
    if size < m["image_bytes"]:
        raise Problem(f"{dev} is {size:,} bytes, smaller than the image ({m['image_bytes']:,} bytes), so nothing "
                      f"was written. Use a bigger stick; this image {m.get('fits', 'needs one at least that big')}.",
                      code=2)
    why = in_use(name, sysdir)
    if why:
        raise Problem(f"{dev} is in use: {why}. Unmount it (sudo umount /dev/{name}?*) or close what uses it, "
                      f"then run again:  {retry_cmd()}", code=2)
    if os.geteuid() != 0:
        raise Problem(f"writing to {dev} needs root. Run again with sudo:  sudo {retry_cmd()}", code=2)
    return name, sysdir, size


def confirm_drive(m, dev, allow_loop):
    """--write, before the long unpack: the refusals, the typed device path, then the fake-stick check."""
    _name, sysdir, size = check_drive(m, dev, allow_loop)
    model = " ".join((sysdir / "device" / f).read_text().strip() for f in ("vendor", "model")
                     if (sysdir / "device" / f).exists())
    print(f"\nThis ERASES {dev} ({size:,} bytes, {human(size)}, {model or 'unknown model'}) and writes "
          f"{m['image_name']} ({m['image_bytes']:,} bytes) to it.")
    answer = input(f"Type {dev} to go on, anything else to stop: ").strip()
    if answer != dev:
        raise Problem("Stopped; nothing was written.", code=2)
    probe_drive(dev, allow_loop)


def probe_drive(dev, allow_loop):
    """The fake-stick check (probe_drive.py, saved in the archive folder by pack; PR 13): about 30 spots of 1 MiB
    are written, read back and put back, so a stick smaller than it says is refused in seconds, not after hours
    of writing. Without the file (an older archive) the read-back after the write still catches it."""
    probe = Path(__file__).resolve().parent / "probe_drive.py"
    if not probe.is_file() or not (probe.parent / "write_image.py").is_file():
        print(f"(No probe_drive.py next to this script, so the quick fake-stick check is skipped; the read-back "
              "after writing still checks every byte.)")
        return
    print(f"Checking that {dev} really holds what it says (a few seconds; what is on it now is put back):",
          flush=True)
    rc = subprocess.run([sys.executable, str(probe), "--yes", *(["--allow-loop"] if allow_loop else []), dev],
                        input=dev + "\n", text=True, check=False).returncode
    if rc == 1:
        raise Problem(f"{dev} did not keep what was written to it: it is fake (smaller than it says) or damaged; "
                      "the lines above say where. Do not use it. Nothing was unpacked or written. Plug in another "
                      f"stick and run again with its name:  {retry_cmd()}")
    if rc != 0:
        raise Problem(f"the fake-stick check could not test {dev} (exit code {rc}); the lines above say why. "
                      f"Nothing was written. Fix that and run again:  {retry_cmd()}", code=2)


def write_drive(img, m, dev, allow_loop, folder=None):
    """After confirm_drive: write every byte, read the image area back, move the backup GPT on a bigger stick.
    img None (--write without --img; DEV 2026-12-16): the chunks are unpacked straight onto the stick, each chunk
    and the whole image checked on the way, with no .img file in between."""
    name, _sysdir, size = check_drive(m, dev, allow_loop)
    try:
        fd = os.open(dev, os.O_WRONLY | os.O_EXCL)
    except OSError as e:
        raise Problem(f"{dev} cannot be opened for writing ({e.strerror}): something uses it. Unmount it and "
                      f"run again:  {retry_cmd()}", code=2) from None
    prog = Progress("writing", m["image_bytes"])
    try:
        if img is None:
            print(f"Unpacking {len(m['chunks'])} chunks straight onto {dev} (each chunk is checked on the way) ...",
                  flush=True)

            def sink(b):
                os.write(fd, b)
                prog.done += len(b)          # unpack() prints the progress
            try:
                digest, got = unpack(folder, m, sink)
                check_image_hash(m, digest, got, "the unpacked image")
            except Problem as e:
                raise Problem(f"{e}\n{dev} is only partly written now, so it will not boot until a run like this "
                              "one finishes.") from None
        else:
            with open(img, "rb") as f:
                while True:
                    b = f.read(BLOCK)
                    if not b:
                        break
                    os.write(fd, b)
                    prog.add(len(b))
        print("  waiting for the stick to finish writing ...", flush=True)
        os.fsync(fd)
    except OSError as e:
        raise Problem(f"writing to {dev} failed after {human(prog.done)}: {e.strerror}. The stick may be "
                      f"damaged or was unplugged. Plug it in again (or try another stick) and run again:  "
                      f"{retry_cmd()}") from None
    finally:
        os.close(fd)
    print("Reading the stick back to check it ...", flush=True)
    fd = os.open(dev, os.O_RDONLY)
    try:
        try:
            import fcntl  # pylint: disable=import-outside-toplevel
            fcntl.ioctl(fd, BLKFLSBUF, 0)
        except OSError:
            pass
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        h, left, prog = hashlib.sha256(), m["image_bytes"], Progress("reading back", m["image_bytes"])
        while left:
            b = os.read(fd, min(BLOCK, left))
            if not b:
                break
            h.update(b)
            left -= len(b)
            prog.add(len(b))
    finally:
        os.close(fd)
    if left or h.hexdigest() != m["image_sha256"]:
        raise Problem(f"the stick {dev} does not give back what was written (SHA-256 differs). It is damaged "
                      "or fake (smaller than it says). Use another stick:  " + retry_cmd())
    print(f"The stick holds exactly the image (SHA-256 matches {MANIFEST}).")
    if size > m["image_bytes"]:
        if shutil.which("sgdisk"):
            subprocess.run(["sgdisk", "-e", dev], check=False)
            print("Moved the partition table's backup copy to the stick's end (sgdisk -e).")
        else:
            print(f"The stick is bigger than the image; when gdisk is installed, run  sudo sgdisk -e {dev}  "
                  "(moves the partition table's backup copy to its end; the stick works without it).")
    print(f"Done. Unplug {dev}; it boots like the stick it was made from.")


# ------------------------------------------------------------------------------------------------

def default_folder():
    return str(Path(__file__).resolve().parent)


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="restore.py", description="Check and restore an archived emergency-info "
                                 "drive image.", formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="check every chunk against MANIFEST.json")
    v.add_argument("--archive", default=default_folder(), help="the archive folder (default: this script's)")
    v.add_argument("--full", action="store_true", help="also unpack the chunks (to nowhere) and check the whole "
                   "image's SHA-256; writes nothing")
    r = sub.add_parser("restore", help="check, join and unpack the chunks into an .img, check it, and print how "
                       "to write it to a stick (or write it with --write)")
    r.add_argument("--archive", default=default_folder(), help="the archive folder (default: this script's)")
    r.add_argument("--img", help="the .img file to make (on a Linux disk: it is sparse). If it exists and is this "
                   "image, it is checked and used. Leave it out with --write to unpack straight onto the stick "
                   "(no file in between)")
    r.add_argument("--write", metavar="/dev/sdX", help="then write it to this USB stick (Linux, root; you type "
                   "the name to confirm), read it back and check it")
    r.add_argument("--allow-loop", action="store_true", help="allow a loop device for --write (tests)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])
    try:
        folder = Path(args.archive).resolve()
        m = load_manifest(folder)
        print(f"Archive {folder.name}: profile {m['profile']}, image {m['image_name']} ({m['image_bytes']:,} "
              f"bytes), {len(m['chunks'])} chunks, packed {m['packed']}.")
        if args.cmd == "verify":
            if args.full:
                digest, size = unpack(folder, m, lambda b: None)
                check_image_hash(m, digest, size, "the unpacked image")
                print(f"All {len(m['chunks'])} chunks are undamaged and unpack to the image (SHA-256 matches).")
            else:
                verify_chunks(folder, m)
            return 0
        if not args.img and not args.write:
            raise Problem("give --img OUT.img (make the image file) or --write /dev/sdX (unpack straight onto "
                          "a stick), or both.", code=2)
        if args.write:
            if not args.img:
                need_zstd()
                check_present(folder, m)
            confirm_drive(m, args.write, args.allow_loop)    # refusals, typed name, fake check: before the unpack
        if not args.img:
            write_drive(None, m, args.write, args.allow_loop, folder=folder)
            return 0
        img = Path(os.path.expanduser(args.img)).resolve()
        restore_img(folder, m, img)
        if args.write:
            write_drive(img, m, args.write, args.allow_loop)
        else:
            instructions(img, m)
        return 0
    except Problem as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        print(f"\nStopped. Run again to start over:  {retry_cmd()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
