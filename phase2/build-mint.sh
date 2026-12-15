#!/usr/bin/env bash
# build-mint.sh: build the emergency-info live system (Phase 2) from the official Linux Mint XFCE ISO.
#
# It never writes to a USB drive. It makes two folders under <root>/phase2/out/, which the Phase 2
# write script (not built yet) copies into the drive's tail:
#   esp/   for partition 2 (FAT32, GPT name prepper_boot): GRUB at EFI/BOOT/BOOTX64.EFI, kernel, initrd
#   live/  for partition 3 (ext4, GPT name prepper_live):  casper/filesystem.squashfs (the system)
#   bios/  legacy BIOS GRUB: core.img for partition 4 (BIOS boot, GPT name prepper_bios) and boot.img,
#          whose first 440 bytes write-tail.sh puts into the drive's first sector
#
# Steps: download the ISO and Kiwix tools (cached, checked against their published SHA-256; Mint's
# SHA-256 list must carry a good signature from Mint's ISO signing key, pinned below), unpack
# the ISO's system image, run "phase2/chroot-setup.sh packages" inside it (add nginx and the rest,
# GRUB, strip the system), copy in phase2/rootfs/ and the Kiwix tools, run "chroot-setup.sh configure"
# (services on, our boot splash and a new initrd for it), pack it again, check it fits the 8 GB tail.
# The boot splash, boot menu background and wallpaper pictures come from phase2/branding/.
# Step 2b adds the "meaning" model for the Ask a question page: llama.cpp's llama-server, built from
# source at a pinned commit, and a small embedding model pinned by SHA-256 (docs/ai-assistant.md stage
# B, DEV A1 2026-12-08). --no-embed leaves it out; the Ask page then keeps its keyword order.
#
# Incremental (2026-12-07): the unpacked ISO and the result of the packages step are kept as layers in
# <root>/phase2/layers/ and stacked with overlayfs. A layer is made again only when its inputs change:
# a new ISO starts fresh; a changed package list or chroot-setup.sh redoes the packages step; a change
# in phase2/rootfs/, the pictures or the Kiwix tools only redoes the cheap configure step and the
# packing. If nothing changed at all, the build stops at once ("already up to date"). --clean starts
# from nothing. Where overlayfs cannot be used, every build is a full one, as before.
#
# Needs root (unpacking keeps file owners; the chroot needs /proc, /sys and /dev), Internet, about
# 15 GB free (3 GB downloads, 8 GB kept layers, 2 GB output), and: sudo apt install curl gnupg xorriso squashfs-tools
# Run "build-mint.sh --help".

set -euo pipefail

# ---- settings ----------------------------------------------------------------------------------
# Moving to Mint 23 should only need MINT_VERSION (and maybe MINT_MIRROR) changed.
MINT_VERSION="22.3"
MINT_EDITION="xfce"
# INFO_PREPPER_MINT_MIRROR: tests only (tests/test_build_mint.sh points it at a file:// folder).
MINT_MIRROR="${INFO_PREPPER_MINT_MIRROR:-https://mirrors.edge.kernel.org/linuxmint/stable}"
# Mint signs sha256sum.txt (sha256sum.txt.gpg) with its ISO signing key. The public key is kept in the
# repo (phase2/keys/linuxmint-iso-signing-key.asc, taken 2026-12-06 from keyserver.ubuntu.com) and its
# fingerprint is pinned here; it matches the one Mint prints in its install guide ("Verify your ISO
# image", linuxmint-installation-guide.readthedocs.io). A mirror cannot change the list without
# breaking the signature. INFO_PREPPER_MINT_KEY / INFO_PREPPER_MINT_KEY_FPR: tests only (a test key).
MINT_KEY_FPR="${INFO_PREPPER_MINT_KEY_FPR:-27DEB15644C6B3CF3BD7D291300F846BA25BAE09}"
# Kiwix tools, pinned: Kiwix publishes only an .md5 next to each file, so the SHA-256 is pinned here
# (taken 2026-12-04 from the official file, whose published MD5 matched). To update, change both lines;
# the newest version is listed at https://download.kiwix.org/release/kiwix-tools/
KIWIX_VERSION="3.8.2"
KIWIX_PINNED_SHA256="b0ae98dd344aa0469a15ab42feff6d5aafb79541a82fb4e2647c74b073123815"
KIWIX_URL="https://download.kiwix.org/release/kiwix-tools/kiwix-tools_linux-x86_64-${KIWIX_VERSION}.tar.gz"
# Meaning search for the Ask a question page (docs/ai-assistant.md stage B, DEV A1 2026-12-08).
# llama.cpp has no signed downloads for Ubuntu 24.04 here, so llama-server is built from source: git
# fetches the pinned tag and the build stops unless it is exactly the pinned commit (git checks every
# file against it). Two static programs are built: one for any x86-64 processor and one for newer ones
# (AVX2); the laptop picks one at boot (embed-start.sh). [GUESS: build flags not yet run on the
# workstation.] To update, change LLAMA_TAG and LLAMA_COMMIT together (tags are listed at
# https://github.com/ggml-org/llama.cpp/tags).
LLAMA_REPO="https://github.com/ggml-org/llama.cpp"
LLAMA_TAG="b13085"
LLAMA_COMMIT="aa16847d7c49c1094d076dc8e1cdd2413b485a98"
# The embedding model: BAAI bge-small-en-v1.5 (MIT), as GGUF (8-bit) from CompendiumLabs, pinned by
# repository revision and SHA-256 (the SHA-256 Hugging Face lists for the file, 2026-12-08). 37 MB.
EMBED_MODEL_NAME="bge-small-en-v1.5-q8_0.gguf"
EMBED_MODEL_URL="https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf/resolve/d32f8c040ea3b516330eeb75b72bcc2d3a780ab7/${EMBED_MODEL_NAME}"
EMBED_PINNED_SHA256="ec38e8da142596baa913124ae50550de284b6916bf59577ef2f0cb9660c2f514"
# Raise when the build flags below change, so programs built before are not reused.
LLAMA_BUILD_VERSION=1
# Tail partition sizes in MB (10^6 bytes), PLAN.md. Together they must fit the 8 GB usb64 tail.
ESP_MB=1000
LIVE_MB=6500
TAIL_MB_SMALL=8000
# Legacy BIOS boot partition in MiB (phase2/write-tail.sh BIOS_MIB): GRUB's core image must fit it.
BIOS_MIB=1
# Share of a partition the files may fill (file system overhead and a margin). [GUESS]
FILL_PERCENT=90
# Kernel command line. noprompt: no "remove the disc and press Enter" at shut down. nopersistent: the
# drive's start-up (casper) otherwise makes an ext4 partition "writable" in the free space at the end of
# the drive on the first boot and saves every change there from then on; the stick must save nothing
# between boots and keep the end of the drive as phase2/write-tail.sh left it (2026-12-13).
KERNEL_ARGS="boot=casper nopersistent noprompt quiet splash"
# Third menu entry, "start-up timing log" (docs/boot-timing.md): no quiet/splash, so the start-up messages
# show on screen; emergency-info.bootlog switches on emergency-info-bootlog.service and the "Save boot logs"
# icon; a bigger kernel message buffer so dmesg keeps the whole start-up.
BOOTLOG_ARGS="boot=casper nopersistent noprompt emergency-info.bootlog log_buf_len=4M"
GRUB_TIMEOUT=3

