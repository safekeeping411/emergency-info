#!/usr/bin/env bash
# Tests for phase2/write-tail.sh. Never touches a real disk: the write tests use sparse image files on
# loop devices, made with usb/make-usb.sh --allow-loop, and only run as root (they skip otherwise).
# The "build" is a fake miniature phase2/out/ made here (a few small files; it does not boot).
#
#   bash tests/test_write_tail.sh          # checks that need no root
#   sudo bash tests/test_write_tail.sh     # also the loop-device tests

set -uo pipefail

HERE="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO="$HERE/.."
SCRIPT="$REPO/phase2/write-tail.sh"
MAKE_USB="$REPO/usb/make-usb.sh"

PASS=0; FAIL=0; SKIP=0
OUT=""; RC=0
WORK="$(mktemp -d)"
export XDG_CONFIG_HOME="$WORK/no-config"   # never your own saved make-stick.py settings
LOOPS=()
FUSE_MNT=""

cleanup() {
    local l
    [ -z "$FUSE_MNT" ] || { umount "$FUSE_MNT" 2>/dev/null; rmdir "$FUSE_MNT" 2>/dev/null; }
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
check() {  # check NAME COMMAND...: passes when the command succeeds
    local name="$1"; shift
    if OUT="$("$@" 2>&1)"; then ok "$name"; else bad "$name"; fi
}
setting() {  # setting FILE NAME: the value of NAME=... in a shell script
    sed -n "s/^$2=\"\{0,1\}\([^\" ]*\)\"\{0,1\}.*/\1/p" "$1" | head -n1
}

# ---- no root needed ----------------------------------------------------------

run_script "" -- --help;                        expect "help" 0 "--replace"
run_script "" -- --help;                        expect "help lists --out" 0 "--out DIR"
run_script "" -- --root "$WORK";                expect "no device is a usage error" 2 "Usage"
OUT="$(printf '' | INFO_PREPPER_ROOT="" bash "$SCRIPT" /dev/sdz 2>&1)"; RC=$?
expect "no --root is a usage error" 2 "build folder"
# Saved settings (phase2/config.sh, DEV A1 2026-12-10): no --root, but make-stick.py saved one.
mkdir -p "$WORK/cfg/emergency-info"
printf 'INFO_PREPPER_ROOT=%s\n' "$WORK/saved" >"$WORK/cfg/emergency-info/config"
OUT="$(printf '' | INFO_PREPPER_ROOT="" XDG_CONFIG_HOME="$WORK/cfg" bash "$SCRIPT" /dev/sdz 2>&1)"; RC=$?
if [ "$(id -u)" -eq 0 ]; then
    expect "config: saved build folder used and named" 1 "Build folder in use \(INFO_PREPPER_ROOT\): $WORK/saved   \(from $WORK/cfg/emergency-info/config\)"
    expect "config: the build is looked for there" 1 "no build in $WORK/saved/phase2/out"
else
    expect "config: saved build folder is not a usage error" 1 "needs root|missing tools"
fi
run_script "" -- --bogus --root "$WORK" /dev/sdz;      expect "unknown option is a usage error" 2 "Unknown option"
run_script "" -- --root "$WORK" /dev/sdz /dev/sdy;     expect "two devices is a usage error" 2 "only one device"
run_script "" -- --root "$WORK" --check --yes /dev/sdz; expect "--check with --yes is a usage error" 2 "changes nothing"
run_script "" -- --root "$WORK" --no-bios --bios-boot-flag /dev/sdz; expect "--bios-boot-flag with --no-bios is a usage error" 2 "bios-boot-flag"
run_script "" -- --root "$WORK" --check --bios-boot-flag /dev/sdz; expect "--bios-boot-flag with --check is a usage error" 2 "bios-boot-flag"
if [ "$(id -u)" -ne 0 ]; then
    run_script "" -- --root "$WORK" /dev/null;   expect "without root refused, even for a dry run" 1 "needs root|missing tools"
fi

# Settings shared with the other scripts must agree (a mismatch would put partitions in the wrong place).
for pair in "ESP_MB phase2/build-mint.sh" "LIVE_MB phase2/build-mint.sh" "FILL_PERCENT phase2/build-mint.sh" \
            "BIOS_MIB phase2/build-mint.sh" \
            "RESERVE_GB_BIG usb/make-usb.sh" "RESERVE_GB_SMALL usb/make-usb.sh" "SMALL_GB usb/make-usb.sh" \
            "RESERVE_GB_HUGE usb/make-usb.sh" "HUGE_GB usb/make-usb.sh" \
            "MIN_GB usb/make-usb.sh" "MAX_GB usb/make-usb.sh"; do
    set -- $pair
    a="$(setting "$SCRIPT" "$1")"; b="$(setting "$REPO/$2" "$1")"
    if [ -n "$a" ] && [ "$a" = "$b" ]; then ok "$1 matches $2 ($a)"; else OUT="write-tail: '$a', $2: '$b'"; bad "$1 matches $2"; fi
done
a="$(setting "$SCRIPT" INFO_NAME)"; b="$(setting "$MAKE_USB" PART_NAME)"
if [ "$a" = "$b" ]; then ok "info_partition name matches make-usb.sh"; else OUT="$a / $b"; bad "info_partition name matches make-usb.sh"; fi
a="$(setting "$SCRIPT" INFO_LABEL)"; b="$(setting "$MAKE_USB" LABEL)"
if [ "$a" = "$b" ]; then ok "drive label matches make-usb.sh"; else OUT="$a / $b"; bad "drive label matches make-usb.sh"; fi
rules="$REPO/phase2/rootfs/etc/udev/rules.d/90-emergency-info-hide.rules"
for n in BOOT_NAME LIVE_NAME BIOS_NAME; do
    v="$(setting "$SCRIPT" "$n")"
    if grep -q "==\"$v\"" "$rules"; then ok "$n ($v) is hidden by the live system's udev rule"; else OUT="$v"; bad "$n is hidden by the udev rule"; fi
done
if grep -qE '^\s*(run|run_quiet) .*(sgdisk|wipefs|mkfs[.a-z0-9]*) .*"\$P1"' "$SCRIPT" \
   || grep -qE 'sgdisk (.* )?(--zap|-Z|-o|--clear)' "$SCRIPT"; then
    OUT="$(grep -nE 'P1"|--zap|-Z|--clear' "$SCRIPT")"; bad "no command writes to partition 1 or clears the table"
else
    ok "no command writes to partition 1 or clears the table"
fi
# The self-check must read the stick, not the kernel's cache of what was just written.
# The function is read into a variable first: with pipefail, "awk | grep -q" fails at random when grep exits
# at the match and awk's next write gets SIGPIPE (CI, PR #121).
SELF_CHECK_SRC="$(awk '/^self_check\(\)/,/^}/' "$SCRIPT")"
if grep -q 'blockdev --flushbufs "\$DEV" "\$P2" "\$P3"' <<<"$SELF_CHECK_SRC"; then
    ok "self-check drops the cached copy before reading back"
else
    bad "self-check drops the cached copy before reading back"
fi

# ---- loop-device tests (root only) -------------------------------------------

make_build() {  # make_build DIR: a fake miniature phase2/out/ in DIR
    local o="$1/phase2/out"
    mkdir -p "$o"/esp/EFI/BOOT "$o"/esp/boot/grub "$o"/esp/casper "$o"/live/casper "$o"/live/.disk
    echo "fake grub" > "$o/esp/EFI/BOOT/BOOTX64.EFI"
    echo "search --file /prepper-boot.id" > "$o/esp/boot/grub/grub.cfg"
    head -c 3000000 /dev/urandom > "$o/esp/casper/vmlinuz"
    head -c 1000000 /dev/urandom > "$o/esp/casper/initrd"
    echo "test-build-1" > "$o/esp/prepper-boot.id"
    head -c 5000000 /dev/urandom > "$o/live/casper/filesystem.squashfs"
    echo 12345 > "$o/live/casper/filesystem.size"
    echo "fake" > "$o/live/.disk/casper-uuid-generic"
    printf 'build:   test-build-1\nchroot:  done\n' > "$o/BUILD-INFO.txt"
    # Legacy BIOS images shaped like GRUB's: boot.img ends in 55 AA; core.img (3 sectors) ends its first
    # sector with the block list grub-mkimage writes (start 2, 2 more sectors, segment 0x820).
    mkdir -p "$o/bios"
    python3 - "$o/bios" <<'EOF'
import os, struct, sys
d = sys.argv[1]
boot = bytearray(os.urandom(512)); boot[510:512] = b"\x55\xaa"
open(os.path.join(d, "boot.img"), "wb").write(boot)
core = bytearray(os.urandom(3 * 512 - 100)); core[488:512] = bytes(12) + struct.pack("<QHH", 2, 2, 0x820)
open(os.path.join(d, "core.img"), "wb").write(core)
EOF
}
le() {  # le FILE OFFSET COUNT: unsigned little-endian number (COUNT 1, 2 or 8)
    od -An -tu"$3" -j "$2" -N "$3" --endian=little "$1" | tr -d ' '
}
mbr_tail() { dd if="$1" bs=1 skip=440 count=72 status=none | od -An -tx1 | tr -d ' \n'; }
first_sector() { sgdisk -i "$2" "$1" | sed -n 's/^First sector: \([0-9]*\).*/\1/p'; }
new_loop() {  # new_loop BYTES: print a loop device backed by a sparse file
    local img="$WORK/disk$RANDOM.img" dev
    truncate -s "$1" "$img" || return 1
    dev="$(losetup -fP --show "$img")" || return 1
    printf '%s\n' "$dev"
}
make_drive() {  # make_drive LOOP: an emergency-info drive, as usb/make-usb.sh makes it
    printf '%s\n' "$1" | bash "$MAKE_USB" --allow-loop --yes "$1" >/dev/null 2>&1
}
nparts() { sgdisk -p "$1" | grep -cE '^ +[0-9]+ '; }

# ---- image-file mode (--image: no root, no loop device; rootless build) --------

if ! command -v sgdisk >/dev/null || ! command -v mkfs.exfat >/dev/null || ! command -v mkfs.vfat >/dev/null \
     || ! command -v mcopy >/dev/null || ! command -v fallocate >/dev/null; then
    skip "image-file tests (install gdisk, exfatprogs, dosfstools, mtools and util-linux)"
else
    IB="$WORK/ibuild"
    make_build "$IB"
    IMG="$WORK/image-64.img"
    truncate -s 62000000000 "$IMG"
    run_script "" -- --root "$IB" --image "$IMG"
    expect "--image: blank image refused (no GPT)" 1 "no GPT partition table"
    printf '%s\n' "$(readlink -f "$IMG")" | bash "$MAKE_USB" --yes --image "$IMG" >/dev/null 2>&1
    mbr_before="$(mbr_tail "$IMG")"
    p1_head_before="$(dd if="$IMG" bs=1M skip=1 count=1 status=none | sha256sum)"
    run_script "" -- --root "$IB" --image "$IMG" /dev/sdz
    expect "--image with a device is a usage error" 2 "not both"
    run_script "" -- --root "$IB" --image "$IMG"
    expect "--image dry run lists the piece copies" 0 "piece_in 2 .*piece_in 3 .*piece_in 4"
    check "--image dry run changes nothing (1 partition)" [ "$(nparts "$IMG")" = 1 ]
    run_script "nope" -- --root "$IB" --yes --image "$IMG"
    expect "--image: wrong answer cancels" 1 "cancelled"
    run_script "$(readlink -f "$IMG")" -- --root "$IB" --yes --image "$IMG"
    expect "--image --yes writes the tail and its self-check passes" 0 "ALL OK. Phase 2 build test-build-1"
    if grep -q "FAIL" <<<"$OUT"; then bad "--image write: no FAIL line"; else ok "--image write: no FAIL line"; fi
    check "--image: partitions 1 2 3 4" [ "$(nparts "$IMG")" = 4 ]
    check "--image: MBR bytes 440-511 unchanged" [ "$(mbr_tail "$IMG")" = "$mbr_before" ]
    check "--image: first MiB of info_partition unchanged" [ "$(dd if="$IMG" bs=1M skip=1 count=1 status=none | sha256sum)" = "$p1_head_before" ]
    check "--image: piece folder removed" [ ! -e "$IMG.tail.tmp" ]
    check "--image: GRUB boot code in the first sector" cmp -s -n 90 "$IMG" "$IB/phase2/out/bios/boot.img"
    run_script "" -- --root "$IB" --check --image "$IMG"
    expect "--image --check reads the build back" 0 "ALL OK: .* has build test-build-1"
    check "--image --check: piece folder removed" [ ! -e "$IMG.tail.tmp" ]
    run_script "$(readlink -f "$IMG")" -- --root "$IB" --yes --image "$IMG"
    expect "--image: second write without --replace refused" 1 "already on"
    # Damage one byte of the squashfs inside partition 3 of the image: --check must see it.
    p3first="$(first_sector "$IMG" 3)"
    off="$(python3 - "$IMG" "$((p3first * 512))" <<'PYEOF'
import sys
with open(sys.argv[1], "rb") as f:
    f.seek(int(sys.argv[2]))
    data = f.read(64 << 20)
want = open(sys.argv[1].replace("image-64.img", "ibuild/phase2/out/live/casper/filesystem.squashfs"), "rb").read(4096)
i = data.find(want)
print(int(sys.argv[2]) + i + 100 if i >= 0 else -1)
PYEOF
)"
    if [ "$off" -gt 0 ]; then
        printf 'X' | dd of="$IMG" bs=1 seek="$off" conv=notrunc status=none
        run_script "" -- --root "$IB" --check --image "$IMG"
        expect "--image --check finds a changed byte in partition 3" 1 "differs: partition 3 /casper/filesystem.squashfs"
    else
        bad "--image: found the squashfs in partition 3 to damage it"
    fi
    # --replace writes it again, over old data, and the check passes.
    run_script "$(readlink -f "$IMG")" -- --root "$IB" --yes --replace --image "$IMG"
    expect "--image --replace writes over a damaged tail" 0 "ALL OK. Phase 2 build test-build-1"
    run_script "" -- --root "$IB" --check --image "$IMG"
    expect "--image --check after --replace" 0 "ALL OK"
    run_script "$(readlink -f "$IMG")" -- --root "$IB" --yes --replace --no-bios --image "$IMG"
    expect "--image --replace --no-bios removes partition 4" 0 "ALL OK"
    check "--image --no-bios: partitions 1 2 3" [ "$(nparts "$IMG")" = 3 ]
    check "--image --no-bios: no boot code in the first sector" cmp -s -n 440 "$IMG" /dev/zero
    mkdir "$IMG.tail.tmp"
    run_script "$(readlink -f "$IMG")" -- --root "$IB" --yes --replace --image "$IMG"
    expect "--image: a piece folder in the way is refused, not deleted" 1 "is in the way"
    check "--image: that folder is still there" [ -d "$IMG.tail.tmp" ]
    rmdir "$IMG.tail.tmp"
