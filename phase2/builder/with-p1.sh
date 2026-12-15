#!/usr/bin/env bash
# with-p1.sh: run a command with partition 1 (info_partition) of a drive image file mounted, without a loop
# device or real root: the patched exfat-fuse (phase2/builder/exfat-fuse.patch) mounts it in place with
# offset= and size=. For the rootless build (docs/rootless-build.md): make-stick.py --container runs it in the
# builder container (podman run --cap-add SYS_ADMIN --device /dev/fuse).
#
#   with-p1.sh [--ro] IMAGE COMMAND [ARGS...]
#
# IMAGE may also be a drive (/dev/sdX) with --ro only: make-stick.py --container step 11 checks the stick.
#
# Every argument that is exactly @P1@ is replaced by the mount folder. The partition is unmounted when the
# command ends (also when it fails); the command's exit code is passed on.
# Example: with-p1.sh drive.img rsync -rtL --delete staging/usb64/info_partition/ @P1@/
set -euo pipefail

usage() { sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; }

ro=""
case "${1:-}" in
    --ro) ro="ro,"; shift ;;
    -h|--help) usage; exit 0 ;;
esac
[ $# -ge 2 ] || { usage >&2; exit 2; }
img="$1"; shift
if [ -b "$img" ]; then
    [ -n "$ro" ] || { echo "ERROR: $img is a drive: only --ro (a check) mounts a drive here; drives are written by usb/write_image.py." >&2; exit 1; }
else
    [ -f "$img" ] || { echo "ERROR: $img is not a drive image file." >&2; exit 1; }
fi
command -v mount.exfat-fuse >/dev/null || { echo "ERROR: mount.exfat-fuse is missing (run me in the builder container)." >&2; exit 1; }

info=$(sgdisk -i 1 "$img" 2>/dev/null || true)
name=$(sed -n "s/^Partition name: '\(.*\)'\$/\1/p" <<<"$info")
first=$(sed -n 's/^First sector: \([0-9]*\).*/\1/p' <<<"$info")
last=$(sed -n 's/^Last sector: \([0-9]*\).*/\1/p' <<<"$info")
[ "$name" = info_partition ] && [ -n "$first" ] && [ -n "$last" ] \
    || { echo "ERROR: partition 1 of $img is not info_partition (make it with usb/make-usb.sh --image)." >&2; exit 1; }

mnt=$(mktemp -d "${TMPDIR:-/tmp}/emergency-info-p1.XXXXXX")
mounted=0
finish() {
    if [ "$mounted" -eq 1 ]; then
        sync
        umount "$mnt" 2>/dev/null || fusermount3 -u "$mnt" 2>/dev/null || umount -l "$mnt"
    fi
    rmdir "$mnt" 2>/dev/null || true
}
trap finish EXIT
mount.exfat-fuse -o "${ro}offset=$((first * 512)),size=$(((last - first + 1) * 512))" "$img" "$mnt" >/dev/null
mounted=1

args=()
for a in "$@"; do
    if [ "$a" = "@P1@" ]; then args+=("$mnt"); else args+=("${a//@P1@/$mnt}"); fi
done
set +e
"${args[@]}"
rc=$?
set -e
exit "$rc"
