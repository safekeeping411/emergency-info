#!/usr/bin/env python3
"""archive_image.py: keep a finished drive image on an archive drive, in checked chunks (DEV 2026-12-15).

    python3 usb/archive_image.py pack IMAGE --to ARCHIVE_FOLDER     # compress, cut into chunks, check them
    python3 usb/archive_image.py verify --archive FOLDER [--full]  # check the chunks (later, after a copy)
    python3 usb/archive_image.py restore --archive FOLDER [--img OUT.img] [--write /dev/sdX]

pack reads a drive image made by make-stick.py (best: --practice --size standard, which fits any stick of the
profile's class), compresses it with zstd as one stream, and cuts the stream into chunks (4 GB by default:
under FAT32's file limit and most cloud upload limits). It writes them into a new folder
ARCHIVE_FOLDER/<profile>-<bytes>-<date>/ with:
  <profile>-<bytes>.img.zst.001, .002, ...
  MANIFEST.json   each chunk's size and SHA-256, the whole image's size and SHA-256, the profile, the sticks
                  it fits, the zstd and repository versions
  SHA256SUMS      the chunk checksums for  sha256sum -c SHA256SUMS
  restore.py      a copy of usb/restore_image.py: verify and restore with only this folder (no repository)
  probe_drive.py, write_image.py   copies from usb/: the fake-stick check restore --write runs before writing
  README.txt      what the folder is and how to restore it by hand
The folder is made as <name>.partial and renamed when every chunk has been read back and checked, so a pack
that stops half way is never taken for a finished one. Nothing is uploaded: sync the folder yourself.

pack refuses an image whose boot menu still loads the virtual machine's pretend WiFi chip (mac80211_hwsim, from
phase2/vm-test.sh --wifi before 2026-12-17): on a real laptop the hotspot went to that chip and phones saw no
network (DEV 2026-12-17). It names the command that takes the chip out.

pack refuses an image that a make-stick run is using (it takes the same run lock, so a run cannot start
while it packs) or that is attached as a loop device, and stops if the image changes while it reads it.

verify and restore are those of restore.py (usb/restore_image.py); see  python3 usb/restore_image.py --help.
Exit code: 0 done and checked, 1 failed (the message says what to do), 2 usage error or refused.
Standard library only; needs the zstd program.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import restore_image as ri  # noqa: E402  pylint: disable=wrong-import-position

REPO = HERE.parent
GB = 1000 ** 3
# The archive size per profile: a little under the smallest stick sold as that size, so an archived image fits
# any of them (DEV 2026-12-15). [GUESS: "64 GB" sticks are 61-64 GB, "128 GB" 123-128 GB, "512 GB" 480-512 GB, as
# usb/make-usb.sh notes; 240 GB and 940 GB follow the same 94%.] Each keeps its class's Phase 2 reserve
# (8 GB under 115 GB, 32 GB under 400 GB, else 64 GB). make-stick.py --practice --size standard uses these.
STANDARD_BYTES = {"usb64": 60 * GB, "usb128": 120 * GB, "usb256": 240 * GB, "usb512": 480 * GB,
                  "usb1tb": 940 * GB}
NOMINAL_GB = {"usb64": 64, "usb128": 128, "usb256": 256, "usb512": 512, "usb1tb": 1000}
DEFAULT_CHUNK = 4 * GB                 # under FAT32's 4 GiB file limit
DEFAULT_LEVEL = 3                      # zstd's default: fast; the content (ZIMs, maps, video) is compressed already


def retry_cmd():
    return shlex.join(["python3", str(Path(sys.argv[0]).resolve())] + sys.argv[1:])


def parse_size(text):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmgt]?)b?", text.strip().lower())
    if not m:
        raise argparse.ArgumentTypeError(f"{text}: give a size like 4G, 1G, 500M or a number of bytes")
    n = int(float(m.group(1)) * 1000 ** " kmgt".index(m.group(2) or " "))
    if n < 1000 ** 2:
        raise argparse.ArgumentTypeError(f"{text}: chunks must be at least 1M")
    return n


def guess_profile(img):
    m = re.fullmatch(r"(?:practice-(usb\w+)|(usb\w+)-\d+)\.img", img.name)
    prof = m and (m.group(1) or m.group(2))
    return prof if prof in STANDARD_BYTES else None


def fits_text(profile, size):
    std, nominal = STANDARD_BYTES[profile], NOMINAL_GB[profile]
    if size <= std:
        return f'fits any "{nominal} GB" stick or bigger (at most the {profile} standard size, {std:,} bytes)'
    return (f"fits only sticks of at least {size:,} bytes: some \"{nominal} GB\" sticks are smaller (make the "
            f"image with  make-stick.py --profile {profile} --practice --size standard  to fit them all)")


def take_lock(img):
    """The make-stick run lock of the output folder the image is in (<out>/images/ or <out>/work/make-stick/),
    so no make-stick run changes the image while it is packed. Returns the open fd, or None."""
    parent = img.parent
    out = parent.parent if parent.name == "images" else (
        parent.parent.parent if parent.name == "make-stick" and parent.parent.name == "work" else None)
    if out is None:
        return None
    path = out / "work" / "make-stick" / "run.lock"
    if not path.parent.is_dir():
        return None
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        who = os.pread(fd, 200, 0).decode("utf-8", "replace").strip() or "unknown"
        os.close(fd)
        raise ri.Problem(f"a make-stick run is using {out} ({who}), so {img.name} may still change. Wait until it "
                         f"has finished, then run again:  {retry_cmd()}", code=2) from None
    os.ftruncate(fd, 0)
    os.pwrite(fd, f"archive_image.py pack, process {os.getpid()}, started {time.strftime('%Y-%m-%d %H:%M')}\n"
              .encode(), 0)
    return fd


def loop_users(img):
    if not shutil.which("losetup"):
        return ""
    out = subprocess.run(["losetup", "-j", str(img)], capture_output=True, text=True, check=False).stdout
    return out.split(":", 1)[0].strip() if out.strip() else ""


def repo_version():
    try:
        return subprocess.run(["git", "-C", str(REPO), "describe", "--always", "--dirty"], capture_output=True,
                              text=True, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def zstd_version():
    return subprocess.run(["zstd", "--version"], capture_output=True, text=True, check=False).stdout.strip()


def compress_into_chunks(img, folder, base, chunk_size, level):
    """One pass: read the image (SHA-256, count of non-zero blocks), zstd it, cut the stream into chunks
    (SHA-256 each). Returns (image sha256, image bytes, data bytes, [chunk dicts])."""
    proc = subprocess.Popen(["zstd", f"-{level}", "-T0", "-q", "-c"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    result = {}

    def feed():
        h, size, data = hashlib.sha256(), 0, 0
        prog = ri.Progress("packing", img.stat().st_size)
        try:
            with open(img, "rb") as f:
                while True:
                    b = f.read(ri.BLOCK)
                    if not b:
                        break
                    h.update(b)
                    size += len(b)
                    if (b != ri.ZERO) if len(b) == ri.BLOCK else any(b):
                        data += len(b)
                    proc.stdin.write(b)
                    prog.add(len(b))
            result.update(sha=h.hexdigest(), size=size, data=data)
        except (BrokenPipeError, OSError) as e:
            result["error"] = e
        finally:
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass

    t = threading.Thread(target=feed, daemon=True)
    t.start()
    chunks, out, h, n = [], None, None, 0
    try:
        while True:
            b = proc.stdout.read(ri.BLOCK)
            if not b:
                break
            while b:
                if out is None:
                    name = f"{base}.zst.{len(chunks) + 1:03d}"
                    out, h, n = open(folder / name, "wb"), hashlib.sha256(), 0
                    chunks.append({"name": name})
                piece = b[:chunk_size - n]
                b = b[len(piece):]
                out.write(piece)
                h.update(piece)
                n += len(piece)
                if n == chunk_size:
                    close_chunk(out, chunks[-1], h, n)
                    out = None
        if out is not None:
            close_chunk(out, chunks[-1], h, n)
            out = None
    except OSError as e:
        proc.kill()
        raise ri.Problem(f"writing the chunks into {folder} failed: {e.strerror}"
                         + (" (the archive drive is full)" if e.errno == 28 else "")
                         + f". Delete {folder}, free space or pick another --to, then run again:  {retry_cmd()}") \
            from None
    finally:
        if out is not None:
            out.close()
        rc = proc.wait()
        t.join()
    if "error" in result:
        raise ri.Problem(f"reading {img} failed: {result['error']}. Check the disk it is on, then run again:  "
                         f"{retry_cmd()}")
    if rc != 0:
        raise ri.Problem(f"zstd stopped with exit code {rc} (its message is above). Run again:  {retry_cmd()}")
    return result["sha"], result["size"], result["data"], chunks


def close_chunk(f, entry, h, n):
    f.flush()
    os.fsync(f.fileno())
    try:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)   # the read-back then reads the disk
    except (AttributeError, OSError):
        pass
    f.close()
    entry.update(bytes=n, sha256=h.hexdigest())


README_TXT = """\
emergency-info drive image archive: {base}
==========================================