MINT_ISO_NAME="linuxmint-${MINT_VERSION}-${MINT_EDITION}-64bit.iso"
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
BRANDING="$REPO/phase2/branding"
BRANDING_FILES=(splash.png shutdown.png grub-background.png wallpaper.png select_c.png grub-theme.txt)
MINT_KEY_FILE="${INFO_PREPPER_MINT_KEY:-$REPO/phase2/keys/linuxmint-iso-signing-key.asc}"

ROOT="${INFO_PREPPER_ROOT:-}"
OUT_ROOT="${INFO_PREPPER_OUT:-}"   # --out: where the build output, work and layers go (default: --root)
ROOT_SRC=INFO_PREPPER_ROOT          # where each folder came from, for the "in use" lines
OUT_SRC=INFO_PREPPER_OUT
# shellcheck source=phase2/config.sh
. "$REPO/phase2/config.sh"         # last fallback: make-stick.py's saved settings
ISO=""
ISO_SHA256=""
KIWIX_TAR=""
KIWIX_SHA256=""
LLAMA_DIR=""
EMBED_MODEL=""
EMBED_SHA256=""
NO_EMBED=0
SKIP_CHROOT=0
DRY_RUN=0
DOWNLOAD_ONLY=0
CLEAN=0
FAST=0
# Squashfs compression. The real drive gets xz (smallest). --fast (test builds only) uses zstd, which
# packs several times faster but makes a bigger image; see phase2/README.md for measured sizes.
COMP_FULL=(-comp xz -b 1M)
COMP_FAST=(-comp zstd -Xcompression-level 3 -b 1M)
# Raise a layer's version when you change how this script makes that layer (its inputs, such as the
# package lists and chroot-setup.sh, are hashed already), so old cached layers are not reused.
BASE_LAYER_VERSION=1
PACKAGES_LAYER_VERSION=1

usage() {
    cat <<EOF
Usage: sudo phase2/build-mint.sh --root DIR [options]

Builds the emergency-info live system from Linux Mint ${MINT_VERSION} ${MINT_EDITION^^} into DIR/phase2/out/.
Never writes to a USB drive.

Options:
  --root DIR           Your build folder (the same as content/stage.py --root, or set
                       INFO_PREPPER_ROOT). Uses DIR/phase2/cache (the downloads), and DIR/phase2/work,
                       DIR/phase2/out and DIR/phase2/layers unless --out says otherwise.
  --out DIR            Output folder (or set INFO_PREPPER_OUT; default: the --root folder): the
                       build goes into DIR/phase2/out/, with DIR/phase2/work and DIR/phase2/layers.
                       The downloads (ISO, Kiwix tools) stay in the --root folder's phase2/cache.
                       Without --root/--out or their variables, the folders make-stick.py saved in
                       ~/.config/emergency-info/config are used (under sudo: your own user's file).
  --iso FILE           Use this Mint ISO instead of downloading ${MINT_ISO_NAME}.
  --iso-sha256 HASH    Expected SHA-256 of --iso (default: Mint's published sha256sum.txt, after
                       checking its signature against Mint's pinned signing key).
  --kiwix-tar FILE     Use this kiwix-tools_linux-x86_64 tar.gz instead of downloading it.
  --kiwix-sha256 HASH  Expected SHA-256 of --kiwix-tar (default: the pinned one for ${KIWIX_VERSION}).
  --llama-dir DIR      Use llama-server-base and llama-server-avx2 from DIR instead of building
                       llama.cpp ${LLAMA_TAG} from source (needs git, cmake, g++).
  --embed-model FILE   Use this embedding model (.gguf) instead of downloading ${EMBED_MODEL_NAME}.
  --embed-sha256 HASH  Expected SHA-256 of --embed-model (default: the pinned one).
  --no-embed           Leave out the meaning model; the Ask a question page keeps its keyword order.
  --dry-run            Check the settings and tools, print the steps, change nothing.
  --download-only      Only download and check the ISO, the Kiwix tools, the embedding model and the
                       llama.cpp source into DIR/phase2/cache (steps 1, 2 and 2b), then stop.
                       make-stick.py uses it to fetch everything first.
  --clean              Forget the cached layers in phase2/layers and build from nothing (also
                       gets the newest packages from Mint's servers again).
  --fast               TEST BUILDS ONLY: pack the system with zstd instead of xz. Much faster, but
                       the image is bigger. Build again without --fast for a real drive.
  --skip-chroot        TESTING ONLY: skip the chroot step (no packages, no GRUB). The result
                       does not boot.
  -h, --help           Show this help.
EOF
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
note() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --root) ROOT="${2:?--root needs a folder}"; ROOT_SRC=--root; shift 2 ;;
        --out) OUT_ROOT="${2:?--out needs a folder}"; OUT_SRC=--out; shift 2 ;;
        --iso) ISO="${2:?--iso needs a file}"; shift 2 ;;
        --iso-sha256) ISO_SHA256="${2:?--iso-sha256 needs a hash}"; shift 2 ;;
        --kiwix-tar) KIWIX_TAR="${2:?--kiwix-tar needs a file}"; shift 2 ;;
        --kiwix-sha256) KIWIX_SHA256="${2:?--kiwix-sha256 needs a hash}"; shift 2 ;;
        --llama-dir) LLAMA_DIR="${2:?--llama-dir needs a folder}"; shift 2 ;;
        --embed-model) EMBED_MODEL="${2:?--embed-model needs a file}"; shift 2 ;;
        --embed-sha256) EMBED_SHA256="${2:?--embed-sha256 needs a hash}"; shift 2 ;;
        --no-embed) NO_EMBED=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --download-only) DOWNLOAD_ONLY=1; shift ;;
        --clean) CLEAN=1; shift ;;
        --fast) FAST=1; shift ;;
        --skip-chroot) SKIP_CHROOT=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown argument: $1" ;;
    esac
done

