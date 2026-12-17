#!/usr/bin/env bash
# Tests for the start-up timing log of the live system (docs/boot-timing.md):
# phase2/rootfs/usr/local/lib/emergency-info/bootlog.sh, save-boot-logs.sh, session-setup.sh, open-home.sh
# and the service that runs bootlog.sh.
#
#   bash tests/test_bootlog.sh
#
# Offline, no root, never a real disk: fake systemd-analyze, journalctl, systemctl, curl, logger, lsusb,
# wmctrl and firefox; the "partitions" are sparse files in a temp folder. What these tests cannot show
# (real timings on a laptop) is DEV's timing run (TODO.md).

# Variables used only inside check's quoted conditions look unused to shellcheck.
# shellcheck disable=SC2034
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ROOTFS="$REPO/phase2/rootfs"
LIBDIR="$ROOTFS/usr/local/lib/emergency-info"
TMP=$(mktemp -d)
trap 'rm -rf --one-file-system "$TMP"' EXIT
PASSED=0
FAILED=0

ok() { PASSED=$((PASSED + 1)); printf 'ok    %s\n' "$1"; }
bad() { FAILED=$((FAILED + 1)); printf 'FAIL  %s\n' "$1"; [ -z "${2:-}" ] || printf '%s\n' "$2" | sed 's/^/      /'; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }

# ---- fake tools ----------------------------------------------------------------------------------

BIN="$TMP/bin"
mkdir -p "$BIN"
export CALLS="$TMP/calls.log"
: >"$CALLS"
cat >"$BIN/systemd-analyze" <<'EOF'
#!/usr/bin/env bash
case "$1" in
    time) echo "Startup finished in 4.1s (firmware) + 2.0s (loader) + 3.2s (kernel) + 40.5s (userspace) = 49.8s" ;;
    blame) echo "31.0s emergency-info-pages.service"; echo " 2.0s NetworkManager.service" ;;
    plot) echo '<svg xmlns="http://www.w3.org/2000/svg"></svg>' ;;
    critical-chain) echo "graphical.target @40.5s" ;;
esac
EOF
# journalctl: the emergency-info-mark lines hold "home page shown" unless FAKE_NO_HOME=1.
cat >"$BIN/journalctl" <<'EOF'
#!/usr/bin/env bash
if [[ " $* " == *" -t emergency-info-mark "* ]]; then
    echo "[   12.300000] mint emergency-info-mark[700]: start.sh: begin (waiting for info_partition)"
    [ "${FAKE_NO_HOME:-0}" = 1 ] || echo "[   48.100000] mint emergency-info-mark[900]: open-home.sh: home page shown"
elif [[ " $* " == *" -u emergency-info-pages.service "* ]]; then
    echo "[   20.000000] mint start.sh[701]: timing: kiwix-manage add wikipedia_en_all_maxi.zim: 9.5 s"
    echo "[   43.000000] mint start.sh[701]: timing: scan 1.0 s, Kiwix library 30.0 s, pages 0.5 s"
else
    echo "[    0.000000] mint kernel: Linux version 6.8.0"
fi
EOF
cat >"$BIN/systemctl" <<'EOF'
#!/usr/bin/env bash
echo "systemctl $*" >>"$CALLS"
case "$1" in is-system-running) echo running ;; esac
exit 0
EOF
cat >"$BIN/curl" <<'EOF'
#!/usr/bin/env bash
[ "${FAKE_CURL_FAIL:-0}" = 1 ] && exit 7
exit 0
EOF
cat >"$BIN/logger" <<'EOF'
#!/usr/bin/env bash
echo "logger $*" >>"$CALLS"
EOF
cat >"$BIN/lsusb" <<'EOF'
#!/usr/bin/env bash
echo "/:  Bus 01.Port 1: Dev 1, Class=root_hub, Driver=xhci_hcd/4p, 480M"
EOF
# Laptop tools (not workstation ones, so not "for tool in": tests/test_setup_dev.sh reads those).
for fake in dmesg lsblk findmnt lscpu; do
    printf '#!/usr/bin/env bash\necho "fake %s output"\n' "$fake" >"$BIN/$fake"
