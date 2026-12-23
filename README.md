# emergency-info: offline information USB for disasters

## Overview

emergency-info builds a self-contained USB drive that gives access to important information when there
is no Internet. It is for one household in a disaster, not for sharing with
neighbors or a wider group. The end result must be turnkey for non-technical people; the only assumption is that
they can boot a laptop from a USB.

The work is split into three phases:

1. **Storage USB:** an exFAT partition holding the content, readable on Windows, Mac and Linux.
2. **Bootable USB:** adds a small Linux system that boots an Intel/AMD laptop straight into a browser
   home page for the content.
3. **WiFi server USB:** the booted laptop also runs an open, read-only WiFi hotspot so phones can reach
   the same home page.

Content priority, highest first: medical help, maps, repair guides, food preparation, then Wikipedia.

> **Status: Phases 1 and 2 work** (first real stick booted a laptop on 2026-12-06), and `make-stick.py` makes a finished drive with one command; Phase 3 (the WiFi hotspot) worked in a first real phone test. The agreed design is in [PLAN.md](PLAN.md), deferred
> work in [TODO.md](TODO.md), and background notes in [Reference.md](Reference.md).

This README is for whoever builds the drives. End-user help (how to boot, Secure Boot, boot-menu keys)
lives in `START-HERE.pdf` on the drive itself.

## Requirements

- A recent Debian or Ubuntu Linux workstation, with `sudo`.
- Python 3 with a virtual environment (`venv/`) for the Python packages in
  [requirements.txt](requirements.txt) (only PyYAML today). System tools such as `curl`, `rsync`, `gdisk`,
  `exfatprogs`, `pandoc` and `weasyprint` still come from `apt`. [setup-dev.sh](setup-dev.sh) checks for all
  of them and installs what is missing (see step 1).
- About 300 GB of free disk space for the build folder (one shared download store, plus a staging folder
  of symlinks per drive profile).
- Internet access for downloading content.
- A USB drive: 128 GB minimum, 256 GB ideal.

## Quick start: one command

Clone the repo, check the workstation once, then let `make-stick.py` do the rest:

```
git clone https://github.com/safekeeping411/emergency-info.git && cd emergency-info
bash setup-dev.sh --install                # once: installs the tools (asks for sudo) and venv/
./make-stick.py --profile usb128 --dry-run # optional: shows every step and the drive it would erase
./make-stick.py --profile usb128 --practice  # optional: steps 1-9 on a pretend drive (disk image)
./make-stick.py --profile usb64 --practice --boot  # optional: ...then use that drive in a virtual machine
./make-stick.py --profile usb64 --practice --size /dev/sdb  # optional: practice at the stick's exact size; the real run then writes that image
./make-stick.py --profile usb128           # the real thing
./make-stick.py --profile usb128 --update  # later: only the changed content, onto that same stick
```

