#!/usr/bin/env bash
# write-tail.sh: write the Phase 2 live system (phase2/build-mint.sh output) into the empty end of an
# emergency-info drive made by usb/make-usb.sh.
#
# Adds three partitions in the tail after info_partition and fills them from <root>/phase2/out/:
#   partition 2  prepper_boot  FAT32, EFI system partition (type EF00), 1 GB    <- out/esp/
#   partition 3  prepper_live  ext4, Linux (type 8300), 6.5 GB                  <- out/live/
#   partition 4  prepper_bios  BIOS boot partition (type EF02), 1 MiB           <- out/bios/core.img
# The rest of the tail stays unallocated (about 24 GB on 128/256 GB drives, about 0.5 GB on 64 GB ones).
# For laptops with an old-style (legacy) BIOS it also writes GRUB's 440-byte start-up code
# (out/bios/boot.img) into the code area of the drive's first sector (the protective MBR). That is the
# only byte range outside the tail it writes: the MBR's partition entry and disk signature (bytes
# 440-511), the GPT and info_partition stay as they are. --no-bios leaves partition 4 and the MBR out
# (UEFI only, as before 2026-12-06).
#
# It NEVER writes to info_partition: it only adds GPT entries, writes inside the new partitions and (unless
# --no-bios) the MBR code area. It checks that partition 1 is unchanged afterwards (its GPT entry and its
# first and last MiB) and that MBR bytes 440-511 are unchanged, then reads every written file back and
# compares checksums.
# Dry run unless you pass --yes, and even then you must type the device path to confirm.
# Run "write-tail.sh --help".

set -euo pipefail

# Must match usb/make-usb.sh (PART_NAME, LABEL, RESERVE_GB_*, SMALL_GB, MIN_GB, MAX_GB) and
# phase2/build-mint.sh (ESP_MB, LIVE_MB, FILL_PERCENT); tests/test_write_tail.sh checks this.
INFO_NAME="info_partition"
CASPER_LABEL="writable"     # ext4 label of the partition older boot systems made (casper persistence)
LINUX_DATA_TYPE="0FC63DAF-8483-4772-8E79-3D69D8477DE4"   # GPT "Linux filesystem" (sfdisk's default)
INFO_LABEL="EMERGENCY"
BOOT_NAME="prepper_boot"     # hidden from the live desktop by rootfs/etc/udev/rules.d/90-emergency-info-hide.rules
LIVE_NAME="prepper_live"
BOOT_FAT_LABEL="PREPBOOT"    # FAT labels are at most 11 characters; GRUB finds the partition by prepper-boot.id
ESP_MB=1000
LIVE_MB=6500
FILL_PERCENT=90
RESERVE_GB_BIG=32
RESERVE_GB_SMALL=8
RESERVE_GB_HUGE=64
SMALL_GB=115
HUGE_GB=400
MIN_GB=58
MAX_GB=2200
GB=1000000000
MB=1000000
MIB=1048576
ESP_GUID="C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
LINUX_GUID="0FC63DAF-8483-4772-8E79-3D69D8477DE4"
# Legacy BIOS boot (2026-12-06): GRUB's core image lives in a BIOS boot partition; must match BIOS_MIB in
# phase2/build-mint.sh.
BIOS_NAME="prepper_bios"
BIOS_MIB=1
BIOS_GUID="21686148-6449-6E6F-744E-656564454649"
# Where grub-bios-setup patches GRUB's images (GRUB 2.x include/grub/i386/pc/boot.h; checked against
# grub-bios-setup 2.12 on 2026-12-06; proven by the SeaBIOS boot in tests/test_write_tail.sh): boot.img holds
# the first sector of core.img (8 bytes at 0x5c), the boot drive (0x64, 0xff = the one the BIOS booted) and a
# 2-byte jump that the installer turns into two NOPs for hard disks and USB sticks (0x66); core.img's first
# sector ends with one block list entry: where the rest of core.img starts (8 bytes at 500), how many sectors
# (2 at 508, set by grub-mkimage) and the memory segment (2 at 510).
BOOT_KERNEL_SECTOR=92
BOOT_DRIVE=100
BOOT_DRIVE_CHECK=102
CORE_LIST_START=500
CORE_LIST_LEN=508
CORE_LIST_SEG=510
MBR_CODE_BYTES=440
MBR_FLAG_BYTE=446

ROOT="${INFO_PREPPER_ROOT:-}"
OUT_ROOT="${INFO_PREPPER_OUT:-}"   # --out: where build-mint.sh put phase2/out/ (default: --root)
ROOT_SRC=INFO_PREPPER_ROOT          # where each folder came from, for the "in use" lines
OUT_SRC=INFO_PREPPER_OUT
# shellcheck source=phase2/config.sh
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"   # last fallback: make-stick.py's saved settings
DRY_RUN=1
ALLOW_LOOP=0
REPLACE=0
CHECK_ONLY=0
NO_BIOS=0
BOOT_FLAG=0
DEVICE_ARG=""
IMAGE=""        # --image FILE: a drive image file instead of a drive (rootless build, no root)

