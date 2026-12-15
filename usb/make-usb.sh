#!/usr/bin/env bash
# make-usb.sh: partition and format a USB drive for emergency-info (Phase 1).
#
# Layout (see PLAN.md):
#   GPT partition table
#   partition 1: exFAT, GPT name "info_partition", drive label "EMERGENCY", from 1 MiB up to the tail
#   tail: left unallocated for the Phase 2 boot and Linux partitions. 32 GB on a "128 GB" or "256 GB"
#   drive; 8 GB on a "64 GB" drive (anything under 115 GB), the usb64 profile in content/manifest.yaml;
#   64 GB on a "512 GB" or bigger drive (400 GB and up), the usb512 profile
#
# This ERASES the whole drive. It is a dry run unless you pass --yes, and even
# then you must type the device path to confirm. Run "make-usb.sh --help".

set -euo pipefail

PART_NAME="info_partition"   # GPT partition name (up to 36 characters)
# exFAT volume labels are limited to 11 characters, so the file system label
# (the drive name Windows, Mac and Linux show) cannot be "info_partition".
# DEV chose "EMERGENCY" (2026-12-02).
LABEL="EMERGENCY"
GB=1000000000
# Unallocated tail for Phase 2, in GB (10^9), as reserved_tail_gb in content/manifest.yaml.
RESERVE_GB_BIG=32       # drives of SMALL_GB and up, under HUGE_GB (usb128, usb256)
RESERVE_GB_SMALL=8      # drives under SMALL_GB (usb64; DEV, 2026-12-02)
RESERVE_GB_HUGE=64      # drives of HUGE_GB and up (usb512; 2026-12-06) [GUESS: 64]
SMALL_GB=115            # a "128 GB" stick is about 123-128 GB, so anything under 115 GB is a "64 GB" one
HUGE_GB=400             # a "256 GB" stick is under 260 GB and a "512 GB" one about 480-512 GB [GUESS]
MIN_GB=58               # smallest drive accepted. A "64 GB" stick is about 61-64 GB. [GUESS]
MAX_GB=2200             # largest drive accepted. Bigger is probably a backup disk, not a stick.
MIB=1048576

DRY_RUN=1
ALLOW_LOOP=0
STAGING=""
DEVICE_ARG=""
IMAGE=""        # --image FILE: a drive image file instead of a drive (rootless build)

usage() {
    cat <<'EOF'
Usage: sudo usb/make-usb.sh [options] DEVICE
       usb/make-usb.sh [options] --image FILE

Partition and format a USB drive for emergency-info:
  GPT, one exFAT partition named info_partition (drive label EMERGENCY),
  and the end of the drive left empty for Phase 2: the last 32 GB on a
  128 or 256 GB drive, the last 8 GB on a 64 GB drive (under 115 GB), the
  last 64 GB on a 512 GB or bigger drive (400 GB and up).
  EVERYTHING ON THE DRIVE IS ERASED.

DEVICE is the whole drive, for example /dev/sdb (not /dev/sdb1).
Find it with:  lsblk -o NAME,SIZE,TRAN,RM,MODEL

Without --yes this is a dry run: it checks the drive and prints every command
it would run, and changes nothing.

Options:
  --yes            Really write to the drive (asks you to type DEVICE to confirm).
  --staging DIR    Your build folder (content/stage.py --root), used to print the
                   copy commands at the end and to refuse a drive that holds it.
  --allow-loop     TESTING ONLY: allow a loop device (a disk image file).
  --image FILE     Lay out a drive image file instead of a drive (no root, no loop
                   device; make-stick.py's rootless build). FILE keeps its size, which
                   picks the tail as for a drive of that size; it must not be attached
                   to a loop device or mounted. Everything in FILE is erased.
  -h, --help       Show this help.

Refuses: non-Linux systems, partitions, loop devices (unless --allow-loop),
drives that are not USB or removable, the drive holding / or /home (or /boot,
/usr, /var, the staging folder), drives in use by LVM/RAID/encryption or swap,
drives mounted outside /media, /run/media or /mnt, and drives smaller than
58 GB or bigger than 2200 GB.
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

# ---- arguments ---------------------------------------------------------------

while [ $# -gt 0 ]; do
    case "$1" in
        --yes) DRY_RUN=0 ;;
        --allow-loop) ALLOW_LOOP=1 ;;
        --staging)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            STAGING="$2"; shift ;;
        --staging=*) STAGING="${1#--staging=}" ;;
        --image)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            IMAGE="$2"; shift ;;
        --image=*) IMAGE="${1#--image=}" ;;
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