fi

if [ "$(id -u)" -ne 0 ]; then
    skip "loop-device tests (run with sudo to include them)"
elif ! command -v sgdisk >/dev/null || ! command -v mkfs.exfat >/dev/null || ! command -v mkfs.vfat >/dev/null \
     || ! command -v mcopy >/dev/null || ! command -v losetup >/dev/null; then
    skip "loop-device tests (install gdisk, exfatprogs, dosfstools, mtools and util-linux)"
elif ! L="$(new_loop 62000000000)"; then     # a "64 GB" stick (8 GB tail), sparse
    skip "loop-device tests (could not set up a loop device here)"
else
    LOOPS+=("$L")
    B="$WORK/build"
    make_build "$B"
    P1="${L}p1"; P2="${L}p2"; P3="${L}p3"

    run_script "" -- --root "$B" "$L"
    expect "loop device refused without --allow-loop" 1 "loop device"
    run_script "" -- --root "$WORK/nothing" --allow-loop "$L"
    expect "missing build refused" 1 "no build in"
    run_script "" -- --root "$B" --allow-loop "$L"
    expect "blank drive refused (no GPT)" 1 "no GPT partition table"

    if ! make_drive "$L"; then
        OUT="make-usb.sh failed"; bad "make-usb.sh makes the test drive"
    else
        # A marker file in info_partition, to check it survives (exfat-fuse where the kernel has no exFAT).
        FUSE_MNT="$(mktemp -d)"
        if mount -t exfat "$P1" "$FUSE_MNT" 2>/dev/null || mount.exfat-fuse "$P1" "$FUSE_MNT" >/dev/null 2>&1; then
            echo "family content" > "$FUSE_MNT/marker.txt"
            umount "$FUSE_MNT"
            MARKER=1
        else
            MARKER=0
        fi
        gpt_before="$(sgdisk -p "$L")"
        mbr_before="$(mbr_tail "$L")"

        cp -a "$B/phase2/out/BUILD-INFO.txt" "$WORK/info.bak"
        echo "chroot:  SKIPPED (testing only; does not boot)" >> "$B/phase2/out/BUILD-INFO.txt"
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "test build made with --skip-chroot refused" 1 "skip-chroot"
        cp -a "$WORK/info.bak" "$B/phase2/out/BUILD-INFO.txt"
        echo "squash:  -comp zstd -- TEST BUILD (--fast): bigger image" >> "$B/phase2/out/BUILD-INFO.txt"
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "a --fast test build is allowed, with a note" 0 "NOTE: .*made with --fast"
        cp -a "$WORK/info.bak" "$B/phase2/out/BUILD-INFO.txt"

        run_script "" -- --root "$B" --allow-loop "$L"
        expect "dry run is the default" 0 "DRY RUN finished"
        expect "dry run prints the sgdisk command for partitions 2 and 3" 0 "sgdisk -n 2:[0-9]+:[0-9]+ -t 2:EF00 -c 2:prepper_boot -n 3:"
        expect "dry run prints partition 4 (BIOS boot)" 0 "-n 4:[0-9]+:[0-9]+ -t 4:EF02 -c 4:prepper_bios"
        expect "dry run prints the 440-byte write to the first sector" 0 "dd if=.*boot.img of=$L bs=440 count=1 conv=notrunc.{0,1},fsync"
        expect "dry run shows the 8 GB tail leaves about 500 MB" 0 "unallocated after them: [45][0-9][0-9] MB"
        if [ "$(head -c 440 "$L" | tr -d '\0' | wc -c)" -eq 0 ]; then ok "dry run left the first sector's code area empty"; else bad "dry run left the code area empty"; fi
        if [ "$(sgdisk -p "$L")" = "$gpt_before" ]; then ok "dry run wrote nothing"; else bad "dry run wrote nothing"; fi

        run_script "/dev/wrong" -- --root "$B" --allow-loop --yes "$L"
        expect "wrong confirmation cancels" 1 "cancelled"
        if [ "$(sgdisk -p "$L")" = "$gpt_before" ]; then ok "cancel wrote nothing"; else bad "cancel wrote nothing"; fi

        run_script "$L" -- --root "$B" --allow-loop --yes "$L"
        expect "--yes with confirmation succeeds" 0 "ALL OK. Phase 2 build test-build-1"
        expect "self-check: partition 1 untouched" 0 "OK: +partition 1 first and last MiB unchanged"
        expect "self-check: files read back" 0 "OK: +all 8 files read back match"
        expect "self-check: MBR partition entry unchanged" 0 "OK: +first sector: disk signature and GPT protective entry unchanged"
        expect "self-check: BIOS core image in partition 4" 0 "OK: +partition 4 holds this build's GRUB core image"
        if ls "$B"/phase2/gpt-backups/*.gpt >/dev/null 2>&1; then ok "GPT backup saved before writing"; else bad "GPT backup saved"; fi

        if [ "$(nparts "$L")" -eq 4 ]; then ok "four partitions"; else OUT="$(sgdisk -p "$L")"; bad "four partitions"; fi
        if sgdisk -p "$L" | grep -qE '^ +4 .* EF02 +prepper_bios$'; then ok "partition 4: EF02 prepper_bios"; else OUT="$(sgdisk -p "$L")"; bad "partition 4: EF02 prepper_bios"; fi
        p4="$(first_sector "$L" 4)"
        if [ "$p4" -gt "$(first_sector "$L" 3)" ] && [ $((p4 % 2048)) -eq 0 ]; then ok "partition 4 after partition 3, 1 MiB aligned"; else OUT="$p4"; bad "partition 4 placement"; fi
        if [ "$(mbr_tail "$L")" = "$mbr_before" ]; then ok "MBR bytes 440-511 (signature, protective entry) unchanged"; else OUT="$(mbr_tail "$L") vs $mbr_before"; bad "MBR bytes 440-511 unchanged"; fi
        if cmp -s -n 92 "$L" "$B/phase2/out/bios/boot.img" && [ "$(le "$L" 92 8)" = "$p4" ] && [ "$(le "$L" 100 1)" = 255 ] \
           && [ "$(le "$L" 102 2)" = 37008 ] && cmp -s -i 104:104 -n 336 "$L" "$B/phase2/out/bios/boot.img"; then
            ok "first sector: GRUB code with only the core sector, boot drive and drive check filled in"
        else
            OUT="sector $(le "$L" 92 8), want $p4"; bad "first sector: GRUB code patched as grub-bios-setup does"
        fi
        if [ "$(le "$L" 446 1)" = 0 ]; then ok "\"active\" flag off by default"; else bad "\"active\" flag off by default"; fi
        if [ "$(le "$L" 450 1)" = 238 ]; then ok "first sector still says GPT drive (protective entry type 0xEE, what Windows and macOS read)"; else bad "protective entry type 0xEE"; fi
        if command -v fsck.exfat >/dev/null; then
            check "info_partition is a clean exFAT after the write (fsck.exfat -n)" fsck.exfat -n "$P1"
        fi
        if [ "$(le "${L}p4" 500 8)" = $((p4 + 1)) ] && [ "$(le "${L}p4" 508 2)" = 2 ] \
           && cmp -s -n 500 "${L}p4" "$B/phase2/out/bios/core.img"; then
            ok "partition 4: core image whose block list points at the sector after its first"
        else
            OUT="start $(le "${L}p4" 500 8), want $((p4 + 1))"; bad "partition 4: core image block list"
        fi
        if sgdisk -p "$L" | grep -qE '^ +2 .* EF00 +prepper_boot$'; then ok "partition 2: EF00 prepper_boot"; else OUT="$(sgdisk -p "$L")"; bad "partition 2: EF00 prepper_boot"; fi
        if sgdisk -p "$L" | grep -qE '^ +3 .* 8300 +prepper_live$'; then ok "partition 3: 8300 prepper_live"; else OUT="$(sgdisk -p "$L")"; bad "partition 3: 8300 prepper_live"; fi
        if [ "$(sgdisk -p "$L" | grep -E '^ +1 ')" = "$(grep -E '^ +1 ' <<<"$gpt_before")" ]; then ok "partition 1 entry unchanged"; else bad "partition 1 entry unchanged"; fi
        if [ "$(blkid -p -o value -s TYPE "$P2")" = "vfat" ]; then ok "partition 2 is FAT"; else bad "partition 2 is FAT"; fi
        if [ "$(blkid -p -o value -s TYPE "$P3")" = "ext4" ]; then ok "partition 3 is ext4"; else bad "partition 3 is ext4"; fi
        check "GRUB is at the removable-media path EFI/BOOT/BOOTX64.EFI" env MTOOLS_SKIP_CHECK=1 mtype -i "$P2" ::/EFI/BOOT/BOOTX64.EFI
        check "the system image is on partition 3" debugfs -R "stat /casper/filesystem.squashfs" "$P3"
        p3_last="$(sgdisk -i 3 "$L" | sed -n 's/^Last sector: \([0-9]*\).*/\1/p')"
        if [ $(( (p3_last + 1) * 512 )) -le 62000000000 ]; then ok "partition 3 ends inside the drive"; else bad "partition 3 ends inside the drive"; fi
        if [ "$MARKER" -eq 1 ] && { mount -t exfat -o ro "$P1" "$FUSE_MNT" 2>/dev/null || mount.exfat-fuse -o ro "$P1" "$FUSE_MNT" >/dev/null 2>&1; }; then
            if [ "$(cat "$FUSE_MNT/marker.txt" 2>/dev/null)" = "family content" ]; then ok "a file in info_partition survives"; else bad "a file in info_partition survives"; fi
            umount "$FUSE_MNT"
        else
            skip "file in info_partition survives (cannot mount exFAT here)"
        fi

        run_script "$L" -- --root "$B" --allow-loop --yes "$L"
        expect "second write without --replace refused" 1 "already on"

        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check passes on a written drive" 0 "ALL OK: .* has build test-build-1"
        # --out (DEV 2026-12-09): the build is read from the output folder, not from --root.
        run_script "" -- --root "$WORK/downloads-only" --out "$B" --allow-loop --check "$L"
        expect "--out: build read from the output folder" 0 "ALL OK: .* has build test-build-1"
        OUT="$(INFO_PREPPER_OUT="$B" bash "$SCRIPT" --root "$WORK/downloads-only" --allow-loop --check "$L" 2>&1)"; RC=$?
        expect "INFO_PREPPER_OUT works like --out" 0 "ALL OK: .* has build test-build-1"
        run_script "" -- --root "$B" --out "$WORK/nothing" --allow-loop --check "$L"
        expect "--out without a build: says how to build there" 1 "no build in $WORK/nothing/phase2/out.*--out $WORK/nothing"
        # DEV 2026-12-06: content copied onto partition 1 after writing (through the partition, while the
        # whole-drive device still had the older bytes cached) made --check fail "first or last MiB changed".
        p1_bytes="$(blockdev --getsize64 "$P1")"
        dd if="$L" bs=1M iflag=skip_bytes,count_bytes skip="$p1_bytes" count=1048576 status=none >/dev/null
        printf 'new family content' | dd of="$P1" bs=1 seek=$((p1_bytes - 4096)) conv=notrunc,fsync status=none
        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check passes after content changed in partition 1" 0 "ALL OK: .* has build test-build-1"
        expect "--check says it does not compare partition 1" 0 "partition 1 not compared"

        expect "--check reports the active flag" 0 "\"active\" flag on the first sector's partition entry: off"
        printf '\001' | dd of="$L" bs=1 seek=200 count=1 conv=notrunc,fsync status=none
        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check finds damaged start-up code in the first sector" 1 "FAIL: first sector does not hold"
        cp "$B/phase2/out/live/casper/filesystem.size" "$WORK/size.bak"
        echo "changed" > "$B/phase2/out/live/casper/filesystem.size"
        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check finds a file that differs from the build" 1 "differs: partition 3 /casper/filesystem.size"
        cp "$WORK/size.bak" "$B/phase2/out/live/casper/filesystem.size"

        # The "active" flag: on only with --bios-boot-flag, and a later write without it clears it.
        run_script "$L" -- --root "$B" --allow-loop --yes --replace --bios-boot-flag "$L"
        expect "--bios-boot-flag write succeeds" 0 "ALL OK. Phase 2 build"
        if [ "$(le "$L" 446 1)" = 128 ]; then ok "--bios-boot-flag sets the active flag (0x80)"; else bad "--bios-boot-flag sets the active flag"; fi
        if [ "$(mbr_tail "$L" | cut -c 1-12,15-)" = "$(cut -c 1-12,15- <<<"$mbr_before")" ]; then ok "--bios-boot-flag changes only that byte of 440-511"; else bad "--bios-boot-flag changes only that byte"; fi
        run_script "$L" -- --root "$B" --allow-loop --yes --replace "$L"
        if [ "$(le "$L" 446 1)" = 0 ]; then ok "a write without --bios-boot-flag clears it"; else bad "a write without --bios-boot-flag clears it"; fi

        # --no-bios: back to UEFI only (no partition 4, empty code area), and --check agrees.
        run_script "$L" -- --root "$B" --allow-loop --yes --replace --no-bios "$L"
        expect "--no-bios --replace removes legacy BIOS boot" 0 "OK: +no legacy BIOS start-up code in the first sector"
        if [ "$(nparts "$L")" -eq 3 ] && [ "$(head -c 440 "$L" | tr -d '\0' | wc -c)" -eq 0 ]; then ok "--no-bios: three partitions, code area empty"; else OUT="$(sgdisk -p "$L")"; bad "--no-bios: three partitions, code area empty"; fi
        if [ "$(mbr_tail "$L")" = "$mbr_before" ]; then ok "--no-bios: MBR bytes 440-511 as make-usb.sh left them"; else bad "--no-bios: MBR bytes 440-511 as before"; fi
        run_script "" -- --root "$B" --allow-loop --check --no-bios "$L"
        expect "--check --no-bios passes on a UEFI-only drive" 0 "ALL OK"
        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check on a UEFI-only drive says how to add BIOS boot" 1 "without legacy BIOS boot"
        mv "$B/phase2/out/bios" "$WORK/bios.bak"
        run_script "" -- --root "$B" --allow-loop --replace "$L"
        expect "a build without out/bios is refused without --no-bios" 1 "no bios/boot.img"
        run_script "" -- --root "$B" --allow-loop --replace --no-bios "$L"
        expect "a build without out/bios is fine with --no-bios" 0 "DRY RUN finished"
        mv "$WORK/bios.bak" "$B/phase2/out/bios"
        head -c 1048577 /dev/urandom > "$WORK/big-core.img"
        cp "$B/phase2/out/bios/core.img" "$WORK/core.bak"; cp "$WORK/big-core.img" "$B/phase2/out/bios/core.img"
        run_script "" -- --root "$B" --allow-loop --replace "$L"
        expect "a core image bigger than 1 MiB is refused" 1 "too big for the 1 MiB"
        cp "$WORK/core.bak" "$B/phase2/out/bios/core.img"
        # An old UEFI-only stick gets legacy BIOS boot with --replace.
        run_script "$L" -- --root "$B" --allow-loop --yes --replace "$L"
        expect "--replace adds legacy BIOS boot to a UEFI-only drive" 0 "OK: +partition 4 holds this build's GRUB core image"

        echo "test-build-2" > "$B/phase2/out/esp/prepper-boot.id"
        run_script "$L" -- --root "$B" --allow-loop --yes --replace "$L"
        expect "--replace writes a new build" 0 "ALL OK. Phase 2 build test-build-2"
        if [ "$(sgdisk -p "$L" | grep -E '^ +1 ')" = "$(grep -E '^ +1 ' <<<"$gpt_before")" ]; then ok "partition 1 entry unchanged after --replace"; else bad "partition 1 entry unchanged after --replace"; fi

        # What casper (the live system's start-up) did on the first boot of a build without nopersistent
        # (casper-helpers find_or_create_persistent_partition, Ubuntu 24.04): an unnamed partition after the
        # last one, made with sfdisk -a, ext4 labelled "writable" (DEV's practice image, 2026-12-13).
        casper_persist() {  # casper_persist LOOP [LABEL]
            local maxend start n
            n=$(( $(sfdisk -l "$1" -q | wc -l) ))
            maxend=$(sfdisk "$1" -l -q -o end | tail -n +2 | sort -n | tail -n1)
            start=$(( (maxend + 1 + 0xfff) & ~0xfff ))
            echo "start=$start" | sfdisk --no-reread -q "$1" -a >/dev/null 2>&1
            partx -u "$1" 2>/dev/null; partx -a "$1" 2>/dev/null
            mkfs.ext4 -q -F -L "${2:-writable}" "${1}p$n" >/dev/null 2>&1
        }
        casper_persist "$L"
        if sgdisk -i 5 "$L" 2>/dev/null | grep -q "^Partition name: ''"; then ok "test drive got casper's unnamed partition 5"; else bad "test drive got casper's unnamed partition 5"; fi
        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check names casper's partition 5 and says --replace" 1 "older build that adds partition 5. Write this build with --yes --replace"
        run_script "$L" -- --root "$B" --allow-loop --yes "$L"
        expect "casper's partition 5: a write without --replace is refused" 1 "already on"
        run_script "$L" -- --root "$B" --allow-loop --yes --replace "$L"
        expect "--replace removes casper's partition 5 and writes the build" 0 "ALL OK. Phase 2 build test-build-2"
        if [ "$(sgdisk -p "$L" | awk '/^ +[0-9]+ /{print $1}' | tr '\n' ' ')" = "1 2 3 4 " ]; then ok "after --replace: partitions 1-4 only"; else bad "after --replace: partitions 1-4 only ($(sgdisk -p "$L" | awk '/^ +[0-9]+ /{print $1}' | tr '\n' ' '))"; fi
        if [ "$(sgdisk -p "$L" | grep -E '^ +1 ')" = "$(grep -E '^ +1 ' <<<"$gpt_before")" ]; then ok "partition 1 entry unchanged after removing casper's partition"; else bad "partition 1 entry unchanged after removing casper's partition"; fi
        # Only that partition: another label after partition 3 is still refused.
        casper_persist "$L" mine
        run_script "$L" -- --root "$B" --allow-loop --yes --replace "$L"
        expect "an unnamed partition not labelled writable is refused" 1 "partition 5 named '' that emergency-info did not make"
        sgdisk -d 5 "$L" >/dev/null 2>&1; partx -d --nr 5 "$L" 2>/dev/null

        sgdisk -d 4 -d 3 "$L" >/dev/null 2>&1; partx -d --nr 3:4 "$L" 2>/dev/null
        run_script "" -- --root "$B" --allow-loop --check "$L"
        expect "--check refuses a half-written tail" 1 "not \(completely\) on"
        run_script "$L" -- --root "$B" --allow-loop --yes --replace "$L"
        expect "--replace recovers a half-written tail (only partition 2)" 0 "ALL OK. Phase 2 build test-build-2"

        run_script "" -- --root "$B" --allow-loop "$P1"
        expect "partition path refused" 1 "is a partition"

        # Drives that are not as make-usb.sh makes them.
        make_drive "$L"
        # ... and a "writable" partition on a drive without our boot partitions is refused too.
        casper_persist "$L"
        run_script "" -- --root "$B" --allow-loop --replace "$L"
        expect "a writable partition without prepper_boot/prepper_live is refused" 1 "partition 2 named '' that emergency-info did not make"
        make_drive "$L"
        sgdisk -n 4:0:+100M -c 4:other "$L" >/dev/null 2>&1; partx -u "$L" 2>/dev/null
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "a foreign partition in the tail is refused" 1 "partition 4 named 'other'"

        make_drive "$L"
        sgdisk -c 1:my_files "$L" >/dev/null 2>&1
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "partition 1 not named info_partition is refused" 1 "not info_partition"

        sgdisk --zap-all "$L" >/dev/null 2>&1
        sgdisk -n 1:2048:0 -t 1:0700 -c 1:info_partition "$L" >/dev/null 2>&1; partx -u "$L" 2>/dev/null; partx -a "$L" 2>/dev/null
        wipefs -a -q "$P1" 2>/dev/null     # the old exFAT is still there at the same place
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "info_partition that is not exFAT is refused" 1 "not exFAT"
        mkfs.exfat -L EMERGENCY "$P1" >/dev/null 2>&1
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "info_partition filling the whole drive (no tail) is refused" 1 "Phase 2 needs 8 GB"
        mkfs.exfat -L OTHER "$P1" >/dev/null 2>&1
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "wrong drive label is refused" 1 "labelled 'OTHER'"

        sgdisk --zap-all "$L" >/dev/null 2>&1
        sgdisk -n 1:4096:-8G -t 1:0700 -c 1:info_partition "$L" >/dev/null 2>&1; partx -u "$L" 2>/dev/null; partx -a "$L" 2>/dev/null
        mkfs.exfat -L EMERGENCY "$P1" >/dev/null 2>&1
        run_script "" -- --root "$B" --allow-loop "$L"
        expect "info_partition not at 1 MiB is refused" 1 "not at 1 MiB"
    fi

    # A "128 GB" stick keeps a 32 GB tail; partitions 2 and 3 use 7.5 GB of it.
    if M="$(new_loop 128000000000)"; then
        LOOPS+=("$M")
        make_drive "$M"
        run_script "$M" -- --root "$B" --allow-loop --yes "$M"
        expect "128 GB drive is written" 0 "ALL OK. Phase 2 build"
        expect "128 GB drive leaves about 24 GB unallocated" 0 "unallocated after them: 24[0-9]{3} MB"
    fi

    # A "512 GB" stick needs a 64 GB tail (usb512): a 32 GB tail is refused.
    if M="$(new_loop 512000000000)"; then
        LOOPS+=("$M")
        sgdisk --zap-all "$M" >/dev/null 2>&1
        sgdisk -n 1:2048:-32G -t 1:0700 -c 1:info_partition "$M" >/dev/null 2>&1; partx -u "$M" 2>/dev/null; partx -a "$M" 2>/dev/null
        mkfs.exfat -L EMERGENCY "${M}p1" >/dev/null 2>&1
        run_script "" -- --root "$B" --allow-loop "$M"
        expect "512 GB drive with a 32 GB tail is refused" 1 "Phase 2 needs 64 GB"
    fi

    # Boot the same written stick twice in QEMU, with a legacy BIOS (SeaBIOS) and with UEFI (OVMF), using
    # real GRUB images made here from the host's GRUB with the production module list (plus serial, sleep
    # and halt for the test). Each GRUB must find partition 2 by prepper-boot.id and run its grub.cfg, which
    # prints a marker on the serial port. Proves write-tail.sh's MBR and core-image patching boots, and that
    # it does not break UEFI boot. A real kernel boot is phase2/vm-test.sh's job.
    boot_tools=1
    for t in grub-mkimage grub-mkstandalone qemu-system-x86_64 timeout; do command -v "$t" >/dev/null || boot_tools=0; done
    for f in /usr/lib/grub/i386-pc/boot.img /usr/lib/grub/x86_64-efi/linux.mod /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_VARS_4M.fd; do
        [ -f "$f" ] || boot_tools=0
    done
    if [ "$boot_tools" -eq 0 ]; then
        skip "GRUB boot tests in QEMU (install qemu-system-x86, ovmf, grub-pc-bin, grub-efi-amd64-bin)"
    elif M="$(new_loop 62000000000)"; then
        LOOPS+=("$M")
        R="$WORK/realbuild"
        make_build "$R"
        o="$R/phase2/out"
        modules="$(sed -n 's/^GRUB_MODULES="\(.*\)"$/\1/p' "$REPO/phase2/chroot-setup.sh")"
        # The embedded start-up file, as phase2/build-mint.sh writes it (its GRUB_EMBED='...' variable since the
        # incremental build; the old heredoc extraction gave an empty file and failed CI on claude-project).
        sed -n "/^GRUB_EMBED='/,/'\$/p" "$REPO/phase2/build-mint.sh" | sed "1s/^GRUB_EMBED='//; \$s/'\$//" > "$WORK/embed.cfg"
        cat > "$o/esp/boot/grub/grub.cfg" <<'EOF'
