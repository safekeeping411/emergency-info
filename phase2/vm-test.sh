#!/usr/bin/env bash
# vm-test.sh: boot a phase2/build-mint.sh build in a virtual machine. Never touches a real disk.
#
# Makes a sparse disk image file and turns it into a finished stick with the real scripts: usb/make-usb.sh
# (partition 1 exFAT info_partition, label EMERGENCY), a little sample content, then phase2/write-tail.sh
# (partitions 2, 3 and 4 from <root>/phase2/out/, and the legacy BIOS start-up code). Then starts it in QEMU
# as a USB stick, with UEFI firmware (OVMF) and with a legacy BIOS (SeaBIOS), and saves screenshots.
# --interactive opens the virtual machine in a window instead (or a VNC screen on a computer without a
# desktop), to look at and use the laptop's screen as on a real laptop. The window is a SPICE window
# (remote-viewer) where that is installed, so copy and paste work between the VM and your desktop. --image boots an image that is
# already a finished stick (make-stick.py --practice --boot uses it); that needs no root.
#
# Needs root (loop device), and:
#   sudo apt install qemu-system-x86 ovmf gdisk exfatprogs dosfstools e2fsprogs mtools rsync
# and for copy and paste with --interactive: sudo apt install virt-viewer
# Much faster where /dev/kvm exists (a normal Linux workstation); without it a boot takes many minutes.
# Run "vm-test.sh --help".

set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ROOT="${INFO_PREPPER_ROOT:-}"
OUT_ROOT="${INFO_PREPPER_OUT:-}"   # --out: build output folder (default: --root); the image goes there too
ROOT_SRC=INFO_PREPPER_ROOT          # where each folder came from, for the "in use" lines
OUT_SRC=INFO_PREPPER_OUT
# shellcheck source=phase2/config.sh
. "$REPO/phase2/config.sh"         # last fallback: make-stick.py's saved settings
SIZE_GB=64            # a "64 GB" stick, so the 8 GB usb64 tail: the tightest fit
FIRMWARE=""           # uefi, bios or both (one boot after the other); default both, uefi with --interactive
GB=1000000000
TAIL_ARGS=()          # --no-bios for write-tail.sh
WAIT=600              # seconds to let the VM run before the last screenshot
SHOTS=6               # screenshots taken during WAIT
CONTENT=""
MENU_WAIT=""          # --menu-wait: boot menu timeout in the image (to photograph the menu)
EARLY=0               # --early: extra screenshots every EARLY_STEP seconds for the first EARLY seconds
EARLY_STEP=5
BOOT=1
DEBUG=0
INTERACTIVE=0         # --interactive: a window or VNC screen you can use, until the VM is closed
DISPLAY_MODE=auto     # --display: auto, spice, gtk, sdl or vnc
WIFI=0                # --wifi: a pretend WiFi chip in the VM, so the hotspot and phone strip come up
REMOVE_WIFI=0         # --remove-wifi: only take the pretend WiFi chip out of --image's boot menu
IMAGE=""              # --image: boot this finished stick image instead of making one
VNC_HOST=127.0.0.1
MEM_MB=4096
OVMF_CODE=${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.fd}   # environment: tests only
OVMF_VARS=${OVMF_VARS:-/usr/share/OVMF/OVMF_VARS_4M.fd}
REMOTE_VIEWER=${REMOTE_VIEWER:-remote-viewer}   # the SPICE window (apt virt-viewer); environment: tests only

