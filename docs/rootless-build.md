# Rootless build: make-stick in a rootless podman container (design, 2026-12-13)

**Status: built, waiting on DEV's workstation test (DEV 2026-12-13: build it; progress checklist below).** DEV A1 2026-12-13: a one-time sudo at setup for the USB udev rule (option A) is fine. DEV asked (2026-12-13) whether the whole `make-stick.py` run can happen
inside a rootless podman container that sees only the build folder (`--root`) and the output folder
(`--out`), so that no sudo password is ever needed. This page lists what needs root today, the rootless way
to do each step, a recommendation, the risks, an effort estimate and an ordered build plan.
Anything not yet tried on a real workstation is marked **[GUESS]**.

## Build progress (resumable checklist)

DEV asked (2026-12-13) that the work go on by itself across sessions. Each line is one small step that is
committed and pushed on its own; a new session picks up at the first open line. `[x]` done, `[ ]` open.

- [x] 0. This checklist; draft PR into `claude-project`.
- [x] 1a. exfat-fuse patch (`phase2/builder/exfat-fuse.patch`): no `blkdev`/`blksize`, plus `offset=` and
      `size=` so partition 1 of a drive image mounts in place; tested on an image file in a user namespace.
      Result (cloud, plain user + `unshare --map-root-user`): 50 MB + 200 files written into partition 1 of
      a 2 GB GPT image, read back after a remount with the same checksum, `fsck.exfat` clean, the bytes after
      partition 1 unchanged; an offset not a multiple of 512, or a window past the end, is refused. Reads
      and writes outside the window are refused too (the tail's boot partitions can never be written).
- [x] 1b. Builder image `phase2/builder/Containerfile` (Debian 13 by digest, for Chromium as a .deb; every
      build tool, venv, patched exfat-fuse) and `phase2/builder/build.sh`; built and smoke-tested with
      rootless podman (cloud, plain user, podman 4.9.3): 2.05 GB, 2:38 to build; in the container overlayfs
      (`userxattr`), proc, chown and the patched exfat-fuse work; rsync of 200 MB + 2,000 files into
      partition 1 of an image took 1.8 s, `fsck.exfat` clean, files owned by the user on the host.
- [x] 1c. `tests/test_builder.sh` (fake podman, 23 checks, in CI; `INFO_PREPPER_PODMAN_TEST=1` as a plain
      user builds the real image and mounts partition 1 of a `make-usb.sh --image` image: 28 passed).
- [x] 2a. `build-mint.sh` runs as a fake root (user namespace): overlay `userxattr`, device nodes back as
      `mksquashfs -pf` pseudo files, `/sys` bind when sysfs cannot be mounted; fake-root layers get their own
      key (a root build's keys are unchanged). The fake ISO now holds a device node, a block device, a setuid
      file and a uid-33 file: `tests/test_build_mint.sh` passes as root (181), under `unshare
      --map-root-user --map-auto` (183, the fake-root path with layers) and inside the rootless builder
      container (183). Trap: in the container, layers must live on a host folder (bind mount), not the
      container's own overlay root (overlayfs on overlayfs is refused): `--out` is a host folder.
- [x] 2b. Regression guard on a real Mint build: rootless and root builds give the same `unsquashfs -lln`
      listing, packages and initrd files; VM boot UEFI and BIOS. Done 2026-12-13 (cloud, 4 cores, same Mint
      22.3 ISO, both `--fast --no-embed`): root on the host vs rootless podman as plain user `tester`. Same
      1,789 packages installed and 180 removed (`packages-*.txt` identical); all 446,691 entries of the system
      image match in type, mode, owner and path, setuid files (18) and device nodes (8, same numbers) included;
      file capabilities (`ping`, `mtr-packet`, `gst-ptp-helper`) identical; by checksum only 9 of 266,731
      files differ, all logs, caches and time stamps (`dpkg.log`, `apt/history.log`, `ldconfig/aux-cache`,
      the date line of `mdadm.conf`...); initrd file lists identical (2,181 entries). Image 2,300 vs 2,310 MB
      (same inode, fragment and xattr counts; the 0.4% is packing, not content **[GUESS]**). Bug found and
      fixed: the chroot needs `mount --rbind /dev` in a fake root (rootless podman's `/dev/null` and friends
      are bind mounts of their own, so a plain bind left empty files and apt could not write `/dev/null`).
      Cloud-only detours: the sandbox's web access reached the Ubuntu mirrors only with `--network host`, and
      there `nginx -t` (configure step) may not bind port 80, so the packages layer was made with
      `--network host` and configure + pack ran in podman's own network (reusing the layer), as on DEV's
      workstation **[GUESS: there the default network works for all steps; DEV's test shows it]**. Not done:
      a VM boot of the rootless build (no KVM here; the contents equal the root build, which has booted).
- [x] 3a. `make-usb.sh --image FILE`: partitions and formats a plain image file (no loop device, no root).
      1.1 to 1.3 s for 64, 130 and 500 GB images; same `sgdisk -p` as the loop-device path; 17 new checks in
      `tests/test_make_usb.sh` run without root (old data erased, sparse, fsck clean, attached image refused).
- [x] 3b. `write-tail.sh --image FILE`: writes and checks the tail in a plain image file. Partitions 2 to 4
      are made as files in `FILE.tail.tmp/`, copied in (range emptied first), and copied out again for the
      self-check, so every check (partition 1 fingerprint, MBR bytes 440-511, every file read back) is the
      same. 6.9 s for the test build on a 62 GB image as a plain user. 18 new checks run without root,
      3 more as root prove the image and the loop-device path give the same partitions, first-sector code
      and GRUB core image.
- [x] 3c. `self_test.py --image FILE`: reads the layout from the image file (sgdisk, `blkid -O`), no root;
      the file checks read partition 1 where the caller mounted it (make-stick: patched exfat-fuse,
      read-only). 6 new tests without root (`ImageFile` in `tests/test_self_test.py`).
- [x] 4a. `make-stick.py --container`: steps 2 to 9 in the builder container; `--practice` fully rootless. Done: `phase2/builder/with-p1.sh` mounts partition 1 of the image in place; a real `--container --practice` run as a plain user (cloud, rootless podman) ended in self-test PASS and write-tail ALL OK; `tests/test_make_stick.py` class `Container` (6 tests, fake podman). Real drive refused with `--container` until 5b.
- [x] 4b. CI runs the rootless practice path (no sudo). Done: CI job `rootless` (Ubuntu runner user, AppArmor user-namespace limit lifted on the runner only) runs `tests.test_make_stick.ContainerPracticeReal`: builds the builder image, then `make-stick.py --practice --container`; a fake `sudo` fails the test if called. Passed in the cloud as plain user `tester`. Also fixed: the root-only skip of `Practice` had slipped onto `FakeContainerRunner` in 4a.
- [x] 5a. `setup-dev.sh --install` adds podman and the USB udev rule (`TAG+="uaccess"`, USB disks only). Done: optional group `rootless` (`--install --with rootless`, not part of `--all`): podman, uidmap, passt, a subuid check (only reported, with the `usermod` command: the script never picks a range) and `/etc/udev/rules.d/70-emergency-info-usb.rules` (one line: `SUBSYSTEM=="block", ENV{DEVTYPE}=="disk|partition", ENV{ID_PATH}=="*-usb-*", TAG+="uaccess"`), then `udevadm trigger`. 17 new checks in `tests/test_setup_dev.sh` (fake sudo, apt, udevadm). **[GUESS]** not yet tried on a real desktop: DEV's workstation test (step 6) checks that a plugged-in stick becomes writable for him.
- [x] 5b. Steps 10 and 11 with only the picked drive; all of `write_image.py`'s refusals unchanged.
      Done, with one change to the plan (DEV A63 2026-12-13: fine as built): step 10 runs `write_image.py` as DEV on the host, not in
      a container, because its refusals (USB or removable only, whole drive, not mounted, same size) read
      `/sys` and the mount table, which a container shows only in part (a mounted stick would not be seen).
      Step 11 runs in the builder with `--device` for that drive only: `with-p1.sh --ro`, `self_test.py
      --image` and `write-tail.sh --check --image` read the stick in place (block devices allowed there
      read-only; `--image` on a drive without `--check` and `with-p1.sh` without `--ro` are refused). The
      drive must be writable by DEV (the udev rule, 5a); that is checked when the drive is picked, so a run
      without the rule stops before anything happens. Real test (cloud, plain user `tester`, rootless
      podman, a 64 GB loop device given to tester as the rule would): steps 1-11 PASS, write_image.py read
      every byte back, self-test PASS, write-tail ALL OK. Guards: 3 new `Container` tests, 6 new checks in
      `tests/test_write_tail.sh`.
- [x] 6. README command reference, DECISIONS.md, TODO.md item for DEV's workstation test. Done: README entries for `--container`, `setup-dev.sh --with rootless`, `--image` on a drive and `with-p1.sh`; DECISIONS.md section 3 entry with guesses 63-65; TODO.md test item (DEV: hands-on tests) and item 7 (waiting on DEV).
- [x] Fix after DEV's first `--container` run (2026-12-14): `phase2/build.lock: Permission denied`. Folders an earlier
      sudo run made (`<root>/phase2` with the Mint ISO cache and the lock, `<out>/phase2` layers and output,
      `gpt-backups`) belong to root, which a rootless build cannot write. `make-stick.py --container` now checks them
      at step 1 and stops with the one `sudo chown -R "$USER:" ...` command; `build-mint.sh` names the same fix in a
      fake root. Guard: `Container.test_files_left_by_sudo_runs_stop_with_the_chown_command`.
- [x] Fix after DEV's second `--container` run (2026-12-14, looked stuck after "[866/867 done]"): detailed progress
      in `<root>/work/make-stick/progress.log` for `tail -f` (DEV A1: one file, header per run; n of m and %).
- [x] Fix (2026-12-14, DEV: Ctrl+C left the container running; iFixit .part 5.77 GB of 4.26 GB): containers named,
      labelled and always removed; earlier runs' containers stopped or refused at step 1; `run.lock`; stage.py
      stops its own downloads on Ctrl+C, one writer per `.part`, a `.part` past its size downloaded again once.
- [ ] 7. (after DEV's PASS) `--container` the default; remove the sudo ticket keeper.

## Short answer

Yes, with one exception and one prerequisite:

- **Steps 1 to 9 (downloads, staging, Mint build, drive image, checks) can all run rootless.** Nothing in
  them needs real root: the Mint build needs a *fake* root (a user namespace, which rootless podman gives
  us), and the drive image can be built as a plain file with no loop device at all.
- **The exception is the exFAT partition.** The kernel only lets real root mount exFAT, and the FUSE driver
  `exfat-fuse` refuses to mount in a user namespace because it always asks for `fuseblk` (hard-coded,
  `fuse/main.c` in relan/exfat 1.4.0). A two-line patch (drop `blkdev` and `blksize`) fixes it; it was
  tried in this session (below). We would carry that patch in our container image.
- **Step 10 (writing the real stick) cannot work without some grant.** A plain user cannot open
  `/dev/sdX` for writing. Recommended: a **one-time** udev rule that gives the logged-in desktop user access
  to USB disks only (installed once by `setup-dev.sh --install`, which already uses sudo for `apt`).
  After that, no run ever asks for a password. All of `usb/write_image.py`'s safety checks stay.

So "no sudo password during a run" is reachable; "no sudo ever, not even at setup" is not, because both the
podman packages and the USB grant need one install-time sudo. DEV accepted that (A1 2026-12-13).

## What was tried in this session (cloud container, kernel 6.18, as a plain user `tester`)

| Test | Result |
|---|---|
| `sgdisk` partitions a 2 GB sparse file | OK, no root |
| `mkfs.exfat` on a file, `blkid -p` on it | OK, no root |
| `mkfs.vfat -C` + `mcopy -s` into a file (prepper_boot) | OK, no root |
| `mkfs.ext4 -d live/` on a file + `debugfs cat` (prepper_live, as write-tail.sh does) | OK, no root |
| `dd conv=notrunc,sparse` a piece into the image at an offset | OK, no root |
| `unshare --map-root-user --map-auto`: overlayfs with `userxattr`, whiteout made | OK |
| same namespace: `chown 33:33`, files keep owners inside; on the host they are subuids (100032) | OK, as expected |
| same namespace: `mount -t proc`, `chroot`, bind `/dev` | OK |
| `unsquashfs` of an image holding a setuid file, a uid-33 file and `/dev/console` | owners and setuid kept; **the char device cannot be made** (EPERM); `mksquashfs -p "/dev/console c ..."` puts it back |
| stock `mount.exfat-fuse` in a user namespace or as a plain user | **refused** (it mounts `fuseblk`, which a user namespace may not; as a plain user it also needs `allow_other`) |
| `mount.exfat-fuse` 1.4.0 rebuilt without `blkdev`/`blksize` | OK in a user namespace: rsync of 1.5 GB + 2,000 small files in 4.8 s, `fsck.exfat` clean |
| rootless `podman run --cap-add SYS_ADMIN --device /dev/fuse -v ...` (podman 4.9.3, Ubuntu 24.04 image) | OK: overlayfs, patched exfat-fuse, chroot, proc, bind `/dev`, chown; a file made by the container's root is owned by the user on the host |

Not tried here: the real Mint ISO, the real chroot (`apt`, GRUB, initrd), podman networking (the cloud has
no `/dev/net/tun`), KVM, a real USB stick, and the kernel exFAT driver's speed for comparison.

## Step by step

| make-stick step | Needs root today because | Rootless way | Change size |
|---|---|---|---|
| 1. Build folder | nothing | host launcher reads the config, mounts `--root` and `--out` into the container at the same paths | small |
| 2. Workstation check | nothing (setup-dev.sh only checks) | the container image has every build tool; the host needs only `podman`, `uidmap`, `passt`, `fuse3` and a `/etc/subuid` line | small |
| 3. Downloads | nothing | runs in the container as its (fake) root. Headless Chrome then needs `--no-sandbox` (the container is the sandbox). Ubuntu's chromium is a snap, which does not run in a container: use Google Chrome's .deb or a Debian base image **[GUESS]**. Khan Academy (usb512, `kolibri` fetch kind) runs kolibri2zim with podman: during step 3 `make-stick.py` starts `podman system service` on a socket that the builder container sees, and its `podman-remote` starts kolibri2zim beside it as a sibling container (no podman inside podman; 2026-12-15) | medium |
| 4. Staging (link, index) | nothing | as is, in the container | none |
| 5. Boot system (`build-mint.sh`) | unsquashfs keeps file owners; overlayfs layers; `chroot` with `/proc`, `/sys`, `/dev`; mksquashfs reads every file | run as the container's fake root: owners map to subuids; overlay needs `-o userxattr` (kernel 5.11+); `/sys` bind instead of a new sysfs if refused **[GUESS]**; device nodes: list them from `unsquashfs -lln` and give them back to `mksquashfs` as `-p` pseudo files. Regression guard: the new build's `unsquashfs -lln` listing (owners, modes, setuid, devices), package list and initrd file list equal a root build's, as done for the incremental build (PR #61) | medium |
| 6. Choose the drive | `losetup` attaches the image | drive list and typed name on the host (lsblk works as a user); the image stays a plain file: no loop device | small |
| 7. Make the image | `make-usb.sh`: sgdisk, mkfs.exfat and mount on the loop device; rsync as root | sgdisk on the file; mkfs.exfat on partition 1 (on a temp file of the partition's size, its few MB of data copied in at the offset, or with the offset option below); rsync through the patched exfat-fuse | medium |
| 8. Write the boot system (`write-tail.sh`) | sgdisk, partx, mkfs, dd on the loop device; root check at the top | same commands on the file: sgdisk; `mkfs.vfat -C` + `mcopy`, `mkfs.ext4 -d` on piece files; `dd conv=notrunc` of the pieces (about 7.5 GB) and of GRUB's 440 bytes into the image | medium |
| 9. Check the image (`self_test.py`, `write-tail.sh --check`) | mounts p1; blkid/sgdisk/debugfs read the loop device | `blkid -p -O OFFSET` and `sgdisk -p` read the file; `debugfs` reads the p3 piece; p1 read-only through the patched exfat-fuse | medium |
| 10. Write the stick (`write_image.py`) | opens `/dev/sdX` for writing, BLKZEROOUT, BLKRRPART | **needs a grant** (next section), then `podman run --device /dev/sdX ...` runs `write_image.py` unchanged (typed name, USB/removable only, exact size, not mounted, read-back) | small |
| 11. Check the stick | mounts p1 of the drive; reads the drive | with the same grant: read the drive and its partitions; p1 through the patched exfat-fuse, read-only | small |
| `--boot` (vm-test.sh) | nothing with `--image` (already rootless) | stays on the host (KVM and a window are simpler there) | none |
| CI | loop-device tests run with sudo | the new file-based paths need no sudo; root tests stay for the old path until it is removed | medium |

Notes:
- `make-usb.sh` and `write-tail.sh` keep their device mode (for anyone who wants it), and gain an image-file
  mode. All their refusals stay: `write-tail.sh` still never touches `info_partition`, checks bytes 440-511
  of the first sector, and refuses a non-empty tail.
- The patched exfat-fuse is the only foreign code we would change. Two options for reading partition 1
  *inside* the drive image: (a) add an `offset=` option to the same patch (libexfat's `exfat_pread`,
  `exfat_pwrite`, `lseek` and size, about 30 lines **[GUESS]**), so the image stays one file and
  `write_image.py`, `--compare` and `vm-test.sh --image` stay exactly as they are; (b) no offset patch:
  `nbdfuse` + `nbdkit --filter=partition` show partition 1 as a file (two FUSE layers, slower **[GUESS]**).
  Recommended: (a), with (b) as the fallback if the patch misbehaves.
- Files in `<out>/phase2/layers/` would be owned by subuids on the host (like root-owned files today, `rm`
  as the user fails); `build-mint.sh --clean` inside the container removes them, or `podman unshare rm -rf`.

## The real stick (step 10): options

| Option | How | For | Against |
|---|---|---|---|
| **A. udev `uaccess` rule (recommended; DEV A1 2026-12-13: one-time sudo at setup is fine)** | one rule file, installed once by `setup-dev.sh --install`: whole USB disks and their partitions (`ENV{ID_PATH}=="*-usb-*"`; not `ID_BUS`, which is `ata` for a USB SSD enclosure, DEV 2026-12-21) get `TAG+="uaccess"`, so the user logged in at the desktop gets read/write on them while logged in; step 10 runs `podman run --device /dev/sdX --device /dev/sdX1..4` | no password in any run; internal disks are never covered; the rule is 2 lines and easy to remove; a locked screen keeps access **[GUESS]**, so overnight runs work | while logged in, any program of DEV's could write any USB disk plugged in. That is close to today: udisks already lets the active desktop user format a removable drive without a password (`org.freedesktop.udisks2.modify-device`, `allow_active=yes`). Does not work over SSH |
| B. udev group rule | same match, `GROUP="infoprepper", MODE="0660"`, DEV added to the group | also works over SSH | permanent while DEV is in the group, logged in or not; needs a log out and in |
| C. udisks `OpenForRestore` | ask udisks over D-Bus for a writable file handle | no rule file | polkit asks for the admin password by default (`open-device` is `auth_admin_keep`): a pop-up, which DEV wanted gone for overnight runs; a polkit rule to allow it is a grant just like A; D-Bus file handles need PyGObject (not standard library) |
| D. Keep sudo for step 10 only | `sudo write_image.py` at the end, password asked at the start as today | no system change | still a password every run (the goal fails) |
| ~~E. `disk` group~~ | | | rejected: also gives write access to the internal disks |
| ~~F. sudoers NOPASSWD, or run all as root~~ | | | DEV rejected both 2026-12-11 |

A narrower variant of A: match only the serial numbers of DEV's own sticks (`ENV{ID_SERIAL_SHORT}`). Safer,
but each new stick needs a sudo once to add its serial. Not recommended for a household making a few sticks
**[GUESS]**.

## Recommended approach

1. A **builder image** (`phase2/builder/Containerfile`): Ubuntu 24.04 (or Debian, for Chrome) pinned by
   digest, with every tool `setup-dev.sh` checks today, the pinned Python packages, and exfat-fuse 1.4.0
   built from source with our patch (no `blkdev`/`blksize`, plus `offset=`). Built locally the first time.
2. **`make-stick.py --container`** (later the default): the host part asks every question first (as now:
   download y/n, drive pick and typed name), then runs steps 2 to 9 in one container:
   `podman run --rm -i --cap-add SYS_ADMIN --device /dev/fuse -v ROOT:ROOT -v OUT:OUT -v REPO:REPO:ro`.
   `SYS_ADMIN` here is only inside the container's own user namespace: it cannot mount or change anything
   on the host. The container sees no host folder except these three (the repo read-only).
3. **Drive image as a plain file** in steps 6 to 9 (no loop device, no `mount`).
4. **Step 10 and 11** in a second short container that gets only the image (read-only) and the one picked
   drive (`--device`), after the one-time udev rule (option A).
5. The sudo ticket keeper (`start_sudo`/`stop_sudo`) is then no longer used; it is removed only after DEV's
   real-stick test of the container flow passes.

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Mint's squashfs holds device nodes, file capabilities or xattrs that a user namespace cannot recreate exactly | medium | compare the `unsquashfs -lln` listing and `getcap -r` with a root build; boot test in the VM (UEFI and BIOS) |
| `apt`, `dpkg` scripts or `mkinitramfs` inside the chroot fail under a fake root | low to medium | mmdebstrap's and podman's own builds do the same every day **[GUESS]**; the build log shows it at once |
| Ubuntu 24.04's AppArmor limit on user namespaces (`apparmor_restrict_unprivileged_userns`) blocks podman inside podman (Khan Academy step) | medium **[GUESS]** | done 2026-12-15: the `kolibri` fetch runs as a sibling container through the host's podman socket (step 3), no nesting |
| exfat-fuse slower than the kernel driver for 600 GB copies | unknown | measure in the first build step; only changed files are copied on a kept image anyway |
| Our patched exfat-fuse writes a broken exFAT | low | `fsck.exfat -n` in the image check (step 9); `write_image.py` reads every byte back |
| Old root-owned files (`<out>/phase2/layers`, `images/`) from today's sudo builds cannot be changed by the container | certain, once | one last `sudo rm -rf` or `sudo chown -R` when switching (printed by the launcher) |
| Headless Chrome with `--no-sandbox` reading web pages | low | the container is the sandbox: it sees only the two folders and the repo |
| The udev rule lets other programs write USB disks while DEV is logged in | low | same as udisks' default for formatting; internal disks never; rule removable in one command |
| Device names change between the drive question and step 10 | low | already handled: step 6 rechecks the serial and size; `--device` gets the path rechecked at step 10 |

## Effort estimate **[GUESS]**

About 7 to 10 working sessions, mostly the image-file mode (steps 7 to 9) and the Mint build regression
check, plus DEV's own runs on the workstation and a real stick.

## Ordered build plan

1. **Spike (1 session):** builder image with the patched exfat-fuse (`offset=` included); measure rsync speed
   into an image on DEV's kind of disk; confirm podman networking, subuids and AppArmor on Mint 22.
2. **Mint build rootless (2 sessions):** `build-mint.sh` runs as fake root in the builder (userxattr overlay,
   device nodes via pseudo files). Guard: same file listing, packages and initrd as a root build; VM boot
   UEFI and BIOS.
3. **Image-file mode (2 to 3 sessions):** `make-usb.sh`, `write-tail.sh`, `self_test.py` on a plain image file;
   tests without sudo; the existing loop-device tests stay green.
4. **Launcher (1 session):** `make-stick.py --container` runs steps 2 to 9 in the builder; `--practice` works
   fully rootless; CI runs it.
5. **Real stick (1 session):** udev rule in `setup-dev.sh --install`; steps 10 and 11 in the short container.
6. **DEV's test:** a practice run and one real stick with `--container`. Done: practice 2026-12-15; real usb64 stick PASS 2026-12-21, no password, screen locked during step 10 (step 11 waited for the unlock).
7. **Clean-up (1 session):** after DEV's PASS, make `--container` the default; remove the sudo ticket keeper
   and the loop-device paths DEV no longer wants.

## Sources

- udisks polkit defaults: [org.freedesktop.UDisks2.policy.in](https://github.com/storaged-project/udisks/blob/master/data/org.freedesktop.UDisks2.policy.in)
  (`modify-device` `allow_active=yes`; `open-device` and `loop-setup` `auth_admin_keep`), and
  [udiskslinuxblock.c](https://github.com/storaged-project/udisks/blob/master/src/udiskslinuxblock.c)
  (`OpenForRestore` checks `open-device`).
- exfat-fuse's hard-coded `blkdev`: [relan/exfat fuse/main.c](https://github.com/relan/exfat/blob/master/fuse/main.c).
- Ubuntu's user-namespace restriction: [Understanding AppArmor User Namespace Restriction](https://discourse.ubuntu.com/t/understanding-apparmor-user-namespace-restriction/58007).
