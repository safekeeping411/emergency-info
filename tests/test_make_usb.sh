#!/usr/bin/env bash
# Tests for usb/make-usb.sh. Never touches a real disk: the write tests use a
# sparse image file on a loop device and only run as root (they skip otherwise).
#
#   bash tests/test_make_usb.sh          # checks that need no root
#   sudo bash tests/test_make_usb.sh     # also the loop-device tests

set -uo pipefail

HERE="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/../usb/make-usb.sh"
GB=1000000000

PASS=0; FAIL=0; SKIP=0
OUT=""; RC=0
WORK="$(mktemp -d)"
LOOPS=()
MOUNTS=()

cleanup() {
    local m l
    for m in "${MOUNTS[@]}"; do umount "$m" 2>/dev/null; rmdir "$m" 2>/dev/null; done
    for l in "${LOOPS[@]}"; do losetup -d "$l" 2>/dev/null; done
    rm -rf "$WORK"
}
trap cleanup EXIT

ok()   { PASS=$((PASS + 1)); printf 'ok    %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$1"; printf '%s\n' "$OUT" | sed 's/^/      | /'; }
skip() { SKIP=$((SKIP + 1)); printf 'skip  %s\n' "$1"; }

# run_script [stdin-text] -- args...: sets OUT (stdout+stderr) and RC.
run_script() {
    local input="$1"; shift
    [ "$1" = "--" ] && shift
    OUT="$(printf '%s\n' "$input" | bash "$SCRIPT" "$@" 2>&1)"
    RC=$?
}

expect() {  # expect NAME RC PATTERN
    if [ "$RC" -eq "$2" ] && grep -qE -- "$3" <<<"$OUT"; then ok "$1"; else bad "$1 (rc=$RC, wanted $2 and /$3/)"; fi
}

new_loop() {  # new_loop BYTES: print a loop device backed by a sparse file
    local img="$WORK/disk$RANDOM.img" dev
    truncate -s "$1" "$img" || return 1
    dev="$(losetup -fP --show "$img")" || return 1
    printf '%s\n' "$dev"
}

part_of() { case "$1" in *[0-9]) printf '%sp1\n' "$1" ;; *) printf '%s1\n' "$1" ;; esac; }

# ---- no root needed ----------------------------------------------------------

run_script "" -- --help;                 expect "help" 0 "--yes"
run_script "" --;                        expect "no device is a usage error" 2 "Usage"
run_script "" -- --bogus /dev/sdz;       expect "unknown option is a usage error" 2 "Unknown option"
run_script "" -- /dev/sdz /dev/sdy;      expect "two devices is a usage error" 2 "only one device"
run_script "" -- /no/such/disk;          expect "missing device refused" 1 "does not exist|missing tools"
touch "$WORK/plain-file"
run_script "" -- "$WORK/plain-file";     expect "regular file refused" 1 "not a block device|missing tools"
run_script "" -- /dev/null;              expect "character device refused" 1 "not a block device|missing tools"
if [ "$(id -u)" -ne 0 ]; then
    run_script "" -- --yes /dev/null;    expect "--yes without root refused" 1 "needs root|missing tools|not a block device"
fi

# ---- image-file mode (--image: no root, no loop device; rootless build) --------

gpt_field() {  # gpt_field IMG FIELD: a line of sgdisk -i 1 (e.g. "First sector")
    sgdisk -i 1 "$1" 2>/dev/null | sed -n "s/^$2: \([^ ]*\).*/\1/p"
}
if ! command -v sgdisk >/dev/null || ! command -v mkfs.exfat >/dev/null || ! command -v blkid >/dev/null; then
    skip "image-file tests (install gdisk, exfatprogs and util-linux)"
