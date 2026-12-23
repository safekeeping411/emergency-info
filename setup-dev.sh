#!/usr/bin/env bash
# setup-dev.sh: check, then (only when asked) install, everything the emergency-info build
# workstation needs to download and stage the content, format the USB drive, build the Phase 2
# laptop system, and run the repo's checks.
#
#   bash setup-dev.sh                 # check only (the default): lists what is missing and prints one
#                                     # command that installs all of it; changes nothing
#   bash setup-dev.sh --install       # installs what is missing (apt, the venv); pmtiles stays manual
#   bash setup-dev.sh --install --all  # also the optional tools (fast, vm, container, tests)
#   bash setup-dev.sh --install --with rootless  # podman and the USB rule for make-stick.py --container
#   bash setup-dev.sh --list          # every tool it knows about, by group
#
# Debian or Ubuntu only for --install. Run it as yourself, not with sudo: it calls sudo for apt
# only, so venv/ stays owned by you. Safe to run again at any time: it
# installs only what is missing.
#
# The tool list is taken from the scripts themselves (usb/make-usb.sh, usb/self_test.py,
# content/stage.py and content/fetch.py, usb/build-start-here.sh, phase2/build-mint.sh,
# phase2/write-tail.sh, phase2/vm-test.sh, the tests). tests/test_setup_dev.sh fails if one of those scripts checks for a
# tool that is not listed here.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: bash setup-dev.sh [--check | --install] [--with GROUPS | --all] [--list]

  --check        Report what is missing, print one command that installs all of it, and change
                 nothing (the default).
  --install      Install what is missing: apt packages (with sudo) and the Python venv in venv/
                 from requirements.txt. pmtiles (not in apt) is never downloaded by this script;
                 it prints the command for it instead.
  --with GROUPS  Also check or install these optional groups (comma-separated): fast, vm, container, tests,
                 branding, rootless. rootless (make-stick.py --container, docs/rootless-build.md) also
                 installs one udev rule (once, with sudo) that lets the user logged in at the desktop
                 write USB disks, never internal ones: RULE_FILE below.
  --all          Same as --with fast,vm,container,tests.
  --list         Print every tool, its apt package and what needs it, then exit.
  -h, --help     Show this help.

Exit status: 0 when every required tool is present (after --install: was installed),
1 when something required is missing, 2 for a usage error.
EOF
}

# ---- settings (the test overrides some of these) -------------------------------------------

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${SETUP_DEV_VENV:-$REPO/venv}"
REQUIREMENTS="$REPO/requirements.txt"
OS_RELEASE="${SETUP_DEV_OS_RELEASE:-/etc/os-release}"
FILE_ROOT="${SETUP_DEV_FILE_ROOT:-}"          # prefix for file checks (fonts, UEFI firmware)
BIN_DIR="${SETUP_DEV_BIN_DIR:-$HOME/.local/bin}"

# pmtiles is not in apt. This script never downloads it (DEV A1 2026-12-05); it prints a command that
# does, for this pinned release, checked against the SHA-256 GitHub shows for the file.
PMTILES_VERSION="1.31.2"
PMTILES_URL="https://github.com/protomaps/go-pmtiles/releases/download/v${PMTILES_VERSION}/go-pmtiles_${PMTILES_VERSION}_Linux_x86_64.tar.gz"
PMTILES_SHA256="3ed7dbf4ec2e6dfe5e25b6f70d1ffc932729f93c86db353bf514dd71010a312f"

