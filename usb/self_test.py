#!/usr/bin/env python3
"""Self-test for a finished emergency-info USB drive (Phase 1). Read-only.

Checks a mounted drive (or any folder) and prints PASS, WARN, FAIL or SKIP for each check, in plain words,
then one overall result. It never writes to the drive: it only reads the partition table through
lsblk/blkid/sysfs and reads files.

Checks:
  1. Drive layout   GPT partition table, partition 1 named info_partition, exFAT, drive label EMERGENCY,
                    at least 32 GB (decimal) after info_partition kept for Phase 2
                    (8 GB on a drive under 115 GB, the usb64 profile; 64 GB on a drive of 400 GB
                    and up, the usb512 profile)
  2. Folders        00-apps/ and 01-medical/ .. 05-wikipedia/ (from content/manifest.yaml)
  3. START-HERE.pdf and PROFILES.pdf at the top of the drive, and they open as PDFs
     PERMISSIONS.txt at the top of the drive (stage.py link writes it), and it is the permissions list
  4. Checksums      every file in CHECKSUMS.sha256 is there and matches (slow: reads every byte)
                    (with --only-copied LOG: all there, but only the files the rsync log lists are read)
  5. Same as staging (only with --staging) the drive's CHECKSUMS.sha256 equals the staging copy's
  6. Free space     at least 10% of the drive free (less is a WARN; DEV confirmed 2026-12-02)

Exit code: 0 when nothing FAILed (WARN and SKIP are allowed), 1 when any check FAILed, 2 for usage errors.

Examples:
  python3 usb/self_test.py /media/$USER/EMERGENCY
  python3 usb/self_test.py --staging ~/info-build/staging/usb128 /media/$USER/EMERGENCY
  python3 usb/self_test.py --quick /media/$USER/EMERGENCY        # skip the slow checksum check
  python3 usb/self_test.py --image drive.img /mnt/p1             # layout read from a drive image file
"""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True       # keep the repo clean; never relevant to the drive itself
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
import stage  # noqa: E402  pylint: disable=wrong-import-position

GB = stage.GB
PART_NAME = "info_partition"         # GPT partition name, as in usb/make-usb.sh
LABEL = stage.DRIVE_LABEL            # exFAT drive label, as LABEL in usb/make-usb.sh
START_HERE = "START-HERE.pdf"
PROFILES = "PROFILES.pdf"                  # every drive size compared (usb/build_profiles.py)
FREE_MIN = 0.10                      # keep about 10% free; below is a WARN (DEV confirmed 2026-12-02)

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"


class Report:
    def __init__(self):
        self.results = []

    def add(self, status, title, detail="", fix=""):
        self.results.append((status, title))
        print(f"{status}  {title}")
        for line in detail.splitlines():
            print(f"      {line}")
        if fix and status in (FAIL, WARN):
            print(f"      What to do: {fix}")
        print(flush=True)

    def failed(self):
        return any(s == FAIL for s, _ in self.results)


def run(cmd):
    """Run a read-only command; return stdout, or None if it is missing or fails."""
    if not shutil.which(cmd[0]):
        return None
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout if res.returncode == 0 else None


# ------------------------------------------------------------------------------------------------
# 1. Drive layout


def device_props(dev):
    """TYPE, FSTYPE, LABEL, PARTLABEL, PTTYPE of a block device. lsblk works without root but reads udev's
    copy, which can be out of date right after a drive is re-partitioned (seen in CI on a reused loop
    device, 2026-12-03); blkid -p reads the device itself (needs root), so its answers win when it has them."""
    props = {}
    out = run(["lsblk", "-J", "-d", "-o", "TYPE,FSTYPE,LABEL,PARTLABEL,PTTYPE", dev])
    if out:
        with_values = json.loads(out).get("blockdevices", [{}])[0]
        props = {k.upper(): v for k, v in with_values.items() if v}
    out = run(["blkid", "-p", "-o", "export", dev])
    if out:
        raw = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        direct = {"FSTYPE": raw.get("TYPE"), "LABEL": raw.get("LABEL"), "PARTLABEL": raw.get("PART_ENTRY_NAME"),
                  "PTTYPE": raw.get("PTTYPE") or raw.get("PART_ENTRY_SCHEME")}
        props.update({k: v for k, v in direct.items() if v})
    return {k: v for k, v in props.items() if v}


def sysfs(name):
    return Path("/sys/class/block") / name


