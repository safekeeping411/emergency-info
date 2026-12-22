# USB partition and format script

`make-usb.sh` prepares a blank USB drive for Phase 1. It **erases the whole drive** and creates:

| Part | Format | Details |
|---|---|---|
| GPT partition table | | |
| Partition 1 | exFAT | GPT name `info_partition`, drive label `EMERGENCY`, from 1 MiB to the start of the tail. Type code 0700 (Microsoft basic data), so Windows, Mac and Linux all open it. |
| Tail: last 32 GB; last 8 GB on a "64 GB" drive, last 64 GB on a "512 GB" or bigger drive | unallocated | Reserved for the Phase 2 boot and Linux partitions. |

**Drive label:** exFAT labels can be at most 11 characters, so the name people see when they plug the drive
in cannot be `info_partition`. The partition keeps that name in the partition table; the drive label is
`EMERGENCY` (DEV's choice). Change `LABEL` in `make-usb.sh` and `DRIVE_LABEL` in
`content/stage.py` together.

Sizes are decimal (32 GB means 32,000,000,000 bytes), matching `content/manifest.yaml`. The tail depends on
the drive size: drives under 115 GB keep 8 GB (content profile `usb64`), drives up to 400 GB keep 32 GB
(`usb128`, `usb256`), drives of 400 GB and up keep 64 GB (`usb512`, `usb1tb`). The dry run prints which
profile fits. A "64 GB" stick gets about a 54-56 GB `info_partition`, a "128 GB" stick about 96 GB, a
"256 GB" stick about 224 GB, a "512 GB" stick about 448 GB.

## Requirements

Linux, `sudo`, and these tools (Debian or Ubuntu):

```
sudo apt update && sudo apt install gdisk exfatprogs util-linux
```

On releases older than Debian 11 or Ubuntu 20.10 use `exfat-utils` instead of `exfatprogs`; the script
handles both.

## Usage

**First time?** Practise the whole build on a disk image file first, with no real drive involved:
[PRACTICE.md](PRACTICE.md).

**Set your folders once per terminal.** The commands below use two shell variables. `INFO_PREPPER_ROOT` is
your build folder (`content/stage.py --root`), and `STAGING` is one profile's staging folder inside it,
`<root>/staging/<profile>`. Pick the profile that matches the drive: `usb64` for a "64 GB" stick, `usb128`
for 128 GB, `usb256` for 256 GB, `usb512` for 512 GB, `usb1tb` for 1 TB.

```
export INFO_PREPPER_ROOT="${USER_CHOICE_ROOT}/full-download"   # your build folder
PROFILE=usb128            # pick one: usb64, usb128, usb256, usb512 or usb1tb
STAGING="$INFO_PREPPER_ROOT/staging/$PROFILE"
ls "$STAGING/info_partition"    # should list START-HERE.pdf, PROFILES.pdf, PERMISSIONS.txt, 00-apps, 01-medical .. 05-wikipedia
```

Replace `${USER_CHOICE_ROOT}/full-download` with your own path if your build folder is somewhere else.
The files in `$STAGING/info_partition/` are relative symlinks into `$INFO_PREPPER_ROOT/downloads/`; the
copy step below (`rsync -L`) turns them into real files on the drive.

1. Plug in the USB drive and find its name. Look for the size and `usb` in the TRAN column:

   ```
   lsblk -o NAME,SIZE,TRAN,RM,MODEL
   ```

2. Dry run (the default). It checks the drive, shows its model, size, partitions and mounts, and prints every
   command it would run. Nothing is changed, and it works without `sudo`:

   ```
   usb/make-usb.sh /dev/sdX
   ```

3. Do it for real. You must type the device path again to confirm:

   ```
   sudo usb/make-usb.sh --yes --staging "$INFO_PREPPER_ROOT" /dev/sdX
   ```

   `--staging` is optional. Note that it takes the **build folder** (`$INFO_PREPPER_ROOT`), not
   `$STAGING`. With it, the script refuses a drive
   that holds that folder, and the copy commands it prints at the end use your real path.

4. At the end it checks the result (GPT, one partition, exFAT, names, the 8, 32 or 64 GB tail free at the end) and prints the
   next steps: plug the drive in again, preview and run the rsync copy, check `CHECKSUMS.sha256`, and unmount.
   This command prints the copy commands for your profile's staging folder:

   ```
   python3 content/stage.py usb --profile "$PROFILE" --mount /media/$USER/EMERGENCY
   ```

5. Copy the content. Plug the drive in again so it mounts at `/media/$USER/EMERGENCY`, then preview the copy
   (`-n` writes nothing) and run it:

   ```
   rsync -rtvnL --delete --modify-window=1 "$STAGING/info_partition/" /media/$USER/EMERGENCY/   # preview
   rsync -rtvL  --delete --modify-window=1 "$STAGING/info_partition/" /media/$USER/EMERGENCY/   # copy
   ```

   Keep the trailing slashes. Then run the self-test below and unmount the drive before you unplug it.

## Safety checks

The script stops with an error, before changing anything, if:

- it is not running on Linux, a required tool is missing, or `--yes` is used without root;
- the path is not a block device, or is a partition (`/dev/sdb1`) instead of a whole drive (`/dev/sdb`);
- it is a loop device (a disk image), unless `--allow-loop` is given (for tests only);
- the drive is neither USB nor marked removable (internal SATA, NVMe and virtual disks are refused);
- the drive holds `/`, `/home`, `/boot`, `/boot/efi`, `/usr`, `/var` or the `--staging` folder;
- the drive is used by LVM, RAID, encryption or swap;
- a partition is mounted anywhere other than `/media`, `/run/media` or `/mnt` (mounts there are unmounted);
- the drive is smaller than 58 GB or bigger than 2200 GB **[GUESS]** (a "64 GB" stick reports about
  61 to 64 GB; anything over 2 TB is more likely a backup disk than a stick);
- with `--yes`, the typed confirmation is not exactly the device path.

## Self-test for a finished drive

`self_test.py` checks a drive after the content is copied. It is **read-only**: it reads the partition
table (lsblk, blkid, `/sys`) and the files, and never writes to the drive. Each check prints `PASS`,
`WARN`, `FAIL` or `SKIP` in plain words, with a "What to do" line for problems, then one overall
`RESULT`. The exit code is 1 if any check FAILed, 0 otherwise (2 for a wrong path).

```
python3 usb/self_test.py /media/$USER/EMERGENCY                          # all checks
python3 usb/self_test.py --staging "$STAGING" /media/$USER/EMERGENCY   # also compare with staging
python3 usb/self_test.py --quick /media/$USER/EMERGENCY                  # skip the slow checksum check
```

| Check | PASS when |
|---|---|
| Drive layout | GPT, partition 1 named `info_partition`, exFAT, label `EMERGENCY`, at least 32 GB after it for Phase 2 (8 GB on a drive under 115 GB, 64 GB on 400 GB and up). Other partitions in the tail are reported, not failed (Phase 2 will add them). SKIP if the path is not a mount point. |
| Folders | `00-apps/` and `01-medical/` .. `05-wikipedia/` all exist (from `folders` in `content/manifest.yaml`). An empty folder is a WARN. |
| START-HERE.pdf, PROFILES.pdf | Each is at the top of the drive, starts with `%PDF-`, ends with `%%EOF`, and `pdfinfo` can read it (if `poppler-utils` is installed). |
| PERMISSIONS.txt | It is at the top of the drive and starts with `ABOUT PERMISSIONS` (written by `stage.py link`, which `download` runs). Missing: run `stage.py link --profile <profile>` and copy again. |
| Checksums | Every file in `CHECKSUMS.sha256` is there and matches. Reuses `stage.py verify`. Reads every byte, so it takes hours on a full drive: 349.5 GB of usb512 took 2 h 56 min (33 MB/s on average, about 115 MB/s at the end) on DEV's workstation, 2026-12-19. Files not in the list are noted. |
| Same as staging | Only with `--staging` (one profile's staging folder, `$STAGING`, which is `<root>/staging/<profile>`): the drive's `CHECKSUMS.sha256` is identical to `<staging>/info_partition/CHECKSUMS.sha256`. |
| Free space | At least 10% of the drive is free; less is a WARN, not a FAIL (DEV confirmed 2026-12-02). |

Run it with the repo's venv active (it uses `content/stage.py`, which needs PyYAML; see
[README.md](../README.md#quick-start)). No `sudo` is needed on a normal desktop. If the layout check says it
"could not read everything" (no udev, for example), run it again as `sudo venv/bin/python usb/self_test.py ...`
(plain `sudo python3` would use the system Python, which may not have PyYAML). `--device /dev/sdX` checks that drive's layout instead of the one
mounted at the path (the tests use this with a loop device).

## Tests

```
bash tests/test_make_usb.sh        # argument and refusal checks, no root needed
sudo bash tests/test_make_usb.sh   # also partitions a sparse 128 GB image on a loop device
```

The tests never touch a real disk. Without root the loop-device tests are skipped. CI runs both on every
pull request.

Self-test tests (`tests/test_self_test.py`): the file checks use a fake drive folder; the layout checks use
sparse images on loop devices and need root, `gdisk`, `exfatprogs` and `fdisk`:

```
python3 -m unittest discover -s tests -v                               # layout tests skip
sudo venv/bin/python -m unittest discover -s tests -p 'test_self_test.py' -v   # includes loop-device tests
```