usage() {
    cat <<'EOF'
Usage: sudo phase2/write-tail.sh --root DIR [options] DEVICE
       phase2/write-tail.sh --root DIR [options] --image FILE

Writes the Phase 2 live system from DIR/phase2/out/ (made by phase2/build-mint.sh) into
the empty end of an emergency-info drive (made by usb/make-usb.sh):
  partition 2  prepper_boot  FAT32 EFI system partition, 1 GB   (from out/esp/)
  partition 3  prepper_live  ext4 Linux partition, 6.5 GB       (from out/live/)
  partition 4  prepper_bios  BIOS boot partition, 1 MiB         (from out/bios/)
plus GRUB's 440-byte start-up code in the drive's first sector, for laptops with an
old-style BIOS. info_partition (partition 1, your content) is never written. The drive
then boots Intel/AMD laptops, with UEFI (Secure Boot off) or a legacy BIOS, into the
Emergency Info home page.

DEVICE is the whole drive, for example /dev/sdb (not /dev/sdb1).
Find it with:  lsblk -o NAME,SIZE,TRAN,RM,MODEL,PARTLABEL

Without --yes this is a dry run: it checks the drive and the build and prints every
command it would run, and changes nothing. It needs sudo either way, to read the
drive's partition table.

Options:
  --root DIR       Your build folder (as for build-mint.sh, or set INFO_PREPPER_ROOT).
  --out DIR        Output folder, if build-mint.sh was given one (or set INFO_PREPPER_OUT):
                   the build is read from DIR/phase2/out/ instead of the --root folder's.
                   Without --root/--out or their variables, the folders make-stick.py saved in
                   ~/.config/emergency-info/config are used (under sudo: your own user's file).
  --yes            Really write (asks you to type DEVICE to confirm).
  --replace        The drive already has the Phase 2 partitions (or half of them, from an
                   interrupted run): write a new build over them. info_partition is still
                   never touched.
  --check          Change nothing: check that the drive's Phase 2 partitions match the build
                   in phase2/out/ (reads every file back), and that info_partition looks right.
  --no-bios        UEFI only: no partition 4 and no start-up code in the first sector (as
                   before 2026-12-06). With --replace it removes them from a drive that has them.
                   With --check it expects them to be absent.
  --bios-boot-flag Also mark the first sector's (protective MBR) partition entry "active". Some
                   old BIOSes only start a USB drive with that mark; some UEFI laptops then refuse
                   it. Off by default; a later write without this switch clears it again.
  --allow-loop     TESTING ONLY: allow a loop device (a disk image file).
  --image FILE     A drive image file made by usb/make-usb.sh --image instead of a drive:
                   as yourself, no sudo and no loop device (make-stick.py's rootless build).
                   The partitions are made as files next to FILE and copied in; --check
                   copies them out again to read them. All the checks below still apply.
  -h, --help       Show this help.

Refuses: anything make-usb.sh refuses (not USB or removable, the system or staging drive,
LVM/RAID/encryption, swap, mounted outside /media, /run/media or /mnt, under 58 GB or over
2200 GB, loop devices without --allow-loop), and also a drive whose partition table is not
a healthy GPT, whose partition 1 is not an exFAT info_partition labelled EMERGENCY starting
at 1 MiB, whose tail after it is smaller than 32 GB (8 GB on drives under 115 GB, 64 GB on
drives of 400 GB and up), or that
has any other partition (except partitions 2, 3 and 4 named prepper_boot, prepper_live and
prepper_bios, with --replace or --check, and, with --replace only, the ext4 "writable"
partition boot systems built before 2026-12-13 made after them on their first start; --replace
removes it). Also refuses a build that is missing files, too
big, or made with --skip-chroot (that one does not boot), and (without --no-bios) a build
without out/bios/ or a drive whose sectors are not 512 bytes.
EOF
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
note() { printf '%s\n' "$*"; }

# Print a command, then run it unless this is a dry run.
run() {
    printf '  $'
    printf ' %q' "$@"
    printf '\n'
    if [ "$DRY_RUN" -eq 0 ]; then
        "$@"
    fi
}
run_quiet() {  # as run, without the tool's own warnings (failures still stop the script)
    printf '  $'
    printf ' %q' "$@"
    printf '\n'
    if [ "$DRY_RUN" -eq 0 ]; then
        "$@" 2>/dev/null
    fi
}

# ---- arguments ---------------------------------------------------------------

while [ $# -gt 0 ]; do
    case "$1" in
        --yes) DRY_RUN=0 ;;
        --allow-loop) ALLOW_LOOP=1 ;;
        --replace) REPLACE=1 ;;
        --check) CHECK_ONLY=1 ;;
        --no-bios) NO_BIOS=1 ;;
        --bios-boot-flag) BOOT_FLAG=1 ;;
        --image)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            IMAGE="$2"; shift ;;
        --image=*) IMAGE="${1#--image=}" ;;
        --root)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            ROOT="$2"; ROOT_SRC=--root; shift ;;
        --root=*) ROOT="${1#--root=}"; ROOT_SRC=--root ;;
        --out)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            OUT_ROOT="$2"; OUT_SRC=--out; shift ;;
        --out=*) OUT_ROOT="${1#--out=}"; OUT_SRC=--out ;;
        -h|--help) usage; exit 0 ;;
        -*) printf 'Unknown option: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
        *)
            [ -z "$DEVICE_ARG" ] || { printf 'Give only one device.\n\n' >&2; usage >&2; exit 2; }
            DEVICE_ARG="$1" ;;
    esac
    shift
done
if [ -n "$IMAGE" ]; then
    [ -z "$DEVICE_ARG" ] || { printf 'Give either a device or --image FILE, not both.\n\n' >&2; usage >&2; exit 2; }
    DEVICE_ARG="$IMAGE"
fi
[ -n "$DEVICE_ARG" ] || { usage >&2; exit 2; }
info_prepper_pick_folders
[ -n "$ROOT" ] || { printf 'Give your build folder with --root DIR (or set INFO_PREPPER_ROOT, or save it in %s by running make-stick.py once).\n\n' "$(info_prepper_config_file)" >&2; usage >&2; exit 2; }
if [ "$CHECK_ONLY" -eq 1 ] && { [ "$DRY_RUN" -eq 0 ] || [ "$REPLACE" -eq 1 ]; }; then
    printf -- '--check changes nothing, so it does not go with --yes or --replace.\n\n' >&2; exit 2
fi
if [ "$BOOT_FLAG" -eq 1 ] && { [ "$NO_BIOS" -eq 1 ] || [ "$CHECK_ONLY" -eq 1 ]; }; then
    printf -- '--bios-boot-flag is for writing legacy BIOS boot, so it does not go with --no-bios or --check.\n\n' >&2; exit 2
fi

# ---- environment -------------------------------------------------------------

[ "$(uname -s)" = "Linux" ] || die "this script only runs on Linux."

missing=()
if [ -n "$IMAGE" ]; then
    tools=(findmnt losetup fallocate blockdev sgdisk blkid mkfs.vfat mkfs.ext4 mcopy mtype debugfs e2fsck fsck.vfat sha256sum dd od cmp)
else
    tools=(lsblk findmnt blockdev wipefs partx sgdisk blkid mkfs.vfat mkfs.ext4 mcopy mtype debugfs
           e2fsck fsck.vfat sha256sum dd od cmp)
