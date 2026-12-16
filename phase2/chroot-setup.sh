#!/usr/bin/env bash
# chroot-setup.sh: runs INSIDE the unpacked Mint live system (a chroot), started by build-mint.sh.
# Never run it on your own computer: it removes the installer and changes system settings.
#
# It runs twice, once per build layer (build-mint.sh caches the result of the first one):
#
#   chroot-setup.sh packages LISTS GRUB_OUT GRUB_CFG BIOS_OUT
#       Installs the few packages we need from Mint's repositories (packages-add.txt), makes the GRUB
#       programs, strips the system (packages-remove.txt, packages-keep.txt). Needs the Internet.
#       LISTS     folder with packages-add.txt, packages-remove.txt, packages-keep.txt
#       GRUB_OUT  where to write the standalone GRUB EFI program (inside the chroot)
#       GRUB_CFG  the grub.cfg to embed in it (inside the chroot)
#       BIOS_OUT  folder for the legacy BIOS GRUB images boot.img and core.img (inside the chroot)
#       Leaves /tmp/packages-removed.txt for build-mint.sh.
#
#   chroot-setup.sh configure KERNEL
#       Runs after build-mint.sh copied phase2/rootfs/ (our pages, services and settings), the Kiwix
#       tools (/opt/kiwix) and the pictures in: switches services on, sets the boot splash, makes the
#       boot menu fonts and a new initrd. Needs no Internet.
#       KERNEL    a copy of the ISO's kernel (vmlinuz): the new initrd is made for the same kernel
#       Leaves /tmp/initrd (with our boot splash), /tmp/emergency-info-grub-fonts/*.pf2 (boot menu fonts)
#       and /tmp/filesystem.manifest for build-mint.sh.

set -euo pipefail

PHASE=${1:?PHASE missing: packages or configure}
case "$PHASE" in
    packages)
        LISTS=${2:?LISTS missing}
        GRUB_OUT=${3:?GRUB_OUT missing}
        GRUB_CFG=${4:?GRUB_CFG missing}
        BIOS_OUT=${5:?BIOS_OUT missing}
        ;;
    configure)
        KERNEL=${2:?KERNEL missing}
        ;;
    *) echo "ERROR: unknown phase: $PHASE (packages or configure)" >&2; exit 1 ;;
esac

if [ ! -f /etc/linuxmint/info ]; then
    echo "ERROR: this does not look like a Linux Mint system image. Refusing." >&2
    exit 1
fi
if [ "$(stat -c %d:%i /)" = "$(stat -c %d:%i /proc/1/root/. 2>/dev/null || true)" ]; then
    echo "ERROR: not in a chroot. Refusing to change this computer." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
APT=(apt-get -y -q -o Dpkg::Options::=--force-confold)

# Do not start services inside the chroot while installing.
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d
chmod +x /usr/sbin/policy-rc.d
trap 'rm -f /usr/sbin/policy-rc.d' EXIT

