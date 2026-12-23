#!/usr/bin/env python3
"""make-stick.py: make a finished emergency-info USB drive with one command.

    ./make-stick.py --profile usb128               # the whole build, then a real USB drive
    ./make-stick.py --profile usb128 --dry-run     # print every step and the drive it would erase
    ./make-stick.py --profile usb64 --practice     # the whole flow on a disk image, not a real drive
    ./make-stick.py --profile usb64 --practice --boot   # ... then start that image in a virtual machine
    ./make-stick.py --profile usb64 --practice --fresh-image   # practice on a new image, not the kept one
    ./make-stick.py --profile usb128 --update      # quick update: only changed content, onto a finished stick

Steps (it stops at the first one that fails, and prints the one command that carries on):
  1. Build folder: print the one in use (INFO_PREPPER_ROOT). The first run asks for it and saves it in
     ~/.config/emergency-info/config (content/stage.py and the phase2 scripts read it too, as their last
     fallback; only this command writes it). Also prints the output folder (INFO_PREPPER_OUT, --out): where the
     boot system build (phase2/out, work, layers) and the drive images go. Default: the build
     folder; give another disk to keep them apart from the downloads and staging folders.
  2. Workstation check: bash setup-dev.sh (changes nothing; prints the install command if a tool is missing).
  3. Downloads: shows the size and a time estimate, then downloads the profile's content (content/stage.py
     download) as you, without sudo. It resumes where it stopped. Only when there is more than 20 GB to
     download (--ask-above GB) does it ask "Continue? y/n" first (DEV 2026-12-16).
     Before the downloads start, a real run asks everything else it needs, so it can run overnight
     (DEV A1 2026-12-11): the drive to erase (step 6, asked early; with --practice there is no question)
     and the sudo password, once. sudo's ticket is then renewed every minute until the run ends, and
     forgotten (sudo -k) when it ends, fails or is stopped. No sudo setting is changed.
  4. Staging: content/stage.py link (writes CHECKSUMS.sha256), then index (searchable PDFs and street
     map search), which runs in the background (messages in <root>/work/make-stick/index-<profile>.log)
     while steps 5 to 7 go on (DEV A1 2026-12-13). On a spinning hard disk it runs 2 at a time with idle disk
     priority, so it does not slow step 7's copy (2026-12-15). The downloads are not all read again here: step 9 checks
     every copied file against CHECKSUMS.sha256 anyway (DEV A1 2026-12-11; `stage.py verify` still does
     the full re-read when you want it).
  5. Boot system: phase2/build-mint.sh (as root; it also downloads the Linux Mint ISO and Kiwix tools the
     first time), started in the background (sudo -n, with the ticket asked for at the start; its messages
     go to <out>/work/make-stick/build-mint.log, a folder of yours: build-mint.sh empties phase2/work as
     root) so it runs while the drive is checked and the content is
     copied into the image (steps 6 and 7); step 8 waits for it (DEV A1 2026-12-11). It keeps its earlier
     work (phase2/layers/) and redoes only what changed, so on later drives it usually finishes at once.
  6. Drive: lists removable USB drives big enough for the profile (never internal disks); you pick one
     and type its name to confirm. A drive that is already an EMERGENCY drive gets a special warning.
     Right after that, usb/probe_drive.py checks that the drive is not fake (smaller than it says): about
     30 spots of 1 MiB from its start to its end are written, read back and put back as they were, in a few
     seconds (DEV A33 2026-12-13). A fake or damaged drive stops the run here, before the long part.
     A real run asks this before the downloads (step 3); here the drive is checked again (same serial
     number and size, still allowed) before its image is made. Its exact size in bytes
     sets the size of its drive image: a sparse file <out>/images/<profile>-<bytes>.img (it only uses disk
     space for what is copied into it), attached as a loop device. An image of the same profile and size
     kept from an earlier drive is reused: nothing is formatted again and only changes are copied.
     --fresh-image makes a new one. (DEV A1 2026-12-11: one image, written to the drive in one go.)
  7. Make the image: usb/make-usb.sh partitions and formats it exactly as it would the drive (GPT, exFAT
     info_partition filling it up to the 8/32/64 GB tail, backup GPT at the drive's real end), then rsync
     copies the staging folder into it (only what changed on a kept image). While step 4's index still
     runs, the first copy leaves out what index writes (the PDF text ZIMs, the street map search and
     CHECKSUMS.sha256); then it waits for index and copies again with the same full rsync as before, which
     brings the image exactly in line with the staging folder (DEV A1 2026-12-13).
  8. Write the boot system into the image's tail (phase2/write-tail.sh).
  9. Check the image: usb/self_test.py (every file's checksum on a new image; on a kept one only the files
     copied since its last full check, unless --full-check) and phase2/write-tail.sh --check. The drive is
     still untouched.
 10. Write the image to the drive (usb/write_image.py): only the parts that hold data (free space in
     info_partition and the empty part of the tail are skipped), with a progress line, then every written
     byte is read back from the drive and compared. This is the only step that erases the drive. A drive
     that this image was written to before (same serial number) gets --compare: each piece is read
     first and only pieces that differ are written and read back (DEV A1 2026-12-11), so a re-test after a
     small change rewrites minutes, not hours.
 11. Check the drive: usb/self_test.py --quick (layout, folders, PDFs, checksum list, free space; step 10
     already proved every byte matches the checked image) and phase2/write-tail.sh --check. PASS or FAIL.
With --practice, steps 6 to 9 use an image of the profile's nominal size (practice-<profile>.img, kept for the
next practice run; --fresh-image starts over) and steps 10 and 11 are left out: no real drive is written.
--practice --size /dev/sdX (or a number of bytes) makes the practice image exactly that stick's size instead
(the stick is only measured). A real run on a stick of exactly that size then uses the practice image at step 6,
so after a good practice run the real run copies only what changed and goes on to write it (DEV 2026-12-15).
--practice --size standard makes it the profile's archive size instead, which fits any stick of its class; keep
that image with usb/archive_image.py pack, and write it to a stick later with the archive's restore.py.

Nothing is erased unless every earlier step passed. Steps that finished are skipped when you run the
same command again after a failure (a drive that was already written only gets step 11). After a PASS the
next run starts from step 2 again, so new content versions go on every drive; downloads, staging, the boot
system build and the kept image reuse what is already there and redo only what changed.
With --practice --boot, a practice drive that passed step 9 is then started in a virtual machine
(phase2/vm-test.sh --image ... --interactive --wifi): a window, or a VNC screen on a computer without a desktop,
showing what a laptop booted from the drive shows, with working mouse and keyboard. Close it (Shut down
on its desktop) to finish; the practice image is kept for the next practice run. Needs QEMU
(and OVMF for UEFI).
--update (DEV 2026-12-23, docs/update-stick.md) updates the content of a finished stick in place, without an
image: steps 1 to 4 as above, then it copies only the files whose checksum differs from the stick's own
CHECKSUMS.sha256 straight onto the stick, deletes the files this profile no longer has, and reads every copied
file back. Nothing is formatted, the boot system is not touched, and files you put on the stick yourself stay.
--refresh ITEMS (with or without --update) makes step 3 fetch those items again although the store has files of
the same name.
Run it as yourself, not with sudo: it asks for your password once, before the downloads, for the steps
that need root (5 to 11: the Mint build, the image, the drive). Steps 1 to 4 run no command as root;
only step 6's fake-drive check runs as root before the downloads, right after the drive is picked.
"""
import argparse
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "content"))
import progress_log  # noqa: E402  pylint: disable=wrong-import-position

# What runs now, for the progress log's "still running" lines (DEV 2026-12-14): set by Build.header and the runners.
NOW = {"step": "starting", "step_start": time.monotonic(), "cmd": None, "cmd_start": None}


def run_logged(cmd, shown, **kw):
    """subprocess.run with a start and an end line in the progress log (command, exit code, how long)."""
    NOW["cmd"], NOW["cmd_start"] = shown, time.monotonic()
    progress_log.log("make-stick", f"  run: {shown}")
    try:
        res = subprocess.run(cmd, **kw)
    finally:
        took = progress_log.elapsed(time.monotonic() - NOW["cmd_start"])
        NOW["cmd"] = None
    progress_log.log("make-stick", f"  end: exit code {res.returncode} after {took}: {shown[:160]}")
    return res
VENV = REPO / "venv"
PROFILES = ("usb64", "usb128", "usb256", "usb512", "usb1tb")   # as in content/manifest.yaml (a test checks)
NOMINAL_GB = {"usb64": 64, "usb128": 128, "usb256": 256, "usb512": 512, "usb1tb": 1000}   # --practice default size
DEFAULT_ROOT = "~/emergency-info-data"
GB = 1000 ** 3
MIB = 1024 ** 2
MIN_GB, MAX_GB = 58, 2200            # drives make-usb.sh accepts (MIN_GB, MAX_GB there)
MINT_ISO_GB = 3.0                    # build-mint.sh: "about 3 GB"
SPEEDS_MBIT = (50, 200)              # [GUESS] typical home connections, for the time estimate
ASK_ABOVE_GB = 20.0                  # DEV 2026-12-16: step 3 asks "Continue? y/n" only above this (--ask-above)
OVMF_CODE = "/usr/share/OVMF/OVMF_CODE_4M.fd"   # UEFI firmware for --boot (as phase2/vm-test.sh)
KEEPALIVE_SECONDS = 60              # sudo's ticket lasts 15 minutes by default; renew well before that
SYSTEM_PATHS = ("/", "/boot", "/boot/efi", "/home", "/usr", "/var")
# rsync to the drive: the flags of content/stage.py RSYNC, with a progress line instead of a file list.
INFO_NAME = "info_partition"         # GPT name of partition 1 (usb/make-usb.sh)
# What `stage.py index` (step 4) writes into staging: left out of step 7's first copy while it still runs
# (DEV A1 2026-12-13); the last copy is the full rsync. Leading / = from the top of info_partition.
INDEX_EXCLUDES = ["--exclude=/CHECKSUMS.sha256", "--exclude=/*/pdf-text-*.zim", "--exclude=/02-maps/search/",
                  "--exclude=/02-maps/search.new/"]
RSYNC = ["rsync", "-rtL", "--delete", "--modify-window=1", "--info=progress2"]
# Step 4's background index on a spinning build disk (2026-12-15, DEV's usb512 run: 25 index readers waiting on the
# disk, 63% of CPU time waiting, step 7's copy at 10.7 MB/s): few readers, and only the disk time the copy leaves.
SPINNING_INDEX_JOBS = 2
GENTLE = ["ionice", "-c3", "-t", "nice", "-n", "10"]   # -t: go on where the disk scheduler has no idle class
STEP_TITLES = {
    1: "Build folder", 2: "Workstation check", 3: "Downloads", 4: "Staging", 5: "Boot system",
    6: "Choose the USB drive", 7: "Make the drive image", 8: "Write the boot system into the image",
    9: "Check the image", 10: "Write the image to the drive", 11: "Check the drive",
}
UPDATE_TITLES = {                    # --update
    1: "Build folder", 2: "Workstation check", 3: "Downloads", 4: "Staging", 5: "Choose the stick to update",
    6: "Copy what changed to the stick", 7: "Check the stick",
}
UPDATE_TEMP = ".emergency-info-update"      # on the stick, while files are copied (then renamed into place)
UPDATE_SPARE = 50 * MIB                     # room kept free on the stick during an update
WITH_P1 = REPO / "phase2" / "builder" / "with-p1.sh"   # --container: run a command with partition 1 mounted
BOOT_SYSTEM_BYTES = 3 * GB           # room for the boot system in the image (squashfs ~2.1 GB, EFI files ~0.1 GB)
NO_SPARSE_FS = {"vfat", "msdos", "exfat", "fuseblk", "ntfs", "ntfs3"}   # image there = the drive's full size



class Failed(Exception):
    """A step failed; the message says what to do. step: the step that failed, when it is not the one
    running (a background step that another step waited for)."""

    def __init__(self, msg, step=None):
        super().__init__(msg)
        self.step = step


# ------------------------------------------------------------------------------------------------
# Small helpers


def config_file():
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "emergency-info" / "config"


def read_config():
    out = {}
    try:
        for line in config_file().read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def write_config(root, out=None):
    f = config_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    text = ("# emergency-info settings, written by make-stick.py. Edit to move the build folder.\n"
            f"INFO_PREPPER_ROOT={root}\n"
            "# Output folder for the boot system build and practice images (default: the build folder):\n")
    text += f"INFO_PREPPER_OUT={out}\n" if out and out != root else "# INFO_PREPPER_OUT=/other/disk/emergency-info-out\n"
    f.write_text(text)


def save_out(out):
    """Set INFO_PREPPER_OUT in the config file (DEV A2 2026-12-09: a new --out replaces the saved one)."""
    f = config_file()
    lines = f.read_text().splitlines() if f.exists() else []
    lines = [ln for ln in lines if not re.match(r"\s*#?\s*INFO_PREPPER_OUT=", ln)]
    lines.append(f"INFO_PREPPER_OUT={out}")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(lines) + "\n")


def ask(prompt):
    print(prompt, end="", flush=True)
    line = sys.stdin.readline()
    if not line:
        raise Failed("no answer (input closed). Nothing was changed.")
    return line.strip()


def human(n):
    return f"{n / GB:.1f} GB" if n >= GB else f"{n / 1e6:.0f} MB"


def hours(nbytes, mbit):
    h = nbytes * 8 / (mbit * 1e6) / 3600
    if h * 60 < 0.5:                 # "about 0 min" read as broken (DEV 2026-12-16)
        return "under 1 min"
    return f"about {h * 60:.0f} min" if h < 1 else f"about {h:.1f} h"


def tree_bytes(top):
    """Bytes of every file under top, following symlinks (the staging folder is links into the store)."""
    total = 0
    for dirpath, _dirs, files in os.walk(top, followlinks=True):
        for name in files:
            try:
                total += os.stat(os.path.join(dirpath, name)).st_size
            except OSError:
                pass
    return total


def reserve_gb(size_gb):
    """The tail usb/make-usb.sh leaves for Phase 2 (content/stage.py phase2_reserve_gb)."""
    if size_gb < 115:
        return 8
    return 32 if size_gb < 400 else 64


def disk_queue(path):
    """The /sys/.../queue folder of the disk holding path, or None if unknown."""
    try:
        st = os.stat(path)
        dev = os.path.realpath(f"/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}")
        for d in (dev, os.path.dirname(dev)):              # a partition's queue is its disk's
            q = os.path.join(d, "queue")
            if os.path.exists(os.path.join(q, "rotational")):
                return q
    except OSError:
        pass
    return None


def spinning_disk(path):
    """True when path is on a spinning hard disk (the kernel's queue/rotational is 1), else False (an SSD, or
    unknown). 2026-12-15: DEV's build folder is on a laptop hard disk, where many readers at once make it seek."""
    q = disk_queue(path)
    try:
        with open(os.path.join(q, "rotational")) as f:
            return f.read().strip() == "1"
    except (OSError, TypeError):
        return False