done
chmod +x "$BIN"/*
export PATH="$BIN:$PATH"

# "Partitions" (sparse files, big enough for the 64 MB read at 64 MB in) and mounted content.
PARTS="$TMP/by-partlabel"
mkdir -p "$PARTS" "$TMP/info/05-wikipedia" "$TMP/info/01-medical"
truncate -s 200M "$PARTS/prepper_live" "$PARTS/info_partition"
printf 'zim' >"$TMP/info/05-wikipedia/a.zim"
printf 'zim' >"$TMP/info/01-medical/b.zim"
printf 'pdf' >"$TMP/info/01-medical/c.pdf"
export INFO_PREPPER_PARTDIR="$PARTS" INFO_PREPPER_CONTENT="$TMP/info"

# ---- bootlog.sh collect --------------------------------------------------------------------------

export INFO_PREPPER_BOOTLOG_DIR="$TMP/bootlog"
out=$(bash "$LIBDIR/bootlog.sh" collect 2>&1); rc=$?
check "collect: exits 0" '[ "$rc" -eq 0 ]' "$out"
tarball=$(cat "$TMP/bootlog/READY" 2>/dev/null)
check "collect: READY names one .tar.gz that exists" '[[ "$tarball" == "$TMP/bootlog/emergency-info-boot-"*.tar.gz ]] && [ -s "$tarball" ]' "$tarball"
check "collect: prints the .tar.gz path" '[ "$(tail -n1 <<<"$out")" = "$tarball" ]' "$out"
mkdir -p "$TMP/x"
tar -xzf "$tarball" -C "$TMP/x" 2>/dev/null
got=$(cd "$TMP/x"/boot-* 2>/dev/null && ls)
for f in summary.txt system.txt systemd-time.txt systemd-blame.txt systemd-critical-chain.txt boot-chart.svg \
         systemd-units.txt marks.txt emergency-info-services.txt journal.txt dmesg.txt disks.txt usb.txt \
         wifi.txt read-speed.txt content.txt; do
    check "collect: bundle has $f" 'grep -qx "$f" <<<"$got"' "$got"
done
S=$(cat "$TMP/x"/boot-*/summary.txt 2>/dev/null)
check "summary: systemd stage times" 'grep -q "Startup finished in" <<<"$S"' "$S"
check "summary: our own steps with their times" 'grep -q "12.300000.*start.sh: begin" <<<"$S" && grep -q "home page shown" <<<"$S"' "$S"
check "summary: Kiwix library time per ZIM" 'grep -q "timing: kiwix-manage add wikipedia_en_all_maxi.zim: 9.5 s" <<<"$S"' "$S"
check "summary: read speed of both partitions" '[ "$(grep -c "64 MB in a row: .* MB/s" <<<"$S")" -eq 2 ] && [ "$(grep -c "200 scattered 4 KB reads" <<<"$S")" -eq 2 ]' "$S"
check "summary: counts ZIM and PDF files" 'grep -qx "ZIM files: 2" <<<"$S" && grep -qx "PDF files: 1" <<<"$S"' "$S"
check "collect: the bundle is readable by the desktop user" '[ "$(stat -c %a "$tarball")" = 644 ] || [ "$(stat -c %a "$tarball")" = 664 ]'
check "collect: notes itself in the journal" 'grep -q "logger -t emergency-info-mark -- bootlog: ready: $tarball" "$CALLS"' "$(cat "$CALLS")"
check "collect: wrote nothing into the content folder" '[ "$(find "$TMP/info" -type f | wc -l)" -eq 3 ]'

# A missing tool is noted in the file; collecting goes on.
MIN="$TMP/min"
mkdir -p "$MIN"
for t in bash cut date mkdir cat tar gzip chmod mv awk sed grep find seq head tail dd stat basename \
         readlink xargs sort wc sleep cp printf blockdev; do
    p=$(command -v "$t") && ln -sf "$p" "$MIN/$t"