fi
for tool in "${tools[@]}"; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [ ${#missing[@]} -gt 0 ]; then
    printf 'ERROR: missing tools: %s\n' "${missing[*]}" >&2
    cat >&2 <<'EOF'
Install them on Debian or Ubuntu with:
  sudo apt update && sudo apt install gdisk dosfstools mtools e2fsprogs util-linux
EOF
    exit 1
fi

[ -n "$IMAGE" ] || [ "$(id -u)" -eq 0 ] || die "this needs root to read the drive's partition table. Run it with sudo (without --yes it is still a dry run and changes nothing)."

# ---- the build ---------------------------------------------------------------

[ -n "$OUT_ROOT" ] || { OUT_ROOT="$ROOT"; OUT_SRC="the build folder"; }
info_prepper_say_folders
OUT="$OUT_ROOT/phase2/out"
if [ "$OUT_ROOT" = "$ROOT" ]; then out_arg=""; else out_arg=" --out $OUT_ROOT"; fi
[ -d "$OUT" ] || die "no build in $OUT. Run: sudo phase2/build-mint.sh --root $ROOT$out_arg"
for f in esp/EFI/BOOT/BOOTX64.EFI esp/boot/grub/grub.cfg esp/casper/vmlinuz esp/casper/initrd \
         esp/prepper-boot.id live/casper/filesystem.squashfs live/casper/filesystem.size; do
    [ -s "$OUT/$f" ] || die "the build in $OUT has no $f. Run phase2/build-mint.sh again."
done
[ -d "$OUT/live/.disk" ] || die "the build in $OUT has no live/.disk folder (casper needs it). Run phase2/build-mint.sh again."
if grep -q 'SKIPPED' "$OUT/BUILD-INFO.txt" 2>/dev/null; then
    die "the build in $OUT was made with --skip-chroot (a test build that does not boot). Build it again without --skip-chroot."
fi
if grep -q 'TEST BUILD (--fast)' "$OUT/BUILD-INFO.txt" 2>/dev/null; then
    echo "NOTE: the build in $OUT was made with --fast (a test build: it boots, but its system image is bigger)."
    echo "      For a drive to keep, build again without --fast (make-stick.py does)."
fi
if [ -n "$(find "$OUT/esp" "$OUT/live" -type l -print -quit)" ]; then
    die "the build in $OUT contains symbolic links, which FAT32 cannot hold. Run phase2/build-mint.sh again."
fi
esp_bytes=$(du -sb "$OUT/esp" | cut -f1)
live_bytes=$(du -sb "$OUT/live" | cut -f1)

# u_le FILE OFFSET COUNT: the unsigned little-endian number of COUNT bytes at OFFSET.
u_le() {
    local v=0 i b
    for ((i = $3 - 1; i >= 0; i--)); do
        b=$(od -An -tu1 -j $(( $2 + i )) -N1 -- "$1" | tr -d ' ')
        v=$(( v * 256 + ${b:-0} ))
    done
    printf '%s\n' "$v"
}
# put_le FILE OFFSET VALUE COUNT: write VALUE as COUNT little-endian bytes at OFFSET (a file, not the drive).
put_le() {
    local i esc=""
    for ((i = 0; i < $4; i++)); do esc+=$(printf '\\0%03o' $(( ($3 >> (8 * i)) & 255 ))); done
    printf '%b' "$esc" | dd of="$1" bs=1 seek="$2" conv=notrunc status=none
}
BIOS_BOOT_IN="$OUT/bios/boot.img"
BIOS_CORE_IN="$OUT/bios/core.img"
if [ "$NO_BIOS" -eq 0 ]; then
    for f in "$BIOS_BOOT_IN" "$BIOS_CORE_IN"; do
        [ -s "$f" ] || die "the build in $OUT has no bios/$(basename "$f") (legacy BIOS boot, added 2026-12-06). Run phase2/build-mint.sh again, or add --no-bios for a UEFI-only drive."
    done
    [ "$(stat -c %s -- "$BIOS_BOOT_IN")" -eq 512 ] && [ "$(u_le "$BIOS_BOOT_IN" 510 2)" -eq 43605 ] \
        || die "$BIOS_BOOT_IN is not GRUB's 512-byte boot.img. Run phase2/build-mint.sh again."
    core_bytes=$(stat -c %s -- "$BIOS_CORE_IN")
    core_sectors=$(( (core_bytes + 511) / 512 ))
    [ "$core_bytes" -le $((BIOS_MIB * MIB)) ] || die "$BIOS_CORE_IN is $core_bytes bytes, too big for the ${BIOS_MIB} MiB BIOS boot partition."
    # An unpatched GRUB i386-pc core image: its block list says "the rest of me starts at sector 2".
    [ "$(u_le "$BIOS_CORE_IN" $CORE_LIST_START 8)" -eq 2 ] && [ "$(u_le "$BIOS_CORE_IN" $CORE_LIST_LEN 2)" -eq $((core_sectors - 1)) ] \
        && [ "$(u_le "$BIOS_CORE_IN" $CORE_LIST_SEG 2)" -eq 2080 ] \
        || die "$BIOS_CORE_IN is not a GRUB i386-pc core image as grub-mkimage makes it. Run phase2/build-mint.sh again."
fi
[ "$esp_bytes" -le $((ESP_MB * MB * FILL_PERCENT / 100)) ] || die "out/esp is $((esp_bytes / MB)) MB, too big for the ${ESP_MB} MB boot partition."
[ "$live_bytes" -le $((LIVE_MB * MB * FILL_PERCENT / 100)) ] || die "out/live is $((live_bytes / MB)) MB, too big for the ${LIVE_MB} MB Linux partition."
BUILD_ID="$(head -n1 "$OUT/esp/prepper-boot.id")"

# ---- which device? (the same checks as usb/make-usb.sh) ----------------------

MOUNTED=()      # mount points to unmount before writing, deepest first
if [ -n "$IMAGE" ]; then
    [ -e "$IMAGE" ] || die "$IMAGE does not exist. Make it with usb/make-usb.sh --image first."
    DEV="$(readlink -f -- "$IMAGE")"
    if [ -b "$DEV" ]; then
        # make-stick.py --container step 11: the finished stick, read in place like an image (no root;
        # the udev rule of setup-dev.sh --with rootless lets the desktop user read it). Checks only.
        [ "$CHECK_ONLY" -eq 1 ] || die "$DEV is a drive: --image takes a drive only with --check. Drives are written by usb/write_image.py (or without --image, as root)."
        IMAGE_DEV=1
        SIZE="$(blockdev --getsize64 "$DEV")" || die "cannot read the size of $DEV."
    else
        [ -f "$DEV" ] || die "$DEV is not a regular file. --image takes a drive image file; give a drive without --image."
        IMAGE_DEV=0
        SIZE="$(stat -c %s -- "$DEV")"
    fi
    NAME="$(basename -- "$DEV")"
    TYPE="image"; TRAN=""; RM=""
    SECTOR=512
    SIZE_GB=$((SIZE / GB))
    [ "$SIZE_GB" -ge "$MIN_GB" ] || die "$DEV is only $SIZE_GB GB. emergency-info drives are 64 GB or bigger."
    [ "$SIZE_GB" -le "$MAX_GB" ] || die "$DEV is $SIZE_GB GB, bigger than any expected USB stick."
    [ "$IMAGE_DEV" -eq 1 ] || [ -z "$(losetup -j "$DEV" 2>/dev/null)" ] || die "$DEV is attached to a loop device ($(losetup -j "$DEV" | cut -d: -f1 | tr '\n' ' ')). Detach it first (losetup -d)."
    if findmnt -rno SOURCE | grep -qxF -- "$DEV" || { [ "$IMAGE_DEV" -eq 1 ] && findmnt -rno SOURCE | grep -qE -- "^$DEV(p?[0-9]+)\$"; }; then
        die "$DEV is mounted (findmnt shows it). Unmount it first."
    fi
    [ -w "$DEV" ] || [ "$CHECK_ONLY" -eq 1 ] || [ "$DRY_RUN" -eq 1 ] || die "you cannot write $DEV (owner $(stat -c %U -- "$DEV"))."
else
[ -e "$DEVICE_ARG" ] || die "$DEVICE_ARG does not exist."
DEV="$(readlink -f -- "$DEVICE_ARG")"
[ -b "$DEV" ] || die "$DEV is not a block device."
NAME="$(basename -- "$DEV")"

TYPE="$(lsblk -dno TYPE -- "$DEV")"
case "$TYPE" in
    disk) ;;
    loop)
        [ "$ALLOW_LOOP" -eq 1 ] || die "$DEV is a loop device (a disk image), not a USB drive. (--allow-loop is for tests only.)" ;;
    part) die "$DEV is a partition. Give the whole drive (for example /dev/sdb, not /dev/sdb1)." ;;
    *) die "$DEV is a '$TYPE' device, not a drive." ;;
esac

TRAN="$(lsblk -dno TRAN -- "$DEV" | tr -d ' ')"
RM="$(lsblk -dno RM -- "$DEV" | tr -d ' ')"
if [ "$TYPE" = "disk" ] && [ "$TRAN" != "usb" ] && [ "$RM" != "1" ]; then
    die "$DEV is not a USB or removable drive (transport '${TRAN:-none}', removable '$RM'). Refusing."
fi

SIZE="$(blockdev --getsize64 "$DEV")"
SECTOR="$(blockdev --getss "$DEV")"
case "$SIZE" in ''|*[!0-9]*) die "could not read the size of $DEV." ;; esac
case "$SECTOR" in ''|*[!0-9]*) die "could not read the sector size of $DEV." ;; esac
SIZE_GB=$((SIZE / GB))
if [ "$NO_BIOS" -eq 0 ] && [ "$SECTOR" -ne 512 ]; then
    die "$DEV has $SECTOR-byte sectors; legacy BIOS boot needs 512-byte ones. Add --no-bios for a UEFI-only drive."