usage() {
    cat <<'EOF'
Usage: sudo phase2/vm-test.sh --root DIR [options]
       phase2/vm-test.sh --image FILE --interactive [--firmware F] [--display D]

Boots DIR/phase2/out/ (from build-mint.sh) in a QEMU virtual machine, with UEFI and then with a
legacy BIOS, from a sparse disk image file DIR/phase2/vm/drive.img made into a finished stick by
usb/make-usb.sh and phase2/write-tail.sh. Screenshots go to DIR/phase2/vm/. Never touches a real disk.

Options:
  --root DIR       Your build folder (as for build-mint.sh, or set INFO_PREPPER_ROOT).
  --out DIR        Output folder, if build-mint.sh was given one (or set INFO_PREPPER_OUT): the
                   build is read from DIR/phase2/out/, and the image and screenshots go to
                   DIR/phase2/vm/ (instead of the --root folder's).
                   Without --root/--out or their variables, the folders make-stick.py saved in
                   ~/.config/emergency-info/config are used (under sudo: your own user's file).
  --size GB        Size of the pretend stick (default 64, which keeps the 8 GB usb64 tail).
  --firmware F     uefi, bios or both (default both: UEFI first, then legacy BIOS; with
                   --interactive the default is uefi).
  --no-bios        Write the stick UEFI only (write-tail.sh --no-bios); implies --firmware uefi.
  --content DIR    Copy this folder into info_partition (for example a small staging folder;
                   symlinks are followed). Default: a tiny sample with START-HERE.pdf.
  --wait SECONDS   How long the VM runs before the last screenshot (default 600).
  --menu-wait S    Keep the boot menu up S seconds instead of 3 (this image only), so a
                   screenshot can catch it.
  --early S        Also take a screenshot every 5 seconds for the first S seconds (boot menu,
                   boot splash).
  --no-boot        Only make the disk image.
  --interactive    Open the virtual machine so you can see and use it (mouse and keyboard) as on a
                   real laptop, until you close it (Shut down on its desktop, or close the window).
                   No screenshots. Opens a window where there is a desktop, else a VNC screen.
  --display D      With --interactive: auto (default: a window when DISPLAY or WAYLAND_DISPLAY is
                   set, else VNC), spice, gtk, sdl or vnc. auto picks spice when remote-viewer
                   (sudo apt install virt-viewer) and a QEMU with SPICE are there, else gtk, else
                   sdl. Only spice shares the clipboard: copy text (or a picture) in the VM and
                   paste it on your desktop, or the other way; a file dragged onto the window goes
                   into the VM's Downloads folder (DEV A1 2026-12-19). Needs spice-vdagent in the
                   build (phase2/packages-add.txt). Closing the SPICE window turns the VM off.
                   VNC listens on this computer only (127.0.0.1,
                   port 5900 or the next free one); from another computer use an SSH tunnel.
  --wifi           Give the VM a pretend WiFi chip (Linux's mac80211_hwsim), so the Phase 3 hotspot
                   starts and the home page shows the phone strip, as on a laptop with WiFi. No
                   phone can join it. Adds modules-load=mac80211_hwsim to the image's boot menu (the
                   test image only; with --image it changes FILE, which must be writable, and takes
                   it out again when the VM is closed, so a stick written from FILE never loads the
                   pretend chip: on a real laptop the hotspot went to it, DEV 2026-12-17).
  --remove-wifi    With --image: only take a pretend WiFi chip (from an older --wifi run) out of
                   FILE's boot menu, then stop. usb/archive_image.py asks for this.
  --image FILE     Boot FILE, a disk image that is already a finished stick (for example the
                   practice image of make-stick.py), instead of making one. No --root and no root
                   needed (run it as yourself, so the window opens on your desktop).
  --debug          Boot with messages on the serial port (DIR/phase2/vm/serial-*.log) instead of
                   the splash screen, to see which service failed.
  -h, --help       Show this help.
EOF
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
note() { printf '%s\n' "$*"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --root) ROOT="${2:?}"; ROOT_SRC=--root; shift 2 ;;
        --out) OUT_ROOT="${2:?}"; OUT_SRC=--out; shift 2 ;;
        --size) SIZE_GB="${2:?}"; shift 2 ;;
        --firmware) FIRMWARE="${2:?}"; shift 2 ;;
        --no-bios) TAIL_ARGS=(--no-bios); FIRMWARE=uefi; shift ;;
        --content) CONTENT="${2:?}"; shift 2 ;;
        --wait) WAIT="${2:?}"; shift 2 ;;
        --menu-wait) MENU_WAIT="${2:?}"; shift 2 ;;
        --early) EARLY="${2:?}"; shift 2 ;;
        --no-boot) BOOT=0; shift ;;
        --debug) DEBUG=1; shift ;;
        --interactive) INTERACTIVE=1; shift ;;
        --display) DISPLAY_MODE="${2:?}"; shift 2 ;;
        --image) IMAGE="${2:?}"; shift 2 ;;
        --wifi) WIFI=1; shift ;;
        --remove-wifi) REMOVE_WIFI=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown argument: $1" ;;
    esac