serial --unit=0 --speed=115200
terminal_output serial console
echo "INFO-PREPPER-GRUB-OK platform=$grub_platform"
sleep 2
halt
EOF
        # shellcheck disable=SC2086  # word list on purpose
        if [ -n "$modules" ] && grep -q 'search --no-floppy --set=root --file /prepper-boot.id' "$WORK/embed.cfg" \
           && grub-mkimage -O i386-pc -o "$o/bios/core.img" -c "$WORK/embed.cfg" -p /boot/grub biosdisk $modules serial sleep halt \
           && cp /usr/lib/grub/i386-pc/boot.img "$o/bios/boot.img" \
           && grub-mkstandalone -O x86_64-efi -o "$o/esp/EFI/BOOT/BOOTX64.EFI" --modules="$modules serial sleep halt" \
                --locales="" --fonts="" --themes="" "boot/grub/grub.cfg=$WORK/embed.cfg" >/dev/null 2>&1; then
            ok "real GRUB images made (i386-pc core $(stat -c %s "$o/bios/core.img") bytes)"
            make_drive "$M"
            run_script "$M" -- --root "$R" --allow-loop --yes "$M"
            expect "stick with real GRUB images is written" 0 "ALL OK. Phase 2 build"
            img="$(losetup -nO BACK-FILE "$M" | tr -d ' ')"
            boot_qemu() {  # boot_qemu bios|uefi LOG: 0 when GRUB printed its marker
                local fw=() pid
                if [ "$1" = uefi ]; then
                    cp /usr/share/OVMF/OVMF_VARS_4M.fd "$WORK/vars.fd"
                    fw=(-drive "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd"
                        -drive "if=pflash,format=raw,file=$WORK/vars.fd")
                fi
                : > "$2"
                timeout 300 qemu-system-x86_64 -machine q35 -m 512 "${fw[@]}" -nic none \
                    -device qemu-xhci -drive if=none,id=stick,format=raw,file="$img" \
                    -device usb-storage,drive=stick,removable=on -display none -serial file:"$2" -no-reboot 2>"$2.err" &
                pid=$!
                for _ in $(seq 1 300); do
                    grep -q 'INFO-PREPPER-GRUB-OK' "$2" 2>/dev/null && break
                    kill -0 "$pid" 2>/dev/null || break
                    sleep 1
                done
                kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
                OUT="$(tr -d '\r' < "$2" | tail -n 5)"
                grep -q 'INFO-PREPPER-GRUB-OK' "$2"
            }
            if boot_qemu bios "$WORK/serial-bios.log" && grep -q 'platform=pc' "$WORK/serial-bios.log"; then
                ok "legacy BIOS (SeaBIOS) starts GRUB from the stick and it reads partition 2's grub.cfg"
            else
                bad "legacy BIOS (SeaBIOS) starts GRUB from the stick"
            fi
            if boot_qemu uefi "$WORK/serial-uefi.log" && grep -q 'platform=efi' "$WORK/serial-uefi.log"; then
                ok "UEFI (OVMF) still starts GRUB from the same stick"
            else
                bad "UEFI (OVMF) still starts GRUB from the same stick"
            fi
            run_script "$M" -- --root "$R" --allow-loop --yes --replace --bios-boot-flag "$M"
            if boot_qemu bios "$WORK/serial-bios2.log" && boot_qemu uefi "$WORK/serial-uefi2.log"; then
                ok "with --bios-boot-flag both firmwares still start GRUB (QEMU's are not picky)"
            else
                bad "with --bios-boot-flag both firmwares still start GRUB"
            fi
        else
            OUT="modules '$modules'; embed: $(cat "$WORK/embed.cfg")"; bad "real GRUB images made"
        fi
    fi