# The one udev rule of the rootless build (docs/rootless-build.md option A, DEV A1 2026-12-13):
# whole USB disks and their partitions get TAG+="uaccess", so the user logged in at the desktop may
# read and write them (systemd-logind's 73-seat-late.rules applies the tag, so the file sorts before 73).
# Matched by the device path (ID_PATH has "-usb-"), not ID_BUS: a USB SSD enclosure says ID_BUS=ata
# (DEV 2026-12-21: SSK Portable SSD 1TB, ID_PATH pci-0000:08:00.3-usb-0:2:1.0-scsi-0:0:0:0).
# Internal (SATA, NVMe) disks never match. Remove the file to take the grant back.
RULE_FILE="/etc/udev/rules.d/70-emergency-info-usb.rules"
RULE_TEXT='# emergency-info (setup-dev.sh --with rootless): the user logged in at the desktop may read and
# write USB disks, so make-stick.py --container writes the stick without sudo. Internal disks never
# match. Delete this file (sudo rm FILE && sudo udevadm control --reload) to take it back.
SUBSYSTEM=="block", ENV{DEVTYPE}=="disk|partition", ENV{ID_PATH}=="*-usb-*", TAG+="uaccess"'
RULE_TEXT="${RULE_TEXT//FILE/$RULE_FILE}"

# Programs content/fetch.py can print web pages with (its PRINTERS list); any one is enough.
PRINTERS=(google-chrome google-chrome-stable chromium chromium-browser microsoft-edge)

