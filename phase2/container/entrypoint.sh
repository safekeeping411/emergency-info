#!/usr/bin/env bash
# entrypoint.sh: start the emergency-info test container (see phase2/container/README.md).
#
#   serve           build the pages from /srv/info (read-only), then run kiwix-serve and nginx
#                   (what the laptop's boot services do: emergency-info-pages, -kiwix, nginx)
#   sample DIR      write the sample content into DIR (mounted from the host) and exit
#
# Set HOTSPOT=1 to show the phone strip and phone card, as when the Phase 3 hotspot is running, and to
# add the hotspot's nginx server (written by hotspot.sh, as on the laptop) on 127.0.0.2 instead of the
# WiFi address. No WiFi, NetworkManager or firewall here.
set -euo pipefail

LIB=/usr/local/lib/emergency-info
RUN=/run/emergency-info

case "${1:-serve}" in
    sample)
        exec python3 /usr/local/lib/emergency-info-container/make_sample.py "${2:?sample needs a folder}"
        ;;
    serve) ;;
    *) echo "usage: entrypoint.sh serve | sample DIR" >&2; exit 2 ;;
esac

# start.sh mounts info_partition itself on the laptop; here the content must already be mounted at
# /srv/info, or it would wait for a partition that never comes.
if ! mountpoint -q /srv/info; then
    echo "emergency-info-test: nothing is mounted at /srv/info (run phase2/test-container.sh)" >&2
    exit 1
fi

mkdir -p "$RUN"
if [ "${HOTSPOT:-0}" = 1 ]; then
    touch "$RUN/hotspot-running"
    "$LIB/hotspot.sh" render "$RUN/hotspot-files" --address 127.0.0.2
    cp "$RUN/hotspot-files/nginx-hotspot.conf" "$RUN/nginx-hotspot.conf"
    install -d -o www-data "$RUN/phones"     # "Use my web browser" (hotspot.sh start makes it on the laptop)
    nginx -t
fi

echo "emergency-info-test: building pages (start.sh)"
"$LIB/start.sh"

# kiwix-serve runs as a throwaway user on the laptop (DynamicUser=yes); nobody is the closest here.
setpriv --reuid=nobody --regid=nogroup --clear-groups "$LIB/kiwix-start.sh" &
KIWIX_PID=$!

nginx -g 'daemon off;' &
NGINX_PID=$!

stop() {
    kill "$NGINX_PID" "$KIWIX_PID" 2>/dev/null || true
    wait 2>/dev/null || true
    exit 0
}
trap stop TERM INT

echo "emergency-info-test: ready (nginx on port 80 in the container)"
# Stop when nginx stops. kiwix-start.sh exits quietly when there are no ZIM files, which is fine.
wait "$NGINX_PID"
