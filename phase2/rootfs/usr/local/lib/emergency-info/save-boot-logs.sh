#!/usr/bin/env bash
# save-boot-logs.sh: the "Save boot logs" desktop icon (shown only after starting from the boot menu
# entry "start-up timing log"; session-setup.sh puts it there). Copies the one .tar.gz that bootlog.sh
# made into memory onto a second USB stick plugged into the laptop. Never writes to this drive.
set -uo pipefail
DIR="${INFO_PREPPER_BOOTLOG_DIR:-/run/emergency-info/bootlog}"
user="${USER:-$(id -un)}"
read -r -a MEDIA <<<"${INFO_PREPPER_MEDIA:-/media/$user /run/media/$user}"

say() {  # say info|warning TEXT
    if [ -n "${DISPLAY:-}" ] && command -v zenity >/dev/null; then
        zenity "--$1" --title="Save boot logs" --width=420 --text="$2" 2>/dev/null
    elif [ -n "${DISPLAY:-}" ] && command -v notify-send >/dev/null; then
        notify-send "Save boot logs" "$2"
    else
        echo "$2"
    fi
}

tarball=$(cat "$DIR/READY" 2>/dev/null)
if [ -z "$tarball" ] || [ ! -s "$tarball" ]; then
    say warning "The start-up log is not ready yet. It is made about one minute after the home page opens.

Please wait a minute, then click Save boot logs again."
    exit 1
fi

target=""
for top in "${MEDIA[@]}"; do
    for d in "$top"/*/; do
        d=${d%/}
        [ -d "$d" ] && [ -w "$d" ] || continue
        case "$(basename "$d")" in EMERGENCY) continue ;; esac   # this drive (mounted read-only anyway)
        target="$d"; break 2
    done
done
if [ -z "$target" ]; then
    say warning "Plug in a USB stick (any stick other than this one), wait 5 seconds, then click Save boot logs again."
    exit 1
fi

name=$(basename "$tarball")
if cp "$tarball" "$target/$name" && sync; then
    say info "Saved $name on the stick \"$(basename "$target")\".

You can take that stick out now and send the file."
else
    say warning "Could not write to the stick \"$(basename "$target")\". Is it full or locked? Try another stick."
    exit 1
fi