done
out=$(INFO_PREPPER_BOOTLOG_DIR="$TMP/bootlog-min" PATH="$MIN" bash "$LIBDIR/bootlog.sh" collect 2>&1); rc=$?
check "collect with tools missing: still exits 0 with a bundle" '[ "$rc" -eq 0 ] && [ -s "$(cat "$TMP/bootlog-min/READY")" ]' "$out"
check "collect with tools missing: says which tool is not installed" \
    'grep -q "(lsusb is not installed)" "$TMP"/bootlog-min/boot-*/usb.txt' "$(cat "$TMP"/bootlog-min/boot-*/usb.txt 2>/dev/null)"

# ---- bootlog.sh watch ----------------------------------------------------------------------------

: >"$CALLS"
start=$(date +%s)
out=$(INFO_PREPPER_BOOTLOG_DIR="$TMP/bootlog-w" INFO_PREPPER_BOOTLOG_WAIT=5 INFO_PREPPER_BOOTLOG_SETTLE=0 \
      bash "$LIBDIR/bootlog.sh" watch 2>&1); rc=$?
took=$(( $(date +%s) - start ))
check "watch: collects once the home page is shown" '[ "$rc" -eq 0 ] && [ -s "$(cat "$TMP/bootlog-w/READY")" ]' "$out"
check "watch: does not wait the full time when all is up (took ${took}s)" '[ "$took" -lt 5 ]'
check "watch: notes when the web server and Kiwix first answer" \
    'grep -q "bootlog: web server (home page) answered first at" "$CALLS" && grep -q "bootlog: Kiwix answered first at" "$CALLS"' "$(cat "$CALLS")"
check "watch: waits for systemd to finish starting" 'grep -q "systemctl is-system-running --wait" "$CALLS"'

: >"$CALLS"
out=$(INFO_PREPPER_BOOTLOG_DIR="$TMP/bootlog-f" INFO_PREPPER_BOOTLOG_WAIT=2 INFO_PREPPER_BOOTLOG_SETTLE=0 \
      FAKE_CURL_FAIL=1 FAKE_NO_HOME=1 bash "$LIBDIR/bootlog.sh" watch 2>&1); rc=$?
check "watch, nothing comes up: still collects after the wait" '[ "$rc" -eq 0 ] && [ -s "$(cat "$TMP/bootlog-f/READY")" ]' "$out"
check "watch, nothing comes up: says what never answered" \
    'grep -q "bootlog: Kiwix did not answer within 2s" "$CALLS" && grep -q "home page not seen within 2s" "$CALLS"' "$(cat "$CALLS")"
check "usage error without a command" '! bash "$LIBDIR/bootlog.sh" >/dev/null 2>&1'

# ---- save-boot-logs.sh ---------------------------------------------------------------------------

unset DISPLAY
MEDIA="$TMP/media/mint"
mkdir -p "$MEDIA"
out=$(INFO_PREPPER_BOOTLOG_DIR="$TMP/empty" INFO_PREPPER_MEDIA="$MEDIA" bash "$LIBDIR/save-boot-logs.sh" 2>&1); rc=$?
check "save, log not ready: asks to wait" '[ "$rc" -eq 1 ] && grep -q "not ready yet" <<<"$out"' "$out"
out=$(INFO_PREPPER_MEDIA="$MEDIA" bash "$LIBDIR/save-boot-logs.sh" 2>&1); rc=$?
check "save, no stick plugged in: asks for one" '[ "$rc" -eq 1 ] && grep -q "Plug in a USB stick" <<<"$out"' "$out"
mkdir -p "$MEDIA/EMERGENCY" "$MEDIA/KINGSTON"
out=$(INFO_PREPPER_MEDIA="$MEDIA" bash "$LIBDIR/save-boot-logs.sh" 2>&1); rc=$?
check "save: copies the .tar.gz to the other stick" '[ "$rc" -eq 0 ] && cmp -s "$tarball" "$MEDIA/KINGSTON/$(basename "$tarball")"' "$out"
check "save: never onto this drive (EMERGENCY)" '[ -z "$(ls -A "$MEDIA/EMERGENCY")" ]'
check "save: says where it went" 'grep -q "on the stick \"KINGSTON\"" <<<"$out"' "$out"

# ---- session-setup.sh and open-home.sh -----------------------------------------------------------