# ---- the tool list ---------------------------------------------------------------------------
# group|kind|what|apt package|needed for
#   kind cmd     = a program on PATH
#   kind file    = a file that must exist
#   kind pymod   = python3 can import these modules (comma-separated)
#   kind venv    = venv/ exists and has every pin in requirements.txt
#   kind pmtiles = the pmtiles program (not in apt; manual command printed)
#   kind printer = any one of PRINTERS (apt package is used on Debian only)
# Groups: core, drive, pages, maps, phase2, search, checks are required; fast, vm, container, tests, branding optional.
ITEMS=(
    "core|cmd|python3|python3|every Python script"
    "core|pymod|venv,ensurepip|python3-venv|creating venv/"
    "core|venv|venv/|(pip)|PyYAML and other pins in requirements.txt"
    "core|cmd|curl|curl|stage.py downloads, build-mint.sh"
    "core|cmd|rsync|rsync|copying staging to the drive"
    "core|cmd|sudo|sudo|make-stick.py runs the Mint build and drive steps as root"
    "drive|cmd|sgdisk|gdisk|make-usb.sh partitions"
    "drive|cmd|mkfs.exfat|exfatprogs|make-usb.sh formats info_partition"
    "drive|cmd|fsck.exfat|exfatprogs|checking the exFAT partition"
    "drive|cmd|lsblk|util-linux|make-usb.sh, self_test.py"
    "drive|cmd|findmnt|util-linux|make-usb.sh, self_test.py, stage.py usb"
    "drive|cmd|blockdev|util-linux|make-usb.sh"
    "drive|cmd|wipefs|util-linux|make-usb.sh"
    "drive|cmd|partx|util-linux|make-usb.sh"
    "drive|cmd|blkid|util-linux|make-usb.sh, self_test.py"
    "drive|cmd|losetup|mount|loop-device practice runs and tests"
    "drive|cmd|fallocate|util-linux|write-tail.sh --image empties a partition range in a drive image"
    "drive|cmd|pdfinfo|poppler-utils|self_test.py checks START-HERE.pdf"
    "drive|cmd|zstd|zstd|usb/archive_image.py packs and restores drive images"
    "pages|cmd|pdftotext|poppler-utils|stage.py check (printed pages), search index"
    "pages|printer|chromium|chromium|printing web pages to PDF (stage.py print items)"
    "pages|cmd|weasyprint|weasyprint|START-HERE.pdf; page printing when there is no Chrome"
    "pages|cmd|pandoc|pandoc|build-start-here.sh"
    "pages|file|/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf|fonts-dejavu-core|START-HERE.pdf font"
    "maps|pmtiles|pmtiles|(manual)|street map and terrain extracts"
    "phase2|cmd|xorriso|xorriso|build-mint.sh reads the Mint ISO"
    "phase2|cmd|gpg|gnupg|build-mint.sh checks the signature on Mint's checksum list"
    "phase2|cmd|unsquashfs|squashfs-tools|build-mint.sh unpacks the system"
    "phase2|cmd|mksquashfs|squashfs-tools|build-mint.sh packs the system"
    "phase2|cmd|flock|util-linux|build-mint.sh lets one build run at a time"
    "phase2|cmd|git|git|build-mint.sh fetches the llama.cpp source (Ask page meaning model)"
    "phase2|cmd|cmake|cmake|build-mint.sh builds llama-server (Ask page meaning model)"
    "phase2|cmd|g++|g++|build-mint.sh builds llama-server (Ask page meaning model)"
    "phase2|cmd|make|make|build-mint.sh builds llama-server (Ask page meaning model)"
    "phase2|cmd|mkfs.vfat|dosfstools|write-tail.sh, vm-test.sh: EFI partition"
    "phase2|cmd|fsck.vfat|dosfstools|write-tail.sh checks the EFI partition"
    "phase2|cmd|mkfs.ext4|e2fsprogs|write-tail.sh, vm-test.sh: Linux partition"
    "phase2|cmd|e2fsck|e2fsprogs|write-tail.sh checks the Linux partition"
    "phase2|cmd|debugfs|e2fsprogs|write-tail.sh reads the Linux partition"
    "phase2|cmd|mcopy|mtools|write-tail.sh, vm-test.sh: fill the EFI partition"
    "phase2|cmd|mtype|mtools|write-tail.sh reads the EFI partition"
    "tests|cmd|mmd|mtools|tests make folders in a pretend EFI partition"
    "search|cmd|zimwriterfs|zim-tools|stage.py index: PDF text ZIMs"
    "search|cmd|zimsearch|zim-tools|stage.py index: checks the finished ZIMs"
    "search|cmd|zimdump|zim-tools|stage.py index: Browse Wikisource list; tests: read a PDF back out of a PDF text ZIM"
    "search|cmd|pdftoppm|poppler-utils|stage.py index: page images for OCR"
    "search|cmd|tesseract|tesseract-ocr|stage.py index: text of scanned PDF pages"
    "checks|cmd|shellcheck|shellcheck|repo checks (CI lints every shell script)"
    "checks|cmd|sfdisk|fdisk|self_test.py tests"
    "fast|cmd|aria2c|aria2|stage.py download: files of 1 GB and up over several connections (else one, with curl)"
    "vm|cmd|qemu-system-x86_64|qemu-system-x86|vm-test.sh boots the laptop system"
    "vm|file|/usr/share/OVMF/OVMF_CODE_4M.fd|ovmf|vm-test.sh UEFI firmware"
    "vm|cmd|mount.exfat-fuse|exfat-fuse|vm-test.sh copies sample content; make-stick.py when the kernel has no exFAT"
    "vm|cmd|pnmtopng|netpbm|vm-test.sh screenshots as PNG (else PPM)"
    "vm|cmd|remote-viewer|virt-viewer|vm-test.sh --interactive: SPICE window with copy and paste between the VM and your desktop"
    "container|cmd|podman|podman|phase2/test-container.sh page tests"
    "rootless|cmd|podman|podman|make-stick.py --container runs the build in the builder image"
    "rootless|cmd|newuidmap|uidmap|rootless podman: user namespaces with many user ids"
    "rootless|cmd|pasta|passt|rootless podman: network for downloads in the container"
    "rootless|subuid|/etc/subuid|(usermod)|rootless podman: your sub-user-id range"
    "rootless|udev|$RULE_FILE|(rule)|make-stick.py --container writes the USB drive without sudo"
    "tests|cmd|nginx|nginx-core|test_hotspot.sh checks the nginx config (nginx -t; tests skip it without)"
    "tests|cmd|dnsmasq|dnsmasq-base|test_hotspot.sh asks the hotspot's name server (tests skip it without)"
    "tests|cmd|nft|nftables|test_hotspot.sh checks the firewall rules (nft -c; tests skip it without)"
    "tests|cmd|node|nodejs|test_build_pages.py and test_map_viewer.py check the page scripts (tests skip it without)"
    "tests|file|/usr/lib/grub/i386-pc/boot.img|grub-pc-bin|test_write_tail.sh boots a test stick with a legacy BIOS (tests skip it without; binaries only, your own boot loader is not changed)"
    "tests|file|/usr/lib/grub/x86_64-efi/linux.mod|grub-efi-amd64-bin|test_write_tail.sh boots a test stick with UEFI (tests skip it without)"
    "branding|cmd|rsvg-convert|librsvg2-bin|phase2/branding/render.sh remakes the boot and wallpaper pictures"
)
REQUIRED_GROUPS="core drive pages maps phase2 search checks"
OPTIONAL_GROUPS="fast vm container tests branding rootless"

