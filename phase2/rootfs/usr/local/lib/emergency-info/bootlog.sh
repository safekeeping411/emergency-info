#!/usr/bin/env bash
# bootlog.sh: start-up timing log of the emergency-info live system (docs/boot-timing.md).
#
# Runs only when the laptop was started from the boot menu entry "start-up timing log"
# (kernel option emergency-info.bootlog; emergency-info-bootlog.service checks it). A normal start does
# none of this. Everything is written into memory (/run/emergency-info/bootlog); nothing goes to the
# drive. The "Save boot logs" desktop icon (save-boot-logs.sh) copies the one .tar.gz to a USB stick.
#
#   bootlog.sh watch     what the service runs: note when Kiwix and the web server first answer, wait
#                        for the start-up to finish and the home page to show, then collect
#   bootlog.sh collect   collect now (also fine to run by hand: sudo bootlog.sh collect)
#
# Our own start-up scripts note their steps with "logger -t emergency-info-mark" (start.sh,
# kiwix-start.sh, open-home.sh); the journal gives each line its time since power-on.
set -uo pipefail

DIR="${INFO_PREPPER_BOOTLOG_DIR:-/run/emergency-info/bootlog}"
PARTS="${INFO_PREPPER_PARTDIR:-/dev/disk/by-partlabel}"
CONTENT="${INFO_PREPPER_CONTENT:-/srv/info}"
WAIT="${INFO_PREPPER_BOOTLOG_WAIT:-600}"     # longest wait for each start-up step, in seconds
SETTLE="${INFO_PREPPER_BOOTLOG_SETTLE:-15}"  # quiet time after the home page shows, before collecting
KIWIX_URL=http://127.0.0.1:8080/kiwix/
HOME_URL=http://127.0.0.1/

mark() { logger -t emergency-info-mark -- "$*" 2>/dev/null || true; }
uptime_s() { cut -d' ' -f1 /proc/uptime; }

# run FILE COMMAND...: the command's output (and errors) into FILE; a missing tool is noted, not fatal.
run() {
    local file="$1"; shift
    {
        printf '$ %s\n' "$*"
        if command -v "$1" >/dev/null 2>&1; then
            "$@" 2>&1
        else
            echo "($1 is not installed)"
        fi
        echo
    } >>"$OUT/$file"
}

# read_speed LABEL: raw read speed of a partition, straight from the stick (no cache): 64 MB in a row,
# and 200 scattered 4 KB reads (the system image is read in small scattered pieces).
read_speed() {
    local dev="$PARTS/$1" start end secs blocks i skip ok=direct
    if [ ! -e "$dev" ]; then echo "$1: not found"; return; fi
    dd if="$dev" of=/dev/null bs=1M count=1 iflag=direct status=none 2>/dev/null || ok=cached
    local flag=(); [ "$ok" = direct ] && flag=(iflag=direct)
    start=$(date +%s.%N)
    dd if="$dev" of=/dev/null bs=1M count=64 skip=64 "${flag[@]}" status=none 2>/dev/null
    end=$(date +%s.%N)
    secs=$(awk -v a="$start" -v b="$end" 'BEGIN { printf "%.2f", b - a }')
    echo "$1: 64 MB in a row: $secs s = $(awk -v s="$secs" 'BEGIN { printf "%.1f", (s > 0 ? 64 / s : 0) }') MB/s ($ok)"
    blocks=$(( $(blockdev --getsize64 "$dev" 2>/dev/null || stat -Lc %s "$dev" 2>/dev/null || echo 0) / 4096 ))
    if [ "$blocks" -gt 0 ]; then
        start=$(date +%s.%N)
        for i in $(seq 200); do
            skip=$(( (RANDOM * 32768 + RANDOM) % blocks ))
            dd if="$dev" of=/dev/null bs=4k count=1 skip="$skip" "${flag[@]}" status=none 2>/dev/null
        done
        end=$(date +%s.%N)
        secs=$(awk -v a="$start" -v b="$end" 'BEGIN { printf "%.2f", b - a }')
        echo "$1: 200 scattered 4 KB reads: $secs s = $(awk -v s="$secs" 'BEGIN { printf "%.1f", s * 5 }') ms each ($ok; $i reads)"
    fi
}