fi

# Image mode and the drive (loop device) mode make the same tail: same partitions, same first sector code,
# same GRUB core image in partition 4 (root only: the drive mode needs a loop device).
if [ "$(id -u)" -eq 0 ] && [ -n "${IB:-}" ] && command -v losetup >/dev/null; then
    IMG2="$WORK/image-same.img"
    truncate -s 62000000000 "$IMG2"
    printf '%s\n' "$(readlink -f "$IMG2")" | bash "$MAKE_USB" --yes --image "$IMG2" >/dev/null 2>&1
    printf '%s\n' "$(readlink -f "$IMG2")" | bash "$SCRIPT" --root "$IB" --yes --image "$IMG2" >/dev/null 2>&1
    if LS="$(new_loop 62000000000)"; then
        LOOPS+=("$LS")
        make_drive "$LS"
        printf '%s\n' "$LS" | bash "$SCRIPT" --root "$IB" --yes --allow-loop "$LS" >/dev/null 2>&1
        layout() { sgdisk -p "$1" | awk '/^ +[0-9]+ / { print $1, $2, $3, $6, $7 }'; }
        OUT="$(diff <(layout "$IMG2") <(layout "$LS"))"
        check "--image and a drive get the same partitions" [ -z "$OUT" ]
        check "--image and a drive get the same first-sector code" cmp -s -n 440 "$IMG2" "$LS"
        p4="$(first_sector "$IMG2" 4)"
        check "--image and a drive get the same GRUB core image" \
            cmp -s -n 1048576 <(dd if="$IMG2" bs=512 skip="$p4" count=2048 status=none) "${LS}p4"
        # make-stick.py --container step 11 (docs/rootless-build.md 5b): the finished drive read in place
        # like an image, read-only; writing a drive through --image is refused.
        run_script "" -- --root "$IB" --check --image "$LS"
        expect "--check --image on a drive reads it in place" 0 "ALL OK: $LS has build test-build-1"
        check "--check --image on a drive: no piece folder next to the device" [ ! -e "$LS.tail.tmp" ]
        check "--check --image on a drive: piece folder in the output folder removed" [ ! -e "$IB/work/write-tail-$(basename "$LS").tail.tmp" ]
        run_script "$LS" -- --root "$IB" --yes --replace --image "$LS"
        expect "--image on a drive without --check is refused" 1 "takes a drive only with --check"
        OUT="$(bash "$REPO/phase2/builder/with-p1.sh" "$LS" true 2>&1)"; RC=$?
        expect "with-p1.sh mounts a drive only with --ro" 1 "only --ro"
        OUT="$(python3 "$REPO/usb/self_test.py" --image "$LS" "$IB" 2>&1)"; RC=$?
        if grep -q "PASS  Drive layout: GPT, info_partition, exFAT" <<<"$OUT"; then ok "self_test.py --image reads a drive's layout"
        else bad "self_test.py --image reads a drive's layout" "$OUT"; fi
    else
        skip "--image vs drive comparison (could not set up a loop device here)"
    fi
fi

printf '\n%d passed, %d failed, %d skipped\n' "$PASS" "$FAIL" "$SKIP"
[ "$FAIL" -eq 0 ]