# ---- arguments ---------------------------------------------------------------------------------

MODE=check
WITH=""
while [ $# -gt 0 ]; do
    case "$1" in
        --check) MODE=check; shift ;;
        --install) MODE=install; shift ;;
        --with) WITH="${2:-}"; [ -n "$WITH" ] || { usage >&2; exit 2; }; shift 2 ;;
        --with=*) WITH="${1#--with=}"; shift ;;
        --all) WITH="fast,vm,container,tests"; shift ;;
        --list) MODE=list; shift ;;
        -h|--help) usage; exit 0 ;;
        *) printf 'ERROR: unknown argument: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
done

GROUPS_ON="$REQUIRED_GROUPS"
for g in ${WITH//,/ }; do
    case " $OPTIONAL_GROUPS " in
        *" $g "*) GROUPS_ON="$GROUPS_ON $g" ;;
        *) printf 'ERROR: unknown group "%s" (optional groups: %s)\n' "$g" "$OPTIONAL_GROUPS" >&2; exit 2 ;;
    esac
done

is_on() { case " $GROUPS_ON " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
is_optional() { case " $OPTIONAL_GROUPS " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

if [ "$MODE" = list ]; then
    printf '%-10s %-28s %-18s %s\n' GROUP TOOL "APT PACKAGE" "NEEDED FOR"
    for item in "${ITEMS[@]}"; do
        IFS='|' read -r group kind what pkg why <<<"$item"
        label="$group"; is_optional "$group" && label="$group*"
        [ "$kind" = printer ] && what="chrome/chromium"
        printf '%-10s %-28s %-18s %s\n' "$label" "$what" "$pkg" "$why"
    done
    printf '\n* optional group: add it with --with %s\n' "${OPTIONAL_GROUPS// /,}"
    exit 0
fi

# ---- checks ------------------------------------------------------------------------------------

os_id() {
    # Prints "debian" or "ubuntu" (or another Debian family name), or nothing.
    [ -r "$OS_RELEASE" ] || return 0
    local id like
    # shellcheck source=/dev/null
    id="$(. "$OS_RELEASE" && printf '%s' "${ID:-}")"
    # shellcheck source=/dev/null
    like="$(. "$OS_RELEASE" && printf '%s' "${ID_LIKE:-}")"
    case " $id $like " in *" debian "*|*" ubuntu "*) printf '%s' "$id" ;; esac
}

have_cmd() { command -v "$1" >/dev/null 2>&1; }

have_printer() {
    local p
    for p in "${PRINTERS[@]}"; do have_cmd "$p" && return 0; done
    return 1
}

venv_ok() {
    # venv/ exists and every "name==version" pin in requirements.txt is installed there.
    [ -x "$VENV/bin/python" ] || return 1
    "$VENV/bin/python" - "$REQUIREMENTS" <<'EOF' >/dev/null 2>&1
import sys
from importlib import metadata
bad = 0
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.split("#", 1)[0].strip()
    if not line:
        continue
    name, _, version = line.partition("==")
    try:
        if metadata.version(name.strip()) != version.strip():
            bad += 1
    except metadata.PackageNotFoundError:
        bad += 1
sys.exit(1 if bad else 0)
EOF
}

pmtiles_ok() { have_cmd pmtiles || [ -x "$BIN_DIR/pmtiles" ]; }

me() { printf '%s' "${USER:-$(id -un)}"; }

# subuid_ok: /etc/subuid and /etc/subgid both give you a range (Debian and Ubuntu's useradd adds one).
subuid_ok() {
    grep -q "^$(me):" "$FILE_ROOT/etc/subuid" 2>/dev/null && grep -q "^$(me):" "$FILE_ROOT/etc/subgid" 2>/dev/null
}

# rule_ok: the udev rule file is there with exactly our text.
rule_ok() { [ "$(cat "$FILE_ROOT$RULE_FILE" 2>/dev/null)" = "$RULE_TEXT" ]; }

# check_item ITEM: 0 if present.
check_item() {
    local group kind what pkg why m
    IFS='|' read -r group kind what pkg why <<<"$1"
    case "$kind" in
        cmd) have_cmd "$what" ;;
        file) [ -e "$FILE_ROOT$what" ] ;;
        pymod)
            have_cmd python3 || return 1
            for m in ${what//,/ }; do python3 -c "import $m" >/dev/null 2>&1 || return 1; done ;;
        venv) venv_ok ;;
        pmtiles) pmtiles_ok ;;
        printer) have_printer ;;
        subuid) subuid_ok ;;
        udev) rule_ok ;;
        *) return 1 ;;
    esac
}

