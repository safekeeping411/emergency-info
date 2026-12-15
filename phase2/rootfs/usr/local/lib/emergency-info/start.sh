#!/usr/bin/env bash
# start.sh: run at boot by emergency-info-pages.service (emergency-info live system, Phase 2).
#
# 1. Waits for the content partition (GPT name info_partition) and mounts it READ-ONLY at /srv/info.
# 2. Builds the home page, PDF shelf and Kiwix library into memory (/run/emergency-info).
# Nothing is ever written to the drive. If the partition is missing, the home page says so.
#
# start.sh --pages-only: only rebuild the pages, keeping the Kiwix library kiwix-serve already uses.
# hotspot.sh runs this when the Phase 3 hotspot starts or stops, to show or hide the phone card.

set -uo pipefail

PART=/dev/disk/by-partlabel/info_partition
MNT=/srv/info
RUN=/run/emergency-info
LIB=/usr/local/lib/emergency-info
WAIT_SECONDS=30

PAGES_ONLY=0
[ "${1:-}" = --pages-only ] && PAGES_ONLY=1

# Start-up timing marks (docs/boot-timing.md): one journal line each, with the time since power-on.
mark() { logger -t emergency-info-mark -- "$*" 2>/dev/null || true; }

mkdir -p "$MNT" "$RUN/www"
[ "$PAGES_ONLY" = 1 ] || mark "start.sh: begin (waiting for info_partition)"

if [ "$PAGES_ONLY" = 0 ] && ! mountpoint -q "$MNT"; then
    for _ in $(seq "$WAIT_SECONDS"); do
        [ -e "$PART" ] && break
        udevadm settle --timeout=1 2>/dev/null || sleep 1
    done
    if [ -e "$PART" ]; then
        mark "start.sh: info_partition found"
        # exFAT has no owners or permissions: make everything readable, nothing writable or runnable.
        mount -t exfat -o ro,nosuid,nodev,noexec,uid=0,gid=0,fmask=0133,dmask=0022 "$PART" "$MNT" \
            || echo "emergency-info: could not mount $PART" >&2
        mark "start.sh: info_partition mounted; building the pages and Kiwix library"
    else
        echo "emergency-info: $PART not found after ${WAIT_SECONDS}s" >&2
    fi
fi

args=(--content "$MNT" --out "$RUN/www" --kiwix-manage /opt/kiwix/kiwix-manage --library "$RUN/library.xml")
# Phase 3 creates $RUN/hotspot-running when the hotspot is up; only then is the phone card shown,
# with the WiFi name and the short address from /etc/emergency-info/settings.
HOTSPOT_SSID="Emergency-Info"
HOTSPOT_NAME="info.lan"
HOTSPOT_ADDRESS="10.42.0.1"
# shellcheck source=/dev/null
[ -r /etc/emergency-info/settings ] && . /etc/emergency-info/settings
if [ -e "$RUN/hotspot-running" ] && [ -n "$HOTSPOT_SSID" ]; then
    args+=(--hotspot-ssid "$HOTSPOT_SSID" --hotspot-address "http://$HOTSPOT_NAME/"
           --hotspot-ip "$HOTSPOT_ADDRESS")
fi
# hotspot.sh writes why the hotspot could not start (no-wifi, no-ap, failed); the home page then says so
# (DEV A5 2026-12-15).
status=$(cat "$RUN/hotspot-status" 2>/dev/null || true)
case "$status" in
    no-wifi|no-ap|failed) args+=(--hotspot-problem "$status") ;;
esac
[ "$PAGES_ONLY" = 1 ] && args+=(--reuse-library)
exec python3 "$LIB/build_pages.py" "${args[@]}"
