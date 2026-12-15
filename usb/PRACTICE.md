# Practice on a disk image before using a real USB drive

This walks through the whole Phase 1 build on a **pretend USB drive**: an image file attached as a loop
device. Nothing on a real drive is touched, so you can learn every step, make mistakes and start over.
It takes about 10 minutes.

`./make-stick.py --profile <profile> --practice` (run from the repo folder) does all of this by itself (on your real build folder,
with the boot system too) and deletes the image at the end. The image goes in the output folder
(`--out DIR`, saved in `~/.config/emergency-info/config`; default the build folder), so it can sit on a
different disk from the downloads. This page walks through the same steps by hand.

You need Linux (Debian or Ubuntu), `sudo`, and the tools from [README.md](README.md#requirements) plus
`rsync`:

```
sudo apt update && sudo apt install gdisk exfatprogs util-linux rsync poppler-utils python3-venv
```

and the repo's Python environment, active in your terminal (once per terminal after the first set-up):

```
python3 -m venv venv && venv/bin/pip install -r requirements.txt   # first time only
. venv/bin/activate
```

Run every command from the top of the repo folder (`cd emergency-info`), in **one terminal window**: the steps
store names in shell variables (`$IMG`, `$LOOP`, ...) that a new window would not have.

## About disk space

The image is a **sparse** file: it claims 128 GB, but only the parts that are written use real disk
space. In this practice that is a few MB, because only the partition table, the empty exFAT file system and
the sample files are written. `ls -lh` shows the claimed size; `du -h` shows the real use. If you later copy
real content into the image, it grows by that much, so do not do that unless you have the space.

## 1. Create the pretend drive

A "128 GB" USB stick holds 128,000,000,000 bytes, so make the image exactly that size (for a 256 GB drive,
use `256000000000`):

```
IMG=~/emergency-practice.img
truncate -s 128000000000 "$IMG"
ls -lh "$IMG"; du -h "$IMG"        # about 120G claimed, 0 used
```

`make-usb.sh` refuses anything under 58 GB. To practise the 64 GB layout (8 GB tail, profile usb64), use
`truncate -s 62000000000` instead. (`truncate -s 128G` would make
128 GiB, which is about 137 GB. That also works, but it is not the size a real stick has.)

## 2. Attach it as a loop device

```
LOOP=$(sudo losetup -fP --show "$IMG")
echo "$LOOP"                        # for example /dev/loop3
lsblk "$LOOP"
```

**Safety check:** `$LOOP` must start with `/dev/loop`. If it is empty or shows anything else (such as
`/dev/sda`), stop here, and do not run the next steps. Every later command uses `$LOOP`, so a wrong value
would point them at a real disk. `make-usb.sh` also refuses non-loop devices that are not USB, and refuses
loop devices unless you add `--allow-loop`, but check anyway.

## 3. Make a small sample build folder

The real build folder holds about 70 to 220 GB of downloads in its shared store (`downloads/`), and each
profile's staging folder is made of symlinks into that store. For practice, make a tiny one the same way:
one small file per folder in a practice store, linked into a `usb128` staging folder, plus START-HERE.pdf
and PERMISSIONS.txt (real files), then write its checksum file:

```
ROOT=~/practice-build
STAGING="$ROOT/staging/usb128"
mkdir -p "$ROOT/downloads/practice" "$STAGING"/info_partition/{00-apps,01-medical,02-maps,03-repair,04-food,05-wikipedia}
cp usb/start-here/START-HERE.pdf "$STAGING/info_partition/"
printf 'ABOUT PERMISSIONS\n\n(Practice copy; `stage.py link` writes the real list.)\n' > "$STAGING/info_partition/PERMISSIONS.txt"
for d in 00-apps 01-medical 02-maps 03-repair 04-food 05-wikipedia; do
    echo "Practice file for $d" > "$ROOT/downloads/practice/$d.txt"
    ln -sr "$ROOT/downloads/practice/$d.txt" "$STAGING/info_partition/$d/practice.txt"
done
python3 content/stage.py --root "$ROOT" checksums --profile usb128
ls -l "$STAGING/info_partition/01-medical"    # practice.txt -> ../../../../downloads/practice/01-medical.txt
```

The `checksums` command prints `Wrote .../CHECKSUMS.sha256 (7 files).` (The real staging folders are linked
by `stage.py download` and `stage.py link`; here you make the links by hand with `ln -sr`. Do not run
`stage.py cleanup` on the practice folder: the practice files are in no manifest item, so it would offer
to delete them.)

## 4. Partition and format it: dry run first

The dry run checks the device and prints every command it would run, and changes nothing:

```
usb/make-usb.sh --allow-loop --staging "$ROOT" "$LOOP"
```

Read the output: drive size, the new layout (a 96 GB `info_partition` and a 32 GB tail) and the commands.
It ends with `DRY RUN finished` and the exact command to do it for real.

## 5. Partition and format it for real

```
sudo usb/make-usb.sh --yes --allow-loop --staging "$ROOT" "$LOOP"
```

It asks you to type the device path. Type the value of `$LOOP` (for example `/dev/loop3`) and press Enter.
It should end with `OK: GPT, 1 partition, exFAT, partition name info_partition, label EMERGENCY, 96 GB,
32 GB free at the end.` On a real drive this is the step that erases everything, which is why you practise
it here.

## 6. Mount the pretend drive

```
MNT=/mnt/emergency-practice
sudo mkdir -p "$MNT"
sudo mount -t exfat -o uid="$(id -u)",gid="$(id -g)" "${LOOP}p1" "$MNT"
findmnt "$MNT"                      # shows exfat and the loop partition
```

`uid` and `gid` make the files yours, so the copy in the next step needs no `sudo`. (A real USB stick is
usually mounted for you at `/media/<you>/EMERGENCY` when you plug it in.)

## 7. Copy the staging folder to it

`stage.py usb` checks the mount and prints the copy commands; it runs none of them:

```
python3 content/stage.py --root "$ROOT" usb --profile usb128 --mount "$MNT"
```

Run the preview, then the copy it printed:

```
rsync -rtvnL --delete --modify-window=1 "$STAGING/info_partition/" "$MNT/"    # preview, writes nothing
rsync -rtvL  --delete --modify-window=1 "$STAGING/info_partition/" "$MNT/"
```

`-L` copies the file each link points to, so the drive gets real files (exFAT cannot store links). Check:
`ls -l "$MNT/01-medical"` shows a plain `practice.txt`, not an arrow.

Be careful with `--delete`: it removes files on the destination that are not in the staging folder. Always
check that the second path is the drive's mount point.

## 8. Run the self-test

```
python3 usb/self_test.py --staging "$STAGING" "$MNT"
```

Every line should be `PASS` and the last line `RESULT: PASS (6 PASS). This drive is ready.` (If the drive
layout line says it "could not read everything", run it again with `sudo venv/bin/python usb/self_test.py ...`.)

Try breaking something to see a FAIL, then put it back:

```
echo oops >> "$MNT/01-medical/practice.txt"
python3 usb/self_test.py "$MNT"                       # Checksums: FAIL, exit code 1
rsync -rtvL --delete --modify-window=1 "$STAGING/info_partition/" "$MNT/"   # repair
python3 usb/self_test.py "$MNT"                       # PASS again
```

## 8b. Optional: add the Phase 2 boot system

If you have a Phase 2 build (`sudo phase2/build-mint.sh --root "$ROOT"`, see
[phase2/README.md](../phase2/README.md#write-it-to-the-drive)), write it into the pretend drive's tail.
Unmount the drive first (the script also unmounts it if it is under `/media`, `/run/media` or `/mnt`):

```
sync && sudo umount "$MNT"
sudo phase2/write-tail.sh --root "$ROOT" --allow-loop "$LOOP"          # dry run
sudo phase2/write-tail.sh --root "$ROOT" --allow-loop --yes "$LOOP"    # type the loop device to confirm
sudo phase2/write-tail.sh --root "$ROOT" --allow-loop --check "$LOOP"  # ALL OK
```

To boot the result in a virtual machine, use `phase2/vm-test.sh` instead (it makes its own image), or let
`make-stick.py` do the whole practice and then open the drive in a window you can use:

```
./make-stick.py --profile usb64 --practice --boot                  # UEFI, like most laptops since about 2013
./make-stick.py --profile usb64 --practice --boot --firmware bios  # legacy BIOS, like older laptops
```

`make-stick.py --practice` runs steps 1 to 9 of a real run (the drive image is made, filled and checked) on an
image of the profile's nominal size; steps 10 and 11 (writing the image to a drive) are left out. It keeps its
image (`work/make-stick/practice-<profile>.img` in the output folder) after the run. The next practice run of the same profile reuses it without erasing: rsync copies only files
that changed and deletes files that are gone from the staging folder, and the boot system is written again
with `--replace`. Measured 2026-12-09 in the cloud on 7.6 GB of test content (exfat-fuse): full copy 46-58 s,
repeat copy with nothing changed 0.3-1.0 s. Add `--fresh-image` to start from a new, empty image (erase,
format, full copy). On a kept image, step 9 re-reads only the files copied since the last full check (all
files must still be there); a new image gets the full check, and a FAIL makes the next
run start a new image. Real drives work the same way since 2026-12-11: their images
(`images/<profile>-<bytes>.img`) are kept too. Delete the image file and the `.json` and `.copied.log` files next to it to
free the disk space.

After the practice drive passes its checks, a window opens (or a VNC screen if this computer has no desktop;
the command prints how to open it, also from another computer over SSH) with what a laptop booted from the
drive shows: boot menu, splash, desktop and the home page in Firefox. Mouse and keyboard work. Use Shut down
on its desktop (or close the window) when done. The virtual machine
gets a pretend WiFi chip, so the Phase 3 hotspot starts and the home page shows the "Use this on your phone"
strip, as on a laptop with WiFi; no phone can join it, and there is no network or Internet. To see the pages
as a phone gets them, use `phase2/test-container.sh`. Without `/dev/kvm` (for example in a cloud machine) the home page took
about 4 minutes to appear (2026-12-08); on a normal Linux computer it should be well under a minute **[GUESS]**.
Mount the drive again (step 6) before step 9 if you want to look at it.

## 9. Clean up

Unmount, detach the loop device and delete the files. Check the names before each command:

```
sync && sudo umount "$MNT" && sudo rmdir "$MNT"
sudo losetup -d "$LOOP"
losetup -a                          # the image should no longer be listed
rm "$IMG"
rm -r "$ROOT"
```

If you closed the terminal and lost the variables, find the loop device with `losetup -a` (it shows the
image file name next to `/dev/loopN`) and use that name.

## When you are ready for the real drive

Do the same steps with the real USB device (for example `/dev/sdb`, found with
`lsblk -o NAME,SIZE,TRAN,RM,MODEL`) and your real build folder and profile, **without** `--allow-loop`. Skip steps 1, 2,
3, 6 and 9: the drive already exists, your desktop mounts it at `/media/<you>/EMERGENCY` when you plug it
in again after step 5, and you unmount it with `sync && umount /media/<you>/EMERGENCY` at the end. See
[README.md](README.md) for the full real-drive instructions, or follow
[the real-stick test checklist](../docs/real-stick-test.md), which also writes the boot system and boots a laptop.