info_prepper_pick_folders
[ -n "$ROOT" ] || { usage >&2; die "give your build folder with --root DIR (or set INFO_PREPPER_ROOT, or save it in $(info_prepper_config_file) by running make-stick.py once)"; }
[ "$(uname -s)" = "Linux" ] || die "this script runs on Linux only"
case "$ROOT" in /*) ;; *) ROOT="$PWD/$ROOT" ;; esac
[ "$ROOT" != "/" ] || die "--root cannot be /"
[ -n "$OUT_ROOT" ] || { OUT_ROOT="$ROOT"; OUT_SRC="the build folder"; }
case "$OUT_ROOT" in /*) ;; *) OUT_ROOT="$PWD/$OUT_ROOT" ;; esac
[ "$OUT_ROOT" != "/" ] || die "--out cannot be /"
info_prepper_say_folders
for hash in "$ISO_SHA256" "$KIWIX_SHA256" "$EMBED_SHA256"; do
    [ -z "$hash" ] || [[ "$hash" =~ ^[0-9a-fA-F]{64}$ ]] || die "not a SHA-256 hash: $hash"
done
[ -z "$ISO" ] || [ -f "$ISO" ] || die "ISO not found: $ISO"
[ -z "$KIWIX_TAR" ] || [ -f "$KIWIX_TAR" ] || die "Kiwix tools file not found: $KIWIX_TAR"
[ -z "$EMBED_MODEL" ] || [ -f "$EMBED_MODEL" ] || die "embedding model not found: $EMBED_MODEL"
if [ -n "$LLAMA_DIR" ]; then
    case "$LLAMA_DIR" in /*) ;; *) LLAMA_DIR="$PWD/$LLAMA_DIR" ;; esac
    for v in base avx2; do
        [ -x "$LLAMA_DIR/llama-server-$v" ] || die "--llama-dir: $LLAMA_DIR/llama-server-$v missing or not executable"
    done
fi
[ $((ESP_MB + LIVE_MB)) -le "$TAIL_MB_SMALL" ] || die "settings: ESP_MB + LIVE_MB is bigger than the 8 GB tail"
for f in "${BRANDING_FILES[@]}"; do
    [ -s "$BRANDING/$f" ] || die "missing $BRANDING/$f (run phase2/branding/render.sh)"
done

CACHE="$ROOT/phase2/cache"
WORK="$OUT_ROOT/phase2/work"
OUT="$OUT_ROOT/phase2/out"
LAYERS="$OUT_ROOT/phase2/layers"
ROOTFS="$WORK/rootfs"
if [ "$FAST" -eq 1 ]; then COMP=("${COMP_FAST[@]}"); else COMP=("${COMP_FULL[@]}"); fi

need=(curl sha256sum gpg xorriso unsquashfs mksquashfs tar flock)
[ "$SKIP_CHROOT" -eq 1 ] || need+=(chroot mount umount)
# Building llama.cpp from source (step 2b) needs git, cmake and a C++ compiler.
[ "$NO_EMBED" -eq 1 ] || [ -n "$LLAMA_DIR" ] || need+=(git cmake g++ make)
missing=()
for tool in "${need[@]}"; do command -v "$tool" >/dev/null || missing+=("$tool"); done
[ "${#missing[@]}" -eq 0 ] || die "missing tools: ${missing[*]} (sudo apt install curl gnupg xorriso squashfs-tools git cmake g++ make)"

if [ "$DRY_RUN" -eq 1 ]; then
    note "Dry run. Nothing is downloaded or changed. The build would:"
    [ "$OUT_ROOT" = "$ROOT" ] || note "  (downloads in $CACHE; output, work and layers in $OUT_ROOT/phase2)"
    note "  1. get ${ISO:-$CACHE/$MINT_ISO_NAME} (from $MINT_MIRROR/$MINT_VERSION/) and check its SHA-256"
    [ -n "$ISO_SHA256" ] || note "     against sha256sum.txt, signed by Mint's key $MINT_KEY_FPR"
    note "  2. get ${KIWIX_TAR:-the Kiwix tools from $KIWIX_URL} and check its SHA-256"
    if [ "$NO_EMBED" -eq 1 ]; then
        note "  2b. (--no-embed: no meaning model for the Ask a question page)"
    else
        note "  2b. get ${EMBED_MODEL:-the embedding model $EMBED_MODEL_URL} and check its SHA-256;"
        if [ -n "$LLAMA_DIR" ]; then
            note "      use llama-server-base and llama-server-avx2 from $LLAMA_DIR"
        else
            note "      build llama.cpp $LLAMA_TAG (commit $LLAMA_COMMIT) from $LLAMA_REPO into $CACHE"
            note "      (two static llama-server programs: any x86-64, and AVX2; kept for the next build)"
        fi
    fi
    note "  (if nothing changed since the last build, stop there: already up to date)"
    [ "$CLEAN" -eq 0 ] || note "  (--clean: first delete the cached layers in $LAYERS)"
    note "  3. unpack the ISO's system image into $LAYERS/base (kept; redone only for a new ISO)"
    note "  4. packages layer in $LAYERS/packages (kept; redone only when the package lists or"
    note "     chroot-setup.sh change):"
    if [ "$SKIP_CHROOT" -eq 1 ]; then
        note "     (skipped: --skip-chroot)"
    else
        note "     chroot-setup.sh packages: nginx, wmctrl, GRUB (UEFI and legacy BIOS), strip the system, no installer"
    fi
    note "  5. stack the layers at $ROOTFS, copy in $REPO/phase2/rootfs/, the pictures in $BRANDING/"
    note "     the Kiwix tools (/opt/kiwix) and the meaning model (/opt/llama)"
    [ "$SKIP_CHROOT" -eq 1 ] || note "     chroot-setup.sh configure: services on, boot splash, a new initrd that carries it, boot menu fonts"
    note "  6. pack it ($([ "$FAST" -eq 1 ] && echo "zstd, TEST BUILD" || echo xz)) into $OUT/live/casper/filesystem.squashfs and fill $OUT/esp/ and $OUT/bios/"
    note "  7. check it fits: EFI partition ${ESP_MB} MB, Linux partition ${LIVE_MB} MB (8 GB tail)"
    exit 0
fi

[ "$(id -u)" -eq 0 ] || die "run with sudo (unpacking the system image keeps file owners; the chroot needs root)"

# Fake root (DEV 2026-12-13, docs/rootless-build.md): inside a rootless podman container (a user namespace)
# we are root only there. File owners map to the user's subuids, overlayfs needs "userxattr" and device
# nodes cannot be made, so they are listed when unpacking and handed back to mksquashfs as pseudo files.
# A real root (sudo) build is unchanged. Layers made one way are not reused the other way (the keys differ).
FAKE_ROOT=0
if ! grep -qE '^ *0 +0 +4294967295 *$' /proc/self/uid_map 2>/dev/null; then
    FAKE_ROOT=1
    note "  Running as root in a user namespace (rootless container): fake-root build."
fi

# ---- safety: never delete through a mount ------------------------------------------------------

mounts_under() {  # print mount points at or under $1
    local dir
    dir=$(realpath -m "$1")
    awk '{print $5}' /proc/self/mountinfo | sed 's/\\040/ /g' | while read -r m; do
        case "$m" in "$dir"|"$dir"/*) printf '%s\n' "$m" ;; esac
    done
}

CHROOT_MOUNTS=()
VIEW_MOUNTED=0
unmount_view() {  # the stacked layers at $ROOTFS (overlayfs)
    if [ "$VIEW_MOUNTED" -eq 1 ]; then
        umount "$ROOTFS" 2>/dev/null || umount -l "$ROOTFS"
        VIEW_MOUNTED=0
    fi
}
unmount_chroot() {
    local i
    for ((i=${#CHROOT_MOUNTS[@]}-1; i>=0; i--)); do
        umount -l "${CHROOT_MOUNTS[$i]}" 2>/dev/null || true
    done
    CHROOT_MOUNTS=()
    if [ -e "$ROOTFS/etc/resolv.conf.emergency-info" ] || [ -L "$ROOTFS/etc/resolv.conf.emergency-info" ]; then
        rm -f "$ROOTFS/etc/resolv.conf"
        mv "$ROOTFS/etc/resolv.conf.emergency-info" "$ROOTFS/etc/resolv.conf"
    fi
}
trap 'unmount_chroot; unmount_view' EXIT

clean_dir() {  # empty a folder we own, refusing if anything is mounted inside it
    local dir="$1"
    if [ -n "$(mounts_under "$dir")" ]; then
        die "something is still mounted under $dir; unmount it first: $(mounts_under "$dir" | tr '\n' ' ')"
    fi
    rm -rf --one-file-system "$dir"
    mkdir -p "$dir"
}

sha256_of() { sha256sum "$1" | cut -d' ' -f1; }

check_sha256() {  # file expected-hash what [cached]
    # With "cached" (a file this script downloaded into $CACHE), a bad file is deleted, so the next
    # run downloads it fresh instead of failing on the same file again.
    local got
    got=$(sha256_of "$1")
    if [ "${got,,}" != "${2,,}" ]; then
        if [ "${4:-}" = cached ]; then
            rm -f -- "$1" "$1.done"
            die "$3: SHA-256 does not match (got $got, expected $2). The bad download was deleted; run again to download it fresh."
        fi
        die "$3: SHA-256 does not match (got $got, expected $2). Delete $1 and run again."
    fi
    note "  SHA-256 OK: $3"
}

check_mint_signature() {  # sums-file signature-file: die unless signed by the pinned Mint key
    local gh status
    [ -s "$MINT_KEY_FILE" ] || die "Mint's signing key is missing: $MINT_KEY_FILE"
    gh=$(mktemp -d)
    if ! gpg --homedir "$gh" --batch --quiet --import "$MINT_KEY_FILE" 2>/dev/null \
       || ! gpg --homedir "$gh" --batch --with-colons --fingerprint 2>/dev/null \
            | awk -F: '$1 == "fpr" {print $10}' | grep -qx "$MINT_KEY_FPR"; then
        rm -rf -- "$gh"
        die "$MINT_KEY_FILE is not Mint's signing key (fingerprint $MINT_KEY_FPR)"
    fi
    # VALIDSIG's last field is the primary key's fingerprint: a good signature by the pinned key only.
    status=$(gpg --homedir "$gh" --batch --status-fd 1 --verify "$2" "$1" 2>/dev/null || true)
    rm -rf -- "$gh"
    awk '$1 == "[GNUPG:]" && $2 == "VALIDSIG" {print $NF}' <<<"$status" | grep -qx "$MINT_KEY_FPR"
}

mkdir -p "$CACHE"
# One build at a time per build folder: the downloads in cache/ (and, without --out, the cached
# layers and out/) are shared.
if ! { exec 9>"$ROOT/phase2/build.lock"; } 2>/dev/null; then
    [ "$FAKE_ROOT" -eq 1 ] && die "cannot write $ROOT/phase2/build.lock: an earlier build run with sudo left it (and probably the rest of $ROOT/phase2) owned by root, which a rootless build cannot write. Give the folders back to you once with: sudo chown -R \"\$USER:\" $ROOT/phase2$([ "$OUT_ROOT" = "$ROOT" ] || printf " %s/phase2" "$OUT_ROOT")"
    die "cannot write $ROOT/phase2/build.lock"
fi
flock -n 9 || die "another build-mint.sh is already running for $ROOT; wait for it to finish"
BUILD_START=$(date +%s)

# ---- 1. Mint ISO -------------------------------------------------------------------------------

step "1. Linux Mint ${MINT_VERSION} ${MINT_EDITION^^} ISO"
# The ISO is downloaded once into $CACHE and kept: later builds reuse it (checking its SHA-256 every
# time) until MINT_VERSION changes. "$ISO.done" marks a finished download; without it, curl resumes.
ISO_FROM=given
ISO_CHECKED="SHA-256 given with --iso-sha256 (no signature check)"
if [ -z "$ISO" ]; then
    ISO_FROM=cached
    ISO="$CACHE/$MINT_ISO_NAME"
    [ -f "$ISO" ] || rm -f -- "$ISO.done"
    if [ ! -f "$ISO.done" ]; then
        note "  downloading $MINT_ISO_NAME into $CACHE (about 3 GB, once; resumes if stopped)"
        curl -fL --retry 3 -C - -o "$ISO" "$MINT_MIRROR/$MINT_VERSION/$MINT_ISO_NAME"
        touch "$ISO.done"
    else
        note "  already downloaded, not downloading again: $ISO"
    fi
fi
if [ -z "$ISO_SHA256" ]; then
    # The list and its signature are saved in $CACHE as a pair and checked on every run, the saved
    # pair too (it is used when the mirror cannot be reached).
    sums="$CACHE/sha256sum-$MINT_VERSION.txt"
    sig="$sums.gpg"
    rm -f -- "$sums.new" "$sig.new"
    if curl -fsSL --retry 5 --retry-delay 5 -o "$sums.new" "$MINT_MIRROR/$MINT_VERSION/sha256sum.txt" \
       && curl -fsSL --retry 5 --retry-delay 5 -o "$sig.new" "$MINT_MIRROR/$MINT_VERSION/sha256sum.txt.gpg"; then
        if ! check_mint_signature "$sums.new" "$sig.new"; then
            rm -f -- "$sums.new" "$sig.new"
            die "Mint's sha256sum.txt from $MINT_MIRROR does not carry a good signature from Mint's signing key ($MINT_KEY_FPR). Not trusting it. Try again later or another mirror (MINT_MIRROR in this script)."
        fi
        mv -- "$sums.new" "$sums"
        mv -- "$sig.new" "$sig"
    else
        rm -f -- "$sums.new" "$sig.new"
        [ -s "$sums" ] && [ -s "$sig" ] || die "could not download Mint's sha256sum.txt and sha256sum.txt.gpg"
        note "  could not download sha256sum.txt (or its signature); using the pair saved on an earlier run"
        check_mint_signature "$sums" "$sig" \
            || die "the saved $sums does not carry a good signature from Mint's signing key; delete it and $sig and run again"
    fi
    note "  signature OK: sha256sum.txt is signed by Mint's key $MINT_KEY_FPR"
    ISO_CHECKED="Mint's sha256sum.txt, signature checked against key $MINT_KEY_FPR"
    ISO_SHA256=$(awk -v n="$MINT_ISO_NAME" '{f=$2; sub(/^\*/, "", f)} f == n {print $1}' \
        "$sums")
    [ -n "$ISO_SHA256" ] || die "$MINT_ISO_NAME is not listed in Mint's sha256sum.txt"
