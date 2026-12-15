#!/usr/bin/env bash
# kiwix-start.sh: run by emergency-info-kiwix.service. Serves the Kiwix library on localhost; nginx
# forwards /kiwix/ to it. Its welcome page is our home page, so Kiwix's own home button leads back. With no ZIM files on the drive there is no library, and it just exits.
set -euo pipefail
# Start-up timing marks (docs/boot-timing.md): one journal line each, with the time since power-on.
mark() { logger -t emergency-info-mark -- "$*" 2>/dev/null || true; }
LIBRARY=/run/emergency-info/library.xml
if [ ! -s "$LIBRARY" ]; then
    echo "emergency-info: no Kiwix library (no ZIM files found); kiwix-serve not started"
    exit 0
fi
mark "kiwix-start.sh: starting kiwix-serve ($(grep -c '<book ' "$LIBRARY" || true) books)"
exec /opt/kiwix/kiwix-serve --address=127.0.0.1 --port=8080 --urlRootLocation=/kiwix \
    --customIndex /run/emergency-info/www/index.html --library "$LIBRARY"
