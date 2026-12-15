#!/usr/bin/env bash
# Tests for phase2/builder/ (the rootless build's builder image, docs/rootless-build.md). Offline by
# default: a fake podman records its calls, nothing is downloaded or built.
#
#   bash tests/test_builder.sh                              build.sh checks with a fake podman
#   INFO_PREPPER_PODMAN_TEST=1 bash tests/test_builder.sh   also builds the real image (rootless podman;
#        downloads Debian packages and the exfat-fuse source) and, run as a plain user, mounts partition 1
#        of a drive image made by make-usb.sh --image with the patched exfat-fuse, copies files in with
#        rsync and checks the result with fsck.exfat

set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SCRIPT="$REPO/phase2/builder/build.sh"
TMP=$(mktemp -d)
trap 'rm -rf --one-file-system "$TMP"' EXIT
PASSED=0
FAILED=0
SKIPPED=0

ok() { PASSED=$((PASSED + 1)); printf 'ok    %s\n' "$1"; }
bad() { FAILED=$((FAILED + 1)); printf 'FAIL  %s\n' "$1"; [ -z "${2:-}" ] || printf '%s\n' "$2" | sed 's/^/      /'; }
skip() { SKIPPED=$((SKIPPED + 1)); printf 'skip  %s\n' "$1"; }

# expect NAME EXIT-CODE GREP-PATTERN -- command...
expect() {
    local name="$1" want="$2" pattern="$3" out rc
    shift 4
    out=$("$@" 2>&1); rc=$?
    if [ "$rc" -ne "$want" ]; then
        bad "$name (exit $rc, wanted $want)" "$out"
    elif [ -n "$pattern" ] && ! grep -qE -- "$pattern" <<<"$out"; then
        bad "$name (output lacks /$pattern/)" "$out"
    else
        ok "$name"
    fi
}

# A fake podman: records its calls and a listing of the build folder it was given; "image exists" answers
# from $TMP/exists.
FAKE="$TMP/podman"
LOG="$TMP/podman.log"
cat >"$FAKE" <<FAKEEOF
#!/usr/bin/env bash
echo "\$*" >>"$LOG"
if [ "\$1 \$2" = "image exists" ]; then [ -e "$TMP/exists" ]; exit; fi
if [ "\$1" = build ]; then
    ctx="\${!#}"
    (cd "\$ctx" && find . -type f | sort) >"$TMP/context.txt"
fi
exit 0
FAKEEOF
chmod +x "$FAKE"
export PODMAN="$FAKE"
BUILD_CA=${INFO_PREPPER_BUILD_CA:-}     # kept for the real build only
unset INFO_PREPPER_BUILD_CA

expect "help" 0 "Builds the builder image" -- bash "$SCRIPT" --help
expect "unknown option" 2 "Unknown option: --bogus" -- bash "$SCRIPT" --bogus
expect "--tag prints the image name" 0 "^localhost/emergency-info-builder:[0-9a-f]{12}$" -- bash "$SCRIPT" --tag
tag=$(bash "$SCRIPT" --tag)
if [ -z "$(cat "$LOG" 2>/dev/null)" ]; then ok "--tag runs no podman"; else bad "--tag runs no podman"; fi

# The tag follows the three inputs and nothing else.
mkdir -p "$TMP/repo"
cp -r "$REPO/phase2" "$TMP/repo/"
cp "$REPO/requirements.txt" "$TMP/repo/"
COPY="$TMP/repo/phase2/builder/build.sh"
if [ "$(bash "$COPY" --tag)" = "$tag" ]; then ok "same inputs, same tag"; else bad "same inputs, same tag"; fi
echo "# changed" >>"$TMP/repo/phase2/README.md"
if [ "$(bash "$COPY" --tag)" = "$tag" ]; then ok "other files do not change the tag"; else bad "other files do not change the tag"; fi
for f in phase2/builder/Containerfile phase2/builder/exfat-fuse.patch requirements.txt; do
    cp "$TMP/repo/$f" "$TMP/saved"
    echo "# changed" >>"$TMP/repo/$f"
    if [ "$(bash "$COPY" --tag)" != "$tag" ]; then ok "a change to $f changes the tag"; else bad "a change to $f changes the tag"; fi
    cp "$TMP/saved" "$TMP/repo/$f"
done

: >"$LOG"
touch "$TMP/exists"
expect "an existing image is not built again" 0 "^localhost/emergency-info-builder:" -- bash "$SCRIPT"
if ! grep -q '^build' "$LOG"; then ok "no podman build when the image exists"; else bad "no podman build when the image exists" "$(cat "$LOG")"; fi

: >"$LOG"
rm -f "$TMP/exists"
expect "a missing image is built" 0 "^localhost/emergency-info-builder:" -- bash "$SCRIPT"
if grep -q "^build --pull=missing -f .*/phase2/builder/Containerfile -t $tag " "$LOG"; then
    ok "podman build gets the Containerfile and the tag"
else
    bad "podman build gets the Containerfile and the tag" "$(cat "$LOG")"
fi
want=$'./phase2/builder/Containerfile\n./phase2/builder/exfat-fuse.patch\n./requirements.txt'
if [ "$(cat "$TMP/context.txt")" = "$want" ]; then
    ok "only the three inputs are sent to podman"
else
    bad "only the three inputs are sent to podman" "$(cat "$TMP/context.txt")"
fi

: >"$LOG"
touch "$TMP/exists"
expect "--rebuild builds even when the image exists" 0 "" -- bash "$SCRIPT" --rebuild
if grep -q '^build' "$LOG"; then ok "--rebuild runs podman build"; else bad "--rebuild runs podman build"; fi