fi
check_sha256 "$ISO" "$ISO_SHA256" "$(basename "$ISO")" "$ISO_FROM"

# ---- 2. Kiwix tools ----------------------------------------------------------------------------

step "2. Kiwix tools (kiwix-serve, kiwix-manage)"
KIWIX_FROM=given
if [ -z "$KIWIX_TAR" ]; then
    KIWIX_FROM=cached
    KIWIX_TAR="$CACHE/$(basename "$KIWIX_URL")"
    if [ ! -f "$KIWIX_TAR" ]; then   # download beside it first, so a cut-off download is never kept
        curl -fsSL --retry 3 -o "$KIWIX_TAR.part" "$KIWIX_URL"
        mv -- "$KIWIX_TAR.part" "$KIWIX_TAR"
    fi
    [ -n "$KIWIX_SHA256" ] || KIWIX_SHA256="$KIWIX_PINNED_SHA256"
fi
[ -n "$KIWIX_SHA256" ] || die "no SHA-256 for the Kiwix tools; give --kiwix-sha256"
check_sha256 "$KIWIX_TAR" "$KIWIX_SHA256" "$(basename "$KIWIX_TAR")" "$KIWIX_FROM"

# ---- 2b. meaning model for the Ask a question page ----------------------------------------------

llama_source() {  # clone the pinned llama.cpp tag into $CACHE and check it is the pinned commit
    local src="$CACHE/llama.cpp-$LLAMA_TAG" head
    if [ -d "$src/.git" ] && [ "$(git -C "$src" rev-parse HEAD 2>/dev/null)" = "$LLAMA_COMMIT" ]; then
        printf '%s\n' "$src"; return 0
    fi
    rm -rf -- "$src" "$src.part"
    git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$LLAMA_TAG" "$LLAMA_REPO" "$src.part" >&2 \
        || die "could not download llama.cpp $LLAMA_TAG from $LLAMA_REPO"
    head=$(git -C "$src.part" rev-parse HEAD)
    [ "$head" = "$LLAMA_COMMIT" ] || die "llama.cpp $LLAMA_TAG is commit $head, not the pinned $LLAMA_COMMIT; refusing it"
    mv -- "$src.part" "$src"
    printf '%s\n' "$src"
}

