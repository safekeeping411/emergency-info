#!/usr/bin/env bash
# session-setup.sh: runs once at login (autostart) in the live session.
# - Adds the "Save boot logs" icon, only when started from the boot menu's "start-up timing log" entry.
# - Trusts the desktop icons, so XFCE runs them without a "untrusted launcher" warning.
# - Turns off the screen lock (the live user has no password, so a lock screen only confuses people).
if grep -qw emergency-info.bootlog "${INFO_PREPPER_CMDLINE:-/proc/cmdline}" 2>/dev/null; then
    mkdir -p "$HOME/Desktop"
    cp "${INFO_PREPPER_SHARE:-/usr/local/share/emergency-info}/save-boot-logs.desktop" "$HOME/Desktop/" 2>/dev/null || true
fi
for f in "$HOME"/Desktop/*.desktop; do
    [ -f "$f" ] || continue
    chmod +x "$f"
    gio set -t string "$f" metadata::xfce-exe-checksum "$(sha256sum "$f" | cut -d' ' -f1)" 2>/dev/null || true
done
xfconf-query -c xfce4-screensaver -p /lock/enabled -n -t bool -s false 2>/dev/null || true
xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/lock-screen-suspend-hibernate -n -t bool -s false 2>/dev/null || true
xfdesktop --reload 2>/dev/null || true