def read_int(path):
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def find_partition(dev):
    """Given a whole drive or a partition, return (partition path, disk name) or raise ValueError."""
    real = os.path.realpath(dev)
    name = os.path.basename(real)
    if not sysfs(name).exists():
        raise ValueError(f"{dev} is not a block device this computer knows about.")
    if (sysfs(name) / "partition").exists():
        return real, os.path.basename(os.path.dirname(os.path.realpath(sysfs(name))))
    parts = sorted((p for p in Path(os.path.realpath(sysfs(name))).iterdir() if (p / "partition").exists()),
                   key=lambda p: read_int(p / "partition") or 0)
    if not parts:
        raise ValueError(f"{dev} has no partitions.")
    for p in parts:
        if device_props(f"/dev/{p.name}").get("PARTLABEL") == PART_NAME:
            return f"/dev/{p.name}", name
    return f"/dev/{parts[0].name}", name


def mounted_device(path):
    """The /dev/... device mounted exactly at path, or None if path is not a mount point."""
    out = run(["findmnt", "-n", "-o", "SOURCE", "--mountpoint", str(path)])
    src = (out or "").strip().split("[")[0]
    return src if src.startswith("/dev/") else None


def image_layout(img):
    """The drive layout of a drive image file (rootless build: no loop device, no root), read with sgdisk
    and blkid -O. Returns (part, disk, props, number, start, size, disk_size, others) as check_layout uses
    them (sectors of 512 bytes), or raises ValueError."""
    img = os.path.realpath(img)
    try:
        st = os.stat(img)
    except OSError as e:
        raise ValueError(f"{img}: {e.strerror}.") from None
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISBLK(st.st_mode)):
        raise ValueError(f"{img} is not a drive image file or a drive.")
    table = run(["sgdisk", "-p", img]) or ""
    numbers = [int(m.group(1)) for m in re.finditer(r"(?m)^ +(\d+) ", table)]
    props = {}
    pt = run(["blkid", "-p", "-o", "value", "-s", "PTTYPE", img])
    if pt and pt.strip():
        props["PTTYPE"] = pt.strip()
    if not numbers:
        raise ValueError(f"{img} has no GPT partitions (partition table: {props.get('PTTYPE', 'none')}). "
                         "Make it with usb/make-usb.sh --image.")
    number = numbers[0]
    info = run(["sgdisk", "-i", str(number), img]) or ""
    first = re.search(r"(?m)^First sector: (\d+)", info)
    last = re.search(r"(?m)^Last sector: (\d+)", info)
    name = re.search(r"(?m)^Partition name: '(.*)'$", info)
    if name:
        props["PARTLABEL"] = name.group(1)
    start = int(first.group(1)) if first else None
    size = int(last.group(1)) - start + 1 if first and last else None
    if start is not None:
        out = run(["blkid", "-p", "-O", str(start * 512), "-o", "export", img])
        raw = dict(line.split("=", 1) for line in (out or "").splitlines() if "=" in line)
        props.update({k: v for k, v in (("FSTYPE", raw.get("TYPE")), ("LABEL", raw.get("LABEL"))) if v})
    others = [f"partition {n}" for n in numbers if n != number]
    return f"{img} (partition {number})", img, props, number, start, size, disk_bytes(img) // 512, others


def disk_bytes(path):
    """Size of a drive image file, or of a drive (make-stick.py --container step 11 reads the drive itself,
    read-only, in the builder container): seeking to the end works for both, without root."""
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.lseek(fd, 0, os.SEEK_END)
    finally:
        os.close(fd)


def check_layout(report, path, device, image=None):
    title = "Drive layout"
    if image is not None:
        try:
            part, disk, props, number, start, size, disk_size, later = image_layout(image)
        except ValueError as e:
            report.add(FAIL, f"{title}: cannot read the image", str(e), "Check the --image path.")
            return
        layout_result(report, title, part, disk, props, number, start, size, disk_size, later)
        return
    if device is None:
        device = mounted_device(path)
        if device is None:
            report.add(SKIP, f"{title}: not checked",
                       f"{path} is a folder, not a mounted drive, so there is no partition table to check.")
            return
    try:
        part, disk = find_partition(device)
    except ValueError as e:
        report.add(FAIL, f"{title}: cannot read the drive", str(e),
                   "Make sure the USB drive is plugged in, then run the self-test again.")
        return

    props = device_props(part)
    pname = os.path.basename(part)
    number = read_int(sysfs(pname) / "partition")
    start = read_int(sysfs(pname) / "start")
    size = read_int(sysfs(pname) / "size")
    disk_size = read_int(sysfs(disk) / "size")
    later = [p.name for p in Path(os.path.realpath(sysfs(disk))).iterdir()
             if (p / "partition").exists() and p.name != pname]
    layout_result(report, title, part, f"/dev/{disk}", props, number, start, size, disk_size, later)