llama_build() {  # build the two static llama-server programs into $1
    local dest="$1" src v flags
    src=$(llama_source)
    rm -rf -- "$dest.part"
    mkdir -p "$dest.part"
    for v in base avx2; do
        # base: any x86-64 processor (SSE only), for old laptops; avx2: Haswell (2013) and newer.
        if [ "$v" = base ]; then
            flags=(-DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_FMA=OFF -DGGML_F16C=OFF -DGGML_BMI2=OFF)
        else
            flags=(-DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_BMI2=ON)
        fi
        note "  building llama-server ($v) from llama.cpp $LLAMA_TAG (a few minutes)"
        cmake -S "$src" -B "$CACHE/llama-build-$v" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
            -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF \
            -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_APP=OFF \
            -DCMAKE_EXE_LINKER_FLAGS=-static "${flags[@]}" >"$CACHE/llama-build-$v.log" 2>&1 \
            || die "llama.cpp configure ($v) failed; see $CACHE/llama-build-$v.log"
        cmake --build "$CACHE/llama-build-$v" --target llama-server -j "$(nproc)" >>"$CACHE/llama-build-$v.log" 2>&1 \
            || die "llama.cpp build ($v) failed; see $CACHE/llama-build-$v.log"
        install -m 0755 "$CACHE/llama-build-$v/bin/llama-server" "$dest.part/llama-server-$v"
    done
    "$dest.part/llama-server-base" --version >/dev/null 2>&1 || die "the llama-server just built does not run"
    rm -rf -- "$CACHE/llama-build-base" "$CACHE/llama-build-avx2"
    rm -rf -- "$dest"
    mv -- "$dest.part" "$dest"
}

EMBED_INFO="left out (--no-embed): the Ask a question page keeps its keyword order"
if [ "$NO_EMBED" -eq 0 ]; then
    step "2b. Meaning model for the Ask a question page (llama.cpp llama-server, ${EMBED_MODEL_NAME})"
    EMBED_FROM=given
    if [ -z "$EMBED_MODEL" ]; then
        EMBED_FROM=cached
        EMBED_MODEL="$CACHE/$EMBED_MODEL_NAME"
        if [ ! -f "$EMBED_MODEL" ]; then
            curl -fsSL --retry 3 -o "$EMBED_MODEL.part" "$EMBED_MODEL_URL"
            mv -- "$EMBED_MODEL.part" "$EMBED_MODEL"
        fi
        [ -n "$EMBED_SHA256" ] || EMBED_SHA256="$EMBED_PINNED_SHA256"
    fi
    [ -n "$EMBED_SHA256" ] || die "no SHA-256 for the embedding model; give --embed-sha256"
    check_sha256 "$EMBED_MODEL" "$EMBED_SHA256" "$(basename "$EMBED_MODEL")" "$EMBED_FROM"
    if [ -n "$LLAMA_DIR" ]; then
        LLAMA_FROM="given ($LLAMA_DIR)"
    elif [ "$DOWNLOAD_ONLY" -eq 1 ]; then
        llama_source >/dev/null
        note "  llama.cpp $LLAMA_TAG source downloaded (commit $LLAMA_COMMIT); it is built by the next full run"
    else
        LLAMA_DIR="$CACHE/llama-server-$LLAMA_TAG-v$LLAMA_BUILD_VERSION"
        if [ -x "$LLAMA_DIR/llama-server-base" ] && [ -x "$LLAMA_DIR/llama-server-avx2" ]; then
            LLAMA_FROM="built earlier ($LLAMA_DIR)"
        else
            llama_build "$LLAMA_DIR"
            LLAMA_FROM="built now"
        fi
        note "  llama-server: llama.cpp $LLAMA_TAG, commit $LLAMA_COMMIT, $LLAMA_FROM"
    fi
    if [ -n "$LLAMA_DIR" ]; then
        LLAMA_ID=$(cat "$LLAMA_DIR/llama-server-base" "$LLAMA_DIR/llama-server-avx2" | sha256sum | cut -d' ' -f1)
        EMBED_INFO="$(basename "$EMBED_MODEL") (sha256 $EMBED_SHA256); llama-server $LLAMA_FROM, programs sha256 $LLAMA_ID"
    fi
fi

if [ "$DOWNLOAD_ONLY" -eq 1 ]; then
    note ""
    note "Downloads done (--download-only): the ISO, the Kiwix tools and the meaning model are in $CACHE. Nothing was built."
    exit 0
fi

# ---- what changed since the last build? --------------------------------------------------------

key_of() { printf '%s\n' "$@" | sha256sum | cut -d' ' -f1; }
tree_hash() {  # names, types, modes, link targets and contents of every file under $1
    (cd "$1" && { find . -printf '%P\t%y\t%m\t%l\n' | LC_ALL=C sort
                  find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum; }) | sha256sum | cut -d' ' -f1
}
# The small start-up file built into both GRUBs (UEFI and legacy BIOS): it finds the EFI partition
# and reads the menu from it (esp/boot/grub/grub.cfg), so the menu and kernel options can change
# without a rebuild. Kept free of the build id so the packages layer, which makes GRUB, can be reused.
GRUB_EMBED='# Embedded in BOOTX64.EFI and core.img by phase2/build-mint.sh.
search --no-floppy --set=root --file /prepper-boot.id
set prefix=($root)/boot/grub
configfile ($root)/boot/grub/grub.cfg'

BASE_KEY=$(key_of "base v$BASE_LAYER_VERSION" "${ISO_SHA256,,}")
# Layers a fake-root build made hold subuid owners and user.overlay.* whiteouts; a root build's hold real
# owners and trusted.overlay.*. Neither may reuse the other's (a root build's key is as before).
[ "$FAKE_ROOT" -eq 0 ] || BASE_KEY=$(key_of "$BASE_KEY" "fake-root")
PACKAGES_KEY=$(key_of "packages v$PACKAGES_LAYER_VERSION" "$BASE_KEY" "skip-chroot=$SKIP_CHROOT" "$GRUB_EMBED" \
    "$(cat "$REPO"/phase2/packages-{add,remove,keep}.txt "$REPO/phase2/chroot-setup.sh" | sha256sum)")
BUILD_KEY=$(key_of "build" "$PACKAGES_KEY" "${KIWIX_SHA256,,}" "embed: $EMBED_INFO" "${COMP[*]}" "$(tree_hash "$REPO/phase2/rootfs")" \
    "$(cd "$BRANDING" && sha256sum "${BRANDING_FILES[@]}")" "$(sha256_of "$REPO/phase2/build-mint.sh")")