else
    IMG="$WORK/image-128.img"
    truncate -s 128000000000 "$IMG"
    run_script "" -- --image "$IMG"
    expect "--image dry run lists the image commands" 0 "copy_extents .*image-128.img 1048576"
    if [ "$(stat -c %b "$IMG")" -eq 0 ]; then ok "--image dry run writes nothing"; else bad "--image dry run writes nothing"; fi
    run_script "" -- --image "$IMG" /dev/sdz
    expect "--image with a device is a usage error" 2 "not both"
    run_script "" -- --image "$WORK/no-such.img"
    expect "--image of a missing file refused" 1 "does not exist"
    run_script "" -- --image /dev/null
    expect "--image of a device refused" 1 "not a regular file"
    truncate -s 16000000000 "$WORK/image-16.img"
    run_script "" -- --image "$WORK/image-16.img"
    expect "--image of a 16 GB file refused as too small" 1 "only 16 GB"
    run_script "nope" -- --yes --image "$IMG"
    expect "--image --yes: wrong answer cancels" 1 "cancelled"
    if [ "$(stat -c %b "$IMG")" -eq 0 ]; then ok "--image cancelled writes nothing"; else bad "--image cancelled writes nothing"; fi

    # Old data in the image (partition 1 and the tail) must be gone afterwards: the image is erased like a drive.
    printf 'OLDFAT' | dd of="$IMG" bs=1 seek=$((1048576 + 4096 * 1024)) conv=notrunc status=none
    printf 'OLDTAIL' | dd of="$IMG" bs=1 seek=$((128000000000 - 10 * GB)) conv=notrunc status=none
    run_script "$(readlink -f "$IMG")" -- --yes --image "$IMG"
    expect "--image --yes lays out a 128 GB image" 0 "OK: GPT, 1 partition, exFAT, partition name info_partition, label EMERGENCY, .* 32 GB free at the end"
    if [ "$(id -u)" -ne 0 ] || [ -O "$IMG" ]; then ok "--image result is owned by the user who ran it"; else bad "--image result owner"; fi
    if [ "$(blkid -p -O 1048576 -o value -s TYPE "$IMG")" = exfat ] \
        && [ "$(blkid -p -O 1048576 -o value -s LABEL "$IMG")" = EMERGENCY ]; then
        ok "--image: exFAT labelled EMERGENCY at 1 MiB"
    else
        bad "--image: exFAT labelled EMERGENCY at 1 MiB"
    fi
    first="$(gpt_field "$IMG" "First sector")"; last="$(gpt_field "$IMG" "Last sector")"
    itail=$(( 128000000000 - (last + 1) * 512 ))
    if [ "$first" = 2048 ] && [ "$itail" -ge $((32 * GB)) ] && [ "$itail" -lt $((32 * GB + 1048576)) ]; then
        ok "--image: partition 1 from 1 MiB, 32 GB tail"
    else
        bad "--image: partition 1 from 1 MiB, 32 GB tail (first $first, tail $itail)"
    fi
    old1="$(dd if="$IMG" bs=1 skip=$((1048576 + 4096 * 1024)) count=6 status=none | tr -d "\0")"
    old2="$(dd if="$IMG" bs=1 skip=$((128000000000 - 10 * GB)) count=7 status=none | tr -d "\0")"
    if [ "$old1" != OLDFAT ] && [ "$old2" != OLDTAIL ]; then ok "--image erases old data in the image"; else bad "--image erases old data in the image"; fi
    if [ ! -e "$IMG.p1.tmp" ]; then ok "--image removes its temporary partition file"; else bad "--image removes its temporary partition file"; fi
    if [ "$(( $(stat -c %b "$IMG") * 512 ))" -lt 100000000 ]; then ok "--image stays sparse (under 100 MB on disk)"; else bad "--image stays sparse"; fi
    if command -v fsck.exfat >/dev/null && L1="$(losetup -o 1048576 --sizelimit $(( (last - first + 1) * 512 )) -rf --show "$IMG" 2>/dev/null)"; then
        LOOPS+=("$L1")
        OUT="$(fsck.exfat -n "$L1" 2>&1)"; RC=$?
        expect "--image: fsck.exfat finds partition 1 clean" 0 "clean"
        run_script "" -- --image "$IMG"
        expect "--image refuses an image attached to a loop device" 1 "attached to a loop device"
        losetup -d "$L1"
    else
        skip "--image fsck and attached-image checks (root only: loop device)"
    fi