fi
[ "$SIZE_GB" -ge "$MIN_GB" ] || die "$DEV is only $SIZE_GB GB. emergency-info drives are 64 GB or bigger."
[ "$SIZE_GB" -le "$MAX_GB" ] || die "$DEV is $SIZE_GB GB, which is bigger than any expected USB stick. Refusing in case it is a backup disk."

holders=()
if [ -d "/sys/class/block/$NAME/holders" ]; then
    for h in "/sys/class/block/$NAME/holders"/*; do
        [ -e "$h" ] && holders+=("$(basename -- "$h")")
    done
fi
[ ${#holders[@]} -eq 0 ] || die "$DEV is in use by ${holders[*]} (LVM, RAID or encryption). Close it first."

disk_of() {  # print the whole-disk device(s) under the file system that holds $1
    local src
    src="$(findmnt -no SOURCE --target "$1" 2>/dev/null | head -n1)" || return 0
    src="${src%%\[*}"
    case "$src" in /dev/*) ;; *) return 0 ;; esac
    lsblk -nrpso NAME,TYPE -- "$src" 2>/dev/null | awk '$2 == "disk" || $2 == "loop" { print $1 }'
}
for path in / /home /boot /boot/efi /usr /var "$ROOT" "$OUT_ROOT"; do
    [ -e "$path" ] || continue
    while read -r disk; do
        [ -n "$disk" ] || continue
        if [ "$(readlink -f -- "$disk")" = "$DEV" ]; then
            die "$DEV holds $path. This is a system or build drive. Refusing."
        fi
    done < <(disk_of "$path")
done

while read -r pname ptype pmount; do
    [ -n "$pname" ] || continue
    pmount="$(printf '%b' "${pmount:-}")"
    case "$ptype" in
        disk|loop|part) ;;
        *) die "$pname on $DEV is a '$ptype' device (LVM, RAID or encryption). Close it first." ;;
    esac
    case "$pmount" in
        "") ;;
        "[SWAP]") die "$pname on $DEV is in use as swap. Refusing." ;;
        /media/*|/run/media/*|/mnt|/mnt/*) MOUNTED=("$pmount" "${MOUNTED[@]}") ;;
        *) die "$pname on $DEV is mounted at $pmount, which is not a normal place for a USB drive. Refusing." ;;
    esac
done < <(lsblk -nrpo NAME,TYPE,MOUNTPOINT -- "$DEV")
fi

# Image mode: each partition is a file in PIECES ("piece"), made there and copied into the image at its
# offset when writing, or copied out of the image to be read when checking. Partition 1 is never copied
# (blkid reads it in place with -O); only its fingerprint is read, as on a drive.
PIECES="$DEV.tail.tmp"
# A drive checked with --image --check: the pieces go into the output folder (never next to /dev/sdX).
[ "${IMAGE_DEV:-0}" -eq 0 ] || PIECES="$OUT_ROOT/work/write-tail-$NAME.tail.tmp"
part_dev() {  # part_dev N: the device path of partition N (image mode: its piece file)
    if [ -n "$IMAGE" ]; then printf '%s/p%s.img\n' "$PIECES" "$1"; return; fi
    case "$NAME" in
        *[0-9]) printf '%sp%s\n' "$DEV" "$1" ;;    # loop0p2, nvme0n1p2, mmcblk0p2
        *) printf '%s%s\n' "$DEV" "$1" ;;          # sdb2
    esac
}
P1="$(part_dev 1)"; P2="$(part_dev 2)"; P3="$(part_dev 3)"; P4="$(part_dev 4)"

# Wait for partition N's device node; make it from /sys where there is no udev (some containers).
wait_part() {
    local p sys i
    [ -z "$IMAGE" ] || return 0
    p="$(part_dev "$1")"; sys="/sys/class/block/$(basename -- "$p")/dev"
    for i in $(seq 1 20); do
        [ -b "$p" ] && return 0
        [ "$i" -eq 10 ] && { partx -a "$DEV" 2>/dev/null || true; }
        if [ -r "$sys" ]; then
            mknod "$p" b "$(cut -d: -f1 "$sys")" "$(cut -d: -f2 "$sys")" 2>/dev/null || true
        fi
        sleep 0.5
    done
    die "$p did not appear. Unplug the drive, plug it in again and re-run."
}

# ---- partition table and partition 1 -----------------------------------------

pttype="$(blkid -p -o value -s PTTYPE -- "$DEV" 2>/dev/null || true)"
[ "$pttype" = "gpt" ] || die "$DEV has no GPT partition table (found '${pttype:-none}'). Make the drive with usb/make-usb.sh first."
verify="$(sgdisk -v "$DEV" 2>&1 || true)"
grep -q 'No problems found' <<<"$verify" || die "the partition table on $DEV has problems; fix or re-make the drive first:
$verify"

# entry N FIELD: one field of GPT entry N from "sgdisk -i N" (empty if there is no such partition).
entry() {
    local info
    info="$(sgdisk -i "$1" "$DEV" 2>/dev/null)" || return 0
    case "$2" in
        type) sed -n 's/^Partition GUID code: \([0-9A-Fa-f-]*\).*/\1/p' <<<"$info" | tr 'a-f' 'A-F' ;;
        guid) sed -n 's/^Partition unique GUID: \([0-9A-Fa-f-]*\).*/\1/p' <<<"$info" ;;
        first) sed -n 's/^First sector: \([0-9]*\).*/\1/p' <<<"$info" ;;
        last) sed -n 's/^Last sector: \([0-9]*\).*/\1/p' <<<"$info" ;;
        name) sed -n "s/^Partition name: '\(.*\)'\$/\1/p" <<<"$info" ;;
    esac
}
# part_blkid N TAG: a blkid value of partition N, read in place (image mode: at its offset in the image).
part_blkid() {
    if [ -n "$IMAGE" ]; then
        blkid -p -O "$(( $(entry "$1" first) * SECTOR ))" -o value -s "$2" -- "$DEV" 2>/dev/null || true
    else
        blkid -p -o value -s "$2" -- "$(part_dev "$1")" 2>/dev/null || true
    fi
}
entry_line() { printf '%s %s %s %s %s' "$(entry "$1" type)" "$(entry "$1" guid)" "$(entry "$1" first)" "$(entry "$1" last)" "$(entry "$1" name)"; }

mapfile -t NUMBERS < <(sgdisk -p "$DEV" | awk '/^ +[0-9]+ / { print $1 }')
[ "${#NUMBERS[@]}" -gt 0 ] && [ "${NUMBERS[0]}" = "1" ] || die "$DEV has no partition 1. Make the drive with usb/make-usb.sh first."
[ "$(entry 1 name)" = "$INFO_NAME" ] || die "partition 1 on $DEV is named '$(entry 1 name)', not $INFO_NAME. This is not an emergency-info drive. Refusing."
P1_FIRST="$(entry 1 first)"; P1_LAST="$(entry 1 last)"
[ $((P1_FIRST * SECTOR)) -eq "$MIB" ] || die "$INFO_NAME starts at byte $((P1_FIRST * SECTOR)), not at 1 MiB as usb/make-usb.sh makes it. Refusing."