clean_dir "$WORK"
if [ "$CLEAN" -eq 0 ] && [ "$(cat "$OUT/BUILD-KEY" 2>/dev/null)" = "$BUILD_KEY" ] \
   && [ -s "$OUT/live/casper/filesystem.squashfs" ] && [ -s "$OUT/esp/EFI/BOOT/BOOTX64.EFI" ] && [ -s "$OUT/BUILD-INFO.txt" ]; then
    step "Already up to date"
    note "  Nothing changed since the last build (same ISO, package lists, rootfs files, pictures, Kiwix"
    note "  tools, meaning model, compression and build scripts). Keeping $OUT:"
    sed 's/^/  /' "$OUT/BUILD-INFO.txt"
    note ""
    note "Done. Output in $OUT (esp/, live/ and bios/). Use --clean to build from nothing anyway."
    exit 0
fi

# Can the layers be stacked with overlayfs here? If not, every build is a full one in $ROOTFS.
USE_LAYERS=1
LAYERS_WHY=""
if [ -n "${INFO_PREPPER_NO_OVERLAY:-}" ]; then   # tests only
    USE_LAYERS=0; LAYERS_WHY="INFO_PREPPER_NO_OVERLAY is set"
elif [[ "$OUT_ROOT" == *[,:]* ]]; then
    USE_LAYERS=0; LAYERS_WHY="the output folder's path has a comma or colon"
else
    mkdir -p "$WORK/probe/lower" "$WORK/probe/upper" "$WORK/probe/work" "$WORK/probe/view" "$LAYERS"
    # A user namespace (fake root) may mount overlayfs only with userxattr (kernel 5.11 and later).
    OVERLAY_EXTRA=""; [ "$FAKE_ROOT" -eq 0 ] || OVERLAY_EXTRA=",userxattr"
    if mount -t overlay overlay -o "lowerdir=$WORK/probe/lower,upperdir=$WORK/probe/upper,workdir=$WORK/probe/work$OVERLAY_EXTRA" \
         "$WORK/probe/view" 2>/dev/null; then
        umount "$WORK/probe/view"
    else
        USE_LAYERS=0; LAYERS_WHY="overlayfs cannot be mounted in $WORK"
    fi
    rm -rf --one-file-system "$WORK/probe"
fi

if [ "$CLEAN" -eq 1 ]; then
    note "  --clean: deleting the cached layers in $LAYERS"
    clean_dir "$LAYERS"
fi

mount_view() {  # upper-dir overlay-work-dir lower-dirs (colon list, top first): stack them at $ROOTFS
    mkdir -p "$1" "$2" "$ROOTFS"
    mount -t overlay overlay -o "lowerdir=$3,upperdir=$1,workdir=$2${OVERLAY_EXTRA:-}" "$ROOTFS"
    VIEW_MOUNTED=1
}

mount_chroot() {
    local m
    for m in dev dev/pts proc sys; do
        mkdir -p "$ROOTFS/$m"
        case "$m" in
            # Fake root (rootless podman): /dev is a tmpfs whose null, zero, random, tty... are bind mounts of
            # their own, so a plain bind would give the chroot empty files in their place; take the whole tree.
            dev) if [ "$FAKE_ROOT" -eq 1 ]; then mount --rbind /dev "$ROOTFS/dev"; else mount --bind /dev "$ROOTFS/dev"; fi ;;
            dev/pts) [ "$FAKE_ROOT" -eq 1 ] && continue          # already in the --rbind of /dev
                     mount --bind /dev/pts "$ROOTFS/dev/pts" ;;
            proc) mount -t proc proc "$ROOTFS/proc" ;;
            sys) mount -t sysfs sys "$ROOTFS/sys" 2>/dev/null || mount --rbind /sys "$ROOTFS/sys" ;;
            *) mount --bind "/$m" "$ROOTFS/$m" ;;
        esac
        CHROOT_MOUNTS+=("$ROOTFS/$m")
    done
}

# ---- 3. unpack ---------------------------------------------------------------------------------