def layout_result(report, title, part, where, props, number, start, size, disk_size, later):
    """Judge a layout read from a drive (sysfs, blkid) or an image file (sgdisk, blkid -O); 512-byte sectors."""
    problems, unknown = [], []

    want = {"PTTYPE": ("partition table", "gpt", "GPT"), "PARTLABEL": ("partition name", PART_NAME, PART_NAME),
            "FSTYPE": ("file system", "exfat", "exFAT"), "LABEL": ("drive label", LABEL, LABEL)}
    for key, (what, expected, shown) in want.items():
        got = props.get(key)
        if got is None:
            unknown.append(what)
        elif (got.lower() != expected.lower()) if key in ("PTTYPE", "FSTYPE") else (got != expected):
            problems.append(f"The {what} is '{got}', but it should be {shown}.")
    if number is not None and number != 1:
        problems.append(f"info_partition is partition {number}, but it should be partition 1.")

    tail = None
    if None not in (start, size, disk_size):
        tail = (disk_size - start - size) * 512             # sysfs counts 512-byte sectors
        need = stage.phase2_reserve_gb(disk_size * 512 // GB)     # 8, 32 or 64, as in usb/make-usb.sh
        if tail < need * GB:
            problems.append(f"Only {stage.gb(tail)} is left after info_partition; Phase 2 needs {need} GB.")
    else:
        unknown.append("free space at the end")

    found = (f"Device {part} on {where}: partition table {props.get('PTTYPE', '?')}, "
             f"name {props.get('PARTLABEL', '?')}, {props.get('FSTYPE', '?')}, label {props.get('LABEL', '?')}"
             + (f", {stage.gb(tail)} after it for Phase 2" if tail is not None else ""))
    if later:
        found += f"\nOther partitions: {', '.join(sorted(later))} (expected once Phase 2 is installed)"
    if problems:
        report.add(FAIL, f"{title}: wrong", "\n".join(problems + [found]),
                   "Re-make the drive with usb/make-usb.sh and copy the files again (see usb/README.md).")
    elif unknown:
        report.add(WARN, f"{title}: could not read everything", f"Could not read: {', '.join(unknown)}.\n{found}",
                   "Run the self-test again with sudo to read the drive directly.")
    else:
        report.add(PASS, f"{title}: GPT, {PART_NAME}, exFAT, label {LABEL}, "
                         f"{stage.gb(tail)} kept for Phase 2", found)


# ------------------------------------------------------------------------------------------------
# 2-6. Files


def expected_folders(manifest):
    data = stage.load_manifest(manifest)
    return [str(f).rstrip("/") for f in (data.get("folders") or {}).values()]


def check_folders(report, root, manifest):
    folders = expected_folders(manifest)
    missing = [f for f in folders if not (root / f).is_dir()]
    empty = [f for f in folders if (root / f).is_dir() and not any((root / f).iterdir())]
    if missing:
        report.add(FAIL, f"Folders: {len(missing)} missing", "Missing: " + ", ".join(missing),
                   "Copy the staging folder to the drive again (rsync, see usb/README.md).")
    elif empty:
        report.add(WARN, f"Folders: all {len(folders)} there, {len(empty)} empty", "Empty: " + ", ".join(empty),
                   "Check that the content for these folders was downloaded and copied.")
    else:
        report.add(PASS, f"Folders: all {len(folders)} there", ", ".join(folders))


def check_start_here(report, root, name=START_HERE, src="usb/start-here/" + START_HERE):
    """A guide PDF at the top of the drive (START-HERE.pdf; PROFILES.pdf since 2026-12-09) that opens."""
    pdf = root / name
    if not pdf.is_file():
        report.add(FAIL, f"{name}: missing", f"There is no {name} at the top of the drive.",
                   f"Copy {src} to the top of the staging folder (stage.py link) and copy it to the drive.")
        return
    size = pdf.stat().st_size
    with open(pdf, "rb") as f:
        head = f.read(8)
        f.seek(max(0, size - 1024))
        end = f.read()
    if not head.startswith(b"%PDF-") or b"%%EOF" not in end:
        report.add(FAIL, f"{name}: damaged", "The file does not look like a complete PDF.",
                   f"Copy {src} to the drive again.")
        return
    info = run(["pdfinfo", str(pdf)])
    if info is None and shutil.which("pdfinfo"):
        report.add(FAIL, f"{name}: does not open", "pdfinfo could not read the file.",
                   f"Copy {src} to the drive again.")
        return
    pages = next((ln.split(":", 1)[1].strip() for ln in (info or "").splitlines() if ln.startswith("Pages:")), None)
    shown = f"{size / 1000:.0f} KB" if size < 1000 ** 2 else stage.gb(size)
    detail = shown + (f", {pages} pages" if pages else
                                    " (install poppler-utils for a full check with pdfinfo)")
    report.add(PASS, f"{name}: there and opens as a PDF", detail)


def check_permissions(report, root):
    """PERMISSIONS.txt: every drive must carry the list of items that need permission to share (DEV
    2026-12-06). DEV's first real stick lacked it (2026-12-06): a staging folder made before `link` wrote it."""
    name = stage.PERMISSIONS
    path = root / name
    fix = ("Run `python3 content/stage.py link --profile <profile>` (it writes the file into the staging "
           "folder), then copy the staging folder to the drive again (rsync).")
    if not path.is_file():
        report.add(FAIL, f"{name}: missing", f"There is no {name} at the top of the drive.", fix)
        return
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        report.add(FAIL, f"{name}: unreadable", str(e), fix)
        return
    if not text.startswith(stage.PERMISSIONS_TITLE):
        report.add(FAIL, f"{name}: not the permissions list",
                   f"The file does not start with {stage.PERMISSIONS_TITLE!r}.", fix)
        return
    items = sum(1 for ln in text.splitlines() if ln.startswith("* "))
    report.add(PASS, f"{name}: there", f"{items} items need permission to share")


def copied_files(log):
    """Files an rsync --log-file (format "%i %n") lists as received, as a set of relative paths.
    None when the log asks for a full check (a line "ALL": make-stick wrote it for a new image)."""
    files = set()
    for line in Path(log).read_text(errors="replace").splitlines():
        if line.strip() == "ALL":
            return None
        m = re.search(r"(?:^|\s)>f\S*\s(.+)$", line)
        if m:                                          # rsync writes odd bytes as \#ooo (octal)
            name = re.sub(rb"\\#([0-7]{3})", lambda o: bytes([int(o.group(1), 8)]), m.group(1).encode())
            files.add(name.decode("utf-8", "replace"))
    return files


def check_checksums(report, root, quick, only_log=None, jobs=None):
    title = "Checksums"
    if quick:
        report.add(SKIP, f"{title}: not checked (--quick)", "Run without --quick to check every file.")
        return
    if not (root / stage.CHECKSUMS).is_file():
        report.add(FAIL, f"{title}: {stage.CHECKSUMS} is missing",
                   "Without it, there is no way to tell if the files are complete.",
                   "Run 'stage.py checksums' on the staging folder and copy it to the drive again.")
        return
    only = copied_files(only_log) if only_log else None
    if only is None:
        print(f"Checking every file against {stage.CHECKSUMS}. This reads the whole drive and can take an hour "
              f"or more on a big drive; a progress line every {stage.VERIFY_EVERY} seconds shows the files and GB "
              "done, the speed and the time left.", flush=True)
    else:
        print(f"Checking only the {len(only)} file(s) copied since the last full check ({only_log}); every listed "
              "file must still be there.", flush=True)
    count, bad, extra = stage.verify_folder(root, only=only, jobs=jobs)
    print()
    note = f"\nNot in the list (not checked): {len(extra)} file(s), for example {extra[0]}" if extra else ""
    if bad:
        shown = bad[:20] + ([f"... and {len(bad) - 20} more"] if len(bad) > 20 else [])
        report.add(FAIL, f"{title}: {len(bad)} of {count} files are missing or damaged", "\n".join(shown) + note,
                   "Copy the staging folder to the drive again (rsync), then re-run the self-test. "
                   "If the same files keep failing, the drive may be wearing out: use another one.")
    elif only is not None:
        hashed = sum(1 for ln in (root / stage.CHECKSUMS).read_text().splitlines()
                     if "  " in ln and ln.split("  ", 1)[1] in only)
        report.add(PASS, f"{title}: the {hashed} copied file(s) match, all {count} files are there",
                   ("Only files copied since the last full check were read (make-stick --practice on a kept "
                    "image). " + note).strip())
    else:
        report.add(PASS, f"{title}: all {count} files match", note.strip())


def check_staging(report, root, staging):
    if staging is None:
        return
    title = "Same as staging copy"
    theirs = Path(staging).expanduser() / "info_partition" / stage.CHECKSUMS
    ours = root / stage.CHECKSUMS
    if not theirs.is_file():
        hint = ""
        if (Path(staging).expanduser() / "staging").is_dir():
            hint = (" That looks like the build folder: give one profile's staging folder instead, "
                    f"e.g. {Path(staging) / 'staging' / 'usb128'}.")
        report.add(FAIL, f"{title}: no {stage.CHECKSUMS} in the staging folder", f"Looked for {theirs}.",
                   "Check the --staging path, or run 'stage.py link --profile ...' first." + hint)
    elif not ours.is_file():
        report.add(FAIL, f"{title}: the drive has no {stage.CHECKSUMS}", "",
                   "Copy the staging folder to the drive again (rsync).")
    elif theirs.read_bytes() != ours.read_bytes():
        report.add(FAIL, f"{title}: the drive is out of date", f"{ours} differs from {theirs}.",
                   "Copy the staging folder to the drive again (rsync with --delete).")
    else:
        report.add(PASS, f"{title}: the drive lists the same files as {staging}")


def check_free(report, root):
    use = shutil.disk_usage(root)
    share = use.free / use.total if use.total else 0
    detail = f"{stage.gb(use.free)} free of {stage.gb(use.total)} ({share:.0%})"
    if share < FREE_MIN:
        report.add(WARN, f"Free space: low, {share:.0%} free", detail,
                   "The drive works, but there is little room for updates. "
                   "Consider a bigger drive or a smaller profile (usb128, or usb64).")
    else:
        report.add(PASS, f"Free space: {share:.0%} free", detail)


# ------------------------------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("path", help="where the drive is mounted, e.g. /media/$USER/EMERGENCY (or any folder)")
    ap.add_argument("--device", help="check this drive's layout (e.g. /dev/sdb or /dev/sdb1) instead of the "
                                     "one mounted at PATH")
    ap.add_argument("--image", metavar="FILE", help="check the layout of this drive image file (made by "
                    "usb/make-usb.sh --image) instead of a drive; PATH is where its partition 1 is mounted "
                    "(rootless build: read-only through the patched exfat-fuse). A drive (/dev/sdX) works too: "
                    "make-stick.py --container step 11 reads the stick this way, read-only")
    ap.add_argument("--staging", help="one profile's staging folder (<root>/staging/<profile>); also check the "
                                      "drive matches its CHECKSUMS.sha256")
    ap.add_argument("--quick", action="store_true", help="skip the slow check of every file's checksum")
    ap.add_argument("--only-copied", metavar="LOG", help="re-read only the files this rsync log (--log-file, "
                    "format '%%i %%n') lists as copied; the others must still be there (make-stick --practice on "
                    "a kept image). A line ALL in it means check every file")
    ap.add_argument("--jobs", type=int, default=stage.DEFAULT_JOBS,
                    help=f"files whose checksum is read at once (default {stage.DEFAULT_JOBS}: every processor core, "
                         "DEV A1 2026-12-13; --jobs 1 reads one file at a time, which may be faster on a slow USB "
                         "stick [GUESS])")
    ap.add_argument("--manifest", default=str(REPO / "content" / "manifest.yaml"), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    root = Path(args.path).expanduser()
    if not root.is_dir():
        print(f"ERROR: {root} is not a folder. Is the drive plugged in and mounted?", file=sys.stderr)
        return 2

    print("emergency-info USB self-test (read-only: nothing on the drive is changed)")
    print(f"Checking: {root}\n", flush=True)
    report = Report()
    if args.image and args.device:
        print("ERROR: give --device or --image, not both.", file=sys.stderr)
        return 2
    check_layout(report, root, args.device, args.image)
    check_folders(report, root, args.manifest)
    check_start_here(report, root)
    check_start_here(report, root, PROFILES, "usb/profiles/" + PROFILES)
    check_permissions(report, root)
    check_checksums(report, root, args.quick, args.only_copied, args.jobs)
    check_staging(report, root, args.staging)
    check_free(report, root)

    counts = {s: sum(1 for r, _ in report.results if r == s) for s in (PASS, WARN, FAIL, SKIP)}
    summary = ", ".join(f"{n} {s}" for s, n in counts.items() if n)
    print("-" * 60)
    if report.failed():
        print(f"RESULT: FAIL ({summary}). This drive is NOT ready. Fix the FAIL items above.")
        return 1
    if counts[WARN] or counts[SKIP]:
        print(f"RESULT: PASS ({summary}). The drive is usable; read the WARN and SKIP notes above.")
    else:
        print(f"RESULT: PASS ({summary}). This drive is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