H="$TMP/home"
mkdir -p "$H/Desktop"
echo "boot=casper noprompt quiet splash" >"$TMP/cmdline-normal"
echo "boot=casper noprompt emergency-info.bootlog log_buf_len=4M" >"$TMP/cmdline-bootlog"
HOME="$H" INFO_PREPPER_CMDLINE="$TMP/cmdline-normal" INFO_PREPPER_SHARE="$ROOTFS/usr/local/share/emergency-info" \
    bash "$LIBDIR/session-setup.sh" >/dev/null 2>&1
check "session setup, normal start: no Save boot logs icon" '[ ! -e "$H/Desktop/save-boot-logs.desktop" ]'
HOME="$H" INFO_PREPPER_CMDLINE="$TMP/cmdline-bootlog" INFO_PREPPER_SHARE="$ROOTFS/usr/local/share/emergency-info" \
    bash "$LIBDIR/session-setup.sh" >/dev/null 2>&1
check "session setup, timing start: Save boot logs icon on the desktop, runnable" '[ -x "$H/Desktop/save-boot-logs.desktop" ]'
check "Save boot logs icon runs save-boot-logs.sh" \
    'grep -qx "Exec=/usr/local/lib/emergency-info/save-boot-logs.sh" "$ROOTFS/usr/local/share/emergency-info/save-boot-logs.desktop"'

cat >"$BIN/wmctrl" <<'EOF'
#!/usr/bin/env bash
[ "$1" = -l ] && echo "0x01 0 mint Emergency Info — Mozilla Firefox"
exit 0
EOF
printf '#!/usr/bin/env bash\nexit 0\n' >"$BIN/firefox"
chmod +x "$BIN/wmctrl" "$BIN/firefox"
: >"$CALLS"
INFO_PREPPER_CMDLINE="$TMP/cmdline-bootlog" bash "$LIBDIR/open-home.sh" >/dev/null 2>&1
check "open-home, timing start: marks desktop, Firefox start, window and home page shown" \
    'grep -q "open-home.sh: begin" "$CALLS" && grep -q "starting Firefox" "$CALLS" && grep -q "Firefox window open" "$CALLS" && grep -q "open-home.sh: home page shown" "$CALLS"' "$(cat "$CALLS")"
: >"$CALLS"
INFO_PREPPER_CMDLINE="$TMP/cmdline-normal" bash "$LIBDIR/open-home.sh" >/dev/null 2>&1
check "open-home, normal start: no extra waiting for the title" '! grep -q "home page shown" "$CALLS"' "$(cat "$CALLS")"

# ---- service and wiring --------------------------------------------------------------------------

UNIT="$ROOTFS/etc/systemd/system/emergency-info-bootlog.service"
check "service runs only with emergency-info.bootlog on the kernel command line" \
    'grep -qx "ConditionKernelCommandLine=emergency-info.bootlog" "$UNIT"'
check "service runs bootlog.sh watch" 'grep -qx "ExecStart=/usr/local/lib/emergency-info/bootlog.sh watch" "$UNIT"'
check "service is switched on by a link in the image" \
    '[ "$(readlink "$ROOTFS/etc/systemd/system/multi-user.target.wants/emergency-info-bootlog.service")" = ../emergency-info-bootlog.service ]'
check "nothing is ordered after the service (it cannot hold up the start-up)" \
    '! grep -rq "emergency-info-bootlog" "$ROOTFS/etc/systemd/system/"*.service --exclude=emergency-info-bootlog.service'
for s in start.sh kiwix-start.sh open-home.sh; do
    check "$s writes start-up marks" 'grep -q "logger -t emergency-info-mark" "$LIBDIR/$s"'
done
check "bootlog.sh and save-boot-logs.sh are executable" '[ -x "$LIBDIR/bootlog.sh" ] && [ -x "$LIBDIR/save-boot-logs.sh" ]'
check "the boot menu entry passes emergency-info.bootlog" 'grep -q "^BOOTLOG_ARGS=.*emergency-info.bootlog" "$REPO/phase2/build-mint.sh"'

echo
echo "$PASSED passed, $FAILED failed"
[ "$FAILED" -eq 0 ]