def bfq_hint(path):
    """A command that switches the disk holding path to the bfq scheduler, or "" when it already uses bfq, has
    none, or is unknown. Only bfq honours the index's idle disk priority (ionice -c3); 2026-12-15 on DEV's laptop
    hard disk (mq-deadline before): step 7's copy went from 10.7 to 72 MB/s with bfq and the idle priority.
    make-stick.py only prints it: it never changes a system setting."""
    q = disk_queue(path)
    try:
        with open(os.path.join(q, "scheduler")) as f:
            line = f.read()
    except (OSError, TypeError):
        return ""
    if "[bfq]" in line or "bfq" not in line.replace("[", " ").replace("]", " ").split():
        return ""
    return f"echo bfq | sudo tee {os.path.join(q, 'scheduler')}"


def fs_type(path):
    """File system type of the mount holding path (from /proc/self/mounts), or "" if unknown."""
    best, kind = "", ""
    real = os.path.realpath(path)
    try:
        with open("/proc/self/mounts") as f:
            for line in f:
                fields = line.split()
                mnt = fields[1].replace("\\040", " ")
                if (real == mnt or real.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best):
                    best, kind = mnt, fields[2]
    except OSError:
        pass
    return kind


def part_path(dev, n):
    return f"{dev}p{n}" if dev[-1].isdigit() else f"{dev}{n}"


def ms_default_manifest():
    return str(REPO / "content" / "manifest.yaml")