# A partition our own older boot system made (2026-12-13): builds before nopersistent let casper, the live
# system's start-up, add an unnamed ext4 partition labelled "writable" in the free space after the boot
# partitions on the first boot (it saved changes there between boots). Only taken as ours when it lies
# after partition 3 and prepper_boot and prepper_live are there too, so no other drive gets past the check.
casper_made() {  # casper_made N
    [ "$(entry "$1" name)" = "" ] && [ "$(entry "$1" type)" = "$LINUX_DATA_TYPE" ] || return 1
    [ "$(entry 2 name)" = "$BOOT_NAME" ] && [ "$(entry 3 name)" = "$LIVE_NAME" ] || return 1
    [ "$(entry "$1" first)" -gt "$(entry 3 last)" ] || return 1
    wait_part "$1"
    [ "$(part_blkid "$1" LABEL)" = "$CASPER_LABEL" ]
}
EXISTING=()     # Phase 2 partitions already there (2, 3 and/or 4)
CASPER=()       # "writable" partitions an older boot system made (removed by --replace)
for n in "${NUMBERS[@]:1}"; do
    want=""; [ "$n" = "2" ] && want="$BOOT_NAME"; [ "$n" = "3" ] && want="$LIVE_NAME"; [ "$n" = "4" ] && want="$BIOS_NAME"
    if [ -z "$want" ] || [ "$(entry "$n" name)" != "$want" ]; then
        if casper_made "$n"; then CASPER+=("$n"); continue; fi
        die "$DEV has a partition $n named '$(entry "$n" name)' that emergency-info did not make. Phase 2 needs the end of the drive empty. Refusing."
    fi
    [ "$(entry "$n" first)" -gt "$P1_LAST" ] || die "partition $n on $DEV lies before the end of $INFO_NAME. Refusing."
    EXISTING+=("$n")
