#!/usr/bin/env bash
# Tests for phase2/vm-test.sh --interactive and --image (the part make-stick.py --practice --boot uses).
#
#   bash tests/test_vm_test.sh
#
# Offline, no root, no real virtual machine: a fake qemu-system-x86_64 records its arguments and exits.
# A real boot of a real build is phase2/vm-test.sh's own job (phase2/README.md).

# Variables used only inside check's quoted conditions look unused to shellcheck.
# shellcheck disable=SC2034
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SCRIPT="$REPO/phase2/vm-test.sh"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
export XDG_CONFIG_HOME="$TMP/no-config"   # never your own saved make-stick.py settings
PASSED=0
FAILED=0

ok() { PASSED=$((PASSED + 1)); printf 'ok    %s\n' "$1"; }
bad() { FAILED=$((FAILED + 1)); printf 'FAIL  %s\n' "$1"; [ -z "${2:-}" ] || printf '%s\n' "$2" | sed 's/^/      /'; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }

# Fake QEMU: "-display help" lists FAKE_DISPLAYS (default gtk and sdl); a boot writes its arguments,
# one per line, to $CALLS and exits at once (as if the VM was shut down).
BIN="$TMP/bin"
mkdir -p "$BIN"
CALLS="$TMP/qemu-args"
cat >"$BIN/qemu-system-x86_64" <<'FAKE'
#!/usr/bin/env bash
if [ "$*" = "-display help" ]; then
    echo "Available display backend types:"; echo none
    for d in ${FAKE_DISPLAYS-gtk sdl}; do echo "$d"; done
    exit 0