# ---- environment -------------------------------------------------------------

[ "$(uname -s)" = "Linux" ] || die "this script only runs on Linux."

missing=()
if [ -n "$IMAGE" ]; then
    tools=(findmnt losetup sgdisk mkfs.exfat blkid python3)
else
    tools=(lsblk findmnt blockdev wipefs partx sgdisk mkfs.exfat blkid)
fi
for tool in "${tools[@]}"; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [ ${#missing[@]} -gt 0 ]; then
    printf 'ERROR: missing tools: %s\n' "${missing[*]}" >&2
    cat >&2 <<'EOF'
Install them on Debian or Ubuntu with:
  sudo apt update && sudo apt install gdisk exfatprogs util-linux
(On releases older than Debian 11 / Ubuntu 20.10, use exfat-utils instead of exfatprogs.)
EOF
    exit 1
fi

if [ -n "$IMAGE" ]; then
    :   # a file you own: no root needed
elif [ "$(id -u)" -ne 0 ]; then
    if [ "$DRY_RUN" -eq 0 ]; then
        die "writing to a drive needs root. Run it with sudo."
    fi
    note "(Not running as root: dry run only. Some checks may show less detail.)"
fi

# ---- which device? -----------------------------------------------------------

MOUNTED=()      # mount points to unmount, deepest first
PARTS=()        # partitions to wipe
if [ -n "$IMAGE" ]; then
    [ -e "$IMAGE" ] || die "$IMAGE does not exist. Make it first, for example: truncate -s 128G $IMAGE"
    DEV="$(readlink -f -- "$IMAGE")"
    [ -f "$DEV" ] || die "$DEV is not a regular file. --image takes a drive image file; give a drive without --image."
    NAME="$(basename -- "$DEV")"
    TYPE="image"; TRAN=""; RM=""
    SIZE="$(stat -c %s -- "$DEV")"
    SECTOR=512
    SIZE_GB=$((SIZE / GB))
    [ "$SIZE_GB" -ge "$MIN_GB" ] || die "$DEV is only $SIZE_GB GB. emergency-info needs a 64 GB drive or bigger."
    [ "$SIZE_GB" -le "$MAX_GB" ] || die "$DEV is $SIZE_GB GB, bigger than any expected USB stick."
    [ -z "$(losetup -j "$DEV" 2>/dev/null)" ] || die "$DEV is attached to a loop device ($(losetup -j "$DEV" | cut -d: -f1 | tr '\n' ' ')). Detach it first (losetup -d)."
    if findmnt -rno SOURCE | grep -qxF -- "$DEV"; then
        die "$DEV is mounted (findmnt shows it). Unmount it first."
    fi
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

SIZE="$(lsblk -bdno SIZE -- "$DEV" | tr -d ' ')"
SECTOR="$(lsblk -dno LOG-SEC -- "$DEV" | tr -d ' ')"
case "$SIZE" in ''|*[!0-9]*) die "could not read the size of $DEV." ;; esac
case "$SECTOR" in ''|*[!0-9]*) die "could not read the sector size of $DEV." ;; esac
SIZE_GB=$((SIZE / GB))
[ "$SIZE_GB" -ge "$MIN_GB" ] || die "$DEV is only $SIZE_GB GB. emergency-info needs a 64 GB drive or bigger."
[ "$SIZE_GB" -le "$MAX_GB" ] || die "$DEV is $SIZE_GB GB, which is bigger than any expected USB stick. Refusing in case it is a backup disk."