# usb_speed: the USB link speed of the stick holding the system (480 = USB 2, 5000 = USB 3).
usb_speed() {
    local dev disk path
    dev=$(readlink -f "$PARTS/prepper_live" 2>/dev/null) || return
    [ -b "$dev" ] || { echo "prepper_live not found"; return; }
    disk=$(lsblk -no PKNAME "$dev" 2>/dev/null | head -n1)
    [ -n "$disk" ] || disk=$(basename "$dev")
    echo "system stick: /dev/$disk ($(lsblk -dno TRAN,MODEL,SIZE "/dev/$disk" 2>/dev/null | xargs))"
    path=$(readlink -f "/sys/block/$disk/device" 2>/dev/null)
    while [ -n "$path" ] && [ "$path" != / ]; do
        if [ -r "$path/speed" ] && [ -r "$path/idProduct" ]; then
            echo "USB link speed: $(cat "$path/speed") Mbit/s (480 = USB 2, 5000 or more = USB 3)"
            return
        fi
        path=${path%/*}
    done
    echo "USB link speed: not found (not a USB stick?)"
}

collect() {
    local stamp tarball
    stamp=$(date +%Y%m%d-%H%M%S)
    OUT="$DIR/boot-$stamp"
    mkdir -p "$OUT"
    mark "bootlog: collecting into $OUT"

    run system.txt uname -a
    run system.txt cat /proc/cmdline
    run system.txt lscpu
    run system.txt free -m
    run systemd-time.txt systemd-analyze time
    run systemd-blame.txt systemd-analyze blame --no-pager
    run systemd-critical-chain.txt systemd-analyze critical-chain --no-pager
    run systemd-critical-chain.txt systemd-analyze critical-chain --no-pager graphical.target
    command -v systemd-analyze >/dev/null && systemd-analyze plot >"$OUT/boot-chart.svg" 2>/dev/null
    run systemd-units.txt systemctl --failed --no-pager
    run systemd-units.txt systemctl list-jobs --no-pager
    run systemd-units.txt systemctl status --no-pager --lines=0 emergency-info-pages.service \
        emergency-info-kiwix.service nginx.service emergency-info-hotspot.service emergency-info-embed.service \
        display-manager.service NetworkManager.service
    run marks.txt journalctl -b --no-pager -o short-monotonic -t emergency-info-mark
    run emergency-info-services.txt journalctl -b --no-pager -o short-monotonic -u emergency-info-pages.service \
        -u emergency-info-kiwix.service -u nginx.service -u emergency-info-hotspot.service -u emergency-info-embed.service
    run journal.txt journalctl -b --no-pager -o short-monotonic
    run dmesg.txt dmesg
    run disks.txt lsblk -o NAME,SIZE,TYPE,FSTYPE,PARTLABEL,LABEL,TRAN,MODEL,ROTA,RO,MOUNTPOINTS
    run disks.txt findmnt
    run disks.txt df -h
    run wifi.txt cat /run/emergency-info/hotspot-status
    run wifi.txt rfkill list
    run wifi.txt nmcli device status
    run wifi.txt nmcli -f GENERAL,WIFI-PROPERTIES device show
    run wifi.txt journalctl -b --no-pager -o short-monotonic -u NetworkManager -u wpa_supplicant
    run usb.txt lsusb -t
    run usb.txt lsusb
    usb_speed >>"$OUT/usb.txt" 2>&1
    { read_speed prepper_live; read_speed info_partition; } >"$OUT/read-speed.txt" 2>&1
    if [ -d "$CONTENT" ]; then
        {
            echo "ZIM files: $(find -L "$CONTENT" -iname '*.zim' 2>/dev/null | wc -l)"
            echo "PDF files: $(find -L "$CONTENT" -iname '*.pdf' 2>/dev/null | wc -l)"
            echo "all files: $(find -L "$CONTENT" -type f 2>/dev/null | wc -l)"
            echo; echo "ZIM files (bytes, name):"
            find -L "$CONTENT" -iname '*.zim' -printf '%s\t%P\n' 2>/dev/null | sort -k2
        } >"$OUT/content.txt"
    else
        echo "content not mounted at $CONTENT" >"$OUT/content.txt"
    fi
    for f in /run/initramfs/initramfs.debug /var/log/casper.log /var/log/Xorg.0.log /var/log/lightdm/lightdm.log; do
        [ -r "$f" ] && cp "$f" "$OUT/" 2>/dev/null
    done
    summary >"$OUT/summary.txt"

    tarball="$DIR/emergency-info-boot-$stamp.tar.gz"
    tar -czf "$tarball.part" -C "$DIR" "boot-$stamp" && mv "$tarball.part" "$tarball"
    chmod -R a+rX "$DIR"
    echo "$tarball" >"$DIR/READY"
    mark "bootlog: ready: $tarball"
    echo "$tarball"
}

# summary: the numbers to look at first.
summary() {
    echo "emergency-info start-up timing summary ($(date '+%Y-%m-%d %H:%M:%S'), collected ${COLLECT_AT:-$(uptime_s)} s after power-on)"
    echo
    echo "== systemd: time per stage"
    command -v systemd-analyze >/dev/null && systemd-analyze time 2>&1
    echo
    echo "== our steps (seconds since power-on, from the journal)"
    if command -v journalctl >/dev/null; then
        journalctl -b --no-pager -o short-monotonic -t emergency-info-mark 2>/dev/null | sed 's/ [^ ]* emergency-info-mark\[[0-9]*\]:/ /'
        journalctl -b --no-pager -o short-monotonic -u emergency-info-pages.service 2>/dev/null | grep -E 'timing:|kiwix-manage|pages written' | tail -n 40
    fi
    echo
    echo "== slowest units (systemd-analyze blame, top 20)"
    command -v systemd-analyze >/dev/null && systemd-analyze blame --no-pager 2>/dev/null | head -n 20
    echo
    echo "== stick"
    cat "$OUT/read-speed.txt" 2>/dev/null
    grep -E '^(system stick|USB link)' "$OUT/usb.txt" 2>/dev/null
    head -n 3 "$OUT/content.txt" 2>/dev/null
    echo
    echo "== processor and memory"
    command -v lscpu >/dev/null && lscpu 2>/dev/null | grep -E '^(Model name|CPU\(s\)):'
    command -v free >/dev/null && free -m 2>/dev/null | sed -n 2p
}

# wait_url NAME URL: note the first time the address answers (up to $WAIT seconds).
wait_url() {
    local i
    for i in $(seq $((WAIT * 2))); do
        if curl -fsS -o /dev/null --max-time 2 "$2" 2>/dev/null; then
            mark "bootlog: $1 answered first at $(uptime_s) s"
            return 0
        fi
        sleep 0.5
    done
    mark "bootlog: $1 did not answer within ${WAIT}s"
    return 1
}

watch() {
    mark "bootlog: watching the start-up"
    wait_url "web server (home page)" "$HOME_URL" &
    local nginx=$!
    # Without ZIM files kiwix-serve does not start; its service exits at once (kiwix-start.sh).
    wait_url "Kiwix" "$KIWIX_URL" &
    local kiwix=$!
    if command -v systemctl >/dev/null; then
        timeout "$WAIT" systemctl is-system-running --wait >/dev/null 2>&1
        mark "bootlog: systemd start-up finished ($(systemctl is-system-running 2>/dev/null))"
    fi
    local i
    for i in $(seq "$WAIT"); do
        journalctl -b --no-pager -o cat -t emergency-info-mark 2>/dev/null | grep -q 'home page shown' && break
        sleep 1
    done
    [ "$i" -lt "$WAIT" ] || mark "bootlog: home page not seen within ${WAIT}s"
    wait "$nginx" 2>/dev/null; wait "$kiwix" 2>/dev/null
    COLLECT_AT=$(uptime_s)
    sleep "$SETTLE"
    collect
}

case "${1:-}" in
    watch) watch ;;
    collect) collect ;;
    *) echo "usage: bootlog.sh watch|collect" >&2; exit 2 ;;
esac