class Runner:
    """Runs the steps' commands, printing each one first. Tests replace `call`."""

    def __init__(self):
        self.root_user = os.geteuid() == 0
        self.keepalive = None
        self.keepalive_stop = None

    def sudo(self):
        return [] if self.root_user else ["sudo"]

    def start_sudo(self, why="Some steps need root."):
        """Ask for the sudo password once, then keep sudo's ticket fresh until stop_sudo (DEV A1 2026-12-11).

        Nothing is changed in the system's sudo settings: the ticket is sudo's own, timed one. A thread runs
        `sudo -n -v` every KEEPALIVE_SECONDS (-n: it never asks, so it cannot hang or pop up); stop_sudo
        stops it and runs `sudo -k`, so no ticket is left behind when the run ends, fails or is stopped."""
        if self.root_user or self.keepalive:
            return
        print(f"{why} sudo asks for your password now, once; it is kept until this run ends, so you can walk away.",
              flush=True)
        if subprocess.run(["sudo", "-v"], check=False).returncode != 0:
            raise Failed("sudo did not work. The drive steps need root (sudo).")
        stop = threading.Event()

        def refresh():
            warned = False
            while not stop.wait(KEEPALIVE_SECONDS):
                rc = subprocess.run(["sudo", "-n", "-v"], check=False, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
                if rc != 0 and not warned:
                    warned = True
                    print("WARNING: sudo could not renew its password ticket; a later step may ask for the "
                          "password again.", file=sys.stderr, flush=True)
        self.keepalive = threading.Thread(target=refresh, name="sudo-keepalive", daemon=True)
        self.keepalive_stop = stop
        self.keepalive.start()

    def stop_sudo(self):
        """Stop renewing the ticket and forget it (sudo -k): nothing stays able to run as root."""
        if not self.keepalive:
            return
        self.keepalive_stop.set()
        self.keepalive.join(timeout=10)
        self.keepalive = None
        subprocess.run(["sudo", "-k"], check=False, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def call(self, cmd, root=False, input_text=None, capture=False, host=False):
        """Run cmd (as root with root=True). Returns (exit code, output if capture else ""). host: only
        meaningful for ContainerRunner (run it on the host, not in the builder container)."""
        if root:
            self.start_sudo()
            cmd = self.sudo() + cmd
        print("  $ " + shlex.join(cmd), flush=True)
        res = run_logged(cmd, shlex.join(cmd), input=input_text, text=True, check=False,
                         stdout=subprocess.PIPE if capture else None,
                         stderr=subprocess.STDOUT if capture else None)
        return res.returncode, (res.stdout or "")

    def start(self, cmd, log, root=False):
        """Start cmd in the background (as root with root=True: sudo -n, so it never asks for a password;
        start_sudo asked first), its output going to the file log. Returns an object with wait() and
        terminate() (subprocess.Popen)."""
        if root:
            self.start_sudo()
            cmd = ([] if self.root_user else ["sudo", "-n"]) + cmd
        print("  $ " + shlex.join(cmd) + f"   (in the background; messages go to {log})", flush=True)
        progress_log.log("make-stick", f"  background start: {shlex.join(cmd)}  (messages: {log})")
        try:
            Path(log).parent.mkdir(parents=True, exist_ok=True)
            f = open(log, "w")
        except PermissionError as e:
            raise Failed(f"cannot write the log {log} ({e.strerror}). Its folder probably belongs to root from "
                         f"an earlier run. Give it back to you with:\n  sudo chown -R \"$USER:\" "
                         f"{shlex.quote(str(Path(log).parent))}\nthen run this command again.") from None
        with f:
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)

    @contextlib.contextmanager
    def host_podman(self, log):
        """Only --container needs this (ContainerRunner.host_podman); without it podman runs here directly."""
        yield

    def query(self, cmd):
        """A read-only look-up (not printed). Returns stdout, or "" if it failed."""
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return res.stdout if res.returncode == 0 else ""


LABEL_RUN = "emergency-info.run"          # podman label: which make-stick run started the container
LABEL_ROOT = "emergency-info.root"        # podman label: its build folder
BUILDER_IMAGE = "localhost/emergency-info-builder"
INNER_PODMAN_SOCK = "/run/emergency-info-podman.sock"   # step 3: your podman, as the builder container sees it


class ContainerRunner(Runner):
    """--container (docs/rootless-build.md, DEV 2026-12-13): every command a step runs goes into the rootless
    builder container (phase2/builder/), so no sudo password is asked and nothing runs as the real root. The
    container's root is you on the host (a user namespace): it sees only the repo (read-only), the build
    folder and the output folder, and gets /dev/fuse for the patched exfat-fuse. Commands marked host=True
    (the browser guide, the virtual machine) and the read-only look-ups (query: lsblk, findmnt) stay on the
    host. Tests replace `podman` with a fake."""

    def __init__(self, podman="podman"):
        super().__init__()
        self.root_user = True            # nothing is wrapped in sudo
        self.podman = podman
        self.image = None                # set by Build.step_tools (phase2/builder/build.sh)
        self.folders = []                # host folders the container sees, at the same paths
        self.env = {}
        self.devices = []                # drives the container sees (step 11: only the picked stick, read-only use)
        # Every container this run starts is named and labelled, so Ctrl+C, a failure or the end of the run can
        # remove it, and the next run can find one that was left (DEV 2026-12-14: Ctrl+C stopped make-stick
        # but not its container, whose curl went on writing the iFixit .part next to the new run's).
        self.run_id = f"{os.getpid()}-{int(time.time())}"
        self.root_label = ""             # the build folder (Build.step_root)
        self.count = 0
        self.podman_sock = None          # step 3: socket of `podman system service` (host_podman)

    @contextlib.contextmanager
    def host_podman(self, log):
        """Step 3: the Khan Academy item (`kolibri` fetch kind) runs kolibri2zim in a podman container, and the
        builder container has no podman of its own (DEV 2026-12-15: "podman is not installed" in --container,
        although it was). For the length of step 3 your podman answers on a socket that the builder
        container sees, so its podman-remote starts kolibri2zim beside it, as you (docs/rootless-build.md:
        a sibling container, not podman inside podman). Its folders are the same paths in both."""
        rt = os.environ.get("XDG_RUNTIME_DIR")
        folder = Path(rt) if rt and os.path.isdir(rt) else Path(tempfile.mkdtemp(prefix="emergency-info-"))
        sock = folder / f"emergency-info-podman-{self.run_id}.sock"
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as f:
            proc = subprocess.Popen([self.podman, "system", "service", "--time=0", f"unix://{sock}"],
                                    stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        try:
            for _ in range(100):                      # it is ready within a second or so
                if sock.exists() or proc.poll() is not None:
                    break
                time.sleep(0.1)
            if sock.exists():
                self.podman_sock = sock
            else:
                print(f"WARNING: podman's service did not start (messages: {log}); the Khan Academy item will "
                      "fail and the other downloads go on.", file=sys.stderr, flush=True)
            yield
        finally:
            self.podman_sock = None
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            with contextlib.suppress(OSError):
                sock.unlink()

    def start_sudo(self, why=""):
        return None

    def stop_sudo(self):
        return None

    def new_name(self):
        self.count += 1
        return f"emergency-info-{self.run_id}-{self.count}"

    def wrap(self, cmd, interactive=False, name=None):
        if not self.image:
            raise Failed("the builder image is not ready (step 2 builds it).")
        # No --cpus, --cpuset-cpus or --cpu-quota: the container uses every processor of this computer, so
        # stage.py's and build-mint.sh's "all cores" defaults count the same cores as on the host (DEV 2026-12-13).
        # --tz=local: the container's clock shows your time zone, as the host's lines in progress.log do
        # (DEV 2026-12-15: stage.py's lines were 5 hours ahead of make-stick's, in UTC).
        pod = [self.podman, "run", "--rm", "--tz=local", "--cap-add", "SYS_ADMIN", "--device", "/dev/fuse",
               "--security-opt", "label=disable", "-v", f"{REPO}:{REPO}:ro"]
        if interactive:
            pod.append("-i")
        if name:
            pod += ["--name", name]
        pod += ["--label", f"{LABEL_RUN}={self.run_id}", "--label", f"{LABEL_ROOT}={self.root_label}"]
        for f in dict.fromkeys(str(x) for x in self.folders):
            pod += ["-v", f"{f}:{f}"]
        pmtiles = shutil.which("pmtiles")             # a single program DEV downloads by hand (setup-dev.sh)
        if pmtiles:
            pod += ["-v", f"{os.path.realpath(pmtiles)}:/usr/local/bin/pmtiles:ro"]
        for d in self.devices:
            pod += ["--device", f"{d}:{d}"]
        for k, v in self.env.items():
            pod += ["-e", f"{k}={v}"]
        if self.podman_sock:                          # step 3 (host_podman)
            pod += ["-v", f"{self.podman_sock}:{INNER_PODMAN_SOCK}", "-e", f"CONTAINER_HOST=unix://{INNER_PODMAN_SOCK}"]
        return pod + ["-w", str(REPO), self.image] + self.inner(cmd)

    @staticmethod
    def inner(cmd):
        """The host's Python (venv) is not in the container; its own python3 has the same pinned packages."""
        return ["python3" if str(c) == sys.executable else str(c) for c in cmd]

    def call(self, cmd, root=False, input_text=None, capture=False, host=False):
        if host:
            return super().call(cmd, input_text=input_text, capture=capture)
        name = self.new_name()
        full = self.wrap(cmd, interactive=input_text is not None, name=name)
        print("  $ " + shlex.join(self.inner(cmd)) + "   (in the builder container)", flush=True)
        try:
            res = run_logged(full, shlex.join(self.inner(cmd)) + "  (in the builder container)", input=input_text,
                             text=True, check=False, stdout=subprocess.PIPE if capture else None,
                             stderr=subprocess.STDOUT if capture else None)
        except BaseException:
            # Ctrl+C kills only podman's client here; the container (and its curl) would go on without this
            self.remove([name])
            raise
        return res.returncode, (res.stdout or "")

    def remove(self, names):
        """Stop and remove containers (by name or id) at once; they get 10 s to stop cleanly."""
        names = [n for n in names if n]
        if not names:
            return
        progress_log.log("make-stick", f"  removing builder container(s): {' '.join(names)}")
        subprocess.run([self.podman, "rm", "-f", "-t", "10", "--ignore", *names], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)

    def running(self, *filters):
        """(id, name, image, running for) of running containers matching podman ps filters."""
        cmd = [self.podman, "ps", "--format", "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.RunningFor}}"]
        for f in filters:
            cmd += ["--filter", f]
        rows = []
        for line in self.query(cmd).splitlines():
            parts = line.split("\t")
            if len(parts) == 4:
                rows.append(tuple(parts))
        return rows

    def remove_all(self):
        """End of the run, whatever happened: remove every container this run started that still exists."""
        self.remove([r[0] for r in self.running(f"label={LABEL_RUN}={self.run_id}")])

    def leftovers(self):
        """Builder containers still running from an earlier run: (this build folder's, unlabelled ones made
        before 2026-12-14). Containers labelled with another build folder belong to another run: left alone."""
        mine = self.running(f"label={LABEL_ROOT}={self.root_label}")
        labelled = {r[0] for r in self.running(f"label={LABEL_ROOT}")}
        old = [r for r in self.running() if r[2].startswith(BUILDER_IMAGE) and r[0] not in labelled]
        return mine, old

    def start(self, cmd, log, root=False):
        print("  $ " + shlex.join(self.inner(cmd)) + f"   (in the builder container, in the background; "
              f"messages go to {log})", flush=True)
        progress_log.log("make-stick", f"  background start: {shlex.join(self.inner(cmd))}  (in the builder "
                         f"container; messages: {log})")
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as f:
            return subprocess.Popen(self.wrap(cmd, name=self.new_name()), stdin=subprocess.DEVNULL, stdout=f,
                                    stderr=subprocess.STDOUT)


# ------------------------------------------------------------------------------------------------
# Drives


def list_drives(runner):
    """Whole disks from lsblk, as dicts: dev, name, size, model, serial, removable, usb, labels, mounts."""
    out = runner.query(["lsblk", "-J", "-b", "-o",
                        "NAME,PATH,SIZE,TYPE,TRAN,RM,VENDOR,MODEL,SERIAL,LABEL,PARTLABEL,MOUNTPOINT,LOG-SEC,"
                        "FSTYPE,FSUSED"])
    try:
        devices = json.loads(out or "{}").get("blockdevices", [])
    except ValueError:
        devices = []
    drives = []
    test_loop = os.environ.get("INFO_PREPPER_TEST_LOOP_DRIVE", "")   # tests only: a loop device as a USB drive
    for d in devices:
        is_test = bool(test_loop) and test_loop.startswith("/dev/loop") and d.get("path") == test_loop
        if d.get("type") != "disk" and not is_test:
            continue
        kids, stack = [], list(d.get("children") or [])
        while stack:
            k = stack.pop()
            kids.append(k)
            stack.extend(k.get("children") or [])
        rm = d.get("rm")
        drives.append({
            "dev": d.get("path") or f"/dev/{d['name']}",
            "name": d["name"],
            "size": int(d.get("size") or 0),
            "model": " ".join(x for x in ((d.get("vendor") or "").strip(), (d.get("model") or "").strip()) if x),
            "serial": (d.get("serial") or "").strip(),
            "removable": rm in (True, 1, "1", "true"),
            "usb": (d.get("tran") or "") == "usb" or is_test,
            "sector": int(d.get("log-sec") or 512),
            "labels": [k.get("label") for k in kids if k.get("label")],
            "partlabels": [k.get("partlabel") for k in kids if k.get("partlabel")],
            "mounts": [m for m in [d.get("mountpoint")] + [k.get("mountpoint") for k in kids] if m],
            "fstype": d.get("fstype") or "",
            "parts": [{"name": k.get("name") or "", "size": int(k.get("size") or 0),
                       "fstype": k.get("fstype") or "", "label": k.get("label") or k.get("partlabel") or "",
                       "used": int(k["fsused"]) if str(k.get("fsused") or "").isdigit() else None,
                       "mount": k.get("mountpoint") or ""}
                      for k in kids if k.get("type") in ("part", None)],
        })
    return drives


def holds_data(drive):
    """DEV A1 2026-12-21: a drive that is neither empty nor an emergency-info drive (it has partitions or a
    file system: a backup disk plugged in by mistake, say) needs its model name typed, not just sdX."""
    return not is_emergency(drive) and bool(drive.get("parts") or drive.get("fstype"))


def contents(drive):
    """Lines that say what is on a drive now: each partition's file system, label, size and used space."""
    lines = []
    for p in drive.get("parts") or []:
        what = " ".join(x for x in (p["fstype"] or "no file system", f"\"{p['label']}\"" if p["label"] else "") if x)
        used = (f", {human(p['used'])} used" if p["used"] is not None else
                ", used space unknown (not mounted)" if p["fstype"] else "")
        lines.append(f"{p['name']}: {what}, {human(p['size'])}{used}" + (f", mounted at {p['mount']}" if p["mount"] else ""))
    if not lines and drive.get("fstype"):
        lines.append(f"{drive['name']}: {drive['fstype']} on the whole drive (no partitions)")
    return lines


def read_sums(text):
    """CHECKSUMS.sha256 as {path: sha256}. The stick's own list is only data: a path that would leave the
    stick is dropped, since --update deletes files by this list."""
    out = {}
    for line in text.splitlines():
        digest, sep, rel = line.partition("  ")
        if sep and rel and not rel.startswith("/") and ".." not in rel.split("/"):
            out[rel] = digest
    return out


def undated(rel):
    """A path without the dates in it, so wiki_2026-10.zim and wiki_2026-12.zim are the same book."""
    return re.sub(r"\d{4}-\d{2}(-\d{2})?[a-z]?|\d{6,8}", "DATE", rel)


def is_finished_stick(drive):
    """--update: partition 1 and the label are ours (is_emergency takes either one)."""
    return "EMERGENCY" in drive["labels"] and INFO_NAME in drive["partlabels"]


def is_emergency(drive):
    return "EMERGENCY" in drive["labels"] or "info_partition" in drive["partlabels"]


def candidates(drives, need_bytes, protected):
    """(drives offered, [(drive, why not)]). Only USB or removable disks; never one holding a system
    folder or the build folder; only drives the profile fits on."""
    good, skipped = [], []
    for d in drives:
        if not (d["usb"] or d["removable"]):
            continue                                   # internal disks are never offered or listed
        size_gb = d["size"] // GB
        usable = d["size"] - reserve_gb(size_gb) * GB - MIB
        held = [m for m in d["mounts"] if m in protected]
        if held:
            skipped.append((d, f"holds {held[0]}"))
        elif size_gb < MIN_GB:
            skipped.append((d, f"only {size_gb} GB; emergency-info needs 64 GB or bigger"))
        elif size_gb > MAX_GB:
            skipped.append((d, f"{size_gb} GB is bigger than any expected USB stick"))
        elif usable < need_bytes:
            skipped.append((d, f"too small for this profile ({human(usable)} usable, needs {human(need_bytes)})"))
        else:
            good.append(d)
    return good, skipped


def mounted_parts(dev, mounts="/proc/self/mounts"):
    """The partitions of dev (/dev/sdb1, /dev/nvme0n1p2, ...) that are mounted now. The desktop mounts a
    plugged-in stick's partitions by itself (DEV 2026-12-20: step 6 stopped on /dev/sdf3)."""
    name = os.path.basename(dev)
    found = []
    try:
        with open(mounts) as f:
            for line in f:
                src = line.split()[0]
                base = os.path.basename(src)
                if src.startswith("/dev/") and base != name and base.startswith(name) \
                        and base[len(name):].lstrip("p").isdigit() and src not in found:
                    found.append(src)
    except OSError:
        pass
    return found


def describe(d):
    tag = "  ** already an EMERGENCY drive **" if is_emergency(d) else ""
    return f"{d['name']:<8} {d['size'] / GB:>6.0f} GB  {d['model'] or 'unknown model'}{tag}"


# ------------------------------------------------------------------------------------------------
# The build


class Build:
    def __init__(self, args, runner):
        self.args = args
        self.run = runner
        self.profile = args.profile
        self.root = None
        self.out = None                 # output folder: phase2/out, work, layers, vm, practice image
        self.state = {"done": {}}
        self.image = None               # the drive image file (steps 6 to 10)
        self.image_loop = None          # its loop device while attached
        self.image_reuse = False        # kept from an earlier run: not formatted again, rsync copies only changes
        self.target = None              # the image's loop device, as a drive dict (steps 7 to 9)
        self.mounted_by_us = None
        self.drive = None
        self.build_job = None           # the background boot system build (step 5), until step 8 waits for it
        self.build_key = None
        self.index_job = None           # `stage.py index` (step 4) in the background, until step 7's last copy
        self.index_key = None
        self.chosen_early = False       # the drive was picked before the downloads (questions_first)
        self.container = getattr(args, "container", False)   # --container: rootless, in the builder container
        self.heartbeat = None           # the progress log's "still running" lines (DEV 2026-12-14)
        self.update = getattr(args, "update", False)         # --update: changed files straight onto a stick
        self.titles = UPDATE_TITLES if self.update else STEP_TITLES
        self.udisks_part = None         # --update --container: the partition udisksctl mounted
        self.will_go = 0                # --update: bytes on the stick you agreed to delete
        self.changes = {}               # --update: what step 6 copied and deleted
        self.updated = False            # --update: step 7 passed

    # ---- bookkeeping ----

    @property
    def state_file(self):
        return self.root / "work" / "make-stick" / "state.json"

    def load_state(self):
        try:
            self.state = json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            self.state = {"done": {}}
        self.state.setdefault("done", {})

    def save_state(self):
        if self.args.dry_run:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.state, indent=2) + "\n")

    def is_done(self, key):
        return key in self.state["done"]

    def mark(self, key):
        self.state["done"][key] = time.strftime("%Y-%m-%d %H:%M")
        self.save_state()

    def header(self, n, extra=""):
        print(f"\n=== Step {n} of {len(self.titles)}: {self.titles[n]}{extra} ===", flush=True)
        if NOW["step"] != "starting":
            progress_log.log("make-stick", f"--- end of {NOW['step']} after "
                             f"{progress_log.elapsed(time.monotonic() - NOW['step_start'])}")
        NOW["step"], NOW["step_start"] = f"step {n} of {len(self.titles)} ({self.titles[n]})", time.monotonic()
        progress_log.log("make-stick", f"=== {NOW['step']}{extra}")

    def skip(self, n, key):
        self.header(n, " (done on " + self.state["done"][key] + ", skipped)")

    def resume_cmd(self, size=None):
        cmd = ["./make-stick.py", "--profile", self.profile]
        if self.args.root:
            cmd += ["--root", str(self.root)]
        if self.args.out:
            cmd += ["--out", str(self.out)]
        if self.args.practice:
            cmd.append("--practice")
            if size or self.args.size:
                cmd += ["--size", size or self.args.size]
        if self.args.full_check:
            cmd.append("--full-check")
        if self.update:
            cmd.append("--update")
        if self.args.refresh:
            cmd += ["--refresh", self.args.refresh]
        if self.args.boot:
            cmd += ["--boot", "--firmware", self.args.firmware]
        if self.container:
            cmd.append("--container")
        return shlex.join(cmd)

    def key(self, step):
        """state.json's name for a finished step 3 or 4: an --update or --refresh run keeps its own."""
        return f"{step}:{self.profile}" + (":update" if self.update else "") \
            + (f":refresh={self.args.refresh}" if self.args.refresh else "")

    def refresh_args(self):
        return ["--refresh", self.args.refresh] if self.args.refresh else []

    def on_host(self, cmd, **kw):
        """Run cmd as you on this computer, with --container too (the builder container cannot see the stick)."""
        return self.run.call(cmd, host=True, **kw) if self.container else self.run.call(cmd, **kw)

    def stage_cmd(self, *rest):
        manifest = [] if self.args.manifest == ms_default_manifest() else ["--manifest", self.args.manifest]
        return [sys.executable, str(REPO / "content" / "stage.py"), *manifest, "--root", str(self.root), *rest]

    def out_args(self):
        """--out for the phase2 scripts, only when the output folder is not the build folder."""
        return [] if self.out == self.root else ["--out", str(self.out)]

    def must(self, cmd, what, **kw):
        rc, out = self.run.call(cmd, **kw)
        if rc != 0:
            raise Failed(f"{what} failed (exit code {rc}). Read its messages above.")
        return out

    # ---- step 1 ----

    def step_root(self):
        self.header(1)
        if self.args.root:
            root, source = self.args.root, "--root"
        elif os.environ.get("INFO_PREPPER_ROOT"):
            root, source = os.environ["INFO_PREPPER_ROOT"], "INFO_PREPPER_ROOT"
        elif read_config().get("INFO_PREPPER_ROOT"):
            root, source = read_config()["INFO_PREPPER_ROOT"], str(config_file())
        else:
            print("First run: where should the build folder go? It holds every download (up to about 1 TB")
            print("for usb1tb, about 100 GB for usb128) and the boot system build.")
            root = ask(f"Build folder [{DEFAULT_ROOT}]: ") or DEFAULT_ROOT
            source = "your answer"
        self.root = Path(root).expanduser().resolve()
        if self.root == Path("/"):
            raise Failed("the build folder cannot be /.")
        if self.args.out:
            out, out_source = self.args.out, "--out"
        elif os.environ.get("INFO_PREPPER_OUT"):
            out, out_source = os.environ["INFO_PREPPER_OUT"], "INFO_PREPPER_OUT"
        elif read_config().get("INFO_PREPPER_OUT"):
            out, out_source = read_config()["INFO_PREPPER_OUT"], str(config_file())
        else:
            out, out_source = str(self.root), "same as the build folder"
        self.out = Path(out).expanduser().resolve()
        if self.out == Path("/"):
            raise Failed("the output folder cannot be /.")
        if not config_file().exists():
            if self.args.dry_run:
                print(f"(Dry run: not saving it in {config_file()}.)")
            else:
                write_config(self.root, self.out)
                source += f", saved in {config_file()}"
                if self.out != self.root:
                    out_source += f", saved in {config_file()}"
        elif self.args.out and read_config().get("INFO_PREPPER_OUT") != str(self.out):
            # DEV A2 2026-12-09: --out is saved the first time it is given, and a new --out replaces it.
            if self.args.dry_run:
                print(f"(Dry run: not saving the output folder in {config_file()}.)")
            else:
                save_out(self.out)
                out_source += f", saved in {config_file()}"
        print(f"Build folder in use (INFO_PREPPER_ROOT): {self.root}   (from {source})")
        print(f"Output folder in use (INFO_PREPPER_OUT): {self.out}   (from {out_source})")
        os.environ["INFO_PREPPER_ROOT"] = str(self.root)
        os.environ["INFO_PREPPER_OUT"] = str(self.out)
        if not self.args.dry_run:
            self.root.mkdir(parents=True, exist_ok=True)
            self.out.mkdir(parents=True, exist_ok=True)
            self.lock_folders()
            self.start_progress_log()
        if self.container:
            self.run.root_label = str(self.root)
            if not self.args.dry_run:
                self.stop_leftovers()
            self.run.folders = [self.root, self.out]
            self.run.env = {"INFO_PREPPER_ROOT": str(self.root), "INFO_PREPPER_OUT": str(self.out)}
            if progress_log.path():
                self.run.env[progress_log.ENV] = progress_log.path()
                self.run.env[progress_log.START_ENV] = os.environ[progress_log.START_ENV]
            self.check_not_root_owned()
        self.load_state()

    def lock_folders(self):
        """One make-stick run per build folder and output folder at a time (DEV 2026-12-14: two runs, one left
        over, wrote the same download). The lock goes with this process, however it ends."""
        self.locks = getattr(self, "locks", [])
        for folder in dict.fromkeys([self.root, self.out]):
            path = folder / "work" / "make-stick" / "run.lock"
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                who = os.pread(fd, 200, 0).decode("utf-8", "replace").strip() or "unknown"
                os.close(fd)
                raise Failed(f"another make-stick run is using {folder} ({who}). Wait for it to finish, or stop "
                             "it (Ctrl+C in its terminal), then run this again.", step=1) from None
            os.ftruncate(fd, 0)
            os.pwrite(fd, f"process {os.getpid()}, started {time.strftime('%Y-%m-%d %H:%M')}\n".encode(), 0)
            self.locks.append(fd)

    def stop_leftovers(self):
        """--container: a builder container from an earlier run that is still running would write the same
        files as this run. This build folder's are stopped; unlabelled ones (made before 2026-12-14) stop the run
        with the command, since they could belong to a run on another build folder."""
        mine, old = self.run.leftovers()
        if mine:
            print(f"Stopping {len(mine)} builder container(s) an earlier run left running on this build folder:")
            for cid, name, _, since in mine:
                print(f"  {name} (running for {since})")
            progress_log.log("make-stick", "stopping leftover containers: " + " ".join(r[1] for r in mine))
            self.run.remove([r[0] for r in mine])
        if old:
            listing = "\n".join(f"  {name} ({image}, running for {since})" for _, name, image, since in old)
            raise Failed("builder container(s) from an earlier make-stick run are still running and may be "
                         f"writing the same files:\n{listing}\nIf no other make-stick run is going, stop them, "
                         f"then run this again:\n  podman rm -f -t 10 {' '.join(r[0] for r in old)}", step=1)

    def progress_file(self):
        return self.root / "work" / "make-stick" / "progress.log"

    def start_progress_log(self):
        """DEV A1 2026-12-14: one file, each run appended under a header; stage.py adds its lines (same variable)."""
        path = self.progress_file()
        progress_log.begin(path)
        progress_log.log("make-stick", "")
        progress_log.log("make-stick", "=" * 100)
        progress_log.log("make-stick", f"make-stick.py run started: {' '.join(sys.argv[1:])}  (process {os.getpid()}, "
                                       f"build folder {self.root}, output folder {self.out})")
        progress_log.log("make-stick", "=" * 100)
        progress_log.log("make-stick", f"=== {NOW['step']}")
        print(f"Detailed progress (watch it from another terminal):  tail -f {path}")
        NOW["step_start"] = time.monotonic()
        self.heartbeat = progress_log.Heartbeat("make-stick", self.progress_report).start()

    def progress_report(self):
        """The "still running" lines: the step, the command in front, and each background job with its log's
        newest line (the boot system build's numbered "==> N." steps say how far it got)."""
        now = time.monotonic()
        lines = [f"still running: {NOW['step']}, {progress_log.elapsed(now - NOW['step_start'])} so far"]
        if NOW["cmd"]:
            lines.append(f"  in front: {NOW['cmd'][:200]}  ({progress_log.elapsed(now - NOW['cmd_start'])} so far)")
        lines += self.copy_speed(now)
        for name, job, log, started in (("PDF and map search (step 4)", self.index_job, self.index_log(),
                                         getattr(self, "index_started", now)),
                                        ("boot system build (step 5)", self.build_job, self.build_log(),
                                         getattr(self, "build_started", now))):
            if not job:
                continue
            state = "running" if job.poll() is None else f"finished (exit code {job.poll()}), waits to be collected"
            text = ""
            try:
                with open(log, "rb") as f:
                    f.seek(max(0, os.path.getsize(log) - 20000))
                    text = f.read().decode("utf-8", "replace")
            except OSError:
                pass
            tail = [ln.strip() for ln in text.replace("\r", "\n").splitlines() if ln.strip()]
            stage = [ln for ln in tail if ln.startswith("==> ")]
            where = f"; at {stage[-1][4:]} (of 7 build steps)" if stage and "build" in name else ""
            lines.append(f"  background: {name} {state}, {progress_log.elapsed(now - started)}{where}")
            if tail:
                lines.append(f"    newest line of {log.name}: {tail[-1][:200]}")
        return lines

    def copy_speed(self, now):
        """Step 7's copy speed for the progress log (2026-12-15: DEV saw 10.7 MB/s on a usb512 --container run):
        how much the sparse image grew since the last report, the computer's load and its disk pressure (the
        share of time some program waited for a disk, /proc/pressure/io), so a slow copy shows what it shares
        the computer with."""
        img = self.image
        if not (NOW["step"].startswith("step 7 ") and img and isinstance(img, Path)):
            self.speed_mark = None
            return []
        try:
            used = img.stat().st_blocks * 512
        except OSError:
            return []
        last, self.speed_mark = getattr(self, "speed_mark", None), (now, used)
        line = f"  image: {human(used)} on disk"
        if last and now > last[0]:
            rate = max(used - last[1], 0) / (now - last[0])
            line += f", {rate / 1e6:.1f} MB/s of new data in the last {progress_log.elapsed(now - last[0])}"
        out = [line]
        facts = []
        try:
            facts.append("load " + Path("/proc/loadavg").read_text().split()[0] + f" on {os.cpu_count()} cores")
        except OSError:
            pass
        try:
            some = Path("/proc/pressure/io").read_text().split()[1]          # "avg10=12.34"
            facts.append(f"disk waits {some.split('=')[1]}% of the last 10 s")
        except (OSError, IndexError):
            pass
        if facts:
            out.append("    computer: " + ", ".join(facts))
        return out

    def not_yours(self):
        """--container: files the build writes that an earlier run with sudo left owned by root (or another user).
        In rootless podman the container's root is you, so it cannot write them (DEV's first --container run:
        "phase2/build.lock: Permission denied"). Only the folders the build writes and their direct contents are
        looked at: a folder made by root holds root's files below it, and downloads/ and staging/ are always yours."""
        uid = os.getuid()
        tops = [self.root / "phase2", self.root / "gpt-backups", self.root / "work" / "make-stick",
                self.out / "phase2", self.out / "images", self.out / "work" / "make-stick"]
        found = []
        for top in dict.fromkeys(tops):
            try:
                items = [top] + (sorted(top.iterdir()) if top.is_dir() and not top.is_symlink() else [])
            except OSError:
                items = [top]
            for item in items:
                try:
                    st = item.lstat()
                except OSError:
                    continue
                if st.st_uid != uid and not any(item.is_relative_to(f) for f in found):
                    found.append(item)
        return found

    def check_not_root_owned(self):
        found = self.not_yours()
        if not found:
            return
        names = "\n".join(f"  {p}" for p in found)
        cmd = "sudo chown -R \"$USER:\" " + " ".join(shlex.quote(str(p)) for p in found)
        msg = (f"--container runs as you, without sudo, but these were made by an earlier run with sudo and belong to "
               f"root, so the build cannot write them:\n{names}\nGive them to you once (the last sudo this needs):\n"
               f"  {cmd}\nthen run this command again. (The boot system's cached layers are then built again once, "
               "the rootless way; nothing else is lost.)")
        if self.args.dry_run:
            print(f"A real run would stop here: {msg}")
            return
        raise Failed(msg)

    # ---- step 2 ----

    def step_tools(self):
        if self.container:
            return self.step_builder()
        if self.is_done("tools"):
            return self.skip(2, "tools")
        self.header(2)
        rc, _ = self.run.call(["bash", str(REPO / "setup-dev.sh")])
        if rc != 0 and self.args.dry_run:
            print("A real run would stop here: tools are missing (bash setup-dev.sh --install installs them).")
        elif rc != 0:
            raise Failed("tools are missing on this workstation. Install them with:\n"
                         "  bash setup-dev.sh --install\n(and the pmtiles command it prints), then run me again.")
        if not self.args.dry_run:
            self.mark("tools")

    def step_builder(self):
        """Step 2 with --container: podman and the builder image instead of the workstation's own tools. The
        image is built the first time (a few minutes) and whenever its inputs change; otherwise reused."""
        self.header(2, " (the builder container)")
        cmd = ["bash", str(REPO / "phase2" / "builder" / "build.sh")]
        if self.args.dry_run:
            print("  $ " + shlex.join(cmd) + "   (builds the builder image the first time; podman, as you)")
            self.run.image = "localhost/emergency-info-builder:<hash>"
            return
        if not shutil.which(getattr(self.run, "podman", "podman")):
            raise Failed("podman is not installed. Install it once with:\n  bash setup-dev.sh --install --with rootless\n"
                         "then run me again.")
        rc, out = self.run.call(cmd, capture=True, host=True)
        lines = [ln for ln in out.splitlines() if ln.startswith("localhost/emergency-info-builder:")]
        if rc != 0 or not lines:
            print(out)
            raise Failed("building the builder image (phase2/builder/build.sh) failed. Read its messages above.")
        self.run.image = lines[-1].strip()
        print(f"Builder image: {self.run.image}")

    # ---- step 3 ----

    def download_plan(self):
        """Run `stage.py plan`, show its summary lines, save the full list. Returns (exit code, output)."""
        print("Working out what to download (one look-up per file; this takes a few minutes)...")
        rc, out = self.run.call(self.stage_cmd("plan", "--profile", self.profile, *self.refresh_args()), capture=True)
        report = self.root / "work" / "make-stick" / f"plan-{self.profile}.txt"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(out)
        for line in out.splitlines():
            if re.match(r"\s*(FAIL |NOTE |Profile total|Still to download|WARNING|A real run would stop|ERROR)", line):
                print("  " + line.strip())
        print(f"  (full list: {report})")
        if "A real run would stop here" in out or rc not in (0, 1):
            raise Failed("the download plan shows a problem (above). Fix it first.")
        return rc, out

    def step_download_question(self):
        """Step 3, first half: look up the downloads, show size and time, and ask "Continue? y/n" only when the
        download is bigger than --ask-above GB (DEV 2026-12-16: a small one just goes on). Returns True when
        there is something to download (the second half, step_download, then downloads it)."""
        key = self.key("download")
        if self.is_done(key):
            self.skip(3, key)
            return False
        self.header(3)
        plan = self.stage_cmd("download", "--profile", self.profile, *self.refresh_args())
        if self.args.dry_run:
            print(f"Would show the download size and time, ask \"Continue? y/n\" only above {self.args.ask_above:g} GB, "
                  "then run (as you, no sudo):")
            print("  $ " + shlex.join(plan))
            if not self.update:
                print("(The Linux Mint ISO is downloaded by the boot system build, step 5.)")
            return False
        rc, out = self.download_plan()
        if rc == 1:
            # DEV 2026-12-07: still stop on a failed look-up, but offer `guide` right here, so a site that
            # refuses scripts (ncvec.org at his home) does not need a second command.
            print("\nSome sites refused this program. You can fetch those files in your web browser now: each page "
                  "opens,\nyou click the file it names, and it is moved into place for you.")
            if ask("Fetch them in your browser now? y/n: ").lower() in ("y", "yes"):
                if self.container:      # your browser and your Downloads folder are on the host
                    self.run.call(self.stage_cmd("guide", "--profile", self.profile), host=True)
                else:
                    self.run.call(self.stage_cmd("guide", "--profile", self.profile))
                rc, out = self.download_plan()
        if rc == 1:
            raise Failed("some files could not be looked up (FAIL lines above). Try again later; if a site keeps "
                         "refusing, fetch those files in your browser with:\n"
                         f"  python3 content/stage.py --root {self.root} guide --profile {self.profile}\n"
                         "then run me again (files you saved by hand are used instead of the failed look-ups).")
        m = re.search(r"Still to download: ([\d.]+) (MB|GB)", out)
        todo = float(m.group(1)) * (GB if m.group(2) == "GB" else 1e6) if m else 0
        iso_done = (self.root / "phase2" / "cache" / "linuxmint-22.3-xfce-64bit.iso.done").exists()
        if self.update:
            iso_done = True             # the boot system is not built
        if not iso_done:
            todo += MINT_ISO_GB * GB
        est = ", ".join(f"{hours(todo, s)} at {s} Mbit/s" for s in SPEEDS_MBIT)
        print(f"\nTo download: {human(todo)} (content{'' if iso_done else ' plus the 3 GB Linux Mint ISO'}). "
              f"Time: {est} [GUESS: depends on your connection].")
        print("Stopping is safe: run the same command again and downloads resume where they stopped.")
        if self.args.ask_above <= 0 or todo > self.args.ask_above * GB:
            if ask("Continue? y/n: ").lower() not in ("y", "yes"):
                raise Failed("stopped at your answer. Nothing was downloaded.")
        else:
            print(f"(Not asking: {self.args.ask_above:g} GB or less. --ask-above GB changes that; 0 always asks.)")
        return True

    def step_download(self):
        """Step 3, second half: the content downloads, as you (no sudo: DEV A1 2026-12-11 keeps every root
        command in steps 5 to 9). The Linux Mint ISO comes with the boot system build (step 5)."""
        print(f"\n=== Step 3 of {len(self.titles)}: {self.titles[3]} (downloading) ===", flush=True)
        with self.run.host_podman(self.root / "work" / "make-stick" / "podman-service.log"):
            self.must(self.stage_cmd("download", "--profile", self.profile, *self.refresh_args()), "downloading the content")
        self.state["done"].pop(self.key("stage"), None)       # new downloads: link and index again
        if self.args.refresh and self.state.get("stick"):
            self.state["stick"]["done"] = []                  # and a stick written before them is written again
        self.mark(self.key("download"))

    def questions_first(self, downloading):
        """Ask everything a real run needs from you before the long part (DEV A1 2026-12-11), so it can run
        overnight: the drive to erase (step 6, checked again before its image is made) and the sudo password."""
        if not self.args.practice:
            self.step_choose(early=True)
        when = "after the downloads, " if downloading else ""
        if not self.container:      # rootless: nothing asks for a password
            self.run.start_sudo(f"Steps 5 to 11 (the boot system build, the image and the drive) run {when}as root.")
        if not self.args.practice:
            self.probe_drive()

    def probe_cmd(self, dev):
        return [sys.executable, str(REPO / "usb" / "probe_drive.py"), "--yes",
                *(["--allow-loop"] if self.test_loop_drive() else []), dev]

    def release_drive(self, dev):
        """Unmount the partitions of the picked drive that the desktop mounted (without ejecting it: Eject powers
        a stick off). The drive was picked and confirmed; nothing on it is changed."""
        for part in mounted_parts(dev):
            print(f"  {part} is mounted (the desktop does that when a stick is plugged in); unmounting it.")
            if self.container:
                rc, _ = self.run.call(["udisksctl", "unmount", "-b", part], host=True)
            else:
                rc, _ = self.run.call(["umount", part], root=True)
            if rc != 0:
                raise Failed(f"could not unmount {part} (exit code {rc}). Close any window showing the stick, "
                             f"then run: udisksctl unmount -b {part}   (not Eject, which powers the stick off), "
                             "and run me again.")

    def probe_drive(self):
        """Step 6, right after the drive is picked (DEV A33 2026-12-13): usb/probe_drive.py tests about 30 spots
        of 1 MiB from the drive's start to its end and puts their old data back, so a fake drive (smaller than
        it says) is refused now, not at step 10's read-back hours later. Not again on a drive already written."""
        if self.stick_done("written"):
            return
        dev = self.drive["dev"]
        self.release_drive(dev)
        print(f"Checking that {dev} really holds {self.drive['size'] / GB:.0f} GB (a few seconds; "
              "what is on it now is put back):")
        cmd = self.probe_cmd(dev)
        if self.container:      # as you, on this computer, like step 10 (the udev rule gives you the drive)
            rc, _ = self.run.call(cmd, input_text=dev + "\n", host=True)
        else:
            rc, _ = self.run.call(cmd, root=True, input_text=dev + "\n")
        if rc == 0:
            return
        self.state.pop("stick", None)
        self.save_state()
        if rc == 1:
            raise Failed(f"{dev} ({describe(self.drive).strip()}) did not keep what was written to it: it is "
                         "fake (smaller than it says) or damaged; the lines above say where. Do not use it. "
                         "Nothing else was done. Plug in another drive and run again; it asks for the drive again.")
        raise Failed(f"the fake-drive check could not test {dev} (exit code {rc}); the lines above say why "
                     "(for example: mounted or in use). Nothing was written. Fix that and run again.")

    # ---- step 4 ----

    def step_stage(self):
        key = self.key("stage")
        if self.is_done(key):
            return self.skip(4, key)
        self.header(4)
        # No `stage.py verify` here (DEV A1 2026-12-11): it re-read every download on every run; step 9
        # checks each copied file against CHECKSUMS.sha256, which catches the same damage.
        link = self.stage_cmd("link", "--profile", self.profile)
        index = self.stage_cmd("index", "--profile", self.profile)
        if self.args.dry_run:
            print("  $ " + shlex.join(link))
            print("  $ " + shlex.join(index) + ("" if self.update else f"   (in the background; messages go to {self.index_log()})"))
            return None
        self.must(link, "linking the staging folder")
        if self.update:                 # nothing else to do meanwhile
            self.must(index, "making the PDFs and the street map searchable")
            return self.mark(key)
        # DEV A1 2026-12-13: index (OCR, ZIMs, map search) runs while the boot system build starts and the
        # content is copied into the image; step 7 waits for it before its last copy.
        print("Making the PDFs and the street map searchable runs in the background; step 7 waits for it.")
        if spinning_disk(self.root):
            index = GENTLE + index + ["--jobs", str(SPINNING_INDEX_JOBS)]
            print(f"The build folder is on a spinning hard disk, so it runs {SPINNING_INDEX_JOBS} at a time and "
                  "gives way to step 7's copy (many readers at once make a hard disk seek, which slowed the "
                  "copy to about 10 MB/s).")
            hint = bfq_hint(self.root)
            if hint:
                print("  Its disk scheduler ignores that low priority. For a faster copy, switch it (until the next "
                      f"restart; nothing else changes):\n    {hint}")
        self.index_job = self.run.start(index, self.index_log())
        self.index_started = time.monotonic()
        self.index_key = key
        return None

    def index_log(self):
        return self.root / "work" / "make-stick" / f"index-{self.profile}.log"

    def wait_index(self):
        """Step 7, before its last copy: wait for the background index of step 4. Failed if it failed."""
        if not self.index_job:
            return
        job, self.index_job = self.index_job, None
        if job.poll() is None:
            print(f"\nWaiting for the PDF and street map search (step 4) to finish; its messages: {self.index_log()}",
                  flush=True)
        rc = job.wait()
        if rc != 0:
            try:
                tail = self.index_log().read_text(errors="replace").splitlines()[-25:]
            except OSError:
                tail = []
            print("\n".join(["--- end of " + str(self.index_log()) + " ---"] + tail + ["---"]), file=sys.stderr)
            raise Failed(f"making the PDFs searchable (stage.py index) failed (exit code {rc}). Read the end of its "
                         f"messages above, or all of them in {self.index_log()}.", step=4)
        print(f"PDF and street map search (step 4) finished; its messages: {self.index_log()}")
        self.mark(self.index_key)

    def stop_index(self):
        """A failure or Ctrl-C while index runs in the background: stop it (the next run redoes step 4)."""
        if not self.index_job:
            return
        job, self.index_job = self.index_job, None
        if job.poll() is None:
            print("Stopping the PDF and street map search (step 4); the next run redoes it.", file=sys.stderr)
            job.terminate()
            try:
                job.wait(timeout=60)
            except subprocess.TimeoutExpired:
                job.kill()
                job.wait()

    # ---- step 5 ----

    def step_build(self):
        key = "build" if self.out == self.root else f"build:{self.out}"   # a new output folder builds again
        if self.is_done(key):
            return self.skip(5, key)
        self.header(5, " (in the background)")
        cmd = ["bash", str(REPO / "phase2" / "build-mint.sh"), "--root", str(self.root), *self.out_args()]
        if self.args.dry_run:
            print("  $ " + shlex.join(self.run.sudo() + cmd) + f"   (in the background; messages go to "
                  f"{self.build_log()})")
            return None
        print("It runs while the drive is checked and the content is copied into the image (steps 6 and 7).")
        print("Step 8 waits for it.")
        self.build_job = self.run.start(cmd, self.build_log(), root=True)
        self.build_started = time.monotonic()
        self.build_key = key
        return None

    def build_log(self):
        # Not in phase2/work: build-mint.sh (as root) empties and remakes that folder, which deleted this log
        # while the build wrote to it and left the folder root's, so the next run could not open it.
        return self.out / "work" / "make-stick" / "build-mint.log"

    def wait_build(self):
        """Before step 8: wait for the background build of step 5. Failed (with the log's end) if it failed."""
        if not self.build_job:
            return
        job, self.build_job = self.build_job, None
        if job.poll() is None:
            print(f"\nWaiting for the boot system build (step 5) to finish; its messages: {self.build_log()}",
                  flush=True)
        rc = job.wait()
        if rc != 0:
            try:
                tail = self.build_log().read_text(errors="replace").splitlines()[-25:]
            except OSError:
                tail = []
            print("\n".join(["--- end of " + str(self.build_log()) + " ---"] + tail + ["---"]), file=sys.stderr)
            raise Failed(f"building the boot system (phase2/build-mint.sh) failed (exit code {rc}). Read the end "
                         f"of its messages above, or all of them in {self.build_log()}.")
        print(f"Boot system build (step 5) finished; its messages: {self.build_log()}")
        self.mark(self.build_key)

    def stop_build(self):
        """A failure or Ctrl-C while the background build runs: stop it (sudo passes the signal on)."""
        if not self.build_job:
            return
        job, self.build_job = self.build_job, None
        if job.poll() is None:
            print("Stopping the boot system build (step 5); the next run redoes it.", file=sys.stderr)
            job.terminate()
            try:
                job.wait(timeout=120)
            except subprocess.TimeoutExpired:
                job.kill()
                job.wait()

    # ---- step 6 ----

    def staging(self):
        return self.root / "staging" / self.profile

    def need_bytes(self):
        content = self.staging() / "info_partition"
        if content.is_dir() and any(content.iterdir()):
            return tree_bytes(content)
        sys.path.insert(0, str(REPO / "content"))
        import stage  # pylint: disable=import-outside-toplevel
        data = stage.load_manifest(self.args.manifest)
        return int(sum(it["size_mb"] for it in stage.select_items(data, self.profile, None)) * 1e6)

    def protected_mounts(self):
        out = set(SYSTEM_PATHS)
        for folder in [self.root] + ([self.out] if self.out != self.root else []):
            src = self.run.query(["findmnt", "-no", "TARGET", "--target", str(folder)]).strip()
            if src:
                out.add(src)
        return out

    def step_choose(self, early=False):
        """Step 6. early=True (a real run, before the downloads): only the questions; the image comes later."""
        if self.chosen_early and not early:
            d = self.recheck_drive()
            if not self.stick_done("written"):
                self.prepare_image(d["size"], self.need_bytes(),
                                   f"exactly the size of {d['name']} ({d['size']:,} bytes)")
            return d
        self.header(6, " (asked now, so the rest needs nobody at the keyboard)" if early else "")
        need = self.need_bytes()
        if self.args.practice:
            size, what = self.practice_size(need)
            self.prepare_image(size, need, what)
            return self.drive
        self.chosen_early = early
        stick = self.state.get("stick")
        drives = list_drives(self.run)
        if stick and stick.get("profile") == self.profile and stick.get("done") and stick.get("serial"):
            same = [d for d in drives if d["serial"] == stick["serial"] and d["size"] == stick["size"]]
            if same and not self.args.dry_run:
                d = same[0]
                print(f"The last run stopped part-way on this drive:\n  {describe(d)}")
                print(f"Already done on it: {', '.join(stick['done'])}.")
                if ask("Carry on with it? y = carry on, n = choose a drive and start it over: ").lower() in ("y", "yes"):
                    self.drive = d
                    return d
            self.state.pop("stick", None)
        good, skipped = candidates(drives, need, self.protected_mounts())
        print(f"This profile ({self.profile}) needs {human(need)} on the drive.")
        for d, why in skipped:
            print(f"  not offered: {d['name']} ({d['size'] / GB:.0f} GB, {d['model'] or 'unknown'}): {why}")
        if not good:
            msg = ("no USB drive big enough was found. Plug one in (removable USB drives only; internal disks "
                   "are never offered) and run again.")
            if self.args.dry_run:
                print(f"A real run would stop here: {msg}")
                return None
            raise Failed(msg)
        print("USB drives you can use (EVERYTHING on the one you pick is erased):")
        for n, d in enumerate(good, 1):
            print(f"  {n}) {describe(d)}")
        if len(good) == 1:
            d = good[0]
        else:
            pick = ask(f"Which drive? Type its number (1-{len(good)}): ")
            if not pick.isdigit() or not 1 <= int(pick) <= len(good):
                raise Failed("no drive picked. Nothing was changed.")
            d = good[int(pick) - 1]
        if d.get("sector", 512) != 512:
            raise Failed(f"{d['name']} uses {d['sector']}-byte sectors; the drive image is made with 512-byte "
                         "sectors (as every USB stick so far). Use another drive.")
        if self.args.dry_run:
            print(f"\nA real run would ERASE {d['dev']}: {describe(d)}")
            print("  It would first check the drive is not fake (a few spots written, read back and put back):")
            print("  $ " + shlex.join(self.run.sudo() + self.probe_cmd(d["dev"]))
                  + f"   (answers its question with {d['dev']})")
            self.drive = d
            self.prepare_image(d["size"], need, f"exactly the size of {d['name']} ({d['size']:,} bytes)")
            return d
        print()
        if is_emergency(d):
            print(f"!!! {d['name']} is ALREADY an emergency-info EMERGENCY drive. Making it again ERASES its content")
            print("!!! and boot system, and builds it fresh. (To change only its content in place: --update.)")
        print(f"!!! EVERYTHING ON {d['dev']} ({describe(d).strip()}) WILL BE ERASED. !!!")
        print("(It is written only at step 10, after its image is made and checked; you can leave after this.")
        print(" Only a fake-drive check comes first: a few spots written, read back and put back as they were.)")
        self.drive_access(d)
        if holds_data(d):
            print(f"!!! {d['name']} is not empty and not an EMERGENCY drive. It holds now:")
            for line in contents(d):
                print(f"!!!   {line}")
            word = d["model"] or f"ERASE {d['name']}"
            print("!!! If that is a backup or any drive you still need, unplug it and cancel.")
            answer = ask(f"Type the drive's model name ({word}) to erase it, or anything else to cancel: ")
            if " ".join(answer.split()).casefold() != " ".join(word.split()).casefold():
                raise Failed("cancelled. Nothing was changed.")
        elif ask(f"Type the drive's name ({d['name']}) to erase it, or anything else to cancel: ") != d["name"]:
            raise Failed("cancelled. Nothing was changed.")
        self.drive = d
        self.state["stick"] = {"profile": self.profile, "dev": d["dev"], "serial": d["serial"],
                               "size": d["size"], "model": d["model"], "done": []}
        self.save_state()
        if not early:
            self.prepare_image(d["size"], need, f"exactly the size of {d['name']} ({d['size']:,} bytes)")
        return d

    def same_drive(self, was):
        """The drives plugged in now that match one picked earlier: serial and size, else name, size and model."""
        drives = list_drives(self.run)
        if was["serial"]:
            return [d for d in drives if d["serial"] == was["serial"] and d["size"] == was["size"]]
        return [d for d in drives if d["dev"] == was["dev"] and d["size"] == was["size"]
                and d["model"] == was["model"]]

    def recheck_drive(self):
        """Step 6 when the drive was picked at the start: hours later, make sure the same drive (serial and
        size; device name, size and model if it has no serial) is still plugged in and still allowed, before
        its image is made and anything is written. Its /dev name may have changed if it was plugged in again."""
        self.header(6, " (picked at the start; checking it is still the same drive)")
        was = self.drive
        same = self.same_drive(was)
        if len(same) != 1:
            self.state.pop("stick", None)
            self.save_state()
            raise Failed(f"the drive you picked ({describe(was).strip()}) is not plugged in now"
                         f"{' (or more than one drive matches it)' if same else ''}. Nothing was written. "
                         "Plug it in and run again; it asks for the drive again.")
        d = same[0]
        good, skipped = candidates([d], self.need_bytes(), self.protected_mounts())
        if not good:
            self.state.pop("stick", None)
            self.save_state()
            raise Failed(f"the drive you picked can no longer be used: {skipped[0][1]}. Nothing was written.")
        if d["dev"] != was["dev"]:
            print(f"  It is now {d['dev']} (was {was['dev']}): same serial number and size.")
            self.state["stick"]["dev"] = d["dev"]
            self.save_state()
        self.drive_access(d)
        print(f"  Still plugged in: {describe(d)}")
        self.drive = d
        return d

    # ---- the drive image (steps 6 to 9) ----

    def practice_image(self):
        return self.out / "work" / "make-stick" / f"practice-{self.profile}.img"

    def image_path(self, size):
        """practice: work/make-stick/practice-<profile>.img; a real drive: images/<profile>-<bytes>.img, or the
        practice image when it is exactly this drive's size and images/ has no kept image for it (DEV
        2026-12-15: practice first, then the real stick, without copying everything again)."""
        if self.args.practice:
            return self.practice_image()
        own = self.out / "images" / f"{self.profile}-{size}.img"
        if isinstance(size, int) and not self.image_reusable(own, size) \
                and self.image_reusable(self.practice_image(), size):
            return self.practice_image()
        return own

    def practice_size(self, need):
        """--practice: (bytes, description). --size BYTES or --size /dev/sdX (the stick's size is read with lsblk;
        nothing is written to it), else the size of the kept practice image, else the profile's nominal size.
        A practice image of the stick's exact size is the one the real run then writes to that stick."""
        nominal = NOMINAL_GB[self.profile]
        arg = self.args.size
        if arg == "standard":                      # the archive size: fits any stick of the class (DEV 2026-12-15)
            sys.path.insert(0, str(REPO / "usb"))
            import archive_image  # pylint: disable=import-outside-toplevel
            arg = str(archive_image.STANDARD_BYTES[self.profile])
        if arg:
            if arg.startswith("/dev/"):
                found = [d for d in list_drives(self.run) if arg in (d["dev"], "/dev/" + d["name"])]
                if not found:
                    raise Failed(f"--size {arg}: no such drive on this computer (lsblk does not list it). Plug the "
                                 "stick in and find its name with  lsblk -d -o NAME,SIZE,TRAN,MODEL  then run "
                                 f"again:  {self.resume_cmd(size='/dev/sdX')}", step=6)
                d = found[0]
                what = f"exactly the size of {d['name']} ({d['size']:,} bytes; nothing is written to it)"
            else:
                d = {"dev": arg, "name": arg, "size": int(arg), "usb": True, "removable": True, "mounts": [],
                     "model": ""}
                what = f"a pretend drive of exactly {d['size']:,} bytes (--size)"
                if self.args.size == "standard":
                    what = (f"the {self.profile} standard size, {d['size']:,} bytes (--size standard: fits any "
                            f"\"{nominal} GB\" stick; for usb/archive_image.py)")
            _good, skipped = candidates([d], need, self.protected_mounts())
            if skipped:
                raise Failed(f"--size {arg}: the {self.profile} profile cannot use it: {skipped[0][1]}. Pick another "
                             f"stick, or another profile, and run again:  {self.resume_cmd(size='/dev/sdX')}", step=6)
            return d["size"], what
        kept = self.practice_image()
        if kept.exists() and self.image_reusable(kept, kept.stat().st_size) \
                and kept.stat().st_size != nominal * GB:
            size = kept.stat().st_size
            return size, f"the kept practice image's size, {size:,} bytes (set by an earlier --size)"
        return nominal * GB, f"a pretend {nominal} GB drive"

    def image_marker(self):
        """Written next to the image once make-usb.sh has made it; it says the image can be reused."""
        return self.image.with_suffix(".json")

    def copied_log(self):
        """rsync's list of files copied into the image since its last full check (DEV A1 2026-12-09)."""
        return self.image.with_suffix(".copied.log")

    def image_reusable(self, img, size):
        """True when the image from an earlier run can be kept: same size and make-usb.sh finished on it."""
        if self.args.fresh_image or not img.exists() or img.stat().st_size != size:
            return False
        try:
            mark = json.loads(img.with_suffix(".json").read_text())
        except (OSError, ValueError):
            return False
        return mark.get("profile") == self.profile and mark.get("size") == size and mark.get("formatted") is True

    def attach_image(self, img):
        rc, out = self.run.call(["losetup", "-fP", "--show", str(img)], root=True, capture=True)
        loop = out.strip().splitlines()[-1] if out.strip() else ""
        if rc != 0 or not loop.startswith("/dev/loop"):
            raise Failed(f"could not attach the drive image as a loop device: {out.strip()}")
        self.image_loop = loop
        return loop

    def detach_image(self):
        if self.image_loop:
            self.run.call(["losetup", "-d", self.image_loop], root=True)
            self.image_loop = None

    def wait_p1(self, dev):
        p1 = part_path(dev, 1)
        for _ in range(6):
            if os.path.exists(p1):
                break
            time.sleep(0.5)
        else:                                          # no udev (containers): ask the kernel for the partitions
            self.run.call(["partx", "-u", dev], root=True)
        return p1

    def image_p1_ok(self, loop):
        """Partition 1 of a kept image is still the exFAT info_partition (blkid reads the image itself)."""
        _rc, out = self.run.call(["blkid", "-p", "-o", "export", self.wait_p1(loop)], root=True, capture=True)
        lines = set(out.split())
        return f"PART_ENTRY_NAME={INFO_NAME}" in lines and "TYPE=exfat" in lines

    def image_file_ok(self, img):
        """--container: partition 1 of a kept image file is still the exFAT info_partition."""
        _rc, table = self.run.call(["sgdisk", "-i", "1", str(img)], capture=True)
        _rc, fs = self.run.call(["blkid", "-p", "-O", str(MIB), "-o", "export", str(img)], capture=True)
        return f"Partition name: '{INFO_NAME}'" in table and "TYPE=exfat" in fs.split()

    def prepare_image(self, size, need, what):
        """Step 6, second half: the sparse image file for this drive size, attached as a loop device."""
        img = self.image_path(size)
        self.image = img
        reuse = self.image_reusable(img, size)
        print(f"Drive image: {what}, in the file {img}")
        print(f"(sparse: it uses real disk space only for what is copied into it, about {human(need)} here).")
        if reuse:
            print("It is kept from an earlier run, so only files that changed are copied and files gone")
            print("from the staging folder are deleted. Add --fresh-image to start a new image instead.")
            if not self.args.practice and img == self.practice_image():
                print("It is your practice image (made at this drive's exact size), so this run copies only what "
                      "changed since your last practice run.")
        elif not self.args.practice and isinstance(size, int) and self.practice_image().exists():
            psize = self.practice_image().stat().st_size
            if psize != size:
                print(f"Your practice image {self.practice_image().name} is {psize:,} bytes, not this drive's "
                      f"{size:,}, so it cannot be written to this drive and a new image is made (everything is "
                      "copied again). Next time, make the practice image at the drive's size with "
                      "--practice --size /dev/sdX (the stick plugged in) or --practice --size BYTES.")
        elif img.exists():
            why = "--fresh-image" if self.args.fresh_image else "the last run did not finish making it"
            print(f"The image from an earlier run is replaced by a new one ({why}).")
        if self.args.dry_run:
            if not reuse:
                print(f"  $ truncate -s {size} {img}")
            if self.container:
                self.target = {"dev": str(img), "name": img.name}
                return
            print(f"  $ {shlex.join(self.run.sudo() + ['losetup', '-fP', '--show', str(img)])}")
            self.target = {"dev": "/dev/loopN", "name": "loopN"}
            return
        bad = fs_type(self.out) in NO_SPARSE_FS
        if bad:
            raise Failed(f"the output folder {self.out} is on a {fs_type(self.out)} disk, which cannot hold sparse "
                         "files, so the image would take the drive's full size. Use --out on a Linux disk (ext4, "
                         "xfs, btrfs).")
        used = img.stat().st_blocks * 512 if reuse else 0
        want = max(need - used, 0) + BOOT_SYSTEM_BYTES
        free = shutil.disk_usage(self.out).free
        if free < want:
            raise Failed(f"not enough free space for the drive image: needs {human(want)}, "
                         f"the output folder's disk ({self.out}) has {human(free)}.")
        img.parent.mkdir(parents=True, exist_ok=True)
        if self.container:                      # a plain file: no loop device (rootless)
            if reuse and not self.image_file_ok(img):
                print("The kept image no longer has an exFAT info_partition; making a new one.")
                reuse = False
            if not reuse:
                self.image_marker().unlink(missing_ok=True)
                img.unlink(missing_ok=True)
                with open(img, "wb") as f:
                    f.truncate(size)
            self.image_reuse = reuse
            self.target = {"dev": str(img), "name": img.name}
            if self.args.practice:
                self.drive = {"dev": str(img), "name": img.name, "size": size, "model": "practice image",
                              "serial": "", "removable": False, "usb": False, "labels": [], "partlabels": [],
                              "mounts": []}
                print(f"Practice drive: the image file {img} (nothing on a real drive is touched)")
            else:
                print(f"Nothing is written to {self.drive['dev']} before step 10.")
            return
        if reuse:
            loop = self.attach_image(img)
            if not self.image_p1_ok(loop):
                print("The kept image no longer has an exFAT info_partition; making a new one.")
                self.detach_image()
                reuse = False
        if not reuse:
            self.image_marker().unlink(missing_ok=True)
            img.unlink(missing_ok=True)
            with open(img, "wb") as f:
                f.truncate(size)
            loop = self.attach_image(img)
        self.image_reuse = reuse
        self.target = {"dev": loop, "name": os.path.basename(loop)}
        if self.args.practice:
            self.drive = {"dev": loop, "name": os.path.basename(loop), "size": size,
                          "model": "practice image", "serial": "", "removable": False, "usb": False,
                          "labels": [], "partlabels": [], "mounts": []}
            print(f"Practice drive: {loop} (nothing on a real drive is touched)")
        else:
            print(f"Image attached as {loop}. Nothing is written to {self.drive['dev']} before step 10.")

    def stick_done(self, step):
        return step in (self.state.get("stick") or {}).get("done", [])

    def stick_mark(self, step):
        self.state["stick"]["done"].append(step)
        self.save_state()

    def test_loop_drive(self):
        """The real-drive flow on a loop device (tests only, INFO_PREPPER_TEST_LOOP_DRIVE)."""
        return bool(self.drive) and self.drive["dev"] == os.environ.get("INFO_PREPPER_TEST_LOOP_DRIVE")

    def drive_access(self, d):
        """--container: you (not root) write the stick at step 10, so it must be yours to read and write: the
        udev rule of setup-dev.sh --with rootless gives the user logged in at the desktop USB disks only.
        Checked when the drive is picked, so an overnight run cannot stop at step 10 for this."""
        if not self.container or self.args.dry_run:
            return
        if os.access(d["dev"], os.R_OK | os.W_OK):
            self.had_access = True
            return
        if getattr(self, "had_access", False):        # it worked earlier in this run: a locked screen
            self.wait_for_drive_access(d["dev"])
            return
        raise Failed(f"you cannot write {d['dev']} as yourself, which --container needs (no sudo). Install the "
                     "USB rule once with:\n  bash setup-dev.sh --install --with rootless\nthen unplug the drive, "
                     "plug it in again (log in at the desktop, not over SSH) and run again. Nothing was changed.")

    def wait_for_drive_access(self, dev, poll=15):
        """--container, steps 10 and 11: the desktop's access to the drive (udev uaccess) is taken away while
        the session is not the active one, which a locked screen causes on DEV's desktop (DEV 2026-12-20:
        "Permission denied: '/dev/sdf'" after a long write; 2026-12-21: step 11 waited until the unlock). It was checked when the drive was picked, so here wait until it comes back
        rather than stop an overnight run."""
        if not self.container or self.args.dry_run or os.access(dev, os.R_OK | os.W_OK):
            return
        msg = (f"  You cannot reach {dev} right now (a locked screen can take the access away). Unlock the "
               "screen and the run carries on by itself; waiting.")
        print(msg, flush=True)
        progress_log.log("make-stick", msg.strip())
        start = time.monotonic()
        while not os.access(dev, os.R_OK | os.W_OK):
            if not os.path.exists(dev):
                raise Failed(f"{dev} is gone (unplugged?). Plug it in again and run again; finished steps are "
                             "skipped.")
            time.sleep(poll)
        took = progress_log.elapsed(time.monotonic() - start)
        print(f"  {dev} can be reached again (waited {took}); carrying on.", flush=True)
        progress_log.log("make-stick", f"  {dev} reachable again after {took}")

    def mount_p1(self, dev, readonly=False, owner=False):
        p1 = part_path(dev, 1)
        for _ in range(20):
            if os.path.exists(p1):
                break
            time.sleep(0.5)
        else:
            self.run.call(["partx", "-u", dev], root=True)
        current = self.run.query(["findmnt", "-nro", "TARGET", "--source", p1]).split("\n")[0].strip()
        if current:
            print(f"  {p1} is already mounted at {current} (by the desktop); using it.")
            return current
        mnt = f"/mnt/emergency-info-{os.path.basename(dev)}"
        self.must(["mkdir", "-p", mnt], "making the mount folder", root=True)
        flags = (["ro"] if readonly else []) + ([f"uid={os.getuid()}", f"gid={os.getgid()}"] if owner else [])
        opts = ["-o", ",".join(flags)] if flags else []
        rc, _ = self.run.call(["mount", "-t", "exfat", *opts, p1, mnt], root=True)
        if rc != 0:
            print("  (no exFAT in this kernel; trying exfat-fuse)")
            self.must(["mount.exfat-fuse", *opts, p1, mnt], f"mounting {p1}", root=True)
        self.mounted_by_us = mnt
        return mnt

    def unmount(self):
        if self.udisks_part:
            part, self.udisks_part = self.udisks_part, None
            self.on_host(["sync"])
            rc, _ = self.on_host(["udisksctl", "unmount", "-b", part])
            if rc != 0:
                raise Failed(f"could not unmount {part}. Close any window showing the stick, then run: "
                             f"udisksctl unmount -b {part}")
        if self.mounted_by_us:
            mnt, self.mounted_by_us = self.mounted_by_us, None
            self.run.call(["sync"])
            self.must(["umount", mnt], f"unmounting {mnt}", root=True)
            self.run.call(["rmdir", mnt], root=True)

    def step_image(self):
        if self.container:
            return self.step_image_file()
        dev = self.target["dev"]
        mk = ["bash", str(REPO / "usb" / "make-usb.sh"), "--yes", "--allow-loop", "--staging", str(self.root), dev]
        src = f"{self.staging() / 'info_partition'}/"
        if self.args.dry_run:
            self.header(7)
            print("  $ " + shlex.join(self.run.sudo() + mk) + f"   (answers its question with {dev})")
            print("  $ " + shlex.join(self.run.sudo() + RSYNC + [src, "<image mount>/"]))
            return
        if self.image_reuse:
            self.header(7, " (image kept: not erased; copying only what changed)")
        else:
            self.header(7)
            self.must(mk, "partitioning and formatting the image (usb/make-usb.sh)", root=True, input_text=dev + "\n")
            self.image_marker().write_text(json.dumps(
                {"profile": self.profile, "size": self.image.stat().st_size, "formatted": True}) + "\n")
        log = self.copied_log()                    # step 9 then reads only what was copied (a new image: all)
        if not self.image_reuse:
            log.unlink(missing_ok=True)            # rsync (root) may own the old one
            log.write_text("ALL\n")
        rsync = RSYNC + [f"--log-file={log}", "--log-file-format=%i %n"]
        mnt = self.mount_p1(dev)
        try:
            if self.index_job and self.index_job.poll() is None:
                # Step 4's index is still writing into staging: copy everything else now, then the full copy.
                print("Copying everything but the search files while step 4 makes them (first copy).", flush=True)
                self.must(rsync + INDEX_EXCLUDES + [src, mnt.rstrip("/") + "/"],
                          "copying the content into the image (rsync, first copy)", root=True)
                self.unmount()
                self.wait_index()
                mnt = self.mount_p1(dev)
                print("Copying again, now with the search files and checksum list (last copy).", flush=True)
            else:
                self.wait_index()
            self.must(rsync + [src, mnt.rstrip("/") + "/"], "copying the content into the image (rsync)", root=True)
        finally:
            self.unmount()

    def step_image_file(self):
        """Step 7 with --container: make-usb.sh --image and rsync through the patched exfat-fuse, in the
        builder container, on the image file itself (no loop device, no root)."""
        img = str(self.image)
        mk = ["bash", str(REPO / "usb" / "make-usb.sh"), "--yes", "--image", img]
        src = f"{self.staging() / 'info_partition'}/"
        if self.args.dry_run:
            self.header(7)
            print("  $ " + shlex.join(mk) + f"   (in the builder container; answers its question with {img})")
            print("  $ " + shlex.join(["bash", str(WITH_P1), img] + RSYNC + [src, "@P1@/"]))
            return
        if self.image_reuse:
            self.header(7, " (image kept: not erased; copying only what changed)")
        else:
            self.header(7)
            self.must(mk, "partitioning and formatting the image (usb/make-usb.sh --image)", input_text=img + "\n")
            self.image_marker().write_text(json.dumps(
                {"profile": self.profile, "size": self.image.stat().st_size, "formatted": True}) + "\n")
        log = self.copied_log()
        if not self.image_reuse:
            log.unlink(missing_ok=True)
            log.write_text("ALL\n")
        rsync = ["bash", str(WITH_P1), img] + RSYNC + [f"--log-file={log}", "--log-file-format=%i %n"]
        if self.index_job and self.index_job.poll() is None:
            print("Copying everything but the search files while step 4 makes them (first copy).", flush=True)
            self.must(rsync + INDEX_EXCLUDES + [src, "@P1@/"], "copying the content into the image (rsync, first copy)")
            self.wait_index()
            print("Copying again, now with the search files and checksum list (last copy).", flush=True)
        else:
            self.wait_index()
        self.must(rsync + [src, "@P1@/"], "copying the content into the image (rsync)")

    def step_tail(self):
        dev = self.target["dev"]
        cmd = ["bash", str(REPO / "phase2" / "write-tail.sh"), "--root", str(self.root), *self.out_args(),
               "--yes", *([] if self.container else ["--allow-loop"])]
        if self.image_reuse:
            cmd.append("--replace")      # a kept image already has (or may have part of) the boot system
        cmd += ["--image", dev] if self.container else [dev]
        self.header(8)
        if self.args.dry_run:
            print("  $ " + shlex.join(self.run.sudo() + cmd) + f"   (answers its question with {dev})")
            return
        self.must(cmd, "writing the boot system into the image (phase2/write-tail.sh)", root=not self.container,
                  input_text=dev + "\n")

    def checks(self, dev, mnt_label, quick=False, only_copied=None, loop=False):
        if self.container:
            return self.checks_file(dev, quick, only_copied)
        st = [sys.executable, str(REPO / "usb" / "self_test.py"), "--staging", str(self.staging()), "--device", dev]
        if quick:
            st.append("--quick")
        if only_copied:
            st += ["--only-copied", str(only_copied)]
        chk = ["bash", str(REPO / "phase2" / "write-tail.sh"), "--root", str(self.root), *self.out_args(), "--check",
               *(["--allow-loop"] if loop else []), dev]
        if self.args.dry_run:
            print("  $ " + shlex.join(self.run.sudo() + st + [mnt_label]))
            print("  $ " + shlex.join(self.run.sudo() + chk))
            return True
        mnt = self.mount_p1(dev, readonly=True)
        try:
            rc1, _ = self.run.call(st + [mnt], root=True)
        finally:
            self.unmount()
        rc2, _ = self.run.call(chk, root=True)
        return rc1 == 0 and rc2 == 0

    def checks_file(self, img, quick=False, only_copied=None):
        """Step 9 with --container: self_test.py --image with partition 1 mounted read-only through the
        patched exfat-fuse, and write-tail.sh --check --image, in the builder container."""
        st = [sys.executable, str(REPO / "usb" / "self_test.py"), "--staging", str(self.staging()), "--image", img]
        if quick:
            st.append("--quick")
        if only_copied:
            st += ["--only-copied", str(only_copied)]
        st = ["bash", str(WITH_P1), "--ro", img] + st + ["@P1@"]
        chk = ["bash", str(REPO / "phase2" / "write-tail.sh"), "--root", str(self.root), *self.out_args(), "--check",
               "--image", img]
        if self.args.dry_run:
            print("  $ " + shlex.join(st))
            print("  $ " + shlex.join(chk))
            return True
        self.clear_check_leftovers(img)
        rc1, _ = self.run.call(st)
        rc2, _ = self.run.call(chk)
        return rc1 == 0 and rc2 == 0

    def clear_check_leftovers(self, img):
        """write-tail.sh --check --image copies the boot partitions into a scratch folder and removes it when it
        ends; a run that was stopped meanwhile leaves it, and the next check refused to start ("... is in the
        way"), which counted as a failed drive and made make-stick forget the written stick (DEV 2026-12-23).
        This run holds the run lock, so no other check is using it: remove it."""
        for left in (Path(f"{img}.tail.tmp"),
                     self.out / "work" / f"write-tail-{os.path.basename(img)}.tail.tmp"):
            if left.exists() and not str(left).startswith("/dev/"):
                print(f"  (removing {left}, left by an earlier run that was stopped during a check)")
                progress_log.log("make-stick", f"  removing leftover {left}")
                shutil.rmtree(left, ignore_errors=True)

    def step_check_image(self):
        """Step 9: the image before any drive is written. A kept image: only the files copied since its last
        full check are re-read (DEV A1 2026-12-09); a new one: every file."""
        self.header(9)
        log = self.copied_log() if not self.args.dry_run and self.copied_log().exists() else None
        if log and self.args.full_check:
            print("--full-check: every file's checksum is read, not only the files copied since the last check.")
            log = None
        ok = self.checks(self.target["dev"], "<image mount>", only_copied=log, loop=True)
        if self.args.dry_run:
            return True
        if ok:
            self.copied_log().unlink(missing_ok=True)       # everything copied so far has been checked
        else:                                              # rsync would not recopy a damaged file of the same size
            self.image_marker().unlink(missing_ok=True)
            print("The next run makes a new image and checks every file. If the same files fail again, a "
                  "download itself may be damaged: check them all with\n"
                  f"  python3 content/stage.py --root {self.root} verify --profile {self.profile}",
                  file=sys.stderr)
        return ok

    # ---- the drive (steps 10 and 11) ----

    def step_write(self):
        dev = self.drive["dev"]
        self.header(10)
        compare = self.written_before()
        cmd = [sys.executable, str(REPO / "usb" / "write_image.py"), "--yes",
               *(["--allow-loop"] if self.test_loop_drive() else []), *(["--compare"] if compare else []),
               str(self.image), dev]
        if self.args.dry_run:
            print("  $ " + shlex.join(self.run.sudo() + cmd) + f"   (answers its question with {dev}"
                  + (", as you, on this computer)" if self.container else ")"))
            return
        if compare:
            print("This image was written to this drive before (same serial number), so only the pieces that")
            print("changed are written: each piece is read from the drive first (DEV A1 2026-12-11).")
        self.detach_image()
        self.release_drive(dev)
        if self.container:
            # As you, on this computer, not in the container: write_image.py's refusals (USB or removable
            # only, whole drive, not mounted anywhere, same size as the image) read this computer's own
            # /sys and mount table, which a container would not show; the udev rule gives you the drive.
            self.drive_access(self.drive)
            self.must(cmd, f"writing the image to {dev} (usb/write_image.py)", input_text=dev + "\n", host=True)
        else:
            self.must(cmd, f"writing the image to {dev} (usb/write_image.py)", root=True, input_text=dev + "\n")
        self.stick_mark("written")
        self.remember_written()

    def written_before(self):
        """True when the image's marker lists this drive's serial: it was written from this image (an
        earlier version of it) before, so most of it should already match."""
        serial = self.drive.get("serial") or ""
        if not serial or self.args.dry_run:
            return False
        try:
            mark = json.loads(self.image_marker().read_text())
        except (OSError, ValueError):
            return False
        return serial in mark.get("written_to", [])

    def remember_written(self):
        serial = self.drive.get("serial") or ""
        try:
            mark = json.loads(self.image_marker().read_text())
        except (OSError, ValueError):
            return
        if serial and serial not in mark.setdefault("written_to", []):
            mark["written_to"].append(serial)
            self.image_marker().write_text(json.dumps(mark) + "\n")

    def step_check_drive(self):
        """Step 11: layout, folders, PDFs, same checksum list as staging, boot system. Every file's checksum
        is not read again: step 10 read every written byte back (image = drive) and step 9 checked the image
        against staging (DEV A1 2026-12-11)."""
        self.header(11)
        dev = self.drive["dev"]
        if self.container:
            # In the builder container, which sees this one drive only; read-only: partition 1 through the
            # patched exfat-fuse at its offset, the boot partitions copied out (write-tail.sh --check --image).
            self.drive_access(self.drive)
            self.run.devices = [dev]
            try:
                return self.checks(dev, "<drive mount>", quick=True)
            finally:
                self.run.devices = []
        if not self.args.dry_run:
            self.run.call(["partx", "-u", dev], root=True)
        return self.checks(dev, "<drive mount>", quick=True, loop=self.test_loop_drive())

    # ---- --update: changed files straight onto a finished stick (DEV 2026-12-23) ----

    def mount_stick(self, readonly):
        """Partition 1 of the picked stick, mounted for you to read (and write). Whatever the desktop mounted is
        unmounted first, so step 7 reads the stick itself, not this computer's memory of it."""
        dev = self.drive["dev"]
        self.release_drive(dev)
        if not self.container:
            return Path(self.mount_p1(dev, readonly=readonly, owner=True))
        part = part_path(dev, 1)
        rc, out = self.on_host(["udisksctl", "mount", "-b", part, *(["-o", "ro"] if readonly else [])], capture=True)
        m = re.search(r" at (/.+?)\.?\s*$", out)
        if rc != 0 or not m:
            raise Failed(f"could not mount {part}: {out.strip() or f'exit code {rc}'}\nIf the screen was locked, "
                         "unlock it and run again.")
        self.udisks_part = part
        return Path(m.group(1))

    def staged_sums(self):
        try:
            return read_sums((self.staging() / "info_partition" / "CHECKSUMS.sha256").read_text())
        except OSError:
            return {}

    def stick_sums(self, mnt):
        try:
            return read_sums((mnt / "CHECKSUMS.sha256").read_text())
        except (OSError, UnicodeDecodeError):
            raise Failed(f"{self.drive['name']} has no readable CHECKSUMS.sha256, so it is not a finished stick and "
                         "cannot be updated. Make it with a full run (without --update).") from None

    def pending_file(self):
        """The files an update of this stick was copying, kept until it passes: an interrupted or failed update
        copies and checks them again whatever the stick's own list says."""
        name = re.sub(r"[^A-Za-z0-9._-]", "_", self.drive["serial"] or str(self.drive["size"]))
        return self.root / "work" / "make-stick" / f"update-{name}.json"

    def pending(self):
        try:
            return set(json.loads(self.pending_file().read_text()))
        except (OSError, ValueError):
            return set()

    @staticmethod
    def on_stick(mnt, rel):
        """Size of a file on the stick, or None."""
        try:
            return (mnt / rel).stat().st_size
        except OSError:
            return None

    def going(self, mnt, old, new):
        """Files on the stick whose book or document this profile no longer has (a newer date is the same one)."""
        keep = {undated(r) for r in new}
        return {r: n for r in old if undated(r) not in keep and "/covers/" not in r and (n := self.on_stick(mnt, r)) is not None}

    def step_pick_stick(self):
        """Step 5, asked before the downloads: a finished stick, and what this profile would take away from it."""
        self.header(5, " (asked now, so the rest needs nobody at the keyboard)")
        good, skipped = candidates(list_drives(self.run), self.need_bytes(), self.protected_mounts())
        for d in [d for d in good if not is_finished_stick(d)]:
            skipped.append((d, "not a finished EMERGENCY stick; make it with a full run (without --update)"))
        good = [d for d in good if is_finished_stick(d)]
        for d, why in skipped:
            print(f"  not offered: {d['name']} ({d['size'] / GB:.0f} GB, {d['model'] or 'unknown'}): {why}")
        if self.args.dry_run:
            for d in good:
                print(f"  could be updated: {describe(d)}")
            print("A real run would ask which stick, then: copy the files whose checksum differs from the stick's own "
                  "list,\ndelete the ones this profile no longer has, and read every copied file back.")
            return
        if not good:
            raise Failed("no finished EMERGENCY stick big enough for this profile is plugged in. Plug it in and run "
                         "again.")
        for n, d in enumerate(good, 1):
            print(f"  {n}) {describe(d)}")
        pick = "1" if len(good) == 1 else ask(f"Which stick? Type its number (1-{len(good)}): ")
        if not pick.isdigit() or not 1 <= int(pick) <= len(good):
            raise Failed("no stick picked. Nothing was changed.")
        self.drive = d = good[int(pick) - 1]
        self.had_access = self.container and os.access(d["dev"], os.R_OK | os.W_OK)
        new = self.staged_sums()
        if not new:
            raise Failed(f"this build folder has no staging folder for {self.profile} yet, so the stick was not made from "
                         "it. Check --profile, or make the stick with a full run (without --update).")
        if not self.container:
            self.run.start_sudo("Mounting the stick needs root.")
        mnt = self.mount_stick(readonly=True)
        try:
            going = self.going(mnt, self.stick_sums(mnt), new)
        finally:
            self.unmount()
        self.will_go = sum(going.values())
        word = d["name"]
        print(f"\n{d['name']} will be updated in place to profile {self.profile}. Nothing is formatted.")
        if going:
            print(f"This profile does not have {len(going)} file(s) ({human(self.will_go)}) that are on the stick; "
                  "they will be DELETED from it:")
            for rel in sorted(going, key=going.get, reverse=True)[:8]:
                print(f"  {human(going[rel])}  {rel}")
            if self.will_go > d["size"] // 20:
                word = "DELETE"
                print(f"!!! That is a lot. Is {self.profile} really this stick's profile?")
        if ask(f"Type {word} to update it, or anything else to cancel: ") != word:
            raise Failed("cancelled. Nothing was changed.")

    def update_plan(self, mnt):
        """{"copy": {file: (new size, size on the stick or None)}, "delete": {file: size}} by the two checksum lists."""
        src = self.staging() / "info_partition"
        old, new, pend = self.stick_sums(mnt), self.staged_sums(), self.pending()
        copy = {}
        for rel, digest in new.items():
            size, have = (src / rel).stat().st_size, self.on_stick(mnt, rel)
            if have != size or old.get(rel) != digest or rel in pend:
                copy[rel] = (size, have)
        names = {r.lower() for r in new}                # exFAT: Book.pdf and book.pdf are one file
        gone = {r: n for r in sorted(set(old) | pend) if r != "CHECKSUMS.sha256" and r.lower() not in names
                and (n := self.on_stick(mnt, r)) is not None}
        return {"copy": copy, "delete": gone, "old": old, "new": new}

    def delete_from_stick(self, mnt, files):
        for rel in files:
            (mnt / rel).unlink()
            for folder in (mnt / rel).parents:
                if folder == mnt or folder.parent == mnt:       # the topic folders stay, even empty
                    break
                try:
                    folder.rmdir()                      # only when it is empty now
                except OSError:
                    break

    def step_copy_changes(self):
        """Step 6. New files are complete before they replace old ones (a temporary folder on the stick), and the
        stick's CHECKSUMS.sha256 comes last."""
        self.header(6)
        same = self.same_drive(self.drive)
        if len(same) != 1:
            raise Failed(f"the stick you picked ({describe(self.drive).strip()}) is not plugged in now. Nothing was "
                         "changed on it. Plug it in and run again.")
        self.drive = same[0]
        if getattr(self, "had_access", False):
            self.wait_for_drive_access(self.drive["dev"])       # a locked screen
        mnt = self.mount_stick(readonly=False)
        try:
            shutil.rmtree(mnt / UPDATE_TEMP, ignore_errors=True)        # left by an interrupted update
            plan = self.changes = self.update_plan(mnt)
            copy, gone = plan["copy"], plan["delete"]
            print(f"To copy: {len(copy)} file(s), {human(sum(n for n, _ in copy.values()))}. To delete: {len(gone)} old "
                  f"file(s), {human(sum(gone.values()))}. Unchanged: {len(plan['new']) - len(copy)} file(s).")
            lost = sum(self.going(mnt, plan["old"], plan["new"]).values())
            if lost > self.will_go + GB:
                raise Failed(f"after the downloads this would delete {human(lost)} of content that has no newer version, "
                             f"not the {human(self.will_go)} you agreed to. Read step 4's messages above for missing "
                             "items. Nothing was changed on the stick; run again to see the list and decide.")
            if not copy and not gone and plan["old"] == plan["new"]:
                return
            free = shutil.disk_usage(mnt).free
            need = (sum(n - (old or 0) for n, old in copy.values()) + max([old or 0 for _, old in copy.values()] or [0])
                    + UPDATE_SPARE + MIB * len(copy) // 4)
            if need > free + sum(gone.values()):
                raise Failed(f"not enough room on the stick: the update needs {human(need)}, and there is {human(free)} free "
                             f"plus {human(sum(gone.values()))} in old files. Nothing was changed on it. Remove files you put "
                             "there yourself, or make the stick again with a full run (without --update).")
            self.pending_file().write_text(json.dumps(sorted(self.pending() | set(copy))) + "\n")
            if need > free:
                print("Deleting the old files first, to make room.")
                self.delete_from_stick(mnt, gone)
                gone = {}
            (mnt / UPDATE_TEMP).mkdir()
            src = f"{self.staging() / 'info_partition'}/"
            # --ignore-times: the checksums said what to copy; rsync would skip a new file of the old size and time
            rsync = ["rsync", "-tOL", "--ignore-times", f"--temp-dir={UPDATE_TEMP}", "--info=progress2"]
            if copy:
                names = self.root / "work" / "make-stick" / "update-files.txt"
                names.write_text("".join(f"{r}\0" for r in sorted(copy)))
                self.copy_to_stick(rsync + ["--from0", f"--files-from={names}", src, f"{mnt}/"])
            self.delete_from_stick(mnt, gone)
            self.copy_to_stick(rsync + [f"{src}CHECKSUMS.sha256", f"{mnt}/"])
            shutil.rmtree(mnt / UPDATE_TEMP, ignore_errors=True)
        except OSError as e:
            raise Failed(f"writing the stick failed: {e}") from None
        finally:
            self.unmount()

    def copy_to_stick(self, cmd):
        rc, _ = self.on_host(cmd)
        if rc != 0:
            raise Failed(f"copying to the stick (rsync) failed (exit code {rc}). Read its messages above.")

    def step_check_stick(self):
        """Step 7: every copied file is read back from the stick (--full-check: every file)."""
        self.header(7)
        log = self.root / "work" / "make-stick" / "update-copied.log"
        log.write_text("".join(f">f+++++++++ {r}\n" for r in sorted(self.changes["copy"])))    # rsync's log format
        mnt = self.mount_stick(readonly=True)
        try:
            rc, _ = self.on_host([sys.executable, str(REPO / "usb" / "self_test.py"), "--staging", str(self.staging()),
                                  *([] if self.args.full_check else ["--only-copied", str(log)]), str(mnt)])
        finally:
            self.unmount()
        if rc == 0:
            self.pending_file().unlink(missing_ok=True)
        return rc == 0

    def update_flow(self):
        """--update, after step 2. Yields each step's number before it runs; the last value is the result."""
        yield 3
        downloading = self.step_download_question()
        yield 5
        self.step_pick_stick()
        yield 3
        if downloading:
            self.step_download()
        yield 4
        self.step_stage()
        if self.args.dry_run:
            return
        yield 6
        self.step_copy_changes()
        yield 7
        self.updated = self.step_check_stick()

    # ---- practice boot (--boot) ----

    def boot_cmd(self):
        return ["bash", str(REPO / "phase2" / "vm-test.sh"), "--image", str(self.image or self.image_path(0)),
                "--interactive", "--wifi", "--firmware", self.args.firmware]

    def check_boot_tools(self):
        """Before the long build: --boot needs QEMU (and OVMF for UEFI) at the end."""
        missing = []
        if not shutil.which("qemu-system-x86_64"):
            missing.append("qemu-system-x86")
        if self.args.firmware == "uefi" and not os.path.exists(OVMF_CODE):
            missing.append("ovmf")
        if missing:
            msg = (f"--boot needs {' and '.join(missing)}: sudo apt install {' '.join(missing)}  "
                   "(or bash setup-dev.sh --install --all)")
            if self.args.dry_run:
                print(f"NOTE: {msg}")
            else:
                raise Failed(msg)

    def boot_practice(self):
        """Start the finished practice image in a virtual machine and wait until it is closed."""
        fw = {"uefi": "UEFI", "bios": "legacy BIOS"}[self.args.firmware]
        print(f"\n=== Boot the practice drive in a virtual machine ({fw}) ===", flush=True)
        if self.args.dry_run:
            print("  $ " + shlex.join(self.boot_cmd()))
            return
        self.detach_image()                            # the VM reads the image file itself
        print("This shows what a laptop booted from the drive shows: boot menu, splash, then the desktop with")
        print("the home page. Use it with the mouse and keyboard. Close it with Shut down on its desktop.")
        print("It has a pretend WiFi chip, so the hotspot starts and the home page shows the phone strip, but")
        print("no phone can join it. It has no network or Internet, as in a disaster. The pretend chip is taken")
        print("out of the image's boot menu again when the virtual machine is closed.")
        rc, _ = self.run.call(self.boot_cmd(), host=True) if self.container else self.run.call(self.boot_cmd())
        if rc != 0:
            print(f"WARNING: the virtual machine did not start or stopped with an error (exit code {rc}). "
                  "The practice drive itself passed.", file=sys.stderr)

    # ---- clean-up ----

    def cleanup(self):
        try:
            self.unmount()
        except Failed as e:
            print(f"WARNING: {e}")
        self.detach_image()
        img = self.image
        if img and img.exists():
            nxt = "practice run" if self.args.practice else f"{self.profile} drive of exactly this size"
            if img == self.practice_image() and img.stat().st_size != NOMINAL_GB[self.profile] * GB:
                nxt = f"practice run or {self.profile} drive of exactly {img.stat().st_size:,} bytes"
            print(f"Drive image kept for the next {nxt} (only changes are copied then): {img}")
            print(f"  It uses {human(img.stat().st_blocks * 512)} of disk space. Delete it (and "
                  f"{self.image_marker().name}, {self.copied_log().name}) to free that; --fresh-image makes "
                  "a new one.")
            others = [p for p in img.parent.glob("*.img") if p != img] if not self.args.practice else []
            for p in others:
                print(f"  Also kept, for another drive size: {p.name} ({human(p.stat().st_blocks * 512)})")

    # ---- all of it ----

    def pending_left(self):
        return bool(self.root and self.drive and self.pending_file().exists())

    def update_result(self):
        if self.args.dry_run:
            print("\nDRY RUN finished. Nothing was changed. Run it again without --dry-run to do it.")
            return 0
        name = f"{self.drive['name']} ({self.drive['model'] or 'unknown model'}, {self.drive['size'] / GB:.0f} GB)"
        print("\n" + "=" * 60)
        if not self.updated:
            print(f"FAIL: stick {name} did NOT pass the checks above. Do not use it.\n"
                  f"Run again to copy those files again:  {self.resume_cmd()}", file=sys.stderr)
            return 1
        for key in (self.key("download"), self.key("stage"), "tools"):
            self.state["done"].pop(key, None)              # the next run looks for new content again
        self.save_state()
        print(f"PASS: stick {name} has the current {self.profile} content "
              f"({len(self.changes['copy'])} file(s) copied, {len(self.changes['delete'])} deleted). Unplug it.")
        print("Its boot system was not changed. After changes in phase2/, do a full run (without --update).")
        return 0

    def main(self):
        mode = " (DRY RUN: nothing is changed)" if self.args.dry_run else (
            " (UPDATE: changed content only, onto a finished stick)" if self.update else
            " (PRACTICE: on a disk image, not a real drive)" if self.args.practice else "")
        print(f"emergency-info make-stick: profile {self.profile}{mode}")
        step = 1
        ok = False
        try:
            if self.args.boot:
                self.check_boot_tools()
            self.step_root()
            step = 2
            self.step_tools()
            if self.update:
                for step in self.update_flow():
                    pass
                ok = self.updated
                return self.update_result()
            step = 3
            downloading = self.step_download_question()
            if not self.args.dry_run:
                step = 6
                self.questions_first(downloading)
            step = 3
            if downloading:
                self.step_download()
            step = 4
            self.step_stage()
            step = 5
            self.step_build()
            step = 6
            if self.step_choose() is None:
                if not self.args.practice:
                    print("\n(Dry run: steps 7 to 11 shown for the drive you plug in.)")
                self.drive = {"dev": "/dev/sdX", "name": "sdX", "size": 0}
                self.image = self.image_path("<bytes>")
                self.target = {"dev": "/dev/loopN", "name": "loopN"}
            if not self.args.practice and self.stick_done("written"):
                print("\n(The image was already written to this drive; only step 11 is left.)")
                step = 4
                self.wait_index()
                step = 5
                self.wait_build()
                ok = True
            else:
                step = 7
                self.step_image()
                step = 5
                self.wait_build()
                step = 8
                self.step_tail()
                step = 9
                ok = self.step_check_image()
            if self.args.practice:
                if self.args.boot:
                    if ok:
                        self.boot_practice()
                    else:
                        print("\nThe practice drive did not pass, so it is not started in a virtual machine.")
            elif ok:
                if not self.stick_done("written"):
                    step = 10
                    self.step_write()
                step = 11
                ok = self.step_check_drive()
        except Failed as e:
            self.stop_index()
            self.stop_build()
            step = e.step or step
            print(f"\nFAILED at step {step} ({self.titles[step]}): {e}", file=sys.stderr)
            progress_log.log("make-stick", f"FAILED at step {step} ({self.titles[step]}): {e}")
            if self.update:
                if self.pending_left():
                    print("The stick is only partly updated; finish the update before you use it.", file=sys.stderr)
            elif step >= 10 and not self.args.practice:
                print("The drive is not finished; do not use it yet.", file=sys.stderr)
            elif step >= 7 and not self.args.practice:
                print(f"The USB drive was not changed (only its image, {self.image}).", file=sys.stderr)
            if self.root and not self.args.dry_run:
                print(f"To carry on (finished steps are skipped):  {self.resume_cmd()}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            self.stop_index()
            self.stop_build()
            print(f"\nStopped at step {step}. To carry on:  {self.resume_cmd()}", file=sys.stderr)
            progress_log.log("make-stick", f"stopped (Ctrl+C or a signal) at step {step}")
            return 130
        finally:
            try:
                self.stop_index()
                self.stop_build()             # before the ticket goes: never leave the build running
                if self.container and hasattr(self.run, "remove_all"):
                    self.run.remove_all()     # no builder container outlives the run
                if not self.args.dry_run:
                    self.cleanup()
            finally:
                self.run.stop_sudo()          # no sudo ticket is left behind, whatever happened
                if self.heartbeat:
                    self.heartbeat.stop()
                progress_log.log("make-stick", f"--- end of {NOW['step']}; run ended (ok={ok})")
                progress_log.end()
                for fd in getattr(self, "locks", []):
                    os.close(fd)              # the next run may start
                self.locks = []
        name = f"{self.drive['name']} ({self.drive.get('model') or 'unknown model'}, " \
               f"{self.drive.get('size', 0) / GB:.0f} GB)" if self.drive.get("size") else self.drive["name"]
        print("\n" + "=" * 60)
        if self.args.dry_run:
            print("DRY RUN finished. Nothing was changed. Run it again without --dry-run to do it.")
            return 0
        if ok:
            print(f"PASS: drive {name} is ready (profile {self.profile}).")
            if not self.args.practice:
                print("Unplug it and label it. To boot it: Secure Boot off, boot menu, pick the USB (START-HERE.pdf).")
            self.state = {"done": {}}                  # the next run starts fresh
            self.save_state()
            return 0
        if step <= 9 and not self.args.practice:
            print(f"FAIL: the drive image did NOT pass the checks above. {self.drive['dev']} was not written.",
                  file=sys.stderr)
        else:
            print(f"FAIL: drive {name} did NOT pass the checks above. Do not use it.", file=sys.stderr)
        print(f"Run again to remake it:  {self.resume_cmd()}", file=sys.stderr)
        if not self.args.practice:
            self.state.pop("stick", None)              # remake from step 6: a failed check means start over
            self.save_state()
        return 1


def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--profile", required=True, choices=PROFILES,
                    help="which content goes on the drive: usb64 (64 GB drive), usb128, usb256, usb512, usb1tb")
    ap.add_argument("--root", help="build folder (default: INFO_PREPPER_ROOT, then the saved setting, "
                                   "then it asks)")
    ap.add_argument("--out", help="output folder for the boot system build (phase2/out, work, layers) and "
                                  "the drive images (images/, and the --practice image), for example on another disk (default: "
                                  "INFO_PREPPER_OUT, then the saved setting, then the build folder)")
    ap.add_argument("--dry-run", action="store_true", help="print every step and the drive it would erase; "
                                                           "change nothing")
    ap.add_argument("--practice", action="store_true", help="steps 1 to 9 only, on an image of the profile's "
                                                            "nominal size; no real USB drive is written")
    ap.add_argument("--size", metavar="BYTES|/dev/sdX|standard", help="with --practice: make the practice image exactly "
                    "this size (a number of bytes, or a plugged-in stick whose size is read; nothing is written to it), so "
                    "the real run for a stick of that size writes this image and copies only what changed; standard: "
                    "the profile's archive size, a little under the smallest stick of its class, so the image fits "
                    "any of them (usb/archive_image.py). Kept for the next practice runs (default: the kept image's "
                    "size, else the profile's nominal size)")
    ap.add_argument("--fresh-image", action="store_true", help="make a new drive image from scratch (format, "
                    "copy everything) instead of keeping the one from the last run of the same size")
    ap.add_argument("--full-check", action="store_true", help="step 9 reads every file's checksum, also on a "
                    "kept image (normally only the files copied since its last full check)")
    ap.add_argument("--update", action="store_true", help="quick update of a finished stick: download and stage what is "
                    "new, copy only changed files straight onto the plugged-in stick, delete the ones the profile no "
                    "longer has, and read the copied files back; no image, no formatting, boot system unchanged "
                    "(with --full-check it reads every file on the stick)")
    ap.add_argument("--refresh", metavar="ITEMS", help="comma-separated item ids for step 3 to fetch again although the "
                    "store has files of the same name (stage.py download --refresh)")
    ap.add_argument("--boot", action="store_true", help="with --practice: after a PASS, start the practice "
                    "drive in a virtual machine (a window, or VNC without a desktop) to see and use what a "
                    "booted laptop shows")
    ap.add_argument("--firmware", choices=("uefi", "bios"), default=None,
                    help="with --boot: uefi (default; laptops from about 2013 on) or bios (older laptops)")
    ap.add_argument("--container", action="store_true", help="rootless: run every step in the builder container "
                    "(podman, phase2/builder/; docs/rootless-build.md), so no sudo password is asked; step 10 "
                    "writes the stick as you (setup-dev.sh --install --with rootless installs the USB rule once)")
    ap.add_argument("--ask-above", type=float, default=ASK_ABOVE_GB, metavar="GB",
                    help=f"step 3 asks \"Continue? y/n\" before downloading only when there is more than this "
                    f"many GB to download (default {ASK_ABOVE_GB:g}; 0 always asks)")
    ap.add_argument("--manifest", default=ms_default_manifest(), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.boot and not args.practice:
        ap.error("--boot goes with --practice (it starts the practice image in a virtual machine, which changes "
                 "its boot menu for the pretend WiFi chip, so a real drive's image is never booted; a real "
                 "drive is booted on a laptop)")
    if args.update and (args.practice or args.fresh_image):
        ap.error("--update writes to a finished stick, without an image: it does not go with --practice or --fresh-image")
    if args.ask_above < 0:
        ap.error("--ask-above takes 0 or more GB (0 always asks)")
    if args.size and not args.practice:
        ap.error("--size goes with --practice (a real run makes the image at the size of the drive you pick)")
    if args.size and not (args.size.isdigit() or args.size.startswith("/dev/") or args.size == "standard"):
        ap.error(f"--size {args.size}: give a number of bytes (lsblk -bdno SIZE /dev/sdX), a drive like /dev/sdb, "
                 "or standard")
    if args.firmware and not args.boot:
        ap.error("--firmware goes with --boot")
    args.firmware = args.firmware or "uefi"
    return args


def main(argv=None):
    args = parse_args(argv)
    if os.geteuid() == 0 and not os.environ.get("INFO_PREPPER_ALLOW_ROOT"):
        print("ERROR: run make-stick.py as yourself, not with sudo. It asks for your password for the steps "
              "that need root.", file=sys.stderr)
        return 2
    def stop(signum, _frame):
        raise KeyboardInterrupt(signal.Signals(signum).name)
    for sig in (signal.SIGTERM, signal.SIGHUP):    # killed or terminal closed: still clean up (stop_sudo)
        signal.signal(sig, stop)
    return Build(args, ContainerRunner() if args.container else Runner()).main()


if __name__ == "__main__":
    # Use the repo's venv (PyYAML) when it exists and this is another Python.
    venv_py = VENV / "bin" / "python"
    if venv_py.exists() and Path(sys.prefix).resolve() != VENV.resolve():
        os.execv(str(venv_py), [str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]])
    sys.exit(main())
