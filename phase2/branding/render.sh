#!/usr/bin/env bash
# render.sh: remake the boot splash, boot menu background and desktop wallpaper PNGs from
# emergency-info.svg (the one source). Run it after editing the SVG, then rebuild with
# phase2/build-mint.sh, which copies the PNGs in this folder into the system:
#   splash.png           boot splash while starting, with "Starting up. Please wait..." (1920x1080)
#   shutdown.png         splash while shutting down: the same picture without that line (1920x1080)
#   grub-background.png  boot menu background, title only; the menu sits below it (1024x768)
#   wallpaper.png        desktop wallpaper (3840x2160, so it stays sharp on big screens)
# select_c.png (the boot menu's highlight bar, one color) is not made here.
#
# Needs: sudo apt install librsvg2-bin fonts-dejavu-core
# To use your own picture instead, replace the PNGs (same names and sizes) and skip this script.

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
SVG=emergency-info.svg
command -v rsvg-convert >/dev/null || { echo "ERROR: missing rsvg-convert (sudo apt install librsvg2-bin)" >&2; exit 1; }
fc-match 'DejaVu Sans' 2>/dev/null | grep -q DejaVu || echo "WARNING: DejaVu Sans font not found; text may look different (sudo apt install fonts-dejavu-core)" >&2

ICON=../../graphics/icon_512px.png   # the app icon (DEV 2026-12-15), drawn above the title
[ -f "$ICON" ] || { echo "ERROR: missing the app icon $ICON (git checkout -- graphics/icon_512px.png)" >&2; exit 1; }
css=$(mktemp)
# rsvg-convert only loads pictures from the SVG's own folder, so the icon is copied in while this runs.
cp "$ICON" app-icon.png
trap 'rm -f "$css" app-icon.png' EXIT

render() {  # out width height hidden-ids...
    local out=$1 w=$2 h=$3 sw sh left top id
    shift 3
    : > "$css"
    for id in "$@"; do printf '#%s { display: none; }\n' "$id" >> "$css"; done
    # Scale the 16:9 picture to cover the whole page, keeping its shape, and crop the middle.
    if [ $((w * 9)) -ge $((h * 16)) ]; then sw=$w; sh=$((w * 9 / 16)); else sh=$h; sw=$((h * 16 / 9)); fi
    left=$(( (w - sw) / 2 )); top=$(( (h - sh) / 2 ))
    rsvg-convert -s "$css" -w "$sw" -h "$sh" --page-width "$w" --page-height "$h" \
        --left="$left" --top="$top" --background-color '#062447' "$SVG" -o "$out.tmp"
    mv "$out.tmp" "$out"
    echo "  $out (${w}x${h})"
}

render splash.png 1920 1080
render shutdown.png 1920 1080 wait
render grub-background.png 1024 768 lead wait
render wallpaper.png 3840 2160 wait