# =================================================================================================
packages_phase() {
# Read a package list: one name or pattern per line, "#" starts a comment.
read_list() { sed 's/#.*//' "$LISTS/$1" | awk 'NF {print $1}'; }
local ADD KEEP REMOVE_PATTERNS
mapfile -t ADD < <(read_list packages-add.txt)
mapfile -t KEEP < <(read_list packages-keep.txt)
mapfile -t REMOVE_PATTERNS < <(read_list packages-remove.txt)

"${APT[@]}" update
"${APT[@]}" install --no-install-recommends "${ADD[@]}"

# GRUB for the drive's EFI partition. Secure Boot is off (PLAN.md), so a plain standalone GRUB is
# enough. Install the build tools only if the image does not already have them, and remove them after.
# The same small start-up file (GRUB_CFG: find the partition holding prepper-boot.id, read its
# boot/grub/grub.cfg) goes into both GRUBs, so UEFI and legacy BIOS laptops show the same menu.
GRUB_MODULES="part_gpt fat ext2 search search_fs_file configfile normal all_video gfxterm linux echo test font png gfxmenu gfxterm_background"
grub_added=()
[ -d /usr/lib/grub/x86_64-efi ] || grub_added+=(grub-efi-amd64-bin)
[ -f /usr/lib/grub/i386-pc/boot.img ] || grub_added+=(grub-pc-bin)
if [ "${#grub_added[@]}" -gt 0 ]; then
    "${APT[@]}" install --no-install-recommends "${grub_added[@]}"
fi
grub-mkstandalone -O x86_64-efi -o "$GRUB_OUT" \
    --modules="$GRUB_MODULES" \
    --locales="" --fonts="" --themes="" \
    "boot/grub/grub.cfg=$GRUB_CFG"
# Legacy BIOS (2026-12-06): a core image with every module built in (no module folder on the drive),
# for the BIOS boot partition (prepper_bios), and the 512-byte boot.img whose first 440 bytes go into the
# drive's first sector. phase2/write-tail.sh fills in where the core image is, as grub-bios-setup would.
mkdir -p "$BIOS_OUT"
# shellcheck disable=SC2086  # GRUB_MODULES is a word list on purpose
grub-mkimage -O i386-pc -o "$BIOS_OUT/core.img" -c "$GRUB_CFG" -p /boot/grub biosdisk $GRUB_MODULES
cp /usr/lib/grub/i386-pc/boot.img "$BIOS_OUT/boot.img"
if [ "${#grub_added[@]}" -gt 0 ]; then
    "${APT[@]}" purge "${grub_added[@]}"
fi

# ---- strip the system (phase2/packages-remove.txt) ---------------------------------------------
installed() { dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' 2>/dev/null | awk '$1 == "ii" {print $2}'; }
mapfile -t REMOVE < <(
    installed | while read -r pkg; do
        for pat in "${REMOVE_PATTERNS[@]}"; do
            # shellcheck disable=SC2053  # $pat is a shell pattern on purpose
            if [[ "$pkg" == $pat ]]; then echo "$pkg"; break; fi
        done
    done)
echo "Removing ${#REMOVE[@]} packages: ${REMOVE[*]}"

# Removing an app also removes Mint's meta packages that list it, which would leave the rest of the
# desktop marked "automatically installed" and let autoremove take it. So first mark as wanted what
# the meta packages and packages-keep.txt name, unless it is on the removal list.
mapfile -t METAS < <(installed | grep -E '^(mint-meta-|ubuntu-(minimal|standard)$)' || true)
mapfile -t WANTED < <(
    { printf '%s\n' "${KEEP[@]}"
      [ "${#METAS[@]}" -eq 0 ] || apt-cache depends --no-suggests --no-conflicts --no-breaks \
          --no-replaces --no-enhances "${METAS[@]}" | awk '/^ +(Depends|Recommends|PreDepends):/ {print $2}'
    } | sed 's/:amd64$//' | sort -u | comm -12 - <(installed | sort -u) | comm -23 - <(printf '%s\n' "${REMOVE[@]}" | sort -u))
apt-mark manual "${WANTED[@]}" >/dev/null

# Dry run first: stop if the removal (and autoremove after it) would take a package we must keep.
plan=$(apt-get -s purge --autoremove "${REMOVE[@]}" 2>&1 | awk '/^Purg / {print $2}' | sort -u)
lost=$(printf '%s\n' "${KEEP[@]}" | sort -u | comm -12 - <(printf '%s\n' "$plan"))
if [ -n "$lost" ]; then
    echo "ERROR: removing packages-remove.txt would also remove these from packages-keep.txt:" >&2
    printf '  %s\n' "$lost" >&2
    exit 1
fi
# Folders the removed packages own, to clear what dpkg leaves behind (for example __pycache__).
mapfile -t OWNED_DIRS < <(dpkg -L $plan 2>/dev/null | while read -r d; do [ -d "$d" ] && echo "$d"; done | sort -u)
"${APT[@]}" purge --autoremove "${REMOVE[@]}"
for d in "${OWNED_DIRS[@]}"; do
    case "$d" in /usr/*/*|/etc/*/*|/var/lib/*) ;; *) continue ;; esac   # never top-level folders
    if [ -d "$d" ] && ! dpkg -S "$d" >/dev/null 2>&1; then rm -rf "$d"; fi
done
printf '%s\n' "$plan" > /tmp/packages-removed.txt
# Check the result too, not only the plan.
missing=$(printf '%s\n' "${KEEP[@]}" | sort -u | comm -23 - <(installed | sort -u))
if [ -n "$missing" ]; then
    echo "ERROR: packages from packages-keep.txt are missing after stripping: $missing" >&2
    exit 1
fi
rm -f /usr/share/applications/ubiquity.desktop /etc/skel/Desktop/ubiquity.desktop \
    /etc/xdg/autostart/mintwelcome.desktop

"${APT[@]}" clean
rm -rf /var/lib/apt/lists/*
echo "chroot-setup.sh packages: done"
}

# =================================================================================================
configure_phase() {
# Our web site replaces nginx's default one.
rm -f /etc/nginx/sites-enabled/default
ln -sf /etc/nginx/sites-available/emergency-info /etc/nginx/sites-enabled/emergency-info
nginx -t

systemctl enable emergency-info-pages.service emergency-info-kiwix.service emergency-info-hotspot.service nginx.service
# The Ask a question page's meaning model (embed-start.sh exits at once when build-mint.sh --no-embed left it out).
systemctl enable emergency-info-embed.service
# casper-md5check checks an ISO's md5sum.txt, which the drive does not have; it only reports a failure.
systemctl mask casper-md5check.service

# Clock: show the laptop's own time (DEV A1 2026-12-16, with Portugal as a second region; it was New York
# time). The hardware clock is read as local time under the UTC zone, so the screen shows whatever the
# laptop's clock says: local time on most Windows laptops, wherever they are; UTC on Macs and Linux
# laptops [GUESS: check in the VM and on a real laptop]. No time sync, so the laptop's clock is never changed.
ln -sf /usr/share/zoneinfo/Etc/UTC /etc/localtime
echo Etc/UTC > /etc/timezone
printf '0.0 0 0.0\n0\nLOCAL\n' > /etc/adjtime
systemctl mask systemd-timesyncd.service

# Desktop defaults from phase2/rootfs/usr/share/glib-2.0/schemas/90_emergency-info.gschema.override (no network
# pop-ups when the hotspot starts).
glib-compile-schemas /usr/share/glib-2.0/schemas

# ---- boot splash, boot menu fonts, initrd (pictures from phase2/branding/) ---------------------
# Our Plymouth theme (phase2/rootfs/usr/share/plymouth/themes/emergency-info/) replaces mint-logo, for
# shutting down here and, through the new initrd below, for starting up.
theme=/usr/share/plymouth/themes/emergency-info/emergency-info.plymouth
[ -s "${theme%/*}/splash.png" ] || { echo "ERROR: boot splash picture missing: ${theme%/*}/splash.png" >&2; exit 1; }
update-alternatives --install /usr/share/plymouth/themes/default.plymouth default.plymouth "$theme" 300
update-alternatives --set default.plymouth "$theme"

# Boot menu fonts for the GRUB theme (theme.txt names them "DejaVu Sans Regular 18", "DejaVu Sans Bold 20").
mkdir -p /tmp/emergency-info-grub-fonts
grub-mkfont -s 18 -o /tmp/emergency-info-grub-fonts/dejavu-sans-18.pf2 /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
grub-mkfont -s 20 -o /tmp/emergency-info-grub-fonts/dejavu-sans-bold-20.pf2 /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf

# The splash starts inside the initrd, so the ISO's initrd (Mint's splash) is replaced by one made
# here for the same kernel. casper's and Plymouth's hooks put the live boot scripts and our theme in it.
kver=""
for k in /boot/vmlinuz-*; do
    if [ -f "$k" ] && cmp -s "$k" "$KERNEL"; then kver=${k#/boot/vmlinuz-}; break; fi
done
if [ -z "$kver" ] || [ ! -d "/lib/modules/$kver" ]; then
    echo "ERROR: no kernel in /boot (with modules) matches the ISO's kernel; cannot make the initrd" >&2
    exit 1
fi
mkinitramfs -o /tmp/initrd "$kver"
listing=$(lsinitramfs /tmp/initrd)
for want in "usr/share/plymouth/themes/emergency-info/splash.png" "scripts/casper" "plymouth/script.so"; do
    if ! grep -q "$want" <<<"$listing"; then
        echo "ERROR: the new initrd has no $want" >&2
        exit 1
    fi
done

# The Kiwix tools must run.
/opt/kiwix/kiwix-serve --version >/dev/null
# The meaning model's program must run on any x86-64 processor (the AVX2 one may not run on the build host).
[ ! -x /opt/llama/llama-server-base ] || /opt/llama/llama-server-base --version >/dev/null 2>&1

# Package list for the live system's records (casper uses it to remove packages after an install).
dpkg-query -W --showformat='${Package} ${Version}\n' > /tmp/filesystem.manifest
echo "chroot-setup.sh configure: done"
}

"${PHASE}_phase"