done
if [ ${#CASPER[@]} -gt 0 ]; then
    note "Partition ${CASPER[*]} on $DEV ('$CASPER_LABEL') was made by an older boot system on its first start"
    note "(it kept changes between boots). Writing this build with --replace removes it."
    [ "$CHECK_ONLY" -eq 0 ] || die "Phase 2 on $DEV is from an older build that adds partition ${CASPER[*]}. Write this build with --yes --replace."
fi
if [ ${#EXISTING[@]} -gt 0 ] && [ "$REPLACE" -eq 0 ] && [ "$CHECK_ONLY" -eq 0 ]; then
    die "Phase 2 is already on $DEV (partitions ${EXISTING[*]}). To write this build over it, add --replace. To check it, use --check."
fi
if [ "$NO_BIOS" -eq 1 ]; then WANT_PARTS="2 3"; else WANT_PARTS="2 3 4"; fi
if [ "$CHECK_ONLY" -eq 1 ] && [ "${EXISTING[*]}" != "$WANT_PARTS" ]; then
    if [ "${EXISTING[*]}" = "2 3" ]; then
        die "Phase 2 is on $DEV without legacy BIOS boot (partitions 1, 2 and 3; no 4 $BIOS_NAME). Write this build with --yes --replace to add it, or check with --no-bios."
    fi
    die "Phase 2 is not (completely) on $DEV: found partitions ${NUMBERS[*]}, expected 1, $WANT_PARTS."
fi

wait_part 1
p1_type="$(part_blkid 1 TYPE)"
p1_label="$(part_blkid 1 LABEL)"
[ "$p1_type" = "exfat" ] || die "$INFO_NAME ($P1) is '${p1_type:-unformatted}', not exFAT. Refusing."
[ "$p1_label" = "$INFO_LABEL" ] || die "$INFO_NAME ($P1) is labelled '$p1_label', not $INFO_LABEL. Refusing."

if [ "$SIZE_GB" -lt "$SMALL_GB" ]; then RESERVE_GB=$RESERVE_GB_SMALL
elif [ "$SIZE_GB" -lt "$HUGE_GB" ]; then RESERVE_GB=$RESERVE_GB_BIG
else RESERVE_GB=$RESERVE_GB_HUGE; fi
TAIL_START=$(( (P1_LAST + 1) * SECTOR ))          # first byte after info_partition
TAIL_BYTES=$(( SIZE - TAIL_START ))
[ "$TAIL_BYTES" -ge $((RESERVE_GB * GB)) ] || die "only $((TAIL_BYTES / MB)) MB is left after $INFO_NAME; Phase 2 needs $RESERVE_GB GB. Re-make the drive with usb/make-usb.sh."

# ---- layout -------------------------------------------------------------------

ALIGN=$((MIB / SECTOR))
TOTAL_SECTORS=$((SIZE / SECTOR))
LAST_USABLE=$(( TOTAL_SECTORS - 2 - 16384 / SECTOR ))   # the backup GPT (header + 128 entries) is at the end
P2_START=$(( (P1_LAST + 1 + ALIGN - 1) / ALIGN * ALIGN ))
P2_END=$(( P2_START + ESP_MB * MB / SECTOR - 1 ))
P3_START=$(( (P2_END + 1 + ALIGN - 1) / ALIGN * ALIGN ))
P3_END=$(( P3_START + LIVE_MB * MB / SECTOR - 1 ))
P4_START=$(( (P3_END + 1 + ALIGN - 1) / ALIGN * ALIGN ))
P4_END=$(( P4_START + BIOS_MIB * MIB / SECTOR - 1 ))
LAST_END=$P4_END; [ "$NO_BIOS" -eq 0 ] || LAST_END=$P3_END
[ "$LAST_END" -le "$LAST_USABLE" ] || die "the Phase 2 partitions do not fit the end of $DEV."
LEFT_MB=$(( (LAST_USABLE - LAST_END) * SECTOR / MB ))
[ "$CHECK_ONLY" -eq 0 ] || P4_START="$(entry 4 first)"   # --check: where partition 4 really is

# GRUB's images with the BIOS boot partition's place filled in, as grub-bios-setup would (without its
# optional error-correction copy, which only helps when other software overwrites part of the core image;
# partition 4 is ours alone). Made in a temporary folder; the drive gets them in the write step.
TMPD="$(mktemp -d)"
cleanup() {
    rm -rf -- "$TMPD"
    if [ -n "$IMAGE" ] && [ "${PIECES_MADE:-0}" -eq 1 ]; then rm -rf -- "$PIECES"; fi
}
trap cleanup EXIT

# Image mode helpers. pieces_dir: a fresh folder for the piece files, next to the image (same disk, which
# has the room; /tmp may be small). piece_out N: copy partition N out of the image into its piece file
# (sparse). piece_in N: copy piece N into the image at partition N's offset; the range is emptied first
# (punch_range), so no old bytes survive where the piece has holes.
pieces_dir() {
    [ -e "$PIECES" ] && [ "${PIECES_MADE:-0}" -eq 0 ] && die "$PIECES is in the way (left by an earlier run?). Remove it and run again."
    PIECES_MADE=1
    rm -rf -- "$PIECES"
    mkdir -p -- "$PIECES"
}
piece_out() {
    local first last
    first="$(entry "$1" first)"; last="$(entry "$1" last)"
    rm -f -- "$(part_dev "$1")"
    dd if="$DEV" of="$(part_dev "$1")" bs=1M iflag=skip_bytes,count_bytes skip=$((first * SECTOR)) \
        count=$(( (last - first + 1) * SECTOR )) conv=sparse status=none
}
punch_range() {  # punch_range BYTE LENGTH: make that range of the image zeros
    fallocate --punch-hole --keep-size --offset "$1" --length "$2" -- "$DEV" 2>/dev/null \
        || dd if=/dev/zero of="$DEV" bs=1M oflag=seek_bytes,count_bytes iflag=count_bytes seek="$1" count="$2" conv=notrunc status=none
}
piece_in() {  # piece_in N FIRST LAST
    local p
    p="$(part_dev "$1")"
    [ "$(stat -c %s -- "$p")" -le $(( ($3 - $2 + 1) * SECTOR )) ] || die "piece $p is bigger than partition $1."
    punch_range $(( $2 * SECTOR )) $(( ($3 - $2 + 1) * SECTOR ))
    dd if="$p" of="$DEV" bs=1M oflag=seek_bytes seek=$(( $2 * SECTOR )) conv=notrunc,sparse,fsync status=none
}
BIOS_BOOT="$TMPD/boot.img"; BIOS_CORE="$TMPD/core.img"
if [ "$NO_BIOS" -eq 0 ] && [ -n "$P4_START" ]; then
    cp -- "$BIOS_BOOT_IN" "$BIOS_BOOT"; cp -- "$BIOS_CORE_IN" "$BIOS_CORE"
    put_le "$BIOS_BOOT" $BOOT_KERNEL_SECTOR "$P4_START" 8
    put_le "$BIOS_BOOT" $BOOT_DRIVE 255 1
    put_le "$BIOS_BOOT" $BOOT_DRIVE_CHECK 37008 2          # 0x90 0x90: two NOPs
    put_le "$BIOS_CORE" $CORE_LIST_START $((P4_START + 1)) 8
fi
head -c "$MBR_CODE_BYTES" /dev/zero > "$TMPD/zeros"
printf '%b' '\0200' > "$TMPD/flag-on"
printf '%b' '\0000' > "$TMPD/flag-off"
FLAG_FILE="$TMPD/flag-off"; [ "$BOOT_FLAG" -eq 0 ] || FLAG_FILE="$TMPD/flag-on"
# The protective MBR apart from its code area and its "active" flag: the disk signature and the partition
# entry that tells Windows and macOS this is a GPT drive. Must be the same after a write run.
mbr_rest() {
    dd if="$DEV" bs=1 skip=$MBR_CODE_BYTES count=$((MBR_FLAG_BYTE - MBR_CODE_BYTES)) status=none | sha256sum
    dd if="$DEV" bs=1 skip=$((MBR_FLAG_BYTE + 1)) count=$((511 - MBR_FLAG_BYTE)) status=none | sha256sum
}
MBR_BEFORE=""

# Fingerprint of partition 1, to prove afterwards that a write run did not touch it: its GPT entry plus a
# checksum of its first and last MiB (the exFAT boot region, and the bytes next to the tail). Taken just
# before writing, after unmounting and dropping the kernel's cached copy: a cached copy can be older than
# the stick (content copied since through the mounted partition), and unmounting itself updates the exFAT
# boot region. Both made the check fail falsely on DEV's first real stick (2026-12-06).
p1_fingerprint() {
    printf '%s\n' "$(entry_line 1)"
    dd if="$DEV" bs=1M iflag=skip_bytes,count_bytes skip=$((P1_FIRST * SECTOR)) count=$MIB status=none | sha256sum
    dd if="$DEV" bs=1M iflag=skip_bytes,count_bytes skip=$((TAIL_START - MIB)) count=$MIB status=none | sha256sum
}
P1_BEFORE=""

if [ -n "$IMAGE" ]; then MODEL="drive image file"; else
MODEL="$(lsblk -dno VENDOR,MODEL -- "$DEV" | tr -s ' ' | sed 's/^ //; s/ $//')"; fi
note ""
note "Drive:      $DEV  (${MODEL:-unknown model})"
note "Size:       $SIZE_GB GB ($SIZE bytes, $SECTOR-byte sectors)"
note "Connection: ${TRAN:-n/a}, removable: $RM, type: $TYPE"
note "Build:      $BUILD_ID  (esp $((esp_bytes / MB)) MB, live $((live_bytes / MB)) MB, from $OUT)"
note ""
note "Current partitions:"
sgdisk -p "$DEV" | sed -n '/^Number/,$p' | sed 's/^/  /'
note ""

# ---- self-check (also the whole of --check) ------------------------------------

FAILS=0
fail() { note "  FAIL: $*"; FAILS=$((FAILS + 1)); }
pass() { note "  OK:   $*"; }

self_check() {
    local n want_name want_type got sum_out sum_dev f rel bad_files=0 checked=0
    note ""
    note "Checking the drive:"
    # Drop the kernel's cached copy of the drive first, so the checks below read the stick itself and
    # not what was just written (a fake-capacity or failing stick would otherwise pass).
    if [ -n "$IMAGE" ]; then     # read what is in the image, not the pieces just written
        pieces_dir
        for n in $WANT_PARTS; do piece_out "$n"; done
    else
        blockdev --flushbufs "$DEV" "$P2" "$P3" 2>/dev/null || true
    fi
    if [ -z "$P1_BEFORE" ]; then
        # --check: nothing was written in this run. Content copied onto the drive since the last write
        # changes partition 1 legitimately, so there is nothing to compare it with.
        note "  --    partition 1 not compared (only a write run checks it is unchanged; content may change)"
    elif [ "$(entry_line 1)" = "$(head -n1 <<<"$P1_BEFORE")" ]; then
        pass "partition 1 ($INFO_NAME) GPT entry unchanged"
    else
        fail "partition 1 ($INFO_NAME) GPT entry changed: was '$(head -n1 <<<"$P1_BEFORE")', now '$(entry_line 1)'"
    fi
    if [ -z "$P1_BEFORE" ]; then
        :
    elif [ "$(p1_fingerprint)" = "$P1_BEFORE" ]; then
        pass "partition 1 first and last MiB unchanged"
    else
        fail "partition 1 first or last MiB changed"
    fi
    got="$(part_blkid 1 TYPE)/$(part_blkid 1 LABEL)"
    [ "$got" = "exfat/$INFO_LABEL" ] && pass "partition 1 is still exFAT, label $INFO_LABEL" || fail "partition 1 is now '$got'"

    got="$(sgdisk -p "$DEV" | awk '/^ +[0-9]+ / { printf "%s ", $1 }')"
    [ "$got" = "1 $WANT_PARTS " ] && pass "partitions 1 $WANT_PARTS and nothing else" || fail "partitions are '$got', expected '1 $WANT_PARTS'"
    grep -q 'No problems found' <<<"$(sgdisk -v "$DEV" 2>&1)" && pass "GPT is healthy (sgdisk -v)" || fail "sgdisk -v reports problems"

    for n in $WANT_PARTS; do
        case "$n" in
            2) want_name=$BOOT_NAME; want_type=$ESP_GUID ;;
            3) want_name=$LIVE_NAME; want_type=$LINUX_GUID ;;
            *) want_name=$BIOS_NAME; want_type=$BIOS_GUID ;;
        esac
        [ "$(entry "$n" name)" = "$want_name" ] && [ "$(entry "$n" type)" = "$want_type" ] \
            && pass "partition $n: name $want_name, type $want_type" \
            || fail "partition $n: name '$(entry "$n" name)', type '$(entry "$n" type)'; expected $want_name, $want_type"
        [ "$(entry "$n" first)" -gt "$P1_LAST" ] && [ $(( $(entry "$n" first) % ALIGN )) -eq 0 ] \
            && pass "partition $n starts after $INFO_NAME, on a 1 MiB boundary" \
            || fail "partition $n starts at sector $(entry "$n" first)"
    done
    got="$(blkid -p -o value -s TYPE -- "$P2" 2>/dev/null || true)"
    [ "$got" = "vfat" ] && pass "partition 2 is FAT" || fail "partition 2 is '$got', expected vfat"
    got="$(blkid -p -o value -s TYPE -- "$P3" 2>/dev/null || true)"
    [ "$got" = "ext4" ] && pass "partition 3 is ext4" || fail "partition 3 is '$got', expected ext4"
    fsck.vfat -n "$P2" >/dev/null 2>&1 && pass "fsck.vfat: partition 2 is clean" || fail "fsck.vfat reports errors on partition 2"
    e2fsck -fn "$P3" >/dev/null 2>&1 && pass "e2fsck: partition 3 is clean" || fail "e2fsck reports errors on partition 3"

    # Read every file back and compare it with the build.
    while IFS= read -r -d '' f; do
        rel="${f#"$OUT"/esp/}"
        sum_out="$(sha256sum <"$f" | cut -d' ' -f1)"
        sum_dev="$(MTOOLS_SKIP_CHECK=1 mtype -i "$P2" "::/$rel" 2>/dev/null | sha256sum | cut -d' ' -f1)"
        checked=$((checked + 1))
        [ "$sum_out" = "$sum_dev" ] || { note "        differs: partition 2 /$rel"; bad_files=$((bad_files + 1)); }
    done < <(find "$OUT/esp" -type f -print0)
    while IFS= read -r -d '' f; do
        rel="${f#"$OUT"/live/}"
        sum_out="$(sha256sum <"$f" | cut -d' ' -f1)"
        sum_dev="$(debugfs -R "cat \"/$rel\"" "$P3" 2>/dev/null | sha256sum | cut -d' ' -f1)"
        checked=$((checked + 1))
        [ "$sum_out" = "$sum_dev" ] || { note "        differs: partition 3 /$rel"; bad_files=$((bad_files + 1)); }
    done < <(find "$OUT/live" -type f -print0)
    [ "$bad_files" -eq 0 ] && pass "all $checked files read back match the build (SHA-256)" \
        || fail "$bad_files of $checked files on the drive differ from the build"

    [ "$(MTOOLS_SKIP_CHECK=1 mtype -i "$P2" ::/prepper-boot.id 2>/dev/null | head -n1)" = "$BUILD_ID" ] \
        && pass "boot partition holds build $BUILD_ID" || fail "boot partition does not hold build $BUILD_ID"

    # Legacy BIOS boot: the code in the first sector and GRUB's core image in partition 4.
    if [ -n "$MBR_BEFORE" ]; then
        [ "$(mbr_rest)" = "$MBR_BEFORE" ] && pass "first sector: disk signature and GPT protective entry unchanged" \
            || fail "first sector: disk signature or protective partition entry changed"
    fi
    if [ "$NO_BIOS" -eq 1 ]; then
        cmp -s -n "$MBR_CODE_BYTES" "$DEV" "$TMPD/zeros" && pass "no legacy BIOS start-up code in the first sector (--no-bios)" \
            || fail "the first sector holds start-up code, expected none (--no-bios)"
    else
        [ "$(entry 4 first)" -gt "$(entry 3 last)" ] && pass "partition 4 lies after partition 3" || fail "partition 4 does not lie after partition 3"
        cmp -s -n "$MBR_CODE_BYTES" "$DEV" "$BIOS_BOOT" && pass "first sector holds GRUB's start-up code, pointing at sector $P4_START" \
            || fail "first sector does not hold this build's GRUB start-up code for sector $P4_START"
        cmp -s -n "$(stat -c %s -- "$BIOS_CORE")" "$P4" "$BIOS_CORE" && pass "partition 4 holds this build's GRUB core image" \
            || fail "partition 4 does not hold this build's GRUB core image"
    fi
    if [ "$(u_le "$DEV" $MBR_FLAG_BYTE 1)" -eq 128 ]; then got=on; else got=off; fi
    if [ "$CHECK_ONLY" -eq 1 ]; then
        note "  --    \"active\" flag on the first sector's partition entry: $got (--bios-boot-flag turns it on)"
    elif [ "$got" = "$([ "$BOOT_FLAG" -eq 1 ] && echo on || echo off)" ]; then
        pass "\"active\" flag on the first sector's partition entry: $got"
    else
        fail "\"active\" flag on the first sector's partition entry is $got"
    fi
}