step "3. Unpack the ISO's system image"
unpack_iso() {  # iso-folder rootfs-folder
    mkdir -p "$1"
    xorriso -osirrox on -indev "$ISO" -extract /casper "$1/casper" -extract /.disk "$1/.disk" \
        2>&1 | grep -v '^xorriso : UPDATE' || true
    [ -f "$1/casper/filesystem.squashfs" ] || die "no casper/filesystem.squashfs in the ISO. Is it a Mint live ISO?"
    : > "$1/devices.pseudo"
    if [ "$FAKE_ROOT" -eq 1 ]; then
        # Device nodes cannot be made in a user namespace: leave them out here and keep them as mksquashfs
        # pseudo-file lines (name, type, octal mode, uid, gid, major, minor), added back when packing.
        unsquashfs -lln "$1/casper/filesystem.squashfs" | awk '
            function mode(p,   m, i, c, bits) {
                m = 0
                for (i = 2; i <= 10; i++) {
                    c = substr(p, i, 1); bits = 0
                    if (c ~ /[rwxst]/) bits = 1
                    m = m * 2 + bits
                }
                if (substr(p, 4, 1) ~ /[sS]/) m += 2048
                if (substr(p, 7, 1) ~ /[sS]/) m += 1024
                if (substr(p, 10, 1) ~ /[tT]/) m += 512
                return sprintf("%o", m)
            }
            $1 ~ /^[cb]/ {
                split($2, o, "/"); maj = $3; sub(/,$/, "", maj)
                path = $NF; sub(/^squashfs-root\//, "", path)
                print path, substr($1, 1, 1), mode($1), o[1], o[2], maj, $4
            }' > "$1/devices.pseudo"
        cut -d' ' -f1 "$1/devices.pseudo" > "$1/devices.exclude"
        note "  fake root: $(grep -c . "$1/devices.pseudo") device node(s) kept aside for packing"
        unsquashfs -q -exclude-file "$1/devices.exclude" -d "$2" "$1/casper/filesystem.squashfs"
    else
        unsquashfs -q -d "$2" "$1/casper/filesystem.squashfs"
    fi
    rm -f "$1/casper/filesystem.squashfs"   # unpacked now; the ISO keeps it
    [ -f "$2/etc/linuxmint/info" ] || die "the system image is not Linux Mint (no /etc/linuxmint/info)"
}
BASE="$LAYERS/base"
PKG="$LAYERS/packages"
BASE_DONE=reused
PACKAGES_DONE=reused
if [ "$USE_LAYERS" -eq 1 ]; then
    if [ "$(cat "$BASE/KEY" 2>/dev/null)" = "$BASE_KEY" ]; then
        note "  already unpacked (same ISO), reusing $BASE"
    else
        note "  new ISO or first build: starting fresh (deleting any older layers in $LAYERS)"
        clean_dir "$LAYERS"
        unpack_iso "$BASE/iso" "$BASE/rootfs"
        echo "$BASE_KEY" > "$BASE/KEY"
        BASE_DONE=made
    fi
    ISO_DIR="$BASE/iso"
else
    note "  no cached layers ($LAYERS_WHY): full build"
    unpack_iso "$WORK/iso" "$ROOTFS"
    ISO_DIR="$WORK/iso"
    BASE_DONE=made
fi
KERNEL=$(find "$ISO_DIR/casper" -maxdepth 1 -name 'vmlinuz*' | sort | head -n1)
INITRD=$(find "$ISO_DIR/casper" -maxdepth 1 -name 'initrd*' | sort | head -n1)
[ -n "$KERNEL" ] && [ -n "$INITRD" ] || die "no kernel (vmlinuz) or initrd in the ISO's casper folder"

# ---- 4. packages -------------------------------------------------------------------------------

step "4. Packages: add, make GRUB, strip the system (chroot)"
packages_step() {  # run "chroot-setup.sh packages" in $ROOTFS; its results (outside the system) go to $1
    local out="$1"
    mkdir -p "$out" "$ROOTFS/tmp/emergency-info-lists"
    install -m 0755 "$REPO/phase2/chroot-setup.sh" "$ROOTFS/tmp/chroot-setup.sh"
    cp "$REPO"/phase2/packages-{add,remove,keep}.txt "$ROOTFS/tmp/emergency-info-lists/"
    printf '%s\n' "$GRUB_EMBED" > "$ROOTFS/tmp/emergency-info-grub.cfg"
    if [ "$SKIP_CHROOT" -eq 1 ]; then
        note "  skipped (--skip-chroot): no packages, no GRUB. This build will NOT boot."
        printf 'not a real GRUB: built with --skip-chroot\n' > "$ROOTFS/tmp/BOOTX64.EFI"
        mkdir -p "$ROOTFS/tmp/emergency-info-bios"
        printf 'not a real GRUB: built with --skip-chroot\n' > "$ROOTFS/tmp/emergency-info-bios/core.img"
        printf 'not a real GRUB: built with --skip-chroot\n' > "$ROOTFS/tmp/emergency-info-bios/boot.img"
        : > "$ROOTFS/tmp/packages-removed.txt"
        # Stand-ins for what the real step does to the system, so tests can follow them through the
        # layers: a file from the package lists, and a removed folder of the ISO's system.
        mkdir -p "$ROOTFS/var/lib/emergency-info-skip-chroot"
        cat "$ROOTFS"/tmp/emergency-info-lists/*.txt > "$ROOTFS/var/lib/emergency-info-skip-chroot/package-lists.txt"
        rm -rf "$ROOTFS/usr/share/doc/emergency-info-skip-chroot-removes"
    else
        mount_chroot
        if [ -e "$ROOTFS/etc/resolv.conf" ] || [ -L "$ROOTFS/etc/resolv.conf" ]; then
            mv "$ROOTFS/etc/resolv.conf" "$ROOTFS/etc/resolv.conf.emergency-info"
        fi
        cp -L /etc/resolv.conf "$ROOTFS/etc/resolv.conf"
        chroot "$ROOTFS" /tmp/chroot-setup.sh packages /tmp/emergency-info-lists /tmp/BOOTX64.EFI \
            /tmp/emergency-info-grub.cfg /tmp/emergency-info-bios
        unmount_chroot
    fi
    mv "$ROOTFS/tmp/BOOTX64.EFI" "$out/BOOTX64.EFI"
    mv "$ROOTFS/tmp/emergency-info-bios/core.img" "$ROOTFS/tmp/emergency-info-bios/boot.img" "$out/"
    mv "$ROOTFS/tmp/packages-removed.txt" "$out/packages-removed.txt"
    rm -rf "$ROOTFS/tmp/emergency-info-bios" "$ROOTFS/tmp/chroot-setup.sh" "$ROOTFS/tmp/emergency-info-lists" \
        "$ROOTFS/tmp/emergency-info-grub.cfg"
}
if [ "$USE_LAYERS" -eq 1 ]; then
    if [ "$(cat "$PKG/KEY" 2>/dev/null)" = "$PACKAGES_KEY" ]; then
        note "  package lists and chroot-setup.sh unchanged: reusing the packages layer made $(cat "$PKG/DATE" 2>/dev/null || echo earlier)"
        note "  (use --clean to get the newest packages from Mint's servers again)"
    else
        note "  package lists, chroot-setup.sh or the ISO changed (or first build): making the packages layer"
        clean_dir "$PKG"
        mount_view "$PKG/upper" "$PKG/overlay-work" "$BASE/rootfs"
        packages_step "$PKG/out"
        unmount_view
        rm -rf --one-file-system "$PKG/overlay-work"
        date -u '+%Y-%m-%d %H:%M UTC' > "$PKG/DATE"
        echo "$PACKAGES_KEY" > "$PKG/KEY"
        PACKAGES_DONE=made
    fi
    PKG_OUT="$PKG/out"
    # The system as packed: the ISO's, then the packages layer, then this build's own changes on top.
    mount_view "$WORK/upper" "$WORK/overlay-work" "$PKG/upper:$BASE/rootfs"
else
    PKG_OUT="$WORK/packages-out"
    packages_step "$PKG_OUT"
    PACKAGES_DONE=made
fi

# ---- 5. our files and settings -----------------------------------------------------------------

step "5. Copy in the emergency-info files and the Kiwix tools, then configure (chroot)"
cp -a --no-preserve=ownership "$REPO/phase2/rootfs/." "$ROOTFS/"
mkdir -p "$ROOTFS/opt/kiwix"
tar -xzf "$KIWIX_TAR" -C "$ROOTFS/opt/kiwix" --strip-components=1 --no-same-owner
for tool in kiwix-serve kiwix-manage; do
    [ -x "$ROOTFS/opt/kiwix/$tool" ] || die "$tool missing from $(basename "$KIWIX_TAR")"
done
# The meaning model for the Ask a question page (emergency-info-embed.service runs it; embed-start.sh).
rm -rf -- "$ROOTFS/opt/llama"
if [ "$NO_EMBED" -eq 0 ]; then
    install -D -m 0755 "$LLAMA_DIR/llama-server-base" "$ROOTFS/opt/llama/llama-server-base"
    install -m 0755 "$LLAMA_DIR/llama-server-avx2" "$ROOTFS/opt/llama/llama-server-avx2"
    install -D -m 0644 "$EMBED_MODEL" "$ROOTFS/opt/llama/models/embed.gguf"
    printf '%s\n' "$EMBED_INFO" > "$ROOTFS/opt/llama/ABOUT.txt"
fi
# Boot splash (Plymouth theme from phase2/rootfs/) and desktop wallpaper pictures.
install -m 0644 "$BRANDING/splash.png" "$BRANDING/shutdown.png" "$ROOTFS/usr/share/plymouth/themes/emergency-info/"
install -D -m 0644 "$BRANDING/wallpaper.png" "$ROOTFS/usr/share/backgrounds/emergency-info/wallpaper.png"
# chroot-setup.sh builds the new initrd for the kernel that matches this one byte for byte.
cp "$KERNEL" "$ROOTFS/tmp/emergency-info-vmlinuz"
install -m 0755 "$REPO/phase2/chroot-setup.sh" "$ROOTFS/tmp/chroot-setup.sh"
if [ "$SKIP_CHROOT" -eq 1 ]; then
    note "  skipped (--skip-chroot): no services, no initrd. This build will NOT boot."
    cp "$INITRD" "$ROOTFS/tmp/initrd"
    mkdir -p "$ROOTFS/tmp/emergency-info-grub-fonts"
    for font in dejavu-sans-18 dejavu-sans-bold-20; do
        printf 'not a real font: built with --skip-chroot\n' > "$ROOTFS/tmp/emergency-info-grub-fonts/$font.pf2"
    done
    : > "$ROOTFS/tmp/filesystem.manifest"
else
    mount_chroot
    chroot "$ROOTFS" /tmp/chroot-setup.sh configure /tmp/emergency-info-vmlinuz
    unmount_chroot
fi

# ---- 6. pack -----------------------------------------------------------------------------------

step "6. Pack the system image and fill the output folders"
BUILD_ID="emergency-info-$(date -u +%Y%m%d-%H%M%S)"
clean_dir "$OUT"
mkdir -p "$OUT/esp/EFI/BOOT" "$OUT/esp/boot/grub" "$OUT/esp/casper" "$OUT/live/casper" "$OUT/bios"
cat > "$OUT/esp/boot/grub/grub.cfg" <<EOF
# Boot menu of the emergency-info live system, made by phase2/build-mint.sh ($BUILD_ID).
set timeout=$GRUB_TIMEOUT
set default=0
# Picture and fonts (phase2/branding/). If they do not load, GRUB keeps its plain text menu.
if loadfont \$prefix/themes/emergency-info/dejavu-sans-18.pf2; then
    loadfont \$prefix/themes/emergency-info/dejavu-sans-bold-20.pf2
    set gfxmode=1024x768,auto
    terminal_output gfxterm
    set theme=\$prefix/themes/emergency-info/theme.txt
fi
menuentry "Emergency information" {
    linux /casper/vmlinuz $KERNEL_ARGS ---
    initrd /casper/initrd
}
menuentry "Emergency information (safe graphics, if the screen stays black)" {
    linux /casper/vmlinuz $KERNEL_ARGS nomodeset ---
    initrd /casper/initrd
}
menuentry "Start-up timing log (for troubleshooting a slow start)" {
    linux /casper/vmlinuz $BOOTLOG_ARGS ---
    initrd /casper/initrd
}
EOF
theme="$OUT/esp/boot/grub/themes/emergency-info"
mkdir -p "$theme"
cp "$BRANDING/grub-theme.txt" "$theme/theme.txt"
cp "$BRANDING/grub-background.png" "$theme/background.png"
cp "$BRANDING/select_c.png" "$theme/select_c.png"
mv "$ROOTFS"/tmp/emergency-info-grub-fonts/*.pf2 "$theme/"
cp "$PKG_OUT/BOOTX64.EFI" "$OUT/esp/EFI/BOOT/BOOTX64.EFI"
cp "$PKG_OUT/core.img" "$PKG_OUT/boot.img" "$OUT/bios/"
cp "$PKG_OUT/packages-removed.txt" "$OUT/packages-removed.txt"
mv "$ROOTFS/tmp/filesystem.manifest" "$OUT/live/casper/filesystem.manifest"
cp "$OUT/live/casper/filesystem.manifest" "$OUT/packages-installed.txt"
cp "$KERNEL" "$OUT/esp/casper/vmlinuz"
# The initrd chroot-setup.sh made (it carries our boot splash), not the ISO's (Mint's splash).
mv "$ROOTFS/tmp/initrd" "$OUT/esp/casper/initrd"
rm -rf "$ROOTFS/tmp/chroot-setup.sh" "$ROOTFS/tmp/emergency-info-grub-fonts" "$ROOTFS/tmp/emergency-info-vmlinuz"
echo "$BUILD_ID" > "$OUT/esp/prepper-boot.id"
# casper checks the medium's .disk/casper-uuid-* against the initrd, so the Linux partition needs it.
cp -a "$ISO_DIR/.disk" "$OUT/live/.disk"
du -sx --block-size=1 "$ROOTFS" | cut -f1 > "$OUT/live/casper/filesystem.size"
# Fake root: the device nodes unpacking left out, where nothing else has taken their place since.
PSEUDO=()
if [ -s "$ISO_DIR/devices.pseudo" ]; then
    while read -r dpath rest; do
        if [ ! -e "$ROOTFS/$dpath" ] && [ ! -L "$ROOTFS/$dpath" ] && [ -d "$ROOTFS/$(dirname "$dpath")" ]; then
            printf '%s %s\n' "$dpath" "$rest"
        fi
    done < "$ISO_DIR/devices.pseudo" > "$WORK/devices.pseudo"
    [ -s "$WORK/devices.pseudo" ] && PSEUDO=(-pf "$WORK/devices.pseudo")
fi
SQUASH_START=$(date +%s)
mksquashfs "$ROOTFS" "$OUT/live/casper/filesystem.squashfs" -noappend "${COMP[@]}" "${PSEUDO[@]}" -no-progress -quiet
SQUASH_SECONDS=$(( $(date +%s) - SQUASH_START ))
unmount_view
clean_dir "$WORK"

# ---- 7. fit check ------------------------------------------------------------------------------

step "7. Size check (must fit the 8 GB tail of a 64 GB drive)"
esp_bytes=$(du -sb "$OUT/esp" | cut -f1)
live_bytes=$(du -sb "$OUT/live" | cut -f1)
core_bytes=$(stat -c %s "$OUT/bios/core.img")
esp_max=$((ESP_MB * 1000000 * FILL_PERCENT / 100))
live_max=$((LIVE_MB * 1000000 * FILL_PERCENT / 100))
mb() { echo $(( ($1 + 500000) / 1000000 )); }
if [ "$USE_LAYERS" -eq 1 ]; then
    layers="unpacked ISO $BASE_DONE, packages $PACKAGES_DONE ($(cat "$PKG/DATE" 2>/dev/null)), configure and pack redone"
else
    layers="none ($LAYERS_WHY): full build"
fi
{
    echo "build:   $BUILD_ID"
    echo "from:    $(basename "$ISO") (sha256 $ISO_SHA256)"
    echo "checked: $ISO_CHECKED"
    echo "kiwix:   $(basename "$KIWIX_TAR") (sha256 $KIWIX_SHA256)"
    echo "embed:   $EMBED_INFO"
    echo "esp:     $(mb "$esp_bytes") MB of a ${ESP_MB} MB partition (limit $(mb "$esp_max") MB)"
    echo "live:    $(mb "$live_bytes") MB of a ${LIVE_MB} MB partition (limit $(mb "$live_max") MB)"
    echo "bios:    core.img $core_bytes bytes of a ${BIOS_MIB} MiB partition (legacy BIOS boot)"
    echo "packages: $(grep -c . "$OUT/packages-installed.txt") installed, $(grep -c . "$OUT/packages-removed.txt") removed (lists in out/)"
    echo "chroot:  $([ "$SKIP_CHROOT" -eq 1 ] && echo "SKIPPED (testing only; does not boot)" || echo "done")"
    if [ "$FAST" -eq 1 ]; then
        echo "squash:  ${COMP[*]} -- TEST BUILD (--fast): bigger image; build again without --fast for a real drive"
    else
        echo "squash:  ${COMP[*]}"
    fi
    echo "layers:  $layers"
    echo "time:    $(( $(date +%s) - BUILD_START )) s in all, $SQUASH_SECONDS s packing"
} | tee "$OUT/BUILD-INFO.txt"
[ "$esp_bytes" -le "$esp_max" ] || die "esp/ is too big for the ${ESP_MB} MB EFI partition"
[ "$live_bytes" -le "$live_max" ] || die "live/ is too big for the ${LIVE_MB} MB Linux partition"
[ "$core_bytes" -le $((BIOS_MIB * 1048576)) ] || die "bios/core.img is too big for the ${BIOS_MIB} MiB BIOS boot partition"
# Written last: a later run with the same inputs finds this and stops at once.
echo "$BUILD_KEY" > "$OUT/BUILD-KEY"
note ""
note "Done. Output in $OUT (esp/, live/ and bios/). phase2/write-tail.sh writes them into the drive's tail."