: >"$LOG"
expect "INFO_PREPPER_BUILD_CA unreadable is refused" 1 "cannot read" -- \
    env INFO_PREPPER_BUILD_CA="$TMP/no-such-ca.crt" bash "$SCRIPT" --rebuild
echo "fake CA" >"$TMP/ca.crt"
expect "INFO_PREPPER_BUILD_CA is mounted for the build" 0 "" -- \
    env INFO_PREPPER_BUILD_CA="$TMP/ca.crt" bash "$SCRIPT" --rebuild
if grep -q -- "-v $TMP/ca.crt:/run/build-ca.crt:ro --build-arg CURL_CA_BUNDLE=/run/build-ca.crt --build-arg PIP_CERT=/run/build-ca.crt" "$LOG"; then
    ok "the CA file reaches curl and pip in the build"
else
    bad "the CA file reaches curl and pip in the build" "$(cat "$LOG")"
fi

expect "podman missing" 1 "podman is not installed" -- env PODMAN="$TMP/no-podman" bash "$SCRIPT"

# The Containerfile pins its base by digest and checks the exfat-fuse source against a pinned SHA-256.
CF="$REPO/phase2/builder/Containerfile"
if grep -Eq '^ARG BASE=docker\.io/library/debian:trixie@sha256:[0-9a-f]{64}$' "$CF"; then
    ok "base image pinned by digest"
else
    bad "base image pinned by digest"
fi
if grep -Eq '^ARG EXFAT_SHA256=[0-9a-f]{64}$' "$CF" && grep -q 'sha256sum -c' "$CF"; then
    ok "exfat-fuse source checked against a pinned SHA-256"
else
    bad "exfat-fuse source checked against a pinned SHA-256"
fi
# The patch must keep fuseblk out (a user namespace may not mount it) and keep the I/O window check.
P="$REPO/phase2/builder/exfat-fuse.patch"
if grep -q '^-.*"blkdev,"' "$P" && grep -q '^+int exfat_set_window' "$P" && grep -q '^+static bool in_window' "$P"; then
    ok "patch drops blkdev and adds the offset window with its I/O check"
else
    bad "patch drops blkdev and adds the offset window with its I/O check"
fi

# ---- the real image (opt-in) ----------------------------------------------------------------------------

if [ "${INFO_PREPPER_PODMAN_TEST:-0}" != 1 ]; then
    skip "real builder image (set INFO_PREPPER_PODMAN_TEST=1)"
elif ! command -v podman >/dev/null 2>&1; then
    skip "real builder image (podman not installed)"
elif [ "$(id -u)" -eq 0 ]; then
    skip "real builder image (run as a plain user: the point is rootless podman)"
else
    if image=$(PODMAN=podman INFO_PREPPER_BUILD_CA="$BUILD_CA" bash "$SCRIPT" 2>"$TMP/build.log"); then
        ok "real image built: $image"
        IMG="$TMP/drive.img"
        truncate -s 64G "$IMG"
        expect "make-usb.sh --image lays out the image as a plain user" 0 "OK: GPT" -- \
            bash -c "echo '$(readlink -f "$IMG")' | bash '$REPO/usb/make-usb.sh' --yes --image '$IMG'"
        first=$(sgdisk -i 1 "$IMG" | sed -n 's/^First sector: \([0-9]*\).*/\1/p')
        last=$(sgdisk -i 1 "$IMG" | sed -n 's/^Last sector: \([0-9]*\).*/\1/p')
        off=$((first * 512)); size=$(((last - first + 1) * 512))
        mkdir -p "$TMP/src/sub"
        head -c 20000000 /dev/urandom >"$TMP/src/big.bin"
        for i in $(seq 300); do echo "$i" >"$TMP/src/sub/f$i.txt"; done
        printf 'TAILMARK' | dd of="$IMG" bs=1 seek=$((off + size + 4096)) conv=notrunc status=none
        expect "rootless container: patched exfat-fuse mounts partition 1 in the image, rsync, fsck clean" 0 "FSCK-CLEAN" -- \
            podman run --rm --cap-add SYS_ADMIN --device /dev/fuse -v "$TMP:$TMP" "$image" bash -ec "
                mkdir -p /mnt/p1
                mount.exfat-fuse -o offset=$off,size=$size '$IMG' /mnt/p1 >/dev/null
                rsync -rt --modify-window=1 '$TMP/src/' /mnt/p1/
                umount /mnt/p1
                mount.exfat-fuse -o ro,offset=$off,size=$size '$IMG' /mnt/p1 >/dev/null
                cmp '$TMP/src/big.bin' /mnt/p1/big.bin
                test \"\$(ls /mnt/p1/sub | wc -l)\" = 300
                umount /mnt/p1
                dd if='$IMG' bs=1M skip=$((off / 1048576)) count=$((size / 1048576)) status=none of='$TMP/p1.bin' conv=sparse
                fsck.exfat -n '$TMP/p1.bin' && echo FSCK-CLEAN"
        if [ "$(dd if="$IMG" bs=1 skip=$((off + size + 4096)) count=8 status=none)" = TAILMARK ]; then
            ok "bytes after partition 1 unchanged"
        else
            bad "bytes after partition 1 unchanged"
        fi
        expect "an offset that is not a multiple of 512 is refused" 1 "multiples of 512" -- \
            podman run --rm --cap-add SYS_ADMIN --device /dev/fuse -v "$TMP:$TMP" "$image" \
                bash -c "mkdir -p /mnt/p1; mount.exfat-fuse -o offset=1000 '$IMG' /mnt/p1"
    else
        bad "real image built" "$(tail -20 "$TMP/build.log")"
    fi
fi

printf '\n%d passed, %d failed, %d skipped\n' "$PASSED" "$FAILED" "$SKIPPED"
[ "$FAILED" -eq 0 ]