if [ "$CHECK_ONLY" -eq 1 ]; then
    for n in $WANT_PARTS; do wait_part "$n"; done
    self_check
    note ""
    [ "$FAILS" -eq 0 ] || die "$FAILS check(s) failed. Write the build again with --yes --replace."
    note "ALL OK: $DEV has build $BUILD_ID in its tail, and $INFO_NAME looks right."
    exit 0
fi

note "New partitions in the tail (after $INFO_NAME, which is not touched):"
note "  $P2  $BOOT_NAME  FAT32 EFI system partition  ${ESP_MB} MB  (sectors $P2_START-$P2_END)  <- out/esp/"
note "  $P3  $LIVE_NAME  ext4 Linux                  ${LIVE_MB} MB  (sectors $P3_START-$P3_END)  <- out/live/"
if [ "$NO_BIOS" -eq 0 ]; then
    note "  $P4  $BIOS_NAME  BIOS boot partition         ${BIOS_MIB} MiB (sectors $P4_START-$P4_END)  <- out/bios/core.img"
    note "  and GRUB's ${MBR_CODE_BYTES}-byte start-up code in the code area of the first sector (legacy BIOS);"
    note "  \"active\" flag on the first sector's entry: $([ "$BOOT_FLAG" -eq 1 ] && echo on || echo off)"
else
    note "  (--no-bios: UEFI only, no partition 4, no start-up code in the first sector)"
