#!/usr/bin/env bash
# open-home.sh: opens the home page in Firefox, maximized. Runs at login (autostart) and from the
# "Home page" desktop icon. Waits up to a minute for the pages to be ready.
URL=http://localhost/
# Start-up timing marks (docs/boot-timing.md): one journal line each, with the time since power-on.
mark() { logger -t emergency-info-mark -- "$*" 2>/dev/null || true; }
mark "open-home.sh: begin (desktop is up)"
for _ in $(seq 60); do
    curl -fsS -o /dev/null "$URL" 2>/dev/null && break
    sleep 1
done
mark "open-home.sh: home page answers; starting Firefox"
# Firefox draws its tabs and its own window buttons in one row, without xfwm4's title bar above them
# (DEV VM check 2026-12-16: browser.tabs.inTitlebar alone does not hide it under xfwm4, Mozilla bug 1681356).
MOZ_GTK_TITLEBAR_DECORATION=client firefox --new-window "$URL" &
# Maximize the window once it appears (Firefox does not do it by itself on first start).
if command -v wmctrl >/dev/null; then
    for _ in $(seq 30); do
        sleep 1
        if wmctrl -l | grep -q "Mozilla Firefox"; then
            wmctrl -r "Mozilla Firefox" -b add,maximized_vert,maximized_horz
            mark "open-home.sh: Firefox window open"
            break
        fi
    done
    # Only for the start-up timing log: note when the home page's title shows in the window.
    if grep -qw emergency-info.bootlog "${INFO_PREPPER_CMDLINE:-/proc/cmdline}" 2>/dev/null; then
        for _ in $(seq 120); do
            if wmctrl -l | grep -q "Emergency Info"; then mark "open-home.sh: home page shown"; break; fi
            sleep 0.5
        done
    fi
fi