done
case "$DISPLAY_MODE" in auto|spice|gtk|sdl|vnc) ;; *) die "--display must be auto, spice, gtk, sdl or vnc" ;; esac
[ "$DISPLAY_MODE" = auto ] || [ "$INTERACTIVE" -eq 1 ] || die "--display goes with --interactive"
[ "$REMOVE_WIFI" -eq 0 ] || [ -n "$IMAGE" ] || die "--remove-wifi goes with --image FILE"
[ "$REMOVE_WIFI" -eq 0 ] || [ "$WIFI" -eq 0 ] || die "--remove-wifi and --wifi do not go together"
if [ -n "$IMAGE" ]; then
    # Only the boot part: the image is already a finished stick.
    [ -f "$IMAGE" ] || die "image not found: $IMAGE"
    [ -r "$IMAGE" ] || die "cannot read $IMAGE (run as the user who owns it, or with sudo)"
    [ "$BOOT" -eq 1 ] || die "--no-boot does nothing with --image"
    [ "${#TAIL_ARGS[@]}" -eq 0 ] && [ -z "$CONTENT" ] && [ -z "$MENU_WAIT" ] && [ "$DEBUG" -eq 0 ] \
        || die "--no-bios, --content, --menu-wait and --debug change the image it makes; they do not go with --image"
fi
[ -n "$IMAGE" ] || info_prepper_pick_folders   # --image needs no build folder
[ -n "$ROOT" ] || [ -n "$IMAGE" ] || die "give your build folder with --root DIR (or set INFO_PREPPER_ROOT, or save it in $(info_prepper_config_file) by running make-stick.py once)"
[[ "$SIZE_GB" =~ ^[0-9]+$ ]] && [ "$SIZE_GB" -ge 64 ] || die "--size must be a whole number of GB, at least 64 (as usb/make-usb.sh)"
[ -n "$FIRMWARE" ] || { [ "$INTERACTIVE" -eq 1 ] && FIRMWARE=uefi || FIRMWARE=both; }
case "$FIRMWARE" in uefi|bios|both) ;; *) die "--firmware must be uefi, bios or both" ;; esac
[[ "$WAIT" =~ ^[0-9]+$ ]] || die "--wait must be a number of seconds"
[ -z "$MENU_WAIT" ] || [[ "$MENU_WAIT" =~ ^[0-9]+$ ]] || die "--menu-wait must be a number of seconds"
[[ "$EARLY" =~ ^[0-9]+$ ]] || die "--early must be a number of seconds"
[ -z "$CONTENT" ] || [ -d "$CONTENT" ] || die "content folder not found: $CONTENT"
[ "$BOOT" -eq 0 ] || [ "$REMOVE_WIFI" -eq 1 ] || command -v qemu-system-x86_64 >/dev/null || die "missing qemu-system-x86_64 (apt install qemu-system-x86)"
[ "$BOOT" -eq 0 ] || [ "$REMOVE_WIFI" -eq 1 ] || [ "$FIRMWARE" = bios ] || [ -f "$OVMF_CODE" ] || die "missing UEFI firmware $OVMF_CODE (apt install ovmf)"