Every option of every command, with examples, is in the [Command reference](#command-reference).

Pick the profile for the drive size: `usb64`, `usb128`, `usb256`, `usb512` or `usb1tb`. Run it as yourself,
not with `sudo`. Plug the drive in first: every question comes at the start (download `Continue? y/n` when
there is more than 20 GB to download, the drive to erase, your password, once), so you can walk away for the rest, overnight too. sudo's ticket is kept
fresh by the run and forgotten (`sudo -k`) when it ends; no sudo setting is changed. Steps 1 to 4 run nothing
as root. It:

1. prints the build folder it uses on every run (the first run asks where it should go, default
   `~/emergency-info-data`, and saves the answer in `~/.config/emergency-info/config`; `--root DIR` overrides it),
   and the output folder: where the boot system build (`phase2/out`, `phase2/work`, about 8 GB of cached
   `phase2/layers`) and the drive images (`images/`, and the `--practice` image) go. It is the build folder unless you give `--out DIR` (for
   example a second disk); `--out` is saved in the same config file, shown on every run, and a new `--out`
   replaces it. Downloads, the Linux Mint ISO and the staging folders stay in the build folder. Run by hand,
   `content/stage.py` and the `phase2/` scripts use the same saved folders when you give no `--root`/`--out`
   (and print which they use); only `make-stick.py` writes the file;
2. checks the workstation tools (`setup-dev.sh`);
3. shows how much there is to download and roughly how long it takes, then downloads the profile's content
   (stopping is safe: downloads resume); it asks `Continue? y/n` first only when there is more than 20 GB to
   download (`--ask-above GB` changes that; `0` always asks);
4. links and indexes the staging folder (the downloads are not all re-read here: step 9 checks every copied
   file); 5. builds the boot system (the first time it also downloads the Linux Mint ISO) in the background,
   so it runs during steps 6 and 7 (log: `<out>/work/make-stick/build-mint.log`; step 8 waits for it);
6. lists the removable USB drives big enough for the profile (internal disks are never offered); you pick one
   and type its name to confirm. It warns you specially if that drive is already an EMERGENCY drive. This
   question comes right after the download size (and `Continue? y/n`, if asked); at step 6 the run checks it is still the same drive (serial
   number and size) first. Right after you pick it, a few seconds' **fake-drive check** (`usb/probe_drive.py`)
   writes about 30 spots of 1 MiB from the drive's start to its end, reads them back and puts back what was
   there, so a drive that is smaller than it says stops the run now instead of after hours of building.
   Nothing else is written to the drive yet. Its exact size in bytes sets the size of its
   **drive image**, a sparse file `<out>/images/<profile>-<bytes>.img` (it uses disk space only for the
   content: about 78 GB for usb128, 700 GB for usb1tb, on the output folder's disk, which must be a Linux
   file system such as ext4);
7. partitions and formats the image exactly as it would the drive and copies the content into it;
8. writes the boot system into the image; 9. checks the image (drive self-test, every file's checksum on a
   new image, only the files copied since the last check on a kept one unless you add `--full-check`; boot
   system check); the drive is still untouched;
10. writes the image to the drive in one pass (`usb/write_image.py`): only the parts that hold data, with a
    progress line, then reads every written byte back from the drive and compares it. A drive this image
    was written to before (same serial number) is compared first and only the pieces that changed are
    written, so a test, change, re-test cycle on the same stick takes one read of it instead of a full write;
11. checks the drive (layout, folders, PDFs, boot system) and ends with **PASS** or **FAIL** and the
    drive's name.

Nothing is erased unless every earlier step passed. If a step fails, it says what failed and prints the one
command that carries on; finished steps are skipped (a drive that was already written only gets its check).
The image is kept: the next drive of the same profile and exact size reuses it, so only changed files are
copied into it before it is written (`--fresh-image` makes a new one; delete `<out>/images/` to free the
space). Every drive is still written in full from the image: there is no in-place update of a drive.

## Advanced: step by step

These are the commands `make-stick.py` runs, for when you want to do one step by hand.
Steps marked **(not built)** describe the plan, not working commands. Full details of steps 3 to 5 are in
[content/README.md](content/README.md#download-and-staging). Before using a real USB drive, practise steps 2
to 5 on a disk image file: [usb/PRACTICE.md](usb/PRACTICE.md). For the first real stick and laptop, follow
[docs/real-stick-test.md](docs/real-stick-test.md) (every step with exact commands, and what to report back).

1. Clone the repo and set up the Python environment (once):
   ```
   git clone https://github.com/safekeeping411/emergency-info.git && cd emergency-info
   bash setup-dev.sh            # checks only: lists every missing tool and prints one command
                                # that installs all of them; changes nothing
   bash setup-dev.sh --install  # or let it install them: apt packages (asks for sudo) and venv/
   . venv/bin/activate          # in each new terminal; then python3 is the venv's
   ```
   Run `setup-dev.sh` as yourself, not with `sudo`. It is safe to run again; it installs only what is
   missing. `pmtiles` (for the map extracts) is not in apt and the script never downloads it: it prints
   the command that does (pinned version, checked against its SHA-256); the one command above includes it. Add `--all` for the optional tools (aria2, which downloads big ZIMs over several connections at once; QEMU and UEFI firmware for `phase2/vm-test.sh`, Podman
   for the page test container, nginx, nftables and Node.js for extra test checks); `--list` shows every tool, its apt package and what needs it.
   With `sudo`, call `sudo venv/bin/python ...` instead, because `sudo` drops the venv from `PATH`.
2. Partition and format the USB (GPT, one exFAT partition named `info_partition` with drive label
   `EMERGENCY`, and 32 GB left unallocated at the end for Phase 2, 8 GB on a 64 GB drive, 64 GB on a 512 GB or bigger drive). It is a dry run unless you add `--yes`;
   see [usb/README.md](usb/README.md):
   `sudo usb/make-usb.sh --yes --staging <root> /dev/sdX`
3. Download content into the build folder `<root>` on the workstation (with the venv active, see step 1).
   Each file is downloaded once into `<root>/downloads/`, and each profile gets a staging folder of
   symlinks, `<root>/staging/<profile>/info_partition/`, with a checksum file:
   `python3 content/stage.py --root <root> download --profile usb256` (`--profile all` fills every
   profile in one run, each shared file downloaded once). `plan` instead of `download` is an optional
   dry run that previews names, sizes and free space; `download` does not need it first. Almost everything downloads by itself (printing a few web pages to PDF needs
   Chrome or Chromium; the street maps need the `pmtiles` program, see
   [content/README.md](content/README.md#scripted-fetchers)). Then `guide --profile usb256` walks you
   through any hand steps (today none; a download a site refuses becomes one) and moves each download into place. Already have a staging folder from the earlier layout? `stage.py migrate`
   moves it into the store without downloading it again.
4. Copy the staging folder to the USB (`stage.py usb --profile ... --mount ...` prints these commands;
   `-L` copies the files the links point to):
   `rsync -rtvL --delete --modify-window=1 <root>/staging/usb256/info_partition/ /media/<user>/EMERGENCY/`
5. Run the self-test on the finished USB (read-only; layout, folders, START-HERE.pdf, PROFILES.pdf, checksums, free
   space), then unmount cleanly; see [usb/README.md](usb/README.md#self-test-for-a-finished-drive):
   `python3 usb/self_test.py --staging <root>/staging/usb256 /media/<user>/EMERGENCY`, then `sync && umount /media/<user>/EMERGENCY`
6. Phase 2: build the live system from the Linux Mint XFCE ISO into `<root>/phase2/out/`
   (see [phase2/README.md](phase2/README.md)): `sudo phase2/build-mint.sh --root <root>` (add `--out <dir>` to put
   the build, its work folder and cached layers on another disk, and give the same `--out` to `write-tail.sh`
   and `vm-test.sh`). Then write the boot and Linux
   partitions into the drive's tail without touching `info_partition` (dry run first, then `--yes`):
   `sudo phase2/write-tail.sh --root <root> /dev/sdX`. Turn Secure Boot off on the laptop and boot from the USB.

To try the laptop's home page, PDF shelf and Kiwix books on your workstation without a USB stick or a
reboot, run `phase2/test-container.sh` (Podman; sample content, or `--content` for a staging folder)
and open `http://127.0.0.1:8088/`. See [phase2/container/README.md](phase2/container/README.md).

## Command reference

One entry per command a builder runs by hand, laid out like a Linux man page (NAME, SYNOPSIS,
DESCRIPTION, OPTIONS, ENVIRONMENT, FILES, EXIT STATUS, EXAMPLES, SEE ALSO; empty sections are left out).
In a SYNOPSIS, `[ ]` is optional, `|` separates choices and `...` repeats. `<root>` is the build folder
and `<out>` the output folder (the build folder unless `--out` is given). Every command also takes
`-h`/`--help`, which prints the same options. Scripts that other scripts or the booted laptop run are in
the [Helper command reference](#helper-command-reference) below; `tests/test_readme_reference.py` fails
when a command gains an option or a script that this reference does not name.

| Command | What it does |
|---|---|
| [make-stick.py](#make-stickpy1) | The whole build, from downloads to a checked USB drive. |
| [setup-dev.sh](#setup-devsh1) | Checks (and installs) the workstation tools. |
| [content/stage.py](#contentstagepy1) | Downloads and stages the content; 12 subcommands. |
| [content/totals.py](#contenttotalspy1) | Checks the manifest and prints size totals per profile. |
| [usb/make-usb.sh](#usbmake-usbsh8) | Partitions and formats a drive (erases it). |
| [usb/self_test.py](#usbself_testpy1) | Read-only check of a finished drive. |
| [usb/write_image.py](#usbwrite_imagepy8) | Writes a drive image to a drive and reads it back. |
| [usb/probe_drive.py](#usbprobe_drivepy8) | Checks in seconds that a drive is not fake (smaller than it says). |
| [usb/archive_image.py](#usbarchive_imagepy1) | Keeps a drive image on an archive drive in checked chunks. |
| [usb/restore_image.py](#usbrestore_imagepy8) | `restore.py` in an archive folder: checks it, makes the .img, writes a stick. |
| [usb/build-start-here.sh](#usbbuild-start-heresh1) | Rebuilds `START-HERE.pdf`. |
| [usb/build_profiles.py](#usbbuild_profilespy1) | Rebuilds `PROFILES.pdf` from the manifest. |
| [phase2/build-mint.sh](#phase2build-mintsh8) | Builds the boot system from the Linux Mint ISO. |
| [phase2/write-tail.sh](#phase2write-tailsh8) | Writes the boot system into a drive's tail. |
| [phase2/vm-test.sh](#phase2vm-testsh8) | Boots a build or a drive image in a virtual machine. |
| [phase2/test-container.sh](#phase2test-containersh1) | Serves the laptop's pages from a Podman container. |

Section (1) is a command you run as yourself, (8) one that needs `sudo`, as in the Linux manual.

### make-stick.py(1)

```text
NAME
    make-stick.py - make a finished emergency-info USB drive with one command

SYNOPSIS
    ./make-stick.py --profile PROFILE [--root DIR] [--out DIR]
                    [--dry-run | --practice [--size BYTES|/dev/sdX|standard] [--boot [--firmware uefi|bios]]]
                    [--fresh-image] [--full-check] [--container] [--ask-above GB]
                    [--refresh ITEMS]
    ./make-stick.py --profile PROFILE --update [--refresh ITEMS] [--full-check] [--root DIR]
                    [--container] [--ask-above GB] [--dry-run]

DESCRIPTION
    Runs the whole build in 11 steps and stops at the first one that fails, printing the
    one command that carries on (finished steps are skipped). Run it as yourself, not with
    sudo: every question comes first (download "Continue? y/n" above 20 GB, the drive to
    erase and its typed name, your sudo password once), then it can run unattended. Steps 1 to 4 run
    nothing as root; sudo's ticket is renewed every minute and forgotten (sudo -k) when
    the run ends, fails or is stopped.

     1  Build folder and output folder: print them (the first run asks and saves them).
     2  Workstation check: bash setup-dev.sh.
     3  Downloads: size and time estimate, "Continue? y/n" only above --ask-above GB (20),
        content/stage.py download.
     4  Staging: stage.py link, then index in the background during steps 5 to 7 (no full
        re-read; step 9 checks every copied file). On a spinning hard disk the index runs 2
        at a time with idle disk priority, so it does not slow step 7's copy.
     5  Boot system: phase2/build-mint.sh, in the background during steps 6 and 7.
     6  Drive: picked before step 3 and checked for fakes then (usb/probe_drive.py); here
        re-check it (serial number, size); make or reuse its image
        <out>/images/<profile>-<bytes>.img, a sparse file of the drive's exact size (or the
        practice image, when it is exactly the drive's size: see --size).
     7  usb/make-usb.sh on the image, then rsync the staging folder into it (while index
        still runs: a first copy without the search files, then the full copy once it ends).
     8  phase2/write-tail.sh on the image (waits for step 5).
     9  Check the image: usb/self_test.py and write-tail.sh --check. Drive still untouched.
    10  usb/write_image.py writes the image to the drive and reads every byte back
        (--compare on a drive this image was written to before).
    11  Check the drive: self_test.py --quick and write-tail.sh --check. PASS or FAIL.

    Only internal disks are never offered; only removable USB drives big enough for the
    profile are listed. Nothing is erased unless steps 1 to 9 passed. After a PASS the next
    run starts again at step 2; downloads, staging, the boot system layers and the kept
    image redo only what changed.

OPTIONS
    --profile PROFILE
        Which content goes on the drive: usb64 (64 GB drive), usb128, usb256, usb512 or
        usb1tb. Required.
    --root DIR
        Build folder (downloads/, staging/, work/, phase2/cache). Saved in the config file
        on first use.
    --out DIR
        Output folder for phase2/out, work, layers, vm and the drive images, for example
        on a second disk (must be a Linux file system such as ext4). Saved in the config
        file; a new --out replaces the saved one.
    --dry-run
        Print every step and the drive it would erase; change nothing.
    --practice
        Steps 1 to 9 only, on <out>/work/make-stick/practice-<profile>.img (the profile's
        nominal size). No real drive is written. The image is kept for the next practice run.
    --size BYTES|/dev/sdX|standard
        With --practice: make the practice image exactly this size, a number of bytes or a
        plugged-in stick whose size is read (nothing is written to it). A later real run on a
        stick of exactly that size writes this practice image (step 6 picks it up), so only
        what changed since the last practice run is copied. Later practice runs keep the
        kept image's size without --size. standard: the profile's archive size (usb64 60 GB,
        usb128 120 GB, usb256 240 GB, usb512 480 GB, usb1tb 940 GB), which fits any stick of
        its class; keep that image with usb/archive_image.py pack.
    --fresh-image
        Make a new drive image (format, copy everything) instead of reusing the kept one.
    --full-check
        Step 9 reads every file's checksum, also on a kept image (normally only the files
        copied since its last full check).
    --update
        Quick update of a finished stick's content, in place (docs/update-stick.md): steps 1
        to 4, then only the files whose checksum differs from the stick's own list are copied
        onto it, files the profile no longer has are deleted, and every copied file is read
        back (--full-check: every file). No image, no formatting; the boot system and files
        you added yourself are left alone. You pick the stick and type its name at the start.
    --refresh ITEMS
        Step 3 fetches these items again (comma-separated ids) although the store has files of
        the same name; same as stage.py download --refresh.
    --ask-above GB
        Step 3 asks "Continue? y/n" before downloading only when there is more than GB
        to download (default 20); a smaller download just starts. 0 always asks.
    --container
        Rootless run, being built (docs/rootless-build.md): no sudo password at all. Steps
        2 to 9 run inside the builder image (phase2/builder/build.sh) with podman, as you,
        with no loop device; the drive image is a plain file. Step 10 runs
        usb/write_image.py as you on this computer (all its refusals unchanged); step 11
        checks the drive read-only in the builder, which sees only that drive. Needs
        bash setup-dev.sh --install --with rootless once (podman and the USB rule that
        lets you write USB drives while logged in at the desktop); without the rule the
        run stops when the drive is picked, before anything is done.
    --boot
        With --practice: after a PASS, start the practice drive in a virtual machine
        (phase2/vm-test.sh --image ... --interactive --wifi). Needs QEMU (and OVMF).
    --firmware uefi|bios
        With --boot: uefi (default; laptops from about 2013 on) or bios (older laptops).

ENVIRONMENT
    INFO_PREPPER_ROOT   Build folder when --root is not given.
    INFO_PREPPER_OUT    Output folder when --out is not given.
    XDG_CONFIG_HOME     Where the config file lives (default ~/.config).
    INFO_PREPPER_PROGRESS_LOG   Set by make-stick.py for its own commands: stage.py adds its
                        download and index progress to that file.

FILES
    ~/.config/emergency-info/config     INFO_PREPPER_ROOT= and INFO_PREPPER_OUT= lines; only
                                      make-stick.py writes it, the other tools read it last.
    <root>/work/make-stick/state.json  finished steps, for carrying on after a failure.
    <out>/images/<profile>-<bytes>.img kept drive image, one per profile and drive size.
    <out>/work/make-stick/build-mint.log   output of the background boot system build.
    <root>/work/make-stick/run.lock        one make-stick run per build folder (also under <out>).
    <root>/work/make-stick/progress.log    detailed progress, every run appended under a header
                                      (watch it with tail -f): steps, every command and its exit
                                      code, each download (n of N, %, speed), and every 30 seconds
                                      what is still running.

EXIT STATUS
    0    PASS (or a dry run finished).
    1    A step failed, or the drive did not pass its checks.
    2    Usage error, or run as root.
    130  Stopped (Ctrl+C or a signal); run the same command to carry on.

EXAMPLES
    ./make-stick.py --profile usb128 --dry-run       # every step and the drive it would erase
    ./make-stick.py --profile usb64 --practice       # steps 1-9 on a disk image
    ./make-stick.py --profile usb64 --practice --boot --firmware bios
    ./make-stick.py --profile usb128                 # the real thing
    ./make-stick.py --profile usb256 --out /mnt/big  # images and boot build on another disk
    ./make-stick.py --profile usb128 --fresh-image --full-check
    ./make-stick.py --profile usb128 --update        # changed content only, onto a finished stick
    ./make-stick.py --profile usb128 --update --refresh map-streets-us-z15   # and a new street map

SEE ALSO
    setup-dev.sh(1), content/stage.py(1), phase2/build-mint.sh(8), usb/make-usb.sh(8),
    phase2/write-tail.sh(8), usb/self_test.py(1), usb/write_image.py(8), usb/probe_drive.py(8),
    phase2/vm-test.sh(8)
```

### setup-dev.sh(1)

```text
NAME
    setup-dev.sh - check the workstation for every tool the scripts need, and install them

SYNOPSIS
    bash setup-dev.sh [--check | --install] [--with GROUPS | --all] [--list]

DESCRIPTION
    Checks every apt tool, the Python venv/ (from requirements.txt) and pmtiles. By default
    it changes nothing and prints one command that installs everything missing. Run it as
    yourself, not with sudo; --install asks for sudo for apt only. pmtiles is not in apt
    and is never downloaded by this script: it prints the command that fetches the pinned
    version and checks its SHA-256. Safe to run again.

OPTIONS
    --check
        Report what is missing and print the install command. The default.
    --install
        Install what is missing: apt packages (with sudo) and venv/.
    --with GROUPS
        Also check or install these optional groups, comma-separated:
          fast       aria2 (big ZIMs over several connections)
          vm         QEMU and UEFI firmware (phase2/vm-test.sh, make-stick.py --boot)
          container  Podman (phase2/test-container.sh)
          tests      nginx, nftables, Node.js (extra test checks)
          branding   librsvg2-bin (phase2/branding/render.sh)
          rootless   podman, uidmap, passt, a subuid range, and one udev rule
                     /etc/udev/rules.d/70-emergency-info-usb.rules: the user logged in at
                     the desktop may write USB disks (never internal ones), so
                     make-stick.py --container needs no sudo. Not part of --all.
                     Delete the file to take it back. A missing subuid range is only
                     reported, with the usermod command to run.
    --all
        Same as --with fast,vm,container,tests.
    --list
        Print every tool, its apt package and what needs it, then exit.

EXIT STATUS
    0    Every required tool is present (after --install: was installed).
    1    Something required is missing.
    2    Usage error.

EXAMPLES
    bash setup-dev.sh                    # what is missing, and one command for all of it
    bash setup-dev.sh --install          # install it (apt asks for your password)
    bash setup-dev.sh --install --all    # also the optional tools
    bash setup-dev.sh --install --with rootless   # podman and the USB rule (--container)
    bash setup-dev.sh --list --with vm   # every tool, with the VM group

SEE ALSO
    requirements.txt, make-stick.py(1)
```

### content/stage.py(1)

```text
NAME
    stage.py - download the content once and build per-profile staging folders

SYNOPSIS
    python3 content/stage.py [--manifest FILE] [--root DIR] COMMAND [options]

    COMMAND is one of: plan, download, manual, guide, check, index, link, checksums,
    verify, usb, cleanup, migrate.

DESCRIPTION
    Reads content/manifest.yaml, finds the newest file names, downloads each file once
    (with resume) into <root>/downloads/<item-id>/, and builds
    <root>/staging/<profile>/info_partition/ out of relative symlinks into that store,
    with a real CHECKSUMS.sha256. Never writes to a USB drive. Run it with the venv active
    (. venv/bin/activate). It prints the build folder in use, and where that came from,
    on stderr.

    PROFILE is usb64, usb128, usb256, usb512 or usb1tb; where noted, "all" means every
    profile, each shared file once. ITEMS is a comma-separated list of item ids from the
    manifest.

GLOBAL OPTIONS
    --manifest FILE   Content manifest (default: manifest.yaml next to stage.py).
    --root DIR        Build folder holding downloads/, staging/ and work/.

COMMANDS
    plan --profile PROFILE|all [--only ITEMS] [--refresh ITEMS] [--reserve-gb N] [--jobs N]
        Show what would be downloaded: names, sizes, free space. Same as download
        --dry-run. One web request per file.

    download --profile PROFILE|all [--only ITEMS] [--refresh ITEMS] [--dry-run]
             [--reserve-gb N] [--quiet] [--connections N] [--jobs N]
        Download into the store, verify, link the profile(s), write checksums. A file
        already in the store is not fetched again, except with --refresh.
        --refresh ITEMS    fetch these items again even though the store has files of the same
                           name (street maps, PDFs, printed pages, a changed link or map
                           area); the old copy stays until the new one is complete. Kiwix
                           books do not need it: a new build has a new name
        --reserve-gb N     spare disk space to keep (default 2)
        --quiet            no curl progress bars
        --connections N    connections for one file of 1 GB or more, with aria2c when
                           installed (default 4; 1 = always curl, one connection)
        --jobs N           items looked up and files downloaded at a time (at most 2 files
                           from one site; a split download has its site to itself; more
                           than 1 shows a line per file instead of progress bars)

    manual --profile PROFILE [--only ITEMS]
        Numbered checklist of what to fetch by hand, and where it goes.

    guide --profile PROFILE [--only ITEMS] [--downloads DIR] [--no-open] [--refresh ITEMS]
        Walk through the hand steps, opening each page and moving each file you save from
        ~/Downloads into place.
        --downloads DIR    where your browser saves files (default: your Downloads folder)
        --no-open          print the links instead of opening them
        --refresh ITEMS    show these items' steps again to fetch a newer version (compared
                           byte for byte; the old file goes to work/replaced/)

    check --profile PROFILE|all [--only ITEMS] [--include-kiwix] [--sample N] [--every-file]
          [--report FILE] [--jobs N]
        Test every download link and hand-step page and write a report. Downloads nothing.
        --include-kiwix    also check Kiwix ZIM items (skipped by default)
        --sample N         files probed per source that has many (default 3)
        --every-file       probe every file (slow for the USGS quads)
        --report FILE      default <root>/work/check-PROFILE.md

    index --profile PROFILE|all [--no-ocr] [--force] [--no-maps] [--jobs N]
        Make the PDFs searchable (one PDF text ZIM per category), build the street map's
        place-name search, and keep only the authors and works in the profile's Wikisource
        book in the Browse Wikisource list (browse.json). Run after download.
        --no-ocr           do not OCR scanned pages (faster; they stay unsearchable)
        --force            rebuild every ZIM, the map search and the Wikisource list even if
                           nothing changed
        --no-maps          skip the street map place-name search
        --jobs N           PDFs read, scanned pages OCR'd and map files read at a time
                           (default: every processor core)

    link --profile PROFILE
        Rebuild a profile's links and CHECKSUMS.sha256 from the store. Offline.

    checksums --profile PROFILE
        Rebuild CHECKSUMS.sha256 in a profile's staging folder.

    verify [--profile PROFILE] [--jobs N] [FOLDER]
        Check FOLDER (default: the profile's staging info_partition) against its
        CHECKSUMS.sha256. Reads every byte.
        --jobs N           files hashed at a time (default: every processor core; 1 = one
                           by one, which may be faster on a slow USB stick [GUESS])

    usb --profile PROFILE --mount DIR
        Print the rsync, verify and unmount commands for a drive mounted at DIR. Runs
        nothing.

    cleanup [--delete]
        List store files that no profile uses. --delete removes them after you type DELETE.

    migrate --from OLD [--yes]
        Move an old single staging folder's files (OLD/info_partition/) into the store after
        checking them. Dry run unless --yes. Same disk only.

    --jobs N (plan, download, check, index) defaults to all this computer's processor
    cores, at least 1; never more than 2 at once on one site or 2 Chrome copies.

ENVIRONMENT
    INFO_PREPPER_ROOT   Build folder when --root is not given; then the folder saved in
                        ~/.config/emergency-info/config by make-stick.py.
    XDG_CONFIG_HOME     Where that config file lives (default ~/.config).

FILES
    <root>/downloads/<item-id>/                 the shared store, each file once
    <root>/staging/<profile>/info_partition/    symlinks + CHECKSUMS.sha256, PERMISSIONS.txt
    <root>/work/                                partial downloads, store.json, check reports

EXIT STATUS
    0 on success, 1 on any error (a failed download, a bad checksum, a refused page),
    2 for a usage error.

EXAMPLES
    python3 content/stage.py --root ~/emergency-info-data plan --profile usb128
    python3 content/stage.py download --profile all          # every profile, shared files once
    python3 content/stage.py download --profile usb256 --only med-fda-drug-labels
    python3 content/stage.py download --profile usb128 --refresh map-streets-us-z15,map-house-numbers
    python3 content/stage.py guide --profile usb128 --refresh food-garden-nj-rutgers
    python3 content/stage.py check --profile all --include-kiwix
    python3 content/stage.py index --profile usb128 --no-ocr
    python3 content/stage.py verify --profile usb128
    python3 content/stage.py verify /media/$USER/EMERGENCY
    python3 content/stage.py usb --profile usb128 --mount /media/$USER/EMERGENCY
    python3 content/stage.py cleanup --delete

SEE ALSO
    content/README.md, content/totals.py(1), make-stick.py(1)
```

### content/totals.py(1)

```text
NAME
    totals.py - check the content manifest and print size totals per profile

SYNOPSIS
    python3 content/totals.py [--root DIR] [MANIFEST]

DESCRIPTION
    Validates content/manifest.yaml (or MANIFEST): required fields, folders, profile
    names, the Phase 2 tail per profile. Then prints, for every profile, the size of its
    items, the PDF text ZIMs that stage.py index makes, the usable space and what is left,
    and fails when a profile does not fit with about 10% free. Sizes are decimal
    (1 GB = 1,000,000,000 bytes). Run it after any manifest change.

OPTIONS
    --root DIR
        Build folder: use the real size of the PDF text ZIMs already built there instead
        of the estimate.

EXIT STATUS
    0 when the manifest is valid and every profile fits; 1 otherwise; 2 usage error.

EXAMPLES
    python3 content/totals.py
    python3 content/totals.py --root ~/emergency-info-data

SEE ALSO
    content/README.md, usb/build_profiles.py(1)
```

### usb/make-usb.sh(8)

```text
NAME
    make-usb.sh - partition and format a USB drive for emergency-info (ERASES IT)

SYNOPSIS
    sudo usb/make-usb.sh [--yes] [--staging DIR] [--allow-loop] DEVICE
    usb/make-usb.sh [--yes] --image FILE

DESCRIPTION
    Makes a GPT with one exFAT partition named info_partition (drive label EMERGENCY) and
    leaves the end of the drive empty for the boot system: the last 32 GB on a 128 or
    256 GB drive, 8 GB on a 64 GB drive (under 115 GB), 64 GB on a 512 GB or bigger drive
    (400 GB and up). DEVICE is the whole drive, for example /dev/sdb (not /dev/sdb1); find
    it with lsblk -o NAME,SIZE,TRAN,RM,MODEL. Without --yes it is a dry run: it checks the
    drive, prints every command it would run and changes nothing. make-stick.py runs it on
    a drive image, not on the drive.

OPTIONS
    --yes            Really write to the drive (you type DEVICE to confirm).
    --staging DIR    Your build folder: used to print the copy commands at the end, and to
                     refuse the drive that holds it.
    --allow-loop     TESTING ONLY: allow a loop device (a disk image file).
    --image FILE     Lay out a drive image file instead of a drive, as yourself (no sudo,
                     no loop device; the rootless build, docs/rootless-build.md). FILE keeps
                     its size, which picks the tail as for a drive of that size. The whole
                     file is erased first; partition 1 is formatted in a temporary file next
                     to it and copied in. Refuses a file attached to a loop device or mounted.

    Refuses: non-Linux systems, partitions, loop devices (without --allow-loop), drives
    that are not USB or removable, the drive holding / or /home (or /boot, /usr, /var, the
    staging folder), drives used by LVM, RAID, encryption or swap, drives mounted outside
    /media, /run/media or /mnt, drives under 58 GB or over 2200 GB.

EXIT STATUS
    0 done (or dry run finished), 1 refused or failed, 2 usage error.

EXAMPLES
    sudo usb/make-usb.sh /dev/sdb                               # dry run
    sudo usb/make-usb.sh --yes --staging "$INFO_PREPPER_ROOT" /dev/sdb
    sudo usb/make-usb.sh --yes --allow-loop /dev/loop7          # practice image
    truncate -s 128G test.img && usb/make-usb.sh --yes --image test.img   # no sudo

SEE ALSO
    usb/README.md, usb/PRACTICE.md, phase2/write-tail.sh(8), make-stick.py(1)
```

### usb/self_test.py(1)

```text
NAME
    self_test.py - read-only self-test of a finished emergency-info drive

SYNOPSIS
    python3 usb/self_test.py [--device DEV | --image FILE] [--staging DIR] [--quick] [--only-copied LOG] [--jobs N] PATH

DESCRIPTION
    Checks a drive mounted at PATH (or any folder) and prints PASS, WARN, FAIL or SKIP for
    each check, then one overall result. Never writes to the drive.
      1  Drive layout: GPT, partition 1 info_partition, exFAT, label EMERGENCY, the Phase 2
         tail (8, 32 or 64 GB by drive size) after it.
      2  Folders 00-apps/ and 01-medical/ .. 05-wikipedia/.
      3  START-HERE.pdf, PROFILES.pdf and PERMISSIONS.txt at the top, and they open.
      4  Checksums: every file in CHECKSUMS.sha256 is there and matches (slow).
      5  Same as staging (only with --staging).
      6  Free space: at least 10% free (less is a WARN).

OPTIONS
    --device DEV        Check this drive's layout (/dev/sdb or /dev/sdb1) instead of the
                        one mounted at PATH.
    --image FILE        Check the layout of a drive image file (usb/make-usb.sh --image)
                        instead of a drive, read with sgdisk and blkid, no sudo. PATH is
                        where its partition 1 is mounted (the rootless build mounts it
                        read-only through the patched exfat-fuse). A drive works too
                        (make-stick.py --container step 11 reads the stick in place).
    --staging DIR       One profile's staging folder (<root>/staging/<profile>): also check
                        the drive's CHECKSUMS.sha256 equals the staging copy's.
    --quick             Skip check 4 (reading every byte).
    --only-copied LOG   Read only the files this rsync log (--log-file, format '%i %n')
                        lists as copied; the others must still be there. A line ALL in the
                        log means every file.
    --jobs N            Files whose checksum is read at a time in check 4 (default: every
                        processor core; 1 = one by one, which may be faster on a slow USB
                        stick [GUESS]).

EXIT STATUS
    0 nothing FAILed (WARN and SKIP are allowed), 1 a check FAILed, 2 usage error.

EXAMPLES
    python3 usb/self_test.py /media/$USER/EMERGENCY
    python3 usb/self_test.py --staging "$INFO_PREPPER_ROOT/staging/usb128" /media/$USER/EMERGENCY
    python3 usb/self_test.py --quick /media/$USER/EMERGENCY
    sudo venv/bin/python usb/self_test.py --device /dev/loop7 /mnt/practice   # an image
    python3 usb/self_test.py --image test.img /mnt/p1                        # no sudo

SEE ALSO
    usb/README.md, content/stage.py(1) verify, make-stick.py(1)
```

### usb/write_image.py(8)

```text
NAME
    write_image.py - write a finished drive image to a USB drive in one pass, and read it back

SYNOPSIS
    sudo venv/bin/python usb/write_image.py [--yes] [--compare] [--allow-loop] IMAGE DEVICE

DESCRIPTION
    IMAGE is a sparse drive image exactly as big as DEVICE, made by make-stick.py
    (<out>/images/<profile>-<bytes>.img). Writes only the parts that hold data: the data
    ranges inside info_partition (its free space is skipped), every byte of the boot
    partitions (holes zeroed with BLKZEROOUT), and the first and last MiB of the drive.
    The unused rest of the tail is skipped. Then it reads every written range back from
    the drive and compares it chunk by chunk (SHA-256); a damaged or fake drive fails here.
    Dry run unless --yes. Standard library only.

OPTIONS
    --yes          Really write (you type the device path to confirm).
    --compare      For a drive written from this image before: read each chunk first and
                   write (and read back) only the chunks that differ. Slower than a plain
                   write on a drive that holds something else, so not the default.
    --allow-loop   Allow a loop device as the drive (tests, practice).

    Refuses: anything that is not a whole USB or removable drive (loop devices only with
    --allow-loop), a drive that is mounted or in use, and a drive whose size in bytes is
    not exactly the image's.

EXIT STATUS
    0 written and verified, 1 write or read-back failed, 2 refused or usage error.

EXAMPLES
    sudo venv/bin/python usb/write_image.py IMAGE /dev/sdb              # dry run
    sudo venv/bin/python usb/write_image.py --yes IMAGE /dev/sdb
    sudo venv/bin/python usb/write_image.py --yes --compare IMAGE /dev/sdb   # same stick again

SEE ALSO
    make-stick.py(1), usb/self_test.py(1), usb/probe_drive.py(8)
```

### usb/probe_drive.py(8)

```text
NAME
    probe_drive.py - check in seconds that a USB drive really holds as much as it says

SYNOPSIS
    sudo venv/bin/python usb/probe_drive.py [--yes] [--allow-loop] DEVICE

DESCRIPTION
    A fake drive says it holds more than it does; what is written past its real size is
    lost or lands on top of earlier data ("wraps around"). make-stick.py runs this right
    after you pick the drive (DEV A33 2026-12-13). About 30 spots of 1 MiB are tested: the
    first and last MiB, every sixteenth of the drive and every power of two from 1 GiB up.
    It reads and keeps what is there, writes marked data to every spot, reads it all back
    from the drive itself (O_DIRECT), then puts the kept data back: nothing on the drive
    changes. A few seconds. A fake that wraps at a size that is not a power of two can slip
    through; make-stick's step 10 read-back still catches it. Dry run unless --yes.
    Standard library only.

OPTIONS
    --yes          Really test (you type the device path to confirm).
    --allow-loop   Allow a loop device as the drive (tests).

    Refuses (as write_image.py): anything that is not a whole USB or removable drive,
    and a drive that is mounted or in use.

EXIT STATUS
    0 every spot kept, 1 fake or damaged (or an I/O error), 2 refused or usage error.

EXAMPLES
    sudo venv/bin/python usb/probe_drive.py /dev/sdb          # dry run
    sudo venv/bin/python usb/probe_drive.py --yes /dev/sdb

SEE ALSO
    make-stick.py(1), usb/write_image.py(8)
```

### usb/archive_image.py(1)

```text
NAME
    archive_image.py - keep a finished drive image on an archive drive, in checked chunks

SYNOPSIS
    python3 usb/archive_image.py pack IMAGE --to FOLDER [--profile PROFILE] [--chunk-size SIZE]
                                 [--level 1-19] [--no-check]
    python3 usb/archive_image.py verify | restore ...      (the same as usb/restore_image.py)

DESCRIPTION
    pack compresses IMAGE (a drive image made by make-stick.py) with zstd as one stream, cuts the
    stream into chunks and writes a new folder FOLDER/<profile>-<bytes>-<date>/ with the chunks
    (<profile>-<bytes>.img.zst.001, ...), MANIFEST.json (each chunk's size and SHA-256 and the whole
    image's), SHA256SUMS (for sha256sum -c), restore.py (a copy of usb/restore_image.py, so a restore
    needs no repository; with probe_drive.py and write_image.py for its fake-stick check) and
    README.txt (the restore by hand). It then reads every chunk back and
    checks it. The folder is <name>.partial until it is finished. Nothing is uploaded: copy or
    sync the folder yourself (DEV 2026-12-15).
    The archive takes about as much room as the image's content: DEV's usb512 practice image packed
    to 307 GiB (330 GB) on 2026-12-19, and a stick restored from it booted and served phones.

    An image fits only sticks at least its size. Make the image to archive with
        ./make-stick.py --profile PROFILE --practice --size standard
    which gives the profile's standard size, a little under the smallest stick of its class [GUESS]:
    usb64 60 GB, usb128 120 GB, usb256 240 GB, usb512 480 GB, usb1tb 940 GB (each keeps its class's
    Phase 2 reserve). Written to a bigger stick, the space after the boot partitions stays unused.

    Refuses an image that a make-stick run is using (it takes that output folder's run lock, so no
    run starts while it packs) or that is attached as a loop device; stops if the image changes
    while it is read; warns when the image's make-stick marker (<image>.json) is missing.

OPTIONS
    --to FOLDER        The folder on the archive drive (or a folder you sync); must exist.
    --profile PROFILE  The image's profile (default: from its name, practice-<profile>.img or
                       <profile>-<bytes>.img).
    --chunk-size SIZE  Decimal size: 4G (default; under FAT32's 4 GiB file limit and most cloud
                       upload limits), 1G for slow links, 500M, or bytes.
    --level 1-19       zstd level (default 3). The content is mostly compressed already; empty
                       space shrinks to almost nothing at any level.
    --no-check         Do not read the chunks back after writing them.

EXIT STATUS
    0 packed and checked, 1 failed (the message names the cause and the command to run again),
    2 refused or usage error.

EXAMPLES
    ./make-stick.py --profile usb512 --practice --size standard
    python3 usb/archive_image.py pack "$INFO_PREPPER_OUT"/work/make-stick/practice-usb512.img \
        --to /media/$USER/ARCHIVE/emergency-info
    python3 /media/$USER/ARCHIVE/emergency-info/usb512-480000000000-20261215-2200/restore.py verify

SEE ALSO
    usb/restore_image.py(8), make-stick.py(1)
```

### usb/restore_image.py(8)

```text
NAME
    restore_image.py (restore.py in an archive folder) - check an archived drive image and turn it
    back into an .img or a USB stick

SYNOPSIS
    python3 restore.py verify [--archive FOLDER] [--full]
    python3 restore.py restore [--archive FOLDER] --img OUT.img
    sudo python3 restore.py restore [--archive FOLDER] [--img OUT.img] --write /dev/sdX [--allow-loop]

DESCRIPTION
    Standard library only, plus the zstd program; it is copied into every archive folder as
    restore.py and works on the folder it is in unless --archive names another one.

    verify checks every chunk's size and SHA-256 against MANIFEST.json and names every missing,
    short or damaged chunk. --full also unpacks the chunks (writing nothing) and checks the whole
    image's SHA-256.

    restore streams the chunks through zstd into OUT.img (a sparse file: empty space takes no disk
    space on ext4), checking each chunk on the way and the whole image's SHA-256 at the end; the
    file is OUT.img.partial until it matches. An OUT.img that already exists is checked and used if
    it is this image, else refused. Then it prints the steps to write it to a stick: find the stick
    with lsblk (unplugged, then plugged in), check its size, dd, cmp, and sgdisk -e on a bigger
    stick; or balenaEtcher / Rufus (DD image mode) on Windows and Mac.

    Stick size: the stick must be at least the image's size. A smaller one is refused before
    anything is unpacked. On a bigger one the partitions land in the same places and the space
    after the boot partitions stays unused; only the partition table's backup copy, which belongs
    at the disk's very end, is moved there (sgdisk -e).

OPTIONS
    --archive FOLDER   The archive folder (default: the folder restore.py is in).
    --full             verify: also unpack and check the whole image.
    --img OUT.img      restore: the image file to make. Leave it out with --write to unpack the
                       chunks straight onto the stick: no .img file and no disk space needed;
                       each chunk is checked on the way and the whole image at the end, then the
                       stick is read back (DEV 2026-12-16). A damaged chunk stops it with the
                       stick half written: copy that chunk again and run it again.
    --write /dev/sdX   restore: then write the image to this stick (Linux, root). Refuses anything
                       that is not a whole USB or removable drive, a drive smaller than the image,
                       and a drive that is mounted or in use, all before unpacking; you type the
                       device path to confirm. Then the fake-stick check (usb/probe_drive.py, saved
                       in the archive folder with write_image.py) tests about 30 spots in seconds
                       and refuses a stick smaller than it says, still before unpacking. Writes
                       every byte, reads the whole image area back
                       and compares its SHA-256 (a fake or failing stick fails here), then runs
                       sgdisk -e on a bigger stick.
    --allow-loop       Allow a loop device for --write (tests).

EXIT STATUS
    0 done and checked, 1 a check failed (the message names the chunk or the cause and the command
    to run again), 2 refused or usage error.

EXAMPLES
    python3 restore.py verify
    python3 restore.py restore --img ~/usb512-480000000000.img
    sudo python3 restore.py restore --write /dev/sdb                   # straight onto the stick
    sudo python3 restore.py restore --img ~/usb512-480000000000.img --write /dev/sdb

SEE ALSO
    usb/archive_image.py(1), usb/write_image.py(8)
```

### usb/build-start-here.sh(1)

```text
NAME
    build-start-here.sh - build START-HERE.pdf from its Markdown source

SYNOPSIS
    bash usb/build-start-here.sh [OUT.pdf]
    bash usb/build-start-here.sh --check

DESCRIPTION
    Turns usb/start-here/START-HERE.md and style.css into a PDF with pandoc and WeasyPrint.
    The built PDF is committed to the repo, so you only need this after editing the
    Markdown or the CSS; stage.py link copies it to the top of each staging folder.
    The PDF's Keywords field carries the sha256 of the Markdown and CSS it was built
    from (the same stamp as PROFILES.pdf), because two WeasyPrint runs never give the
    same bytes.

OPTIONS
    --check   change nothing; fail if START-HERE.pdf was not built from the current
              START-HERE.md and style.css (CI runs it). Needs only pdfinfo.

FILES
    usb/start-here/START-HERE.md, usb/start-here/style.css   the source
    usb/start-here/START-HERE.pdf                            the default output

EXIT STATUS
    0 written (or up to date with --check), 1 pandoc or weasyprint missing, the build
    failed, or --check found the PDF out of date; 2 unknown option.

EXAMPLES
    bash usb/build-start-here.sh
    bash usb/build-start-here.sh /tmp/START-HERE.pdf
    bash usb/build-start-here.sh --check

SEE ALSO
    usb/build_profiles.py(1)
```

### usb/build_profiles.py(1)

```text
NAME
    build_profiles.py - build PROFILES.pdf (every drive size side by side) from the manifest

SYNOPSIS
    python3 usb/build_profiles.py [--check]

DESCRIPTION
    Generates usb/profiles/PROFILES.md and PROFILES.pdf (landscape) from
    content/manifest.yaml, with content/totals.py's numbers. PROFILES.md is generated:
    never edit it. Rebuild after ANY manifest change, or CI fails.

OPTIONS
    --check   Change nothing; fail if PROFILES.md or PROFILES.pdf is out of date (compares
              the Markdown, and the source hash in the PDF's Keywords). CI runs this.

EXIT STATUS
    0 written (or up to date with --check), 1 out of date or failed, 2 usage error.

EXAMPLES
    python3 usb/build_profiles.py
    python3 usb/build_profiles.py --check

SEE ALSO
    content/totals.py(1), usb/build-start-here.sh(1)
```

### phase2/build-mint.sh(8)

```text
NAME
    build-mint.sh - build the emergency-info boot system from the Linux Mint XFCE ISO

SYNOPSIS
    sudo phase2/build-mint.sh --root DIR [--out DIR] [--iso FILE [--iso-sha256 HASH]]
                              [--kiwix-tar FILE [--kiwix-sha256 HASH]] [--llama-dir DIR]
                              [--embed-model FILE [--embed-sha256 HASH]] [--no-embed]
                              [--dry-run | --download-only] [--clean] [--fast]
                              [--skip-chroot]

DESCRIPTION
    Builds the live system from Linux Mint 22.3 XFCE into <out>/phase2/out/{esp,live,bios}.
    Never writes to a USB drive. The first run downloads the Mint ISO (checked against
    Mint's signed sha256sum.txt and pinned key), the Kiwix tools, the embedding model and
    the llama.cpp source into <root>/phase2/cache. Builds are incremental: cached layers
    in <out>/phase2/layers/ (about 8 GB) are keyed by their inputs, so a later build redoes
    only what changed, and prints "Already up to date" when nothing did. One build at a
    time per build folder.

OPTIONS
    --root DIR           Your build folder (same as stage.py --root).
    --out DIR            Output folder: phase2/out, phase2/work, phase2/layers go there.
                         The downloads stay in <root>/phase2/cache.
    --iso FILE           Use this Mint ISO instead of downloading it.
    --iso-sha256 HASH    Expected SHA-256 of --iso (default: Mint's published one).
    --kiwix-tar FILE     Use this kiwix-tools_linux-x86_64 tar.gz instead of downloading.
    --kiwix-sha256 HASH  Expected SHA-256 of --kiwix-tar (default: the pinned 3.8.2 one).
    --llama-dir DIR      Use llama-server-base and llama-server-avx2 from DIR instead of
                         building llama.cpp from source (needs git, cmake, g++).
    --embed-model FILE   Use this .gguf embedding model instead of downloading
                         bge-small-en-v1.5-q8_0.gguf.
    --embed-sha256 HASH  Expected SHA-256 of --embed-model (default: the pinned one).
    --no-embed           Leave out the meaning model; the Ask a question page keeps its
                         keyword order.
    --dry-run            Check settings and tools, print the steps, change nothing.
    --download-only      Only download and check the inputs into phase2/cache, then stop.
    --clean              Forget the cached layers and build from nothing (also gets the
                         newest packages from Mint's servers).
    --fast               TEST BUILDS ONLY: zstd instead of xz. Much faster, bigger image.
    --skip-chroot        TESTING ONLY: no packages, no GRUB. The result does not boot.

ENVIRONMENT
    INFO_PREPPER_ROOT, INFO_PREPPER_OUT   instead of --root and --out; without either, the
                                          folders saved by make-stick.py (under sudo: the
                                          calling user's ~/.config/emergency-info/config).

FILES
    <root>/phase2/cache/     ISO, Kiwix tools, model, llama.cpp source (downloaded once)
    <out>/phase2/out/        the build: esp/, live/, bios/, BUILD-KEY
    <out>/phase2/layers/     cached overlay layers (base, packages)
    <out>/phase2/work/       scratch space and logs

EXIT STATUS
    0 built (or already up to date), 1 failed or a usage error.

EXAMPLES
    sudo phase2/build-mint.sh --root ~/emergency-info-data --dry-run
    sudo phase2/build-mint.sh --root ~/emergency-info-data
    sudo phase2/build-mint.sh --root ~/emergency-info-data --out /mnt/big --fast   # quick test
    sudo phase2/build-mint.sh --root ~/emergency-info-data --clean

SEE ALSO
    phase2/README.md, phase2/write-tail.sh(8), phase2/vm-test.sh(8)
```

### phase2/write-tail.sh(8)

```text
NAME
    write-tail.sh - write the boot system into the empty end of an emergency-info drive

SYNOPSIS
    sudo phase2/write-tail.sh --root DIR [--out DIR] [--yes [--replace] | --check]
                              [--no-bios | --bios-boot-flag] [--allow-loop] DEVICE
    phase2/write-tail.sh --root DIR [--out DIR] [--yes [--replace] | --check] [...] --image FILE

DESCRIPTION
    Writes <out>/phase2/out/ (from build-mint.sh) into the tail of a drive made by
    make-usb.sh:
      partition 2  prepper_boot  FAT32 EFI system partition, 1 GB    (out/esp/)
      partition 3  prepper_live  ext4 Linux partition, 6.5 GB        (out/live/)
      partition 4  prepper_bios  BIOS boot partition, 1 MiB          (out/bios/)
    plus GRUB's 440-byte start-up code in the first sector, for old-style BIOS laptops.
    info_partition is never written. Without --yes it is a dry run (it still needs sudo
    to read the partition table). make-stick.py runs it on a drive image.

OPTIONS
    --root DIR         Your build folder.
    --out DIR          Output folder, if build-mint.sh was given one.
    --yes              Really write (you type DEVICE to confirm).
    --replace          The drive already has the Phase 2 partitions (or half of them):
                       write a new build over them.
    --check            Change nothing: check the Phase 2 partitions match the build (reads
                       every file back) and that info_partition looks right. Not with --yes.
    --no-bios          UEFI only: no partition 4 and no start-up code. With --replace it
                       removes them; with --check it expects them absent.
    --bios-boot-flag   Also mark the protective MBR entry "active" (some old BIOSes need it;
                       some UEFI laptops then refuse the drive). Off by default.
    --allow-loop       TESTING ONLY: allow a loop device.
    --image FILE       A drive image made by usb/make-usb.sh --image instead of a drive, as
                       yourself (no sudo, no loop device; the rootless build). Partitions 2 to
                       4 are made as files in FILE.tail.tmp/ and copied in; --check copies
                       them out again to read every file back. All checks stay the same.
                       With --check, FILE may be a drive (make-stick.py --container step
                       11): read in place, pieces in <out>/work/; never written this way.

    Refuses everything make-usb.sh refuses, and a drive whose partition table is not a
    healthy GPT, whose partition 1 is not an exFAT info_partition labelled EMERGENCY at
    1 MiB, whose tail is too small (8/32/64 GB by drive size), or that has any other
    partition; also a build that is incomplete, too big or made with --skip-chroot.

ENVIRONMENT
    INFO_PREPPER_ROOT, INFO_PREPPER_OUT   as for build-mint.sh.

EXIT STATUS
    0 written, checked or dry run finished; 1 refused or failed (or --check found a
    difference); 2 usage error.

EXAMPLES
    sudo phase2/write-tail.sh --root ~/emergency-info-data /dev/sdb          # dry run
    sudo phase2/write-tail.sh --root ~/emergency-info-data --yes /dev/sdb
    sudo phase2/write-tail.sh --root ~/emergency-info-data --yes --replace /dev/sdb
    sudo phase2/write-tail.sh --root ~/emergency-info-data --check /dev/sdb
    phase2/write-tail.sh --root ~/emergency-info-data --yes --image test.img   # no sudo

SEE ALSO
    phase2/README.md, usb/make-usb.sh(8), phase2/build-mint.sh(8), docs/real-stick-test.md
```

### phase2/vm-test.sh(8)

```text
NAME
    vm-test.sh - boot the boot system, or a finished drive image, in a QEMU virtual machine

SYNOPSIS
    sudo phase2/vm-test.sh --root DIR [--out DIR] [--size GB] [--firmware uefi|bios|both]
                           [--no-bios] [--content DIR] [--wait S] [--menu-wait S]
                           [--early S] [--no-boot] [--debug] [--wifi]
                           [--interactive [--display auto|spice|gtk|sdl|vnc]]
    phase2/vm-test.sh --image FILE --interactive [--firmware uefi|bios] [--display D]
                      [--wifi]
    phase2/vm-test.sh --image FILE --remove-wifi

DESCRIPTION
    First form: makes a sparse pretend stick <out>/phase2/vm/drive.img with make-usb.sh
    and write-tail.sh (a tiny sample, or --content), boots it with UEFI and then with a
    legacy BIOS, and saves screenshots to <out>/phase2/vm/. You judge the screenshots.
    Second form: boots FILE, an image that is already a finished stick (for example
    make-stick.py's practice image), as yourself, without root. Never touches a real disk.

OPTIONS
    --root DIR       Your build folder.
    --out DIR        Output folder, if build-mint.sh was given one.
    --size GB        Size of the pretend stick (default 64: the 8 GB usb64 tail).
    --firmware F     uefi, bios or both (default both; with --interactive, uefi).
    --no-bios        Write the stick UEFI only; implies --firmware uefi.
    --content DIR    Copy this folder into info_partition (symlinks followed).
    --wait S         Seconds before the last screenshot (default 600).
    --menu-wait S    Keep the boot menu up S seconds instead of 3, for a screenshot.
    --early S        Also a screenshot every 5 seconds for the first S seconds.
    --no-boot        Only make the disk image.
    --interactive    Open the VM to use with mouse and keyboard until you close it (Shut
                     down on its desktop). No screenshots.
    --display D      With --interactive: auto (a window when DISPLAY or WAYLAND_DISPLAY is
                     set, else VNC), spice, gtk, sdl or vnc. auto picks spice when
                     remote-viewer (apt virt-viewer) and a QEMU with SPICE are there. Only
                     spice shares the clipboard with your desktop (copy a bug's text out of
                     the VM) and takes files dragged onto the window (into the VM's
                     Downloads folder); it needs spice-vdagent in the build. Closing the
                     SPICE window turns the VM off. VNC listens on 127.0.0.1 only, port
                     5900 or the next free one.
    --wifi           A pretend WiFi chip (mac80211_hwsim), so the hotspot starts and the
                     home page shows the phone strip. With --image it changes FILE's boot
                     menu while the VM runs and takes it out again when the VM is closed.
    --remove-wifi    With --image: only take a pretend WiFi chip left by an older --wifi run
                     out of FILE's boot menu (archive_image.py pack asks for this).
    --image FILE     Boot this finished stick image instead of making one.
    --debug          Boot messages to <out>/phase2/vm/serial-*.log instead of the splash.

ENVIRONMENT
    INFO_PREPPER_ROOT, INFO_PREPPER_OUT   as for build-mint.sh.
    DISPLAY, WAYLAND_DISPLAY              pick a window over VNC with --display auto.
    REMOTE_VIEWER                         tests only: the SPICE viewer to run.

FILES
    <out>/phase2/vm/drive.img, shot-*.png, serial-*.log

EXIT STATUS
    0 the VM ran (it does not judge the screenshots), 1 an error or a usage error.

EXAMPLES
    sudo phase2/vm-test.sh --root ~/emergency-info-data                    # both firmwares
    sudo phase2/vm-test.sh --root ~/emergency-info-data --firmware bios --early 60
    sudo phase2/vm-test.sh --root ~/emergency-info-data --interactive --wifi
    phase2/vm-test.sh --image ~/emergency-info-data/work/make-stick/practice-usb64.img \
        --interactive --display vnc

SEE ALSO
    make-stick.py(1) --practice --boot, phase2/build-mint.sh(8), phase2/README.md
```

### phase2/test-container.sh(1)

```text
NAME
    test-container.sh - serve the laptop's home page and books from a Podman container

SYNOPSIS
    phase2/test-container.sh [--content DIR] [--port N] [--hotspot] [--work DIR]
                             [--check | --stop | --build-only]

DESCRIPTION
    Builds the test image (quick after the first time), starts the container with the
    laptop's page builder, kiwix-serve and nginx (from phase2/rootfs/), and prints the
    address to open, http://127.0.0.1:8088/ by default. Content is read-only. Without
    --content it serves a small made-up sample, written fresh on every run. Not the boot,
    the desktop or WiFi.

OPTIONS
    --content DIR   Content to serve: a staging folder such as
                    <root>/staging/usb128/info_partition (links followed), or a mounted
                    drive such as /media/$USER/EMERGENCY. Default: the sample.
    --port N        Port on this computer, 127.0.0.1 only (default 8088).
    --hotspot       Show the phone strip and phone card, as when the hotspot runs.
    --work DIR      Where the sample and the Kiwix tools download go
                    (default ~/.cache/emergency-info-test).
    --check         Start, test every page type with curl, print PASS or FAIL, stop.
    --stop          Stop the container.
    --build-only    Build the image and the sample; start nothing.

EXIT STATUS
    0 started (or PASS, stopped, built), 1 an error, a usage error or a --check FAIL.

EXAMPLES
    phase2/test-container.sh                         # sample content
    phase2/test-container.sh --content "$INFO_PREPPER_ROOT/staging/usb128/info_partition"
    phase2/test-container.sh --hotspot --port 8090
    phase2/test-container.sh --check
    podman logs -f emergency-info-test                 # its log

SEE ALSO
    phase2/container/README.md
```

## Helper command reference

Scripts that other scripts or the booted laptop normally run, but that also take arguments on the command
line, in the same man-page layout. Most are for testing or for looking into a problem; the warnings say
which ones must not run on your workstation. `$LIB` below is `/usr/local/lib/emergency-info` on the booted
laptop (in the repo: `phase2/rootfs/usr/local/lib/emergency-info`). Modules with no command line of their
own (`content/fetch.py`, `drug_reference.py`, `pdf_index.py`, `map_search.py`, `address_index.py`,
`phase2/config.sh`, the `.js` pages) are left out: `stage.py` and the other commands use them.

### On the workstation

#### .github/scripts/check_md_links.py(1), check_data_files.py(1)

```text
NAME
    check_md_links.py - check every relative Markdown link in the repo (offline)
    check_data_files.py - check every YAML and CSV file's syntax

SYNOPSIS
    python3 .github/scripts/check_md_links.py
    python3 .github/scripts/check_data_files.py

DESCRIPTION
    The CI job "checks" runs both on every pull request. They take no options.

EXIT STATUS
    0 no problems, 1 a broken link or a bad file (each is printed).
```

#### content/kolibri_zim.py(1)

```text
NAME
    kolibri_zim.py - sizes of a Khan Academy topic pick, for choosing topics

SYNOPSIS
    python3 content/kolibri_zim.py CHANNEL_DB TOPIC_PATH...

DESCRIPTION
    Prunes the Kolibri channel database CHANNEL_DB to the given topic paths (in a temporary
    folder) and prints each topic's size, video and exercise count, then the total with
    shared files counted once. The real build (stage.py download, fetch kind kolibri) uses
    the same code with the manifest's keep: list. See docs/khan-trim.md.

EXAMPLES
    python3 content/kolibri_zim.py channel.sqlite3 "Math/Early math" "Science/Biology"
```

#### content/kolibri2zim_pruned.py(1)

```text
NAME
    kolibri2zim_pruned.py - run kolibri2zim 1.2.1 on a channel database we already pruned

SYNOPSIS
    python kolibri2zim_pruned.py PRUNED_DB [kolibri2zim options...]

DESCRIPTION
    Runs only inside the pinned kolibri2zim podman image (fetch.KOLIBRI_IMAGE), where
    stage.py starts it. It copies PRUNED_DB in place of kolibri2zim's own channel download
    and puts one lock around every database query (kolibri2zim's shared connection
    crashed 1 run in 3). Every other argument goes to kolibri2zim unchanged.
```

#### content/map_sample.py(1), phase2/container/make_sample.py(1)

```text
NAME
    map_sample.py - write made-up "Sampleton" street map files (no download, nothing real)
    make_sample.py - write a small sample of drive content for the test container

SYNOPSIS
    python3 content/map_sample.py DIR
    python3 phase2/container/make_sample.py DIR

DESCRIPTION
    Used by the tests and by phase2/test-container.sh. DIR is created if needed.

EXAMPLES
    python3 phase2/container/make_sample.py /tmp/sample && ls /tmp/sample
```

#### phase2/builder/build.sh(1)

```text
NAME
    build.sh - build the builder image for the rootless make-stick run (podman, as you)

SYNOPSIS
    bash phase2/builder/build.sh [--tag | --rebuild]

DESCRIPTION
    Builds localhost/emergency-info-builder:<hash> from phase2/builder/Containerfile (Debian 13
    pinned by digest, every build tool, the pinned Python packages, and exfat-fuse 1.4.0 with
    phase2/builder/exfat-fuse.patch: plain FUSE that a user namespace may mount, with
    offset= and size= so partition 1 of a drive image mounts in place). The hash covers the
    Containerfile, the patch and requirements.txt, so only a change to one of them builds a
    new image (about 3 minutes, 2 GB). Prints the image name. See docs/rootless-build.md.

OPTIONS
    --tag       Print the image name only; build nothing.
    --rebuild   Build it again even if it exists (picks up Debian updates).

ENVIRONMENT
    PODMAN                  podman command (tests use a fake one).
    INFO_PREPPER_BUILD_CA   A CA file to trust for the build's downloads (only behind a
                            TLS-inspecting proxy).

EXIT STATUS
    0 built or already there, 1 podman missing or the build failed, 2 usage error.
```

#### phase2/builder/with-p1.sh(1)

```text
NAME
    with-p1.sh - run a command with partition 1 of a drive image mounted (inside the builder)

SYNOPSIS
    bash phase2/builder/with-p1.sh [--ro] IMAGE COMMAND [ARG ...]

DESCRIPTION
    Mounts info_partition of the drive image file IMAGE (or, with --ro only, of a drive) with the patched exfat-fuse
    (offset= and size=, no loop device, no root), replaces every argument @P1@ with the
    mount folder, runs COMMAND, unmounts and passes on its exit status. Refuses an image
    whose partition 1 is not named info_partition. Used by make-stick.py --container.

OPTIONS
    --ro    Mount read-only (checks).

EXIT STATUS
    COMMAND's status; 1 if the image is not a drive image or the mount failed; 2 usage error.
```

#### phase2/branding/render.sh(1)

```text
NAME
    render.sh - remake the boot splash, boot menu background and wallpaper PNGs

SYNOPSIS
    bash phase2/branding/render.sh

DESCRIPTION
    Renders splash.png, shutdown.png (1920x1080), grub-background.png (1024x768) and
    wallpaper.png (3840x2160) from emergency-info.svg and the app icon
    (graphics/icon_512px.png) into phase2/branding/. Run it after editing the SVG or the
    icon, then rebuild with build-mint.sh. Takes no options. Needs rsvg-convert
    (setup-dev.sh --with branding).

EXIT STATUS
    0 written, 1 rsvg-convert or the icon missing, or a render failed.
```

#### graphics/make_icons.py(1)

```text
NAME
    make_icons.py - make every copy of the app icon from graphics/icon_512px.png

SYNOPSIS
    python3 graphics/make_icons.py [--src PNG]

DESCRIPTION
    Writes the browser tab and top bar icon (icon-96.png), the phone home-screen icon
    (icon-180.png), the desktop icon (usr/share/pixmaps/emergency-info.png), and the drive
    icons usb/drive-icon/autorun.ico (Windows) and VolumeIcon.icns (Mac). stage.py link
    copies the drive icons to the top of every staging folder with autorun.inf. Run it after
    changing the icon, then commit the files. The boot splash takes the icon through
    phase2/branding/render.sh. Needs rsvg-convert (setup-dev.sh --with branding).

OPTIONS
    --src PNG   the icon picture (default graphics/icon_512px.png).

EXIT STATUS
    0 written, 1 rsvg-convert missing.
```

#### phase2/chroot-setup.sh(8)

```text
NAME
    chroot-setup.sh - customize the unpacked Mint system from inside its chroot

SYNOPSIS
    chroot-setup.sh packages LISTS GRUB_OUT GRUB_CFG BIOS_OUT
    chroot-setup.sh configure KERNEL

DESCRIPTION
    NEVER RUN IT ON YOUR OWN COMPUTER: it removes packages and changes system settings.
    build-mint.sh copies it into the chroot and runs it twice, once per cached layer.
      packages   installs packages-add.txt from Mint's servers, makes the GRUB programs
                 (GRUB_OUT with GRUB_CFG embedded; BIOS_OUT for boot.img and core.img) and
                 strips the system (packages-remove.txt, packages-keep.txt in LISTS).
                 Needs the Internet. Leaves /tmp/packages-removed.txt.
      configure  after rootfs/ and the Kiwix tools are copied in: switches services on,
                 sets the splash, makes the boot menu fonts and a new initrd for KERNEL.
                 Leaves /tmp/initrd, /tmp/emergency-info-grub-fonts/ and
                 /tmp/filesystem.manifest.

SEE ALSO
    phase2/build-mint.sh(8), phase2/README.md
```

#### phase2/container/entrypoint.sh(8)

```text
NAME
    entrypoint.sh - start the emergency-info test container

SYNOPSIS
    entrypoint.sh [serve]
    entrypoint.sh sample DIR

DESCRIPTION
    Runs inside the Podman container that phase2/test-container.sh starts.
      serve       build the pages from /srv/info (read-only), then run kiwix-serve and
                  nginx, as the laptop's boot services do. The default.
      sample DIR  write the sample content into DIR (mounted from the host) and exit.

ENVIRONMENT
    HOTSPOT=1   show the phone strip and card and add the hotspot's nginx server on
                127.0.0.2 (test-container.sh --hotspot sets it).

EXIT STATUS
    2 for an unknown command.
```

### On the booted laptop

These run from systemd services or at login. A family member never needs them; they are here for
testing and for finding out why something did not start. Run them in a terminal on the booted laptop.

#### build_pages.py(8)

```text
NAME
    build_pages.py - build the home page, PDF shelf and Kiwix library at boot

SYNOPSIS
    python3 $LIB/build_pages.py --content DIR --out DIR [--kiwix-manage PATH
                                [--library FILE] [--reuse-library]]
                                [--hotspot-ssid NAME [--hotspot-address URL]
                                [--hotspot-ip IP]] [--hotspot-problem STATUS]

DESCRIPTION
    Reads the drive's content (read-only) and writes the pages into memory. start.sh runs
    it at boot; phase2/test-container.sh runs it in the container.

OPTIONS
    --content DIR          where info_partition is mounted (read-only), e.g. /srv/info
    --out DIR              folder for the pages, in memory, e.g. /run/emergency-info/www
    --kiwix-manage PATH    path to kiwix-manage, to build the Kiwix library
    --library FILE         library.xml to write (needs --kiwix-manage)
    --reuse-library        read the existing --library instead of building it again
                           (pages-only rebuild)
    --hotspot-ssid NAME    Phase 3: WiFi name; writes phone.html and links it
    --hotspot-address URL  Phase 3: address phones open (default http://info.lan/) [GUESS]
    --hotspot-ip IP        Phase 3: the laptop's hotspot address, shown as a fallback
    --hotspot-problem STATUS
                           Phase 3: why the hotspot could not start (no-wifi, no-ap or
                           failed, from hotspot.sh); the home page says so, with the USB
                           WiFi adapter hint

EXAMPLES
    python3 phase2/rootfs/usr/local/lib/emergency-info/build_pages.py \
        --content "$INFO_PREPPER_ROOT/staging/usb128/info_partition" --out /tmp/pages
```

#### start.sh(8)

```text
NAME
    start.sh - mount the content read-only and build the pages (emergency-info-pages.service)

SYNOPSIS
    $LIB/start.sh [--pages-only]

DESCRIPTION
    Waits for the GPT partition named info_partition, mounts it READ-ONLY at /srv/info and
    runs build_pages.py into /run/emergency-info. If the partition is missing, the home page
    says so. Nothing is ever written to the drive.

OPTIONS
    --pages-only   only rebuild the pages, keeping the Kiwix library kiwix-serve uses
                   (hotspot.sh runs this when the hotspot starts or stops)
```

#### hotspot.sh(8)

```text
NAME
    hotspot.sh - the Phase 3 open WiFi hotspot for the family's phones

SYNOPSIS
    sudo $LIB/hotspot.sh start | stop
    $LIB/hotspot.sh render DIR [--address A] [--iface I]

DESCRIPTION
    start   find a WiFi device that can make a hotspot, make an OPEN hotspot with
            NetworkManager (in memory only), let phones reach only DHCP, DNS and the web
            server (nftables), add the phones' nginx server and show the phone strip.
            No suitable WiFi chip: says so and exits without an error.
            emergency-info-hotspot.service runs this at boot.
    stop    stop the hotspot and hide the phone card again.
    render  only write the nginx, dnsmasq and nftables files into DIR; changes nothing
            else (tests and the test container).

OPTIONS
    --address A   (render) the laptop's IPv4 address on the hotspot
    --iface I     (render) the WiFi interface name

FILES
    /etc/emergency-info/settings          WiFi name and addresses
    /run/emergency-info/hotspot-status    off, no-wifi, no-ap, failed or running

EXIT STATUS
    0 done (also when there is no WiFi), 1 the hotspot failed, 2 usage error.
```

#### bootlog.sh(8)

```text
NAME
    bootlog.sh - start-up timing log (boot menu entry "start-up timing log")

SYNOPSIS
    sudo $LIB/bootlog.sh watch | collect

DESCRIPTION
    watch     what emergency-info-bootlog.service runs: note when Kiwix and the web server
              first answer, wait for the home page, then collect.
    collect   collect now: systemd-analyze, journal, dmesg, disk and USB facts, a read test
              and the emergency-info-mark lines, into one .tar.gz in
              /run/emergency-info/bootlog/. The "Save boot logs" icon copies it to a second
              stick. See docs/boot-timing.md.

EXIT STATUS
    2 for a missing or unknown command.
```

#### embed-start.sh(8)

```text
NAME
    embed-start.sh - start the small meaning model for the Ask a question page

SYNOPSIS
    $LIB/embed-start.sh [--print]

DESCRIPTION
    Starts llama.cpp's llama-server with bge-small-en-v1.5 on localhost
    (emergency-info-embed.service): llama-server-avx2 on processors with AVX2 and FMA, else
    llama-server-base. Without the programs or the model (build-mint.sh --no-embed) it just
    exits.

OPTIONS
    --print   print the command it would run; start nothing
```

#### Run with no arguments

| Command | What runs it, and what it does |
|---|---|
| `$LIB/kiwix-start.sh` | `emergency-info-kiwix.service`: serves the Kiwix library on localhost; exits when the drive has no ZIM files. |
| `$LIB/open-home.sh` | Login and the "Home page" icon: opens the home page in Firefox, maximized; waits up to a minute for the pages. |
| `$LIB/session-setup.sh` | Login: adds the "Save boot logs" icon in timing-log mode, trusts the desktop icons, turns off the screen lock. |
| `$LIB/save-boot-logs.sh` | The "Save boot logs" icon: copies the timing log to a second USB stick. Never writes to this drive. |

## Repo layout

| Path | What it is |
|---|---|
| `README.md` | This file. |
| `PLAN.md` | The agreed three-phase plan and drive layout. |
| `DECISIONS.md` | Every decision made so far, by area, with date, reason and PR. |
| `TODO.md` | Running list of deferred ideas and later work. |
| `CLAUDE.md` | Guidance and safety rules for Claude Code sessions working on this repo. |
| `Reference.md` | Raspberry Pi / Internet-in-a-Box notes and a content wishlist. Reference only. |
| `LICENSE` | MIT license for the code in this repo. |
| `.github/` | CI workflow (five parallel jobs summed up by `checks`), its venv set-up action and helper scripts: shellcheck, Markdown link check, YAML/CSV check. |
| `content/` | Content manifest (`manifest.yaml`), `totals.py` for size totals, and `stage.py` to download and stage the content. |
| `usb/` | `make-usb.sh`: partitions and formats the USB drive (dry run by default). `self_test.py`: read-only check of a finished drive. `write_image.py`: writes a finished drive image to a drive in one pass and reads it back. `start-here/` and `build-start-here.sh`: source and build script for `START-HERE.pdf`. `build_profiles.py` and `profiles/`: `PROFILES.pdf`, every drive size compared, generated from the manifest. |
| `requirements.txt` | Pinned Python packages, installed into `venv/` on the workstation and in CI. |
| `make-stick.py` | One command for the whole build: tools check, downloads, staging, boot system, drive choice, a drive image of the drive's exact size (format, copy, boot system, checks), one-pass write to the drive with read-back, drive check. Images are kept per profile and size; repeat runs copy and check only changes (`--fresh-image` starts over). `--dry-run`, `--practice` (steps 1-9 on an image, no drive written), `--practice --boot` (then opens the practice drive in a virtual machine window), `--out DIR` (boot system build and drive images in another folder). |
| `setup-dev.sh` | Checks the workstation for every tool the scripts need (default) and installs what is missing with `--install` (Debian/Ubuntu). |
| `phase2/` | Phase 2 live system: `build-mint.sh` customizes the Linux Mint XFCE ISO (boot-time home page, PDF shelf, Kiwix, desktop icons); see [phase2/README.md](phase2/README.md). |
| `tests/` | Offline tests for `stage.py` (fake manifest, local web server), `make-usb.sh` (loop device), the Phase 2 build script (fake ISO) and page builder, and `setup-dev.sh` (fake apt). |

## Roadmap

- [ ] Phase 1: storage USB with content in priority order, checksums and `START-HERE.pdf`.
- [ ] Phase 2: bootable Linux USB (x86-64, UEFI, Secure Boot off) that opens a browser home page.
- [ ] Phase 3: open, read-only WiFi hotspot with an on-screen card showing how to connect a phone.
- [ ] Later: persistence between boots and admin access control (see [TODO.md](TODO.md)).

## License

The code and documentation in this repo are under the [MIT License](LICENSE). Content downloaded onto
the drive, such as Wikipedia, OpenStreetMap maps and iFixit guides, keeps its own license; check each
source's terms before sharing a drive.