# Anything stacked on top of the drive (LVM, RAID, encryption) must be closed first.
holders=()
if [ -d "/sys/class/block/$NAME/holders" ]; then
    for h in "/sys/class/block/$NAME/holders"/*; do
        [ -e "$h" ] && holders+=("$(basename -- "$h")")
    done
fi
[ ${#holders[@]} -eq 0 ] || die "$DEV is in use by ${holders[*]} (LVM, RAID or encryption). Close it first."

# Refuse the drive that holds a system folder or the staging folder.
disk_of() {  # print the whole-disk device(s) under the file system that holds $1
    local src
    src="$(findmnt -no SOURCE --target "$1" 2>/dev/null | head -n1)" || return 0
    src="${src%%\[*}"                     # btrfs shows /dev/sda2[/@]
    case "$src" in /dev/*) ;; *) return 0 ;; esac
    lsblk -nrpso NAME,TYPE -- "$src" 2>/dev/null | awk '$2 == "disk" || $2 == "loop" { print $1 }'
}
protected=(/ /home /boot /boot/efi /usr /var)
[ -n "$STAGING" ] && protected+=("$STAGING")
for path in "${protected[@]}"; do
    [ -e "$path" ] || continue
    while read -r disk; do
        [ -n "$disk" ] || continue
        if [ "$(readlink -f -- "$disk")" = "$DEV" ]; then
            die "$DEV holds $path. This is a system or staging drive. Refusing."
        fi
    done < <(disk_of "$path")
done

# Look at every partition: what is mounted, and where.
while read -r pname ptype pmount; do
    [ -n "$pname" ] || continue
    pmount="$(printf '%b' "${pmount:-}")"     # lsblk -r escapes spaces as \x20
    case "$ptype" in
        disk|loop|part) ;;
        *) die "$pname on $DEV is a '$ptype' device (LVM, RAID or encryption). Close it first." ;;
    esac
    [ "$ptype" = "part" ] && PARTS+=("$pname")
    case "$pmount" in
        "") ;;
        "[SWAP]") die "$pname on $DEV is in use as swap. Refusing." ;;
        /media/*|/run/media/*|/mnt|/mnt/*) MOUNTED=("$pmount" "${MOUNTED[@]}") ;;
        *) die "$pname on $DEV is mounted at $pmount, which is not a normal place for a USB drive. Refusing." ;;
    esac
done < <(lsblk -nrpo NAME,TYPE,MOUNTPOINT -- "$DEV")
fi

# ---- layout ------------------------------------------------------------------

if [ "$SIZE_GB" -lt "$SMALL_GB" ]; then
    RESERVE_GB=$RESERVE_GB_SMALL
    PROFILE_HINT="usb64"
elif [ "$SIZE_GB" -lt "$HUGE_GB" ]; then
    RESERVE_GB=$RESERVE_GB_BIG
    PROFILE_HINT="usb128 or usb256"
else
    RESERVE_GB=$RESERVE_GB_HUGE
    PROFILE_HINT="usb512 or usb1tb"
fi

START_SECTOR=$((MIB / SECTOR))
END_BYTES=$(( (SIZE - RESERVE_GB * GB) / MIB * MIB ))     # partition ends on a 1 MiB boundary
END_SECTOR=$((END_BYTES / SECTOR - 1))
PART_BYTES=$((END_BYTES - MIB))
TAIL_BYTES=$((SIZE - END_BYTES))

if [ -n "$IMAGE" ]; then
    PART="$DEV (partition 1, at byte $MIB)"
    MODEL="drive image file"
else
case "$NAME" in
    *[0-9]) PART="${DEV}p1" ;;     # loop0p1, nvme0n1p1, mmcblk0p1
    *) PART="${DEV}1" ;;           # sdb1
esac
MODEL="$(lsblk -dno VENDOR,MODEL -- "$DEV" | tr -s ' ' | sed 's/^ //; s/ $//')"
fi
note ""
note "Drive:      $DEV  (${MODEL:-unknown model})"
note "Size:       $SIZE_GB GB ($SIZE bytes, $SECTOR-byte sectors)"
note "Connection: ${TRAN:-n/a}, removable: $RM, type: $TYPE"
note ""
if [ -z "$IMAGE" ]; then
note "Current partitions and mounts:"
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT -- "$DEV" | sed 's/^/  /'
fi
note ""
note "New layout:"
note "  GPT partition table"
note "  $PART  exFAT  name $PART_NAME  label $LABEL  $(((PART_BYTES + GB / 2) / GB)) GB  (sectors $START_SECTOR-$END_SECTOR)"
note "  unallocated tail: $((TAIL_BYTES / GB)) GB, reserved for Phase 2"
note "  content profile for this drive: $PROFILE_HINT (content/manifest.yaml)"
note ""

if [ "$DRY_RUN" -eq 1 ]; then
    note "DRY RUN: nothing will be changed. These are the commands that --yes would run:"
else
    note "!!! EVERYTHING ON $DEV WILL BE ERASED. !!!"
    printf 'Type %s to erase it, or anything else to cancel: ' "$DEV"
    answer=""
    read -r answer || true
    if [ "$answer" != "$DEV" ]; then
        die "cancelled. Nothing was changed."
    fi
    note ""
    note "Erasing and partitioning $DEV:"
fi

# ---- do it -------------------------------------------------------------------

mkfs_exfat() {
    # exfatprogs (Debian 11+, Ubuntu 20.10+) takes -L; the older exfat-utils takes -n.
    local version
    version="$(mkfs.exfat -V 2>&1 || true)"
    case "$version" in
        *exfatprogs*) run mkfs.exfat -L "$LABEL" "$PART" ;;
        *) run mkfs.exfat -n "$LABEL" "$PART" ;;
    esac
}

reread_partitions() {
    run blockdev --rereadpt "$DEV" || true
    run partx -u "$DEV" || run partx -a "$DEV" || true
    if command -v udevadm >/dev/null 2>&1; then run udevadm settle || true; fi
    [ "$DRY_RUN" -eq 1 ] && return 0
    local i
    for i in $(seq 1 20); do
        [ -b "$PART" ] && return 0
        [ "$i" -eq 10 ] && { partx -a "$DEV" 2>/dev/null || true; }
        sleep 0.5
    done
    die "$PART did not appear after partitioning. Unplug the drive, plug it in again and re-run."
}

# Image file: erase it by cutting it to nothing and back to its size (sparse, instant), partition it,
# format partition 1 as a temporary file of its size next to the image, and copy only the parts of that
# file that hold data into the image at partition 1's offset (mkfs.exfat cannot write at an offset).
copy_extents() {  # copy the data (not the holes) of file $1 into file $2 at byte $3
    python3 - "$@" <<'PY'
import os, sys
src, dst, at = sys.argv[1], sys.argv[2], int(sys.argv[3])
with open(src, "rb") as f, open(dst, "r+b") as g:
    end, pos = os.fstat(f.fileno()).st_size, 0
    while pos < end:
        try:
            pos = os.lseek(f.fileno(), pos, os.SEEK_DATA)
        except OSError:          # no data after pos
            break
        hole = os.lseek(f.fileno(), pos, os.SEEK_HOLE)
        while pos < hole:
            n = min(hole - pos, 8 << 20)
            buf = os.pread(f.fileno(), n, pos)
            os.pwrite(g.fileno(), buf, at + pos)
            pos += len(buf)
    os.fsync(g.fileno())
PY
}

if [ -n "$IMAGE" ]; then
    P1TMP="$DEV.p1.tmp"
    run truncate -s 0 -- "$DEV"
    run truncate -s "$SIZE" -- "$DEV"
    run sgdisk -n "1:$START_SECTOR:$END_SECTOR" -t 1:0700 -c "1:$PART_NAME" "$DEV"
    run rm -f -- "$P1TMP"
    run truncate -s "$PART_BYTES" -- "$P1TMP"
    run mkfs.exfat -L "$LABEL" "$P1TMP"
    printf '  $ copy_extents %q %q %q   (the formatted partition into the image)\n' "$P1TMP" "$DEV" "$MIB"
    if [ "$DRY_RUN" -eq 0 ]; then
        copy_extents "$P1TMP" "$DEV" "$MIB"
    fi
    run rm -f -- "$P1TMP"
else
for mp in "${MOUNTED[@]}"; do
    run umount -- "$mp"
done
for p in "${PARTS[@]}"; do
    run wipefs -a -q -- "$p"
done
run sgdisk --zap-all "$DEV"
run wipefs -a -q -- "$DEV"
run sgdisk -n "1:$START_SECTOR:$END_SECTOR" -t 1:0700 -c "1:$PART_NAME" "$DEV"
reread_partitions
mkfs_exfat
run sync
fi

# ---- check -------------------------------------------------------------------

USERNAME="${SUDO_USER:-${USER:-you}}"
MOUNT="/media/$USERNAME/$LABEL"
if [ -n "$STAGING" ]; then
    STAGING_DIR="$(readlink -f -- "$STAGING")"
else
    STAGING_DIR="<root>"
fi
SRC="$STAGING_DIR/staging/<profile>/info_partition"

if [ "$DRY_RUN" -eq 1 ]; then
    note ""
    note "DRY RUN finished. Nothing was changed."
    hint="sudo $0 --yes"
    [ -n "$IMAGE" ] && hint="$0 --yes"
    [ "$ALLOW_LOOP" -eq 1 ] && hint="$hint --allow-loop"
    [ -n "$STAGING" ] && hint="$hint --staging $(printf '%q' "$STAGING")"
    if [ -n "$IMAGE" ]; then
        note "To do it for real:  $hint --image $(printf '%q' "$IMAGE")"
    else
        note "To do it for real:  $hint $DEVICE_ARG"
    fi
    exit 0
fi

note ""
note "Checking the result:"
if [ -n "$IMAGE" ]; then
    fstype="$(blkid -p -O "$MIB" -o value -s TYPE -- "$DEV" 2>/dev/null || true)"
    label="$(blkid -p -O "$MIB" -o value -s LABEL -- "$DEV" 2>/dev/null || true)"
    info="$(sgdisk -i 1 "$DEV" 2>/dev/null || true)"
    gptname="$(printf '%s\n' "$info" | sed -n "s/^Partition name: '\(.*\)'$/\1/p")"
    first="$(printf '%s\n' "$info" | sed -n 's/^First sector: \([0-9]*\).*/\1/p')"
    last="$(printf '%s\n' "$info" | sed -n 's/^Last sector: \([0-9]*\).*/\1/p')"
    pstart=$(( ${first:-0} * SECTOR ))
    psize=$(( (${last:-0} - ${first:-0} + 1) * SECTOR ))
    nparts="$(sgdisk -p "$DEV" 2>/dev/null | awk 'f && NF { n++ } /^Number/ { f = 1 } END { print n + 0 }')"
