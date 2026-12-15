#!/usr/bin/env bash
# Tests for phase2/test-container.sh (the Podman test container). Offline by default: a fake podman
# records its calls, nothing is downloaded or built.
#
#   bash tests/test_podman_container.sh                              argument and refusal checks
#   INFO_PREPPER_PODMAN_TEST=1 bash tests/test_podman_container.sh   also builds the real image and runs
#        test-container.sh --check (needs podman; downloads Ubuntu packages and the pinned Kiwix tools)

set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SCRIPT="$REPO/phase2/test-container.sh"
TMP=$(mktemp -d)
trap 'rm -rf --one-file-system "$TMP"' EXIT
PASSED=0
FAILED=0

ok() { PASSED=$((PASSED + 1)); printf 'ok    %s\n' "$1"; }
bad() { FAILED=$((FAILED + 1)); printf 'FAIL  %s\n' "$1"; [ -z "${2:-}" ] || printf '%s\n' "$2" | sed 's/^/      /'; }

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

# A fake podman that only records how it was called.
FAKE="$TMP/podman"
LOG="$TMP/podman.log"
cat >"$FAKE" <<FAKEEOF
#!/usr/bin/env bash
echo "\$*" >>"$LOG"
exit 0
FAKEEOF
chmod +x "$FAKE"
export PODMAN="$FAKE"

expect "help" 0 "Usage: phase2/test-container.sh" -- bash "$SCRIPT" --help
expect "unknown option" 1 "unknown option: --bogus" -- bash "$SCRIPT" --bogus
expect "port must be a number" 1 "must be a number" -- bash "$SCRIPT" --port abc
expect "port in range" 1 "1 to 65535" -- bash "$SCRIPT" --port 70000
expect "missing content folder" 1 "content folder not found" -- bash "$SCRIPT" --content "$TMP/nothing-here"
expect "podman missing" 1 "podman not found" -- env PODMAN="$TMP/no-podman" bash "$SCRIPT" --work "$TMP/w0"

# The sample folder is rewritten on every run, so a folder the script did not make must never be deleted.
mkdir -p "$TMP/w1/sample"
echo "keep me" >"$TMP/w1/sample/precious.txt"
expect "refuses to delete a folder it did not make" 1 "not a sample folder made by this script" -- \
    bash "$SCRIPT" --work "$TMP/w1"
if [ -f "$TMP/w1/sample/precious.txt" ]; then ok "that folder is untouched"; else bad "that folder was deleted"; fi

: >"$LOG"
expect "--stop" 0 "Stopped emergency-info-test" -- bash "$SCRIPT" --stop
if grep -q "^rm -f -t 5 emergency-info-test$" "$LOG"; then ok "--stop removes the container"; else bad "--stop did not call podman rm" "$(cat "$LOG")"; fi

# A Kiwix tools file with the wrong SHA-256 is refused and deleted, and nothing is built.
version=$(sed -n 's/^KIWIX_VERSION="\(.*\)"$/\1/p' "$REPO/phase2/build-mint.sh")
mkdir -p "$TMP/w2/kiwix"
echo "not the real kiwix tools" >"$TMP/w2/kiwix/kiwix-tools_linux-x86_64-$version.tar.gz"
: >"$LOG"
expect "wrong Kiwix SHA-256 refused" 1 "wrong SHA-256" -- bash "$SCRIPT" --work "$TMP/w2"
if [ ! -e "$TMP/w2/kiwix/kiwix-tools_linux-x86_64-$version.tar.gz" ]; then ok "bad Kiwix file deleted"; else bad "bad Kiwix file kept"; fi
if ! grep -q "^build" "$LOG"; then ok "no image built after a bad download"; else bad "image was built" "$(cat "$LOG")"; fi

# ---- opt-in: the real container -----------------------------------------------------------------

if [ "${INFO_PREPPER_PODMAN_TEST:-0}" = 1 ]; then
    unset PODMAN
    expect "real container: --check on the sample (with phone card)" 0 "All checks passed" -- \
        bash "$SCRIPT" --check --hotspot --port 18088 --work "$TMP/real"
else
    echo "skip  real container (set INFO_PREPPER_PODMAN_TEST=1; needs podman and the Internet)"
fi

echo
echo "$PASSED passed, $FAILED failed"
[ "$FAILED" -eq 0 ]