Profile {profile}, packed {packed}. The image is {size:,} bytes and {fits}.
It is one zstd stream, cut into {count} chunks ({compressed:,} bytes in all). MANIFEST.json has each
chunk's SHA-256 and the whole image's.

Copy or sync the whole folder. To check it later (needs Python 3):
    python3 restore.py verify            (every chunk; add --full to also check the unpacked image)

To make the .img again and write it to a USB stick (needs Python 3 and zstd; it prints the steps):
    python3 restore.py restore --img ~/{base}
    sudo python3 restore.py restore --write /dev/sdX     (Linux; straight onto the stick, no .img file;
                                                           asks you to type /dev/sdX)

The same by hand, without Python (Linux or Mac with zstd):
    sha256sum -c SHA256SUMS                          (Mac: shasum -a 256 -c SHA256SUMS; every line OK)
    cat {base}.zst.??? | zstd -d --sparse -o ~/{base}
    sha256sum ~/{base}                               (must print {sha})
Then write ~/{base} to a stick of at least {size:,} bytes, for example with balenaEtcher, or
    sudo dd if=$HOME/{base} of=/dev/sdX bs=4M conv=fsync oflag=direct status=progress
after finding the stick with  lsblk -d -o NAME,SIZE,TRAN,MODEL  (unplugged, then plugged in: the new line).
On a stick bigger than the image, then run  sudo sgdisk -e /dev/sdX  (moves the partition table's backup
copy to the stick's end).
"""


def boot_partition_offset(img):
    """Byte offset of GPT partition 2 when it is prepper_boot (a finished stick image), else None."""
    with open(img, "rb") as f:
        f.seek(512)
        hdr = f.read(92)
        if len(hdr) < 92 or hdr[:8] != b"EFI PART":
            return None
        entries_lba = int.from_bytes(hdr[72:80], "little")
        entry_size = int.from_bytes(hdr[84:88], "little")
        f.seek(entries_lba * 512 + entry_size)               # entry 2
        e = f.read(entry_size)
    if len(e) < 128:
        return None
    name = e[56:128].decode("utf-16-le", "replace").rstrip("\0")
    return int.from_bytes(e[32:40], "little") * 512 if name == "prepper_boot" else None


PRETEND_WIFI = "mac80211_hwsim"


def check_no_pretend_wifi(img):
    """Refuse an image whose boot menu loads the VM's pretend WiFi chip (DEV's real laptop 2026-12-17)."""
    off = boot_partition_offset(img)
    if off is None:
        return
    if not shutil.which("mtype"):
        print("WARNING: mtype (mtools) is not installed, so the boot menu was not checked for the virtual "
              "machine's pretend WiFi chip. Install it with  sudo apt install mtools.", file=sys.stderr)
        return
    r = subprocess.run(["mtype", "-i", f"{img}@@{off}", "::/boot/grub/grub.cfg"], capture_output=True, text=True,
                       env={**os.environ, "MTOOLS_SKIP_CHECK": "1"}, check=False)
    if r.returncode == 0 and PRETEND_WIFI in r.stdout:
        raise ri.Problem(f"{img.name}'s boot menu still loads the virtual machine's pretend WiFi chip "
                         f"({PRETEND_WIFI}, from a --boot or vm-test.sh --wifi run). A stick written from it makes "
                         "its hotspot on that pretend chip, so phones see no network. Take it out with  bash "
                         f"{shlex.quote(str(REPO / 'phase2' / 'vm-test.sh'))} --image {shlex.quote(str(img))} "
                         f"--remove-wifi  and run again:  {retry_cmd()}", code=2)


def pack(args):
    img = Path(os.path.expanduser(args.image)).resolve()
    if not img.is_file():
        raise ri.Problem(f"{img}: no such image file. make-stick.py keeps them in "
                         "$INFO_PREPPER_OUT/images/<profile>-<bytes>.img and "
                         "$INFO_PREPPER_OUT/work/make-stick/practice-<profile>.img (ls those folders).", code=2)
    profile = args.profile or guess_profile(img)
    if profile not in STANDARD_BYTES:
        raise ri.Problem(f"cannot tell the profile from the name {img.name}. Add --profile usb64|usb128|usb256|"
                         f"usb512|usb1tb and run again:  {retry_cmd()} --profile usb512", code=2)
    to = Path(os.path.expanduser(args.to)).resolve()
    if not to.is_dir():
        raise ri.Problem(f"{to}: no such folder (is the archive drive plugged in and mounted?). Make it with  "
                         f"mkdir -p {shlex.quote(str(to))}  and run again:  {retry_cmd()}", code=2)
    if not shutil.which("zstd"):
        raise ri.Problem("the zstd program is not installed. Install it with  sudo apt install zstd  (or bash "
                         f"setup-dev.sh --install), then run again:  {retry_cmd()}", code=2)
    lock = take_lock(img)
    try:
        dev = loop_users(img)
        if dev:
            raise ri.Problem(f"{img.name} is attached as {dev}, so something may still write to it. Detach it with  "
                             f"sudo losetup -d {dev}  when nothing uses it, then run again:  {retry_cmd()}", code=2)
        check_no_pretend_wifi(img)
        marker = img.with_suffix(".json")
        if not marker.exists():
            print(f"WARNING: {marker.name} is missing, so make-stick.py may not have finished this image. Pack it "
                  "only if its make-stick run passed step 9 (Check the image).", file=sys.stderr)
        before = img.stat()
        size = before.st_size
        base = f"{profile}-{size}.img"
        final = to / f"{profile}-{size}-{time.strftime('%Y%m%d-%H%M')}"
        work = final.with_name(final.name + ".partial")
        if final.exists() or work.exists():
            raise ri.Problem(f"{final.name} (or .partial) already exists in {to}. Wait a minute or delete it "
                             f"(rm -r {shlex.quote(str(work))}), then run again:  {retry_cmd()}", code=2)
        free, used = shutil.disk_usage(to).free, before.st_blocks * 512
        print(f"Packing {img} ({size:,} bytes, {ri.human(used)} on disk) for profile {profile}: it {fits_text(profile, size)}.")
        print(f"Into {final} (chunks of {args.chunk_size:,} bytes, zstd -{args.level}; "
              f"{ri.human(free)} free there; the chunks need at most about {ri.human(used)}).", flush=True)
        if size > STANDARD_BYTES[profile]:
            print(f"NOTE: this image {fits_text(profile, size)}.")
        work.mkdir()
        sha, isize, data, chunks = compress_into_chunks(img, work, base, args.chunk_size, args.level)
        after = img.stat()
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise ri.Problem(f"{img.name} changed while it was packed (a make-stick run, or a mount?). Delete "
                             f"{work}, make sure nothing uses the image, and run again:  {retry_cmd()}")
        m = {"format": ri.FORMAT, "profile": profile, "image_name": base, "image_bytes": isize, "image_sha256": sha,
             "data_bytes": data, "compressed_bytes": sum(c["bytes"] for c in chunks), "chunk_size": args.chunk_size,
             "compression": f"zstd -{args.level}", "zstd_version": zstd_version(),
             "standard_bytes": STANDARD_BYTES[profile], "fits": fits_text(profile, isize),
             "source": str(img), "repo_version": repo_version(), "packed": time.strftime("%Y-%m-%d %H:%M"),
             "chunks": chunks}
        (work / ri.MANIFEST).write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
        (work / "SHA256SUMS").write_text("".join(f"{c['sha256']}  {c['name']}\n" for c in chunks), encoding="utf-8")
        shutil.copyfile(HERE / "restore_image.py", work / "restore.py")
        for helper in ("probe_drive.py", "write_image.py"):         # restore --write's fake-stick check
            shutil.copyfile(HERE / helper, work / helper)
        (work / "README.txt").write_text(README_TXT.format(
            base=base, profile=profile, packed=m["packed"], size=isize, fits=m["fits"], count=len(chunks),
            compressed=m["compressed_bytes"], sha=sha), encoding="utf-8")
        if not args.no_check:
            print("Reading the chunks back to check them ...", flush=True)
            ri.verify_chunks(work, m)
        os.replace(work, final)
        print(f"\nDone: {final}\n  {len(chunks)} chunks, {ri.human(m['compressed_bytes'])} (the image is "
              f"{ri.human(isize)}, {ri.human(data)} of it data). Image SHA-256 {sha}.\n"
              f"  Sync or copy the whole folder. Check a copy with:  python3 {shlex.quote(str(final))}/restore.py "
              f"verify\n  Restore: python3 {shlex.quote(str(final))}/restore.py restore --img ~/{base}")
        return 0
    finally:
        if lock is not None:
            os.close(lock)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["verify"], ["restore"]):
        return ri.main(argv)
    ap = argparse.ArgumentParser(prog="archive_image.py", description="Keep finished drive images on an archive "
                                 "drive in checked chunks; check and restore them.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack", help="compress an image into checked chunks in a new archive folder")
    p.add_argument("image", help="the drive image, for example "
                   "$INFO_PREPPER_OUT/work/make-stick/practice-usb512.img")
    p.add_argument("--to", required=True, help="the folder on the archive drive (or a folder you sync); a new "
                   "<profile>-<bytes>-<date> folder is made in it")
    p.add_argument("--profile", choices=sorted(STANDARD_BYTES), help="the image's profile (default: from its name)")
    p.add_argument("--chunk-size", type=parse_size, default=DEFAULT_CHUNK, metavar="SIZE",
                   help="chunk size, decimal: 4G (default; under FAT32's file limit), 1G for slow links, or bytes")
    p.add_argument("--level", type=int, default=DEFAULT_LEVEL, choices=range(1, 20), metavar="1-19",
                   help=f"zstd level (default {DEFAULT_LEVEL}; higher is slower and only a little smaller)")
    p.add_argument("--no-check", action="store_true", help="do not read the chunks back after writing them")
    sub.add_parser("verify", help="check an archive folder's chunks (the same as its restore.py verify)", add_help=False)
    sub.add_parser("restore", help="unpack an archive folder into an .img (the same as its restore.py restore)",
                   add_help=False)
    args = ap.parse_args(argv)
    try:
        return pack(args)
    except ri.Problem as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        print(f"\nStopped. Delete the .partial folder it left, then run again:  {retry_cmd()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