else
fstype="$(blkid -p -o value -s TYPE -- "$PART" 2>/dev/null || true)"
label="$(blkid -p -o value -s LABEL -- "$PART" 2>/dev/null || true)"
gptname="$(blkid -p -o value -s PART_ENTRY_NAME -- "$PART" 2>/dev/null || true)"
pname="$(basename -- "$PART")"
pstart=$(( $(cat "/sys/class/block/$pname/start") * 512 ))
psize=$(( $(cat "/sys/class/block/$pname/size") * 512 ))
nparts="$(lsblk -nro TYPE -- "$DEV" | grep -c '^part$' || true)"
fi
tail_now=$((SIZE - pstart - psize))
ok=1
[ "$fstype" = "exfat" ] || { note "  FAIL: file system is '$fstype', expected exfat"; ok=0; }
[ "$label" = "$LABEL" ] || { note "  FAIL: label is '$label', expected $LABEL"; ok=0; }
[ "$gptname" = "$PART_NAME" ] || { note "  FAIL: partition name is '$gptname', expected $PART_NAME"; ok=0; }
[ "$nparts" = "1" ] || { note "  FAIL: found $nparts partitions, expected 1"; ok=0; }
[ "$pstart" -eq "$MIB" ] || { note "  FAIL: partition starts at byte $pstart, expected $MIB"; ok=0; }
[ "$tail_now" -ge $((RESERVE_GB * GB)) ] || { note "  FAIL: only $tail_now bytes free at the end, expected $RESERVE_GB GB"; ok=0; }
[ "$ok" -eq 1 ] || die "the drive does not look right. Re-run, or try another drive."
note "  OK: GPT, 1 partition, exFAT, partition name $PART_NAME, label $LABEL, $(((psize + GB / 2) / GB)) GB, $((tail_now / GB)) GB free at the end."
sgdisk -p "$DEV" | sed 's/^/  /'
if [ -n "$IMAGE" ]; then
    note ""
    note "Done: $DEV is laid out like a drive. make-stick.py fills partition 1 and writes the tail."
    exit 0
fi

cat <<EOF

Done. Next steps:

1. Unplug the drive and plug it in again. Your desktop mounts it at
   $MOUNT
   (or run: udisksctl mount -b $PART)

2. Preview the copy (nothing is written):
   rsync -rtvnL --delete --modify-window=1 '$SRC/' '$MOUNT/'
   (<profile> is usb64, usb128, usb256, usb512 or usb1tb: the one you staged for this drive.)

3. Copy the staging folder to the drive (-L copies the files the links point to):
   rsync -rtvL --delete --modify-window=1 '$SRC/' '$MOUNT/'
   (python3 content/stage.py --root '$STAGING_DIR' usb --profile <profile> --mount '$MOUNT'
   prints the same commands.)

4. Check every file against the checksums:
   cd '$MOUNT' && sha256sum -c --quiet CHECKSUMS.sha256 && echo ALL OK

5. Flush and unmount before unplugging:
   cd / && sync && umount '$MOUNT'
EOF