fi

# ---- loop-device tests (root only) -------------------------------------------

if [ "$(id -u)" -ne 0 ]; then
    skip "loop-device tests (run with sudo to include them)"
elif ! command -v sgdisk >/dev/null || ! command -v mkfs.exfat >/dev/null || ! command -v losetup >/dev/null; then
    skip "loop-device tests (install gdisk, exfatprogs and util-linux)"
elif ! L="$(new_loop 128000000000)"; then     # a "128 GB" stick, sparse
    skip "loop-device tests (could not set up a loop device here)"
else
    LOOPS+=("$L")
    P="$(part_of "$L")"

    run_script "" -- "$L"
    expect "loop device refused without --allow-loop" 1 "loop device"

    run_script "" -- --allow-loop "$L"
    expect "dry run is the default" 0 "DRY RUN finished"
    expect "dry run prints the sgdisk command" 0 "sgdisk -n 1:2048:"
    expect "dry run prints mkfs.exfat" 0 "mkfs.exfat"
    run_script "" -- --allow-loop --staging "$WORK" "$L"
    expect "dry run hint keeps --staging" 0 "--yes --allow-loop --staging $WORK"
    if [ -z "$(blkid -p -o value -s PTTYPE "$L" 2>/dev/null)" ]; then ok "dry run wrote nothing"; else bad "dry run wrote nothing"; fi

    run_script "/dev/wrong" -- --allow-loop --yes "$L"
    expect "wrong confirmation cancels" 1 "cancelled"
    if [ -z "$(blkid -p -o value -s PTTYPE "$L" 2>/dev/null)" ]; then ok "cancel wrote nothing"; else bad "cancel wrote nothing"; fi

    run_script "" -- --allow-loop --yes "$L"
    expect "empty confirmation cancels" 1 "cancelled"

    run_script "$L" -- --allow-loop --yes "$L"
    expect "--yes with confirmation succeeds" 0 "OK: GPT, 1 partition, exFAT"

    if [ "$(blkid -p -o value -s PTTYPE "$L")" = "gpt" ]; then ok "partition table is GPT"; else bad "partition table is GPT"; fi
    if [ "$(blkid -p -o value -s TYPE "$P")" = "exfat" ]; then ok "partition is exFAT"; else bad "partition is exFAT"; fi
    if [ "$(blkid -p -o value -s PART_ENTRY_NAME "$P")" = "info_partition" ]; then ok "GPT name is info_partition"; else bad "GPT name is info_partition"; fi
    label="$(blkid -p -o value -s LABEL "$P")"
    if [ "$label" = "EMERGENCY" ]; then ok "exFAT drive label is EMERGENCY"; else bad "exFAT drive label is EMERGENCY ($label)"; fi
    if sgdisk -p "$L" | grep -qE '^ +1 .* 0700 +info_partition$'; then ok "type code 0700 (basic data)"; else OUT="$(sgdisk -p "$L")"; bad "type code 0700"; fi
    nparts="$(sgdisk -p "$L" | grep -cE '^ +[0-9]+ ')"
    if [ "$nparts" -eq 1 ]; then ok "exactly one partition"; else bad "exactly one partition ($nparts)"; fi
    pn="$(basename "$P")"
    start=$(( $(cat "/sys/class/block/$pn/start") * 512 ))
    size=$(( $(cat "/sys/class/block/$pn/size") * 512 ))
    tail=$(( 128000000000 - start - size ))
    if [ "$start" -eq 1048576 ]; then ok "starts at 1 MiB"; else bad "starts at 1 MiB ($start)"; fi
    if [ "$tail" -ge $((32 * GB)) ] && [ "$tail" -lt $((32 * GB + 1048576)) ]; then
        ok "32 GB left unallocated at the end"
    else
        bad "32 GB left unallocated at the end ($tail bytes)"
    fi
    if command -v fsck.exfat >/dev/null; then
        if OUT="$(fsck.exfat -n "$P" 2>&1)"; then ok "fsck.exfat is clean"; else bad "fsck.exfat is clean"; fi
    fi

    run_script "" -- "$P"
    expect "partition path refused" 1 "is a partition"

    # Mounted drives: unmounted when under /mnt, refused elsewhere.
    MNT="/mnt/emergency-info-test-$$"
    mkdir -p "$MNT"
    if mount -t exfat "$P" "$MNT" 2>/dev/null; then
        MOUNTS+=("$MNT")
        echo hello >"$MNT/old-file.txt"
        run_script "$L" -- --allow-loop --yes "$L"
        expect "re-format unmounts a drive mounted under /mnt" 0 "umount -- $MNT"
        if ! findmnt -n "$MNT" >/dev/null; then ok "drive was unmounted"; else bad "drive was unmounted"; fi

        ODD="$WORK/odd-mount"
        mkdir -p "$ODD"
        if mount -t exfat "$P" "$ODD" 2>/dev/null; then
            MOUNTS+=("$ODD")
            run_script "$L" -- --allow-loop --yes "$L"
            expect "drive mounted outside /media, /run/media or /mnt refused" 1 "not a normal place"
            umount "$ODD"
        else
            skip "odd mount point refusal (mount failed)"
        fi
    else
        rmdir "$MNT"
        skip "mounted-drive tests (this kernel cannot mount exFAT)"
    fi

    run_script "" -- --allow-loop "$L"
    expect "128 GB drive keeps a 32 GB tail (usb128/usb256)" 0 "content profile for this drive: usb128 or usb256"

    # A "512 GB" stick (about 500 GB in real bytes) keeps a 64 GB tail (usb512 profile).
    if M="$(new_loop 500000000000)"; then
        LOOPS+=("$M")
        run_script "" -- --allow-loop "$M"
        expect "512 GB drive dry run keeps a 64 GB tail (usb512)" 0 "unallocated tail: 64 GB, reserved for Phase 2"
        expect "512 GB drive dry run picks the usb512 profile" 0 "content profile for this drive: usb512 or usb1tb"
    fi

    # A "64 GB" stick (about 62 GB in real bytes) keeps only an 8 GB tail (usb64 profile).
    if M="$(new_loop 62000000000)"; then
        LOOPS+=("$M")
        run_script "" -- --allow-loop "$M"
        expect "64 GB drive dry run picks the usb64 profile" 0 "content profile for this drive: usb64"
        run_script "$M" -- --allow-loop --yes "$M"
        expect "64 GB drive is formatted" 0 "OK: GPT, 1 partition, exFAT"
        mpn="$(basename "$(part_of "$M")")"
        mtail=$(( 62000000000 - $(cat "/sys/class/block/$mpn/start") * 512 - $(cat "/sys/class/block/$mpn/size") * 512 ))
        if [ "$mtail" -ge $((8 * GB)) ] && [ "$mtail" -lt $((8 * GB + 1048576)) ]; then
            ok "64 GB drive: 8 GB left unallocated at the end"
        else
            bad "64 GB drive: 8 GB left unallocated at the end ($mtail bytes)"
        fi
    fi

    if S="$(new_loop 57000000000)"; then
        LOOPS+=("$S")
        run_script "" -- --allow-loop "$S"
        expect "57 GB drive refused as too small" 1 "only 57 GB"
    fi

    if S="$(new_loop 16000000000)"; then
        LOOPS+=("$S")
        run_script "" -- --allow-loop "$S"
        expect "16 GB drive refused as too small" 1 "only 16 GB"
    fi
fi

printf '\n%d passed, %d failed, %d skipped\n' "$PASS" "$FAIL" "$SKIP"
[ "$FAIL" -eq 0 ]