# The window or VNC screen for --interactive. With a desktop: a SPICE window (shared clipboard) when
# this QEMU has SPICE (it lists the spice-app display) and remote-viewer is installed, else GTK, else
# SDL. Without a desktop (DISPLAY, WAYLAND_DISPLAY), or with a QEMU built without any window, it is
# VNC. Prints what it chose.
pick_display() {
    local have spice=0
    have=$(qemu-system-x86_64 -display help 2>/dev/null || true)
    grep -qx spice-app <<<"$have" && command -v "$REMOTE_VIEWER" >/dev/null && spice=1
    if [ "$DISPLAY_MODE" = auto ]; then
        if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
            if [ "$spice" -eq 0 ]; then
                if grep -qx spice-app <<<"$have"; then
                    note "    (no remote-viewer, so no shared clipboard: sudo apt install virt-viewer)"
                else
                    note "    (this QEMU has no SPICE, so no shared clipboard)"
                fi
            fi
            if [ "$spice" -eq 1 ]; then DISPLAY_MODE=spice
            elif grep -qx gtk <<<"$have"; then DISPLAY_MODE=gtk
            elif grep -qx sdl <<<"$have"; then DISPLAY_MODE=sdl
            else note "    (this QEMU has no GTK or SDL window; using VNC)"; DISPLAY_MODE=vnc
            fi
        else
            note "    (no desktop here: DISPLAY and WAYLAND_DISPLAY are not set; using VNC)"
            DISPLAY_MODE=vnc
        fi
    elif [ "$DISPLAY_MODE" = spice ]; then
        grep -qx spice-app <<<"$have" || die "this QEMU has no SPICE; try --display gtk"
        command -v "$REMOTE_VIEWER" >/dev/null || die "missing remote-viewer (sudo apt install virt-viewer)"
        [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || die "no desktop here (DISPLAY is not set); try --display vnc"
    elif [ "$DISPLAY_MODE" != vnc ]; then
        grep -qx "$DISPLAY_MODE" <<<"$have" || die "this QEMU cannot open a $DISPLAY_MODE window; try --display vnc"
        [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || die "no desktop here (DISPLAY is not set); try --display vnc"
    fi
}

# The pretend WiFi chip: every "linux ..." line of the boot menu loads mac80211_hwsim (once).
wifi_cfg() {
    grep -q mac80211_hwsim "$1" || sed -i 's/^\([[:space:]]*linux .*\) ---$/\1 modules-load=mac80211_hwsim ---/' "$1"
}

# The image's boot menu (partition 2, prepper_boot, FAT32), read and written with mtools at its byte
# offset, so no loop device and no root are needed. Sets BOOT_AT ("FILE@@OFFSET").
image_boot_at() {
    local p2 first tool
    for tool in sgdisk mcopy; do command -v "$tool" >/dev/null || die "--wifi needs $tool (apt install gdisk mtools)"; done
    p2=$(sgdisk -i 2 "$IMG" 2>/dev/null)
    grep -q "Partition name: 'prepper_boot'" <<<"$p2" || die "$IMG has no prepper_boot partition 2 (not a finished stick?)"
    first=$(sed -n 's/^First sector: \([0-9]*\).*/\1/p' <<<"$p2")
    BOOT_AT="$IMG@@$((first * 512))"
}

# Take the pretend WiFi chip back out of the image's boot menu (after the VM, and --remove-wifi).
unwifi_image() {
    local cfg="$VM/grub-unwifi.cfg"
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "$BOOT_AT" ::/boot/grub/grub.cfg "$cfg" 2>/dev/null || return 1
    grep -q mac80211_hwsim "$cfg" || return 0
    sed -i 's/ modules-load=mac80211_hwsim//g' "$cfg"
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "$BOOT_AT" "$cfg" ::/boot/grub/grub.cfg 2>/dev/null || return 1
    note "    pretend WiFi chip taken out of the boot menu in $IMG again"
}

# First free VNC display number (port 5900 + N) on VNC_HOST.
free_vnc() {
    local n
    for n in $(seq 0 20); do
        if ! python3 -c 'import socket, sys
s = socket.socket()
try:
    s.bind((sys.argv[1], int(sys.argv[2])))
except OSError:
    sys.exit(1)' "$VNC_HOST" $((5900 + n)); then continue; fi
        echo "$n"; return 0
    done
    die "no free VNC port between 5900 and 5920"
}

if [ -n "$IMAGE" ]; then
    IMG=$(cd "$(dirname "$IMAGE")" && pwd)/$(basename "$IMAGE")
    VM=$(mktemp -d "${TMPDIR:-/tmp}/emergency-info-vm.XXXXXX")   # firmware settings, monitor socket, logs
    trap 'rm -rf "$VM"' EXIT
else
    [ "$(id -u)" -eq 0 ] || die "run with sudo (it uses a loop device for the image file)"
    [ -n "$OUT_ROOT" ] || { OUT_ROOT="$ROOT"; OUT_SRC="the build folder"; }
    info_prepper_say_folders
    OUT="$OUT_ROOT/phase2/out"
    [ -f "$OUT/esp/EFI/BOOT/BOOTX64.EFI" ] && [ -f "$OUT/live/casper/filesystem.squashfs" ] \
        || die "no build in $OUT; run phase2/build-mint.sh first"
    for tool in sgdisk mkfs.exfat mkfs.vfat mkfs.ext4 mcopy losetup rsync truncate; do
        command -v "$tool" >/dev/null || die "missing tool: $tool"
    done
    VM="$OUT_ROOT/phase2/vm"
    IMG="$VM/drive.img"
    MNT="$VM/mnt"
    mkdir -p "$VM" "$MNT"
    LOOP=""
    cleanup() {
        mountpoint -q "$MNT" && umount "$MNT"
        [ -z "$LOOP" ] || losetup -d "$LOOP" 2>/dev/null || true
    }
    trap cleanup EXIT
fi
[ "$INTERACTIVE" -eq 0 ] || pick_display

if [ -n "$IMAGE" ] && [ "$REMOVE_WIFI" -eq 1 ]; then
    [ -w "$IMG" ] || die "--remove-wifi changes the image's boot menu, but $IMG is not writable"
    image_boot_at
    unwifi_image || die "cannot read or write the boot menu in $IMG"
    note "No pretend WiFi chip in the boot menu of $IMG."
    exit 0
fi

if [ -n "$IMAGE" ] && [ "$WIFI" -eq 1 ]; then
    [ -w "$IMG" ] || die "--wifi changes the image's boot menu, but $IMG is not writable"
    image_boot_at
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "$BOOT_AT" ::/boot/grub/grub.cfg "$VM/grub-test.cfg" \
        || die "cannot read the boot menu from $IMG"
    wifi_cfg "$VM/grub-test.cfg"
    # Taken out again however the script ends, so the image never reaches a stick with the pretend chip.
    trap 'unwifi_image || echo "WARNING: could not take the pretend WiFi chip out of $IMG; run: bash $0 --image $IMG --remove-wifi" >&2; rm -rf "$VM"' EXIT
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "$BOOT_AT" "$VM/grub-test.cfg" ::/boot/grub/grub.cfg \
        || die "cannot write the boot menu into $IMG"
    note "    pretend WiFi chip: modules-load=mac80211_hwsim added to the boot menu in $IMG (until the VM is closed)"
fi

if [ -z "$IMAGE" ]; then

# ---- disk image --------------------------------------------------------------------------------
# Made with the real scripts, as on a real stick: usb/make-usb.sh (partition 1), then the content, then
# phase2/write-tail.sh (partitions 2, 3, 4 and the legacy BIOS start-up code in the first sector).

note "==> Disk image $IMG (${SIZE_GB} GB sparse)"
rm -f "$IMG"
truncate -s $(( SIZE_GB * GB )) "$IMG"
LOOP=$(losetup --find --show --partscan "$IMG")
printf '%s\n' "$LOOP" | bash "$REPO/usb/make-usb.sh" --allow-loop --yes "$LOOP" > "$VM/make-usb.log" 2>&1 \
    || die "usb/make-usb.sh failed; see $VM/make-usb.log"
p1="${LOOP}p1"
if [ ! -b "$p1" ]; then   # containers without udev: make the device node from /sys
    sysdev="/sys/class/block/$(basename "$LOOP")p1/dev"
    [ -r "$sysdev" ] && mknod "$p1" b "$(cut -d: -f1 "$sysdev")" "$(cut -d: -f2 "$sysdev")"
fi
[ -b "$p1" ] || die "$p1 did not appear"

# The kernel's exFAT driver, or exfat-fuse where the kernel has none (some containers).
mount -t exfat "$p1" "$MNT" 2>/dev/null || mount.exfat-fuse "$p1" "$MNT" \
    || die "cannot mount exFAT (apt install exfat-fuse)"
if [ -n "$CONTENT" ]; then
    rsync -rtL --modify-window=1 "$CONTENT"/ "$MNT"/
else
    mkdir -p "$MNT"/{00-apps,01-medical,02-maps,03-repair,04-food,05-wikipedia}
    cp "$REPO/usb/start-here/START-HERE.pdf" "$MNT/START-HERE.pdf"
    cp "$REPO/usb/start-here/START-HERE.pdf" "$MNT/01-medical/Sample first aid guide.pdf"
    mkdir -p "$MNT/04-food/canning"
    cp "$REPO/usb/start-here/START-HERE.pdf" "$MNT/04-food/canning/Sample canning guide.pdf"
fi
umount "$MNT"
note "    partition 1 info_partition (exFAT EMERGENCY) made by usb/make-usb.sh ($VM/make-usb.log)"

printf '%s\n' "$LOOP" | bash "$REPO/phase2/write-tail.sh" --root "$ROOT" --out "$OUT_ROOT" --allow-loop --yes "${TAIL_ARGS[@]}" "$LOOP" \
    > "$VM/write-tail.log" 2>&1 || die "phase2/write-tail.sh failed; see $VM/write-tail.log"
note "    partitions 2, 3$([ "${#TAIL_ARGS[@]}" -eq 0 ] && echo ", 4 and the first sector's start-up code") written by phase2/write-tail.sh ($VM/write-tail.log)"
if [ "$DEBUG" -eq 1 ] || [ -n "$MENU_WAIT" ] || [ "$WIFI" -eq 1 ]; then
    cp "$OUT/esp/boot/grub/grub.cfg" "$VM/grub-test.cfg"
    [ "$WIFI" -eq 0 ] || wifi_cfg "$VM/grub-test.cfg"
    [ "$DEBUG" -eq 0 ] || sed -i 's/quiet splash/console=tty0 console=ttyS0,115200 systemd.show_status=1 systemd.journald.forward_to_console=1/' \
        "$VM/grub-test.cfg"
    [ -z "$MENU_WAIT" ] || sed -i "s/^set timeout=.*/set timeout=$MENU_WAIT/" "$VM/grub-test.cfg"
    MTOOLS_SKIP_CHECK=1 mcopy -o -i "${LOOP}p2" "$VM/grub-test.cfg" ::/boot/grub/grub.cfg 2>/dev/null
fi
sync
losetup -d "$LOOP"; LOOP=""
[ "$BOOT" -eq 1 ] || exit 0
fi   # [ -z "$IMAGE" ]

# ---- boot --------------------------------------------------------------------------------------

boot_vm() {  # boot_vm uefi|bios: boot the image once, screenshots shot-<firmware>-*.png
    local fw="$1" firmware=() accel mon qemu_pid viewer_pid step_s i t elapsed times shot display=() n spice
    if [ "$fw" = uefi ]; then
        note "==> Booting in QEMU with UEFI (OVMF), as a USB stick$([ "$INTERACTIVE" -eq 1 ] || echo "; screenshots in $VM/")"
        cp "$OVMF_VARS" "$VM/OVMF_VARS.fd"
        firmware=(-drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE"
                  -drive "if=pflash,format=raw,file=$VM/OVMF_VARS.fd")
    else
        note "==> Booting in QEMU with a legacy BIOS (SeaBIOS), as a USB stick$([ "$INTERACTIVE" -eq 1 ] || echo "; screenshots in $VM/")"
    fi
    accel=(-accel "tcg,thread=multi")
    if [ -w /dev/kvm ]; then
        accel=(-accel kvm -cpu host)
    elif [ "$INTERACTIVE" -eq 1 ]; then
        note "    No /dev/kvm access: the VM runs MUCH slower (4 to 10 minutes to the home page). On a normal"
        note "    Linux computer: sudo usermod -aG kvm \$USER, then log out and in again."
    fi
    display=(-display none)
    if [ "$INTERACTIVE" -eq 1 ]; then
        case "$DISPLAY_MODE" in
            spice)
                # SPICE on a socket only this user can open (no network port), plus the channel that
                # spice-vdagent in the VM uses for the clipboard and for files dragged onto the window.
                spice="$VM/spice-$fw.sock"; rm -f "$spice"
                display=(-display none -spice "unix=on,addr=$spice,disable-ticketing=on"
                         -device virtio-serial-pci -chardev "spicevmc,id=vdagent,name=vdagent"
                         -device "virtserialport,chardev=vdagent,name=com.redhat.spice.0")
                note "    SPICE window (remote-viewer): copy and paste work between the VM and your desktop;"
                note "    drag a file onto the window to put it in the VM's Downloads folder." ;;
            gtk) display=(-display "gtk,zoom-to-fit=on") ;;
            sdl) display=(-display sdl) ;;
            vnc) n=$(free_vnc); display=(-display none -vnc "$VNC_HOST:$n")
                 note "    VNC screen on $VNC_HOST port $((5900 + n)). Open it with a VNC viewer on this computer:"
                 note "        vncviewer localhost:$((5900 + n))      (sudo apt install tigervnc-viewer)"
                 note "    From another computer: ssh -L $((5900 + n)):localhost:$((5900 + n)) $(id -un)@$(hostname), then"
                 note "    open localhost:$((5900 + n)) in a VNC viewer there." ;;
        esac
        note "    Mouse and keyboard work inside the VM. Close it with Shut down on its desktop (or close the"
        note "    window, or Ctrl+C here)."
    fi
    mon="$VM/monitor-$fw.sock"
    rm -f "$mon" "$VM"/shot-"$fw"-*.ppm "$VM"/shot-"$fw"-*.png "$VM/serial-$fw.log"
    qemu-system-x86_64 -machine q35 "${accel[@]}" -m "$MEM_MB" -smp "$(nproc)" "${firmware[@]}" \
        -device qemu-xhci -drive if=none,id=stick,format=raw,file="$IMG" \
        -device usb-storage,drive=stick,removable=on -device usb-tablet -nic none \
        -vga std "${display[@]}" -serial file:"$VM/serial-$fw.log" \
        -monitor unix:"$mon",server,nowait -no-reboot &
    qemu_pid=$!
    if [ "$INTERACTIVE" -eq 1 ] && [ "$DISPLAY_MODE" = spice ]; then
        for ((i = 0; i < 300; i++)); do   # up to 30 s for QEMU to open the socket
            [ -e "$spice" ] || ! kill -0 "$qemu_pid" 2>/dev/null && break
            sleep 0.1
        done
        if [ -e "$spice" ]; then
            "$REMOTE_VIEWER" --title "Emergency info VM ($fw)" "spice+unix://$spice" &
            viewer_pid=$!
            # Whichever ends first ends the other: closing the window turns the VM off (as the GTK
            # window does), and Shut down in the VM closes the window.
            while kill -0 "$qemu_pid" 2>/dev/null && kill -0 "$viewer_pid" 2>/dev/null; do sleep 1; done
            kill "$qemu_pid" "$viewer_pid" 2>/dev/null || true
            wait "$viewer_pid" 2>/dev/null || true
        else
            note "    QEMU did not open the SPICE socket $spice"
        fi
    fi
    if [ "$INTERACTIVE" -eq 1 ]; then
        wait "$qemu_pid" || true
        note "    The VM was closed."
        return 0
    fi
    step_s=$(( WAIT / SHOTS )); [ "$step_s" -ge 1 ] || step_s=1
    # Seconds after start for each screenshot: every EARLY_STEP s up to --early, then every WAIT/SHOTS s.
    times=()
    for ((t = EARLY_STEP; t <= EARLY; t += EARLY_STEP)); do times+=("$t"); done
    for i in $(seq "$SHOTS"); do t=$(( i * step_s )); [ "$t" -le "$EARLY" ] || times+=("$t"); done
    elapsed=0
    i=0
    for t in "${times[@]}"; do
        i=$((i + 1))
        sleep $(( t - elapsed )); elapsed=$t
        kill -0 "$qemu_pid" 2>/dev/null || { note "    the VM stopped"; break; }
        shot="$VM/shot-$fw-$(printf %02d "$i")-$(printf %04d "$t")s.ppm"
        printf 'screendump %s\n' "$shot" | python3 -c '
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall(sys.stdin.buffer.read()); time.sleep(1)' "$mon"
        if command -v pnmtopng >/dev/null && [ -f "$shot" ]; then pnmtopng "$shot" > "${shot%.ppm}.png" && rm -f "$shot"; fi
        note "    $(ls "${shot%.ppm}".* 2>/dev/null | head -n1)"
    done
    kill "$qemu_pid" 2>/dev/null || true
    wait "$qemu_pid" 2>/dev/null || true
}
case "$FIRMWARE" in
    uefi|bios) boot_vm "$FIRMWARE" ;;
    both) boot_vm uefi; boot_vm bios ;;
esac
if [ "$INTERACTIVE" -eq 1 ]; then note "Done."; else note "Done. Screenshots and serial-*.log are in $VM/"; fi