MISSING_REQ=0
MISSING_OPT=0
APT_PKGS=()
NEED_VENV=0
NEED_PMTILES=0
NEED_PRINTER=0
NEED_SUBUID=0
NEED_RULE=0

add_pkg() {
    local p
    for p in "${APT_PKGS[@]}"; do [ "$p" = "$1" ] && return 0; done
    APT_PKGS+=("$1")
}

run_checks() {
    MISSING_REQ=0; MISSING_OPT=0; APT_PKGS=(); NEED_VENV=0; NEED_PMTILES=0; NEED_PRINTER=0; NEED_SUBUID=0; NEED_RULE=0
    local item group kind what pkg why label status
    local current=""
    for item in "${ITEMS[@]}"; do
        IFS='|' read -r group kind what pkg why <<<"$item"
        is_on "$group" || continue
        if [ "$group" != "$current" ]; then
            current="$group"
            if is_optional "$group"; then printf '\n[%s] (optional)\n' "$group"; else printf '\n[%s]\n' "$group"; fi
        fi
        label="$what"
        [ "$kind" = printer ] && label="chrome/chromium"
        [ "$kind" = file ] && label="$(basename "$what")"
        [ "$kind" = pymod ] && label="python3 venv module"
        [ "$kind" = subuid ] && label="subuid range for $(me)"
        [ "$kind" = udev ] && label="USB udev rule"
        if check_item "$item"; then
            status="ok     "
        elif [ "$kind" = printer ] && have_cmd weasyprint; then
            # WeasyPrint can print pages too (less faithfully), so Chrome is only recommended then.
            status="note   "
            why="$why: WeasyPrint is used until Chrome or Chromium is installed"
            NEED_PRINTER=1
        else
            status="MISSING"
            if is_optional "$group"; then MISSING_OPT=$((MISSING_OPT + 1)); else MISSING_REQ=$((MISSING_REQ + 1)); fi
            case "$kind" in
                venv) NEED_VENV=1 ;;
                pmtiles) NEED_PMTILES=1 ;;
                printer) NEED_PRINTER=1 ;;
                subuid) NEED_SUBUID=1 ;;
                udev) NEED_RULE=1 ;;
                *) add_pkg "$pkg" ;;
            esac
        fi
        printf '  %s  %-28s %-18s %s\n' "$status" "$label" "$pkg" "$why"
    done
    # The venv is made by python3 -m venv, so it needs python3-venv first.
    if [ "$NEED_VENV" -eq 1 ] && ! check_item "core|pymod|venv,ensurepip|python3-venv|"; then add_pkg python3-venv; fi
}