fi
note "  unallocated after them: $LEFT_MB MB"
[ ${#EXISTING[@]} -eq 0 ] || note "  (--replace: the old partitions ${EXISTING[*]} are removed and made again)"
[ ${#CASPER[@]} -eq 0 ] || note "  (--replace: partition ${CASPER[*]} '$CASPER_LABEL' from an older boot system is removed)"
note ""

if [ "$DRY_RUN" -eq 1 ]; then
    note "DRY RUN: nothing will be changed. These are the commands that --yes would run:"
else
    note "Your content in $INFO_NAME is not touched. Only the empty end of the drive is written."
    printf 'Type %s to write the boot system to it, or anything else to cancel: ' "$DEV"
    answer=""
    read -r answer || true
    [ "$answer" = "$DEV" ] || die "cancelled. Nothing was changed."
    note ""
    note "Writing to $DEV:"
fi

# ---- do it ---------------------------------------------------------------------

BACKUP_DIR="$ROOT/phase2/gpt-backups"
BACKUP="$BACKUP_DIR/$NAME-$(date +%Y%m%d-%H%M%S).gpt"

for mp in "${MOUNTED[@]}"; do
    run umount -- "$mp"
done
if [ "$DRY_RUN" -eq 0 ]; then   # partition 1 as it is now on the stick, after unmounting (see p1_fingerprint)
    sync
    blockdev --flushbufs "$DEV" "$P1" 2>/dev/null || true
    P1_BEFORE="$(p1_fingerprint)"
    MBR_BEFORE="$(mbr_rest)"
fi
run mkdir -p -- "$BACKUP_DIR"
run sgdisk --backup="$BACKUP" "$DEV"          # restore with: sgdisk --load-backup=FILE DEVICE
if [ -n "$IMAGE" ]; then
    for n in "${EXISTING[@]}" "${CASPER[@]}"; do   # as wipefs on a drive, but the whole old partition
        first="$(entry "$n" first)"; last="$(entry "$n" last)"
        printf '  $ punch_range %s %s   (old partition %s emptied)\n' $((first * SECTOR)) $(( (last - first + 1) * SECTOR )) "$n"
        [ "$DRY_RUN" -eq 1 ] || punch_range $((first * SECTOR)) $(( (last - first + 1) * SECTOR ))
    done
else
for n in "${EXISTING[@]}" "${CASPER[@]}"; do
    run wipefs -a -q -- "$(part_dev "$n")"
done
fi
del=()
for n in "${EXISTING[@]}" "${CASPER[@]}"; do del+=(-d "$n"); done
new4=()
[ "$NO_BIOS" -eq 1 ] || new4=(-n "4:$P4_START:$P4_END" -t 4:EF02 -c "4:$BIOS_NAME")
run sgdisk "${del[@]}" \
    -n "2:$P2_START:$P2_END" -t 2:EF00 -c "2:$BOOT_NAME" \
    -n "3:$P3_START:$P3_END" -t 3:8300 -c "3:$LIVE_NAME" "${new4[@]}" "$DEV"
if [ -n "$IMAGE" ]; then
    printf '  $ mkdir %q   (partitions 2 to 4 are made as files there, then copied into the image)\n' "$PIECES"
    [ "$DRY_RUN" -eq 1 ] || pieces_dir
    run truncate -s $(( (P2_END - P2_START + 1) * SECTOR )) -- "$P2"
    run truncate -s $(( (P3_END - P3_START + 1) * SECTOR )) -- "$P3"
    [ "$NO_BIOS" -eq 1 ] || run truncate -s $(( (P4_END - P4_START + 1) * SECTOR )) -- "$P4"
else
run partx -u "$DEV"
run_quiet partx -a "$DEV" || true                   # adds 2 and 3 where -u only updates
if command -v udevadm >/dev/null 2>&1; then run udevadm settle || true; fi
if [ "$DRY_RUN" -eq 0 ]; then for n in $WANT_PARTS; do wait_part "$n"; done; fi
run wipefs -a -q -- "$P2"
run wipefs -a -q -- "$P3"
fi
run mkfs.vfat -F 32 -n "$BOOT_FAT_LABEL" "$P2"
# Fill both partitions without mounting them: mtools for FAT, mkfs.ext4 -d for ext4.
run_quiet env MTOOLS_SKIP_CHECK=1 mcopy -s -Q -i "$P2" "$OUT"/esp/* ::/
run mkfs.ext4 -q -F -L "$LIVE_NAME" -d "$OUT/live" "$P3"
# Legacy BIOS: GRUB's core image into partition 4, then its 440 bytes of start-up code into the code area of
# the first sector (nothing after byte 440: disk signature and partition entry stay). Then the "active" flag
# (one byte), only where it is not already as wanted.
if [ "$NO_BIOS" -eq 0 ]; then
    if [ -n "$IMAGE" ]; then
        run dd if="$BIOS_CORE" of="$P4" bs=512 conv=notrunc,fsync status=none
    else
        run dd if="$BIOS_CORE" of="$P4" bs=512 conv=fsync status=none
    fi
    run dd if="$BIOS_BOOT" of="$DEV" bs="$MBR_CODE_BYTES" count=1 conv=notrunc,fsync status=none
elif ! cmp -s -n "$MBR_CODE_BYTES" "$DEV" "$TMPD/zeros"; then
    run dd if="$TMPD/zeros" of="$DEV" bs="$MBR_CODE_BYTES" count=1 conv=notrunc,fsync status=none
fi
if ! cmp -s -n 1 -i "$MBR_FLAG_BYTE:0" "$DEV" "$FLAG_FILE"; then
    run dd if="$FLAG_FILE" of="$DEV" bs=1 seek="$MBR_FLAG_BYTE" count=1 conv=notrunc,fsync status=none
fi
if [ -n "$IMAGE" ]; then
    printf '  $ piece_in 2 %s %s; piece_in 3 %s %s' "$P2_START" "$P2_END" "$P3_START" "$P3_END"
    [ "$NO_BIOS" -eq 1 ] || printf '; piece_in 4 %s %s' "$P4_START" "$P4_END"
    printf '   (the partitions into the image at their offsets)\n'
    if [ "$DRY_RUN" -eq 0 ]; then
        piece_in 2 "$P2_START" "$P2_END"
        piece_in 3 "$P3_START" "$P3_END"
        [ "$NO_BIOS" -eq 1 ] || piece_in 4 "$P4_START" "$P4_END"
        rm -rf -- "$PIECES"; PIECES_MADE=0
    fi
fi
run sync

if [ "$DRY_RUN" -eq 1 ]; then
    note ""
    note "DRY RUN finished. Nothing was changed."
    hint="sudo $0 --root $(printf '%q' "$ROOT") --yes"
    [ -z "$IMAGE" ] || hint="$0 --root $(printf '%q' "$ROOT") --yes"
    [ "$OUT_ROOT" = "$ROOT" ] || hint="$hint --out $(printf '%q' "$OUT_ROOT")"
    [ "$REPLACE" -eq 1 ] && hint="$hint --replace"
    [ "$NO_BIOS" -eq 1 ] && hint="$hint --no-bios"
    [ "$BOOT_FLAG" -eq 1 ] && hint="$hint --bios-boot-flag"
    [ "$ALLOW_LOOP" -eq 1 ] && hint="$hint --allow-loop"
    if [ -n "$IMAGE" ]; then note "To do it for real:  $hint --image $(printf '%q' "$IMAGE")"
    else note "To do it for real:  $hint $DEVICE_ARG"; fi
    exit 0
fi

self_check
note ""
[ "$FAILS" -eq 0 ] || die "$FAILS check(s) failed. The partition table before this run is saved in $BACKUP. Try again with --replace, or another drive."
note "ALL OK. Phase 2 build $BUILD_ID is in the tail of $DEV; $INFO_NAME was not touched."
sgdisk -p "$DEV" | sed -n '/^Number/,$p' | sed 's/^/  /'
cat <<EOF

Next:
1. Run: sync, then unplug the drive.
2. Boot a laptop from it: turn Secure Boot off in the laptop's firmware settings, then pick the
   USB drive in its boot menu (often F12, F10, F9 or Esc right after power on; it may be listed
   as "UEFI: <drive name>", or on older laptops as "USB HDD: <drive name>"). The Emergency Info
   home page should open by itself.
3. Later builds: run this again with --replace (only the Phase 2 partitions and the first
   sector's start-up code are rewritten).
EOF