fi
printf '%s\n' "$@" >"$CALLS"
# A SPICE boot: make the socket file, then run until killed (the viewer closing ends the VM).
for a in "$@"; do
    case "$a" in unix=on,addr=*) s=${a#unix=on,addr=}; : >"${s%%,*}"; exec sleep "${FAKE_RUN:-30}" ;; esac
done
# FAKE_MENU_AT=FILE@@OFFSET: keep the boot menu as the VM saw it (--wifi tests).
[ -z "${FAKE_MENU_AT:-}" ] || MTOOLS_SKIP_CHECK=1 mtype -i "$FAKE_MENU_AT" ::/boot/grub/grub.cfg >"$CALLS.menu"
FAKE
chmod +x "$BIN/qemu-system-x86_64"
: >"$TMP/OVMF_CODE.fd"; : >"$TMP/OVMF_VARS.fd"
# Fake remote-viewer (only on PATH in the SPICE tests): records its arguments and "closes the window".
VBIN="$TMP/vbin"
mkdir -p "$VBIN"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$@" >"$CALLS.viewer"\nexec sleep "${FAKE_VIEW:-0}"\n' >"$VBIN/remote-viewer"
chmod +x "$VBIN/remote-viewer"
IMG="$TMP/practice-usb64.img"
truncate -s 1M "$IMG"

# run [env assignments...] -- args...: runs vm-test.sh with the fakes, as this (non-root) user.
run() {
    local envs=()
    while [ "$1" != -- ]; do envs+=("$1"); shift; done
    shift
    rm -f "$CALLS" "$CALLS.viewer"
    OUT=$(env -u DISPLAY -u WAYLAND_DISPLAY PATH="$BIN:$PATH" CALLS="$CALLS" OVMF_CODE="$TMP/OVMF_CODE.fd" \
          OVMF_VARS="$TMP/OVMF_VARS.fd" TMPDIR="$TMP" "${envs[@]}" bash "$SCRIPT" "$@" 2>&1)
    RC=$?
    ARGS=$(cat "$CALLS" 2>/dev/null)
    VIEW=$(cat "$CALLS.viewer" 2>/dev/null)
}
has() { grep -qxF -- "$1" <<<"$ARGS"; }

run -- --image "$IMG" --interactive
check "--image needs no --root and no root" '[ "$RC" -eq 0 ]' "$OUT"
check "no desktop: VNC on 127.0.0.1 only" 'has -vnc && grep -qx "127.0.0.1:[0-9]*" <<<"$ARGS"' "$ARGS"
check "no desktop: says so and how to open VNC" \
    'grep -q "no desktop here" <<<"$OUT" && grep -q "vncviewer localhost:59" <<<"$OUT" && grep -q "ssh -L 59" <<<"$OUT"' "$OUT"
check "boots the image as a USB stick" "has 'if=none,id=stick,format=raw,file=$IMG' && has usb-storage,drive=stick,removable=on" "$ARGS"
check "UEFI firmware by default (one boot)" "has 'if=pflash,format=raw,readonly=on,file=$TMP/OVMF_CODE.fd'" "$ARGS"
check "mouse lines up (usb-tablet)" 'has usb-tablet' "$ARGS"
check "no network, as in a disaster" 'has -nic && has none' "$ARGS"
check "no screenshots in interactive mode" '! grep -q "screenshot\|shot-" <<<"$OUT"' "$OUT"
check "temp VM folder removed afterwards" '[ -z "$(ls -d "$TMP"/emergency-info-vm.* 2>/dev/null)" ]'

run DISPLAY=:9 -- --image "$IMG" --interactive --firmware bios
check "desktop: GTK window" '[ "$RC" -eq 0 ] && has gtk,zoom-to-fit=on && ! has -vnc' "$OUT$ARGS"
check "--firmware bios: SeaBIOS (no pflash)" '! grep -q pflash <<<"$ARGS"' "$ARGS"

# SPICE window: shared clipboard (DEV A1 2026-12-19).
run DISPLAY=:9 FAKE_DISPLAYS="spice-app gtk sdl" REMOTE_VIEWER="$VBIN/remote-viewer" -- --image "$IMG" --interactive
check "desktop with SPICE and remote-viewer: SPICE window by default" \
    '[ "$RC" -eq 0 ] && has -spice && ! has gtk,zoom-to-fit=on && ! has -vnc' "$OUT$ARGS"
check "SPICE on a unix socket only, no network port, no password prompt" \
    'grep -qx "unix=on,addr=.*/spice-uefi.sock,disable-ticketing=on" <<<"$ARGS" && ! grep -q "port=" <<<"$ARGS"' "$ARGS"
check "SPICE: clipboard channel for spice-vdagent" \
    'has virtio-serial-pci && has spicevmc,id=vdagent,name=vdagent && has virtserialport,chardev=vdagent,name=com.redhat.spice.0' "$ARGS"
check "SPICE: remote-viewer opens the same socket" \
    'grep -qx "spice+unix://.*/spice-uefi.sock" <<<"$VIEW" && grep -q "copy and paste work" <<<"$OUT"' "$VIEW$OUT"
start=$SECONDS
run DISPLAY=:9 FAKE_DISPLAYS="spice-app gtk" FAKE_RUN=60 REMOTE_VIEWER="$VBIN/remote-viewer" -- --image "$IMG" --interactive
check "SPICE: closing the window turns the VM off" '[ "$RC" -eq 0 ] && [ $((SECONDS - start)) -lt 20 ] && grep -q "The VM was closed" <<<"$OUT"' "$OUT"
start=$SECONDS
run DISPLAY=:9 FAKE_DISPLAYS="spice-app gtk" FAKE_RUN=1 FAKE_VIEW=60 REMOTE_VIEWER="$VBIN/remote-viewer" -- --image "$IMG" --interactive
check "SPICE: Shut down in the VM closes the window" '[ "$RC" -eq 0 ] && [ $((SECONDS - start)) -lt 20 ]' "$OUT"

run DISPLAY=:9 FAKE_DISPLAYS="spice-app gtk" REMOTE_VIEWER="$TMP/none/remote-viewer" -- --image "$IMG" --interactive
check "no remote-viewer: GTK window and says how to get the clipboard" \
    '[ "$RC" -eq 0 ] && has gtk,zoom-to-fit=on && ! has -spice && grep -q "apt install virt-viewer" <<<"$OUT"' "$OUT$ARGS"
run DISPLAY=:9 REMOTE_VIEWER="$VBIN/remote-viewer" -- --image "$IMG" --interactive
check "QEMU without SPICE: GTK window and says so" \
    '[ "$RC" -eq 0 ] && has gtk,zoom-to-fit=on && grep -q "no SPICE" <<<"$OUT"' "$OUT$ARGS"
run DISPLAY=:9 FAKE_DISPLAYS="spice-app gtk" REMOTE_VIEWER="$TMP/none/remote-viewer" -- --image "$IMG" --interactive --display spice
check "--display spice without remote-viewer is refused" '[ "$RC" -ne 0 ] && grep -q "apt install virt-viewer" <<<"$OUT" && [ -z "$ARGS" ]' "$OUT"
run DISPLAY=:9 REMOTE_VIEWER="$VBIN/remote-viewer" -- --image "$IMG" --interactive --display spice
check "--display spice with a QEMU without SPICE is refused" '[ "$RC" -ne 0 ] && grep -q "no SPICE" <<<"$OUT"' "$OUT"
run FAKE_DISPLAYS="spice-app gtk" REMOTE_VIEWER="$VBIN/remote-viewer" -- --image "$IMG" --interactive
check "no desktop: VNC even with SPICE there" '[ "$RC" -eq 0 ] && has -vnc && ! has -spice' "$OUT$ARGS"
check "spice-vdagent is in the build (packages-add.txt)" 'grep -q "^spice-vdagent " "$REPO/phase2/packages-add.txt"'

run DISPLAY=:9 FAKE_DISPLAYS=sdl -- --image "$IMG" --interactive
check "desktop, QEMU without GTK: SDL window" '[ "$RC" -eq 0 ] && has sdl' "$OUT$ARGS"

run DISPLAY=:9 FAKE_DISPLAYS= -- --image "$IMG" --interactive
check "desktop, QEMU without GTK or SDL: VNC" '[ "$RC" -eq 0 ] && has -vnc && grep -q "no GTK or SDL" <<<"$OUT"' "$OUT"

run DISPLAY=:9 -- --image "$IMG" --interactive --display vnc
check "--display vnc on a desktop" '[ "$RC" -eq 0 ] && has -vnc' "$OUT"

run -- --image "$IMG" --interactive --display gtk
check "--display gtk without a desktop is refused" '[ "$RC" -ne 0 ] && grep -q "try --display vnc" <<<"$OUT" && [ -z "$ARGS" ]' "$OUT"

run -- --image "$IMG" --display vnc
check "--display without --interactive is refused" '[ "$RC" -ne 0 ] && grep -q "goes with --interactive" <<<"$OUT"' "$OUT"

run -- --image "$TMP/missing.img" --interactive
check "missing image is refused" '[ "$RC" -ne 0 ] && grep -q "image not found" <<<"$OUT"' "$OUT"

for opt in "--content $TMP" "--debug" "--menu-wait 5" "--no-bios"; do
    # shellcheck disable=SC2086  # $opt is one or two words on purpose
    run -- --image "$IMG" --interactive $opt
    check "$opt does not go with --image" '[ "$RC" -ne 0 ] && grep -q "do not go with --image" <<<"$OUT"' "$OUT"
done

# --wifi on an image: a tiny GPT image whose partition 2 (prepper_boot, FAT) holds a boot menu.
if command -v sgdisk >/dev/null && command -v mkfs.vfat >/dev/null && command -v mcopy >/dev/null; then
    W="$TMP/wifi.img"
    truncate -s 40M "$W"
    sgdisk -n 1:2048:+8M -c 1:info_partition -n 2:0:+16M -t 2:EF00 -c 2:prepper_boot "$W" >/dev/null
    first=$(sgdisk -i 2 "$W" | sed -n 's/^First sector: \([0-9]*\).*/\1/p')
    dd if=/dev/zero of="$TMP/p2.fat" bs=1M count=16 status=none
    mkfs.vfat "$TMP/p2.fat" >/dev/null
    printf 'set timeout=3\nmenuentry a {\n    linux /casper/vmlinuz boot=casper quiet splash ---\n}\nmenuentry b {\n    linux /casper/vmlinuz boot=casper quiet splash nomodeset ---\n}\n' >"$TMP/grub.cfg"
    MTOOLS_SKIP_CHECK=1 mmd -i "$TMP/p2.fat" ::/boot ::/boot/grub
    MTOOLS_SKIP_CHECK=1 mcopy -i "$TMP/p2.fat" "$TMP/grub.cfg" ::/boot/grub/grub.cfg
    dd if="$TMP/p2.fat" of="$W" bs=512 seek="$first" conv=notrunc status=none
    menu() { MTOOLS_SKIP_CHECK=1 mtype -i "$W@@$((first * 512))" ::/boot/grub/grub.cfg; }
    seen() { cat "$CALLS.menu" 2>/dev/null; }
    run FAKE_MENU_AT="$W@@$((first * 512))" -- --image "$W" --interactive --wifi
    check "--wifi: while the VM runs, every boot entry loads mac80211_hwsim" \
        '[ "$RC" -eq 0 ] && [ "$(seen | grep -c "quiet splash.* modules-load=mac80211_hwsim ---$")" -eq 2 ]' "$OUT$(seen)"
    check "--wifi: taken out of the image again when the VM is closed (DEV's stick 2026-12-17)" \
        '! menu | grep -q mac80211_hwsim && [ "$(menu | grep -c "quiet splash ---$")" -eq 1 ] && grep -q "taken out of the boot menu" <<<"$OUT"' "$OUT$(menu)"
    # An image left with the pretend chip by an older vm-test.sh: --wifi adds it once, --remove-wifi clears it.
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "$W@@$((first * 512))" - ::/boot/grub/grub.cfg \
        < <(sed 's/ ---$/ modules-load=mac80211_hwsim ---/' "$TMP/grub.cfg")
    rm -f "$CALLS.menu"
    run FAKE_MENU_AT="$W@@$((first * 512))" -- --image "$W" --interactive --wifi
    check "--wifi on an image that already has it adds it once" '[ "$RC" -eq 0 ] && [ "$(seen | grep -o mac80211_hwsim | wc -l)" -eq 2 ]' "$(seen)"
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "$W@@$((first * 512))" - ::/boot/grub/grub.cfg \
        < <(sed 's/ ---$/ modules-load=mac80211_hwsim ---/' "$TMP/grub.cfg")
    run -- --image "$W" --remove-wifi
    check "--remove-wifi: pretend chip gone, nothing booted" \
        '[ "$RC" -eq 0 ] && ! menu | grep -q mac80211_hwsim && [ -z "$ARGS" ] && cmp -s <(menu) "$TMP/grub.cfg"' "$OUT$(menu)"
    run -- --image "$W" --remove-wifi
    check "--remove-wifi on a clean image changes nothing" '[ "$RC" -eq 0 ] && cmp -s <(menu) "$TMP/grub.cfg"' "$OUT"
    run -- --remove-wifi
    check "--remove-wifi needs --image" '[ "$RC" -ne 0 ] && grep -q "goes with --image" <<<"$OUT"' "$OUT"
    run -- --image "$IMG" --interactive --wifi
    check "--wifi refuses an image that is not a finished stick" \
        '[ "$RC" -ne 0 ] && grep -q "no prepper_boot partition 2" <<<"$OUT" && [ -z "$ARGS" ]' "$OUT"
else
    printf 'skip  --wifi tests (need gdisk, dosfstools, mtools)\n'
fi

run -- --interactive
check "no --root and no --image is refused" '[ "$RC" -ne 0 ] && grep -q "give your build folder" <<<"$OUT"' "$OUT"

# Saved settings (phase2/config.sh, DEV A1 2026-12-10).
mkdir -p "$TMP/cfg/emergency-info"
printf 'INFO_PREPPER_ROOT=%s\nINFO_PREPPER_OUT=%s\n' "$TMP/saved" "$TMP/savedout" >"$TMP/cfg/emergency-info/config"
run XDG_CONFIG_HOME="$TMP/cfg" -- --interactive
check "config: a saved build folder is enough" '! grep -q "give your build folder" <<<"$OUT"' "$OUT"
if [ "$(id -u)" -eq 0 ]; then
    run XDG_CONFIG_HOME="$TMP/cfg" -- --no-boot
    check "config: saved folders used and named" \
        'grep -q "Build folder in use (INFO_PREPPER_ROOT): $TMP/saved   (from $TMP/cfg/emergency-info/config)" <<<"$OUT" && grep -q "no build in $TMP/savedout/phase2/out" <<<"$OUT"' "$OUT"
fi
run XDG_CONFIG_HOME="$TMP/cfg" -- --image "$IMG" --interactive
check "config: --image does not say a build folder" '[ "$RC" -eq 0 ] && ! grep -q "Build folder in use" <<<"$OUT"' "$OUT"

run -- --help
check "help lists --out" 'grep -q -- "--out DIR" <<<"$OUT"' "$OUT"
check "image and screenshots go to the --out folder" 'grep -q "VM=\"\$OUT_ROOT/phase2/vm\"" "$SCRIPT" && grep -q -- "--out \"\$OUT_ROOT\"" "$SCRIPT"'
if [ "$(id -u)" -eq 0 ]; then
    run -- --root "$TMP/r" --out "$TMP/o" --no-boot
    check "--out: the build is looked for in the output folder" '[ "$RC" -ne 0 ] && grep -q "no build in $TMP/o/phase2/out" <<<"$OUT"' "$OUT"
fi

if [ "$(id -u)" -ne 0 ]; then
    run -- --root "$TMP" --interactive
    check "making an image still needs root" '[ "$RC" -ne 0 ] && grep -q "run with sudo" <<<"$OUT"' "$OUT"
fi

printf '\n%d passed, %d failed\n' "$PASSED" "$FAILED"
[ "$FAILED" -eq 0 ]