# ---- installing ------------------------------------------------------------------------------

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

install_apt() {
    [ "${#APT_PKGS[@]}" -gt 0 ] || return 0
    say "Installing with apt: ${APT_PKGS[*]}"
    sudo apt-get update
    sudo apt-get install -y "${APT_PKGS[@]}"
}

install_printer() {
    [ "$NEED_PRINTER" -eq 1 ] || return 0
    if [ "$(os_id)" = debian ]; then
        say "Installing chromium (for printing web pages to PDF)"
        sudo apt-get install -y chromium
    else
        cat <<'EOF'

==> Not installing Chrome or Chromium: on Ubuntu, apt's chromium-browser is only a stub for the
    snap. Pages are printed with WeasyPrint until one is installed. For better printed pages,
    install Google Chrome from https://www.google.com/chrome/ (the .deb file), then run this again.
EOF
    fi
}

install_venv() {
    [ "$NEED_VENV" -eq 1 ] || return 0
    say "Setting up the Python environment in $VENV from requirements.txt"
    [ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
    "$VENV/bin/pip" install --disable-pip-version-check -r "$REQUIREMENTS"
}

# rule_command: installs the udev rule and applies it to drives already plugged in.
rule_command() {
    local q="'"
    printf '%s' "printf ${q}%s\\n${q} ${q}${RULE_TEXT}${q} | sudo tee $RULE_FILE >/dev/null && sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=block --action=change"
}

install_rule() {
    [ "$NEED_RULE" -eq 1 ] || return 0
    say "Installing the USB udev rule $RULE_FILE (USB disks only; delete the file to take it back)"
    sudo mkdir -p "$(dirname "$FILE_ROOT$RULE_FILE")"
    printf '%s\n' "$RULE_TEXT" | sudo tee "$FILE_ROOT$RULE_FILE" >/dev/null
    if have_cmd udevadm; then
        sudo udevadm control --reload
        sudo udevadm trigger --subsystem-match=block --action=change
    fi
}

print_subuid_steps() {
    [ "$NEED_SUBUID" -eq 1 ] || return 0
    printf '\n==> %s has no range in /etc/subuid and /etc/subgid, which rootless podman needs. This script\n' "$(me)"
    printf '    does not pick one for you (it must not overlap another user'"'"'s). Look at both files, then, with a\n'
    printf '    free range, run for example:\n\n    sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 %s\n' "$(me)"
}

pmtiles_command() {
    printf 'curl -fL -o /tmp/pmtiles.tar.gz %s && echo "%s  /tmp/pmtiles.tar.gz" | sha256sum -c - && mkdir -p %s && tar -xzf /tmp/pmtiles.tar.gz -C %s pmtiles && rm /tmp/pmtiles.tar.gz' \
        "$PMTILES_URL" "$PMTILES_SHA256" "$BIN_DIR" "$BIN_DIR"
}

venv_command() {
    printf 'python3 -m venv %s && %s/bin/pip install -r %s' "$VENV" "$VENV" "$REQUIREMENTS"
}

# full_command: one command line that installs everything found missing.
full_command() {
    local parts=() pkgs=("${APT_PKGS[@]}") out="" part
    if [ "$NEED_PRINTER" -eq 1 ] && [ "$(os_id)" = debian ]; then pkgs+=(chromium); fi
    [ "${#pkgs[@]}" -eq 0 ] || parts+=("sudo apt-get update && sudo apt-get install -y ${pkgs[*]}")
    [ "$NEED_VENV" -eq 0 ] || parts+=("$(venv_command)")
    [ "$NEED_PMTILES" -eq 0 ] || parts+=("$(pmtiles_command)")
    [ "$NEED_RULE" -eq 0 ] || parts+=("$(rule_command)")
    for part in "${parts[@]}"; do out="${out:+$out && }$part"; done
    printf '%s' "$out"
}

print_pmtiles_steps() {
    [ "$NEED_PMTILES" -eq 1 ] || return 0
    printf '\n==> pmtiles is not in apt, and this script does not download it. To install pmtiles %s\n' "$PMTILES_VERSION"
    printf '    (checked against its published SHA-256), run:\n\n%s\n\n' "$(pmtiles_command)"
    printf '    Then make sure %s is on your PATH (Ubuntu adds ~/.local/bin at login once it exists).\n' "$BIN_DIR"
}

# ---- main --------------------------------------------------------------------------------------

if [ "$(id -u)" -eq 0 ] && [ -z "${SETUP_DEV_ALLOW_ROOT:-}" ]; then
    die "run this as yourself, not with sudo or as root; it asks for sudo only for apt, so venv/ stays yours"
fi

printf 'emergency-info workstation check (%s)\n' "$( [ "$MODE" = install ] && echo "install mode" || echo "check only, nothing is changed")"
run_checks

if [ "$MODE" = check ]; then
    printf '\n'
    if [ "$MISSING_REQ" -eq 0 ]; then
        printf 'All required tools are present.'
    else
        printf '%d required tool(s) missing.' "$MISSING_REQ"
    fi
    [ "$MISSING_OPT" -eq 0 ] || printf ' %d optional tool(s) missing.' "$MISSING_OPT"
    printf '\n'
    cmd="$(full_command)"
    if [ -n "$cmd" ]; then
        printf '\nTo install everything missing, copy and run this one command:\n\n%s\n\n' "$cmd"
        printf 'Or run: bash setup-dev.sh --install%s (does the same, except pmtiles).\n' "${WITH:+ --with $WITH}"
    fi
    print_subuid_steps
    if [ -z "$WITH" ]; then
        printf 'Optional test tools (%s) were not checked; add --all to include them.\n' "$OPTIONAL_GROUPS"
    fi
    [ "$MISSING_REQ" -eq 0 ] || exit 1
    exit 0
fi

# install mode
if [ "$MISSING_REQ" -eq 0 ] && [ "$MISSING_OPT" -eq 0 ] && [ "$NEED_PRINTER" -eq 0 ]; then
    printf '\nNothing to install: everything checked is already present.\n'
    exit 0
fi
[ -n "$(os_id)" ] || die "--install works on Debian or Ubuntu only (checked $OS_RELEASE). Install the packages listed above by hand."
if [ "${#APT_PKGS[@]}" -gt 0 ] || [ "$NEED_PRINTER" -eq 1 ] || [ "$NEED_RULE" -eq 1 ]; then
    have_cmd sudo || die "sudo is not installed; install the apt packages listed above as root"
fi

install_apt
install_printer
install_venv
install_rule

say "Checking again"
run_checks
print_pmtiles_steps
print_subuid_steps
printf '\n'
if [ "$MISSING_REQ" -eq 0 ]; then
    if [ "$NEED_PRINTER" -eq 1 ]; then
        printf 'Done, except Chrome or Chromium (see the note above); WeasyPrint prints pages meanwhile.\n'
    else
        printf 'Done: all required tools are present.\n'
    fi
    exit 0
fi
if [ "$MISSING_REQ" -eq 1 ] && [ "$NEED_PMTILES" -eq 1 ]; then
    printf 'Done, except pmtiles: run the command above, then run this script again to check.\n'
    exit 1
fi
printf '%d required tool(s) still missing; see the list above.\n' "$MISSING_REQ"
exit 1
