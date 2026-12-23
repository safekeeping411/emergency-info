#!/usr/bin/env bash
# Tests for phase2/rootfs/usr/local/lib/emergency-info/hotspot.sh (Phase 3 open WiFi hotspot).
#
#   bash tests/test_hotspot.sh
#
# Offline, no root, no WiFi: fake nmcli, nginx, systemctl, nft and rfkill record how they were called,
# and every path the script writes is moved into a temp folder. If the real nginx is installed, the
# hotspot server it writes is also checked with "nginx -t"; if nft is installed and we are root, the
# firewall rules are checked with "nft -c". What these tests cannot show (a real WiFi chip making the
# hotspot, phones joining it) needs a real laptop (TODO.md).

# Variables used only inside check's quoted conditions look unused to shellcheck.
# shellcheck disable=SC2034
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
LIBDIR="$REPO/phase2/rootfs/usr/local/lib/emergency-info"
SCRIPT="$LIBDIR/hotspot.sh"
SNIPPET="$REPO/phase2/rootfs/etc/nginx/snippets/emergency-info-site.conf"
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
CALLS="$TMP/calls.log"
# nmcli: FAKE_WIFI says what the laptop has: "ap" (WiFi that can make a hotspot), "noap" (WiFi that
# cannot), "none" (no WiFi), "pretend" (only vm-test.sh --wifi's pretend chips wlan0, wlan1), "both"
# (pretend chips listed first, then the real wlp2s0). FAKE_UP_FAILS=N makes the first N "connection up"
# fail. FAKE_UNREADY=N: the WiFi device says "20 (unavailable)" for its first N state checks.
# Each argument goes on its own line after the call, so tests can check that a WiFi name with spaces
# stays one argument.
cat >"$BIN/nmcli" <<'EOF'
#!/usr/bin/env bash
{ echo "nmcli $*"; for a in "$@"; do echo "  [$a]"; done; } >>"$CALLS"
count() { local n; n=$(( $(cat "$CALLS.$1" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$CALLS.$1"; echo "$n"; }
case "$*" in
    "-t -f DEVICE,TYPE device status")
        echo "enp3s0:ethernet"
        echo "lo:loopback"
        case "$FAKE_WIFI" in pretend|both) echo "wlan0:wifi"; echo "wlan1:wifi" ;; esac
        case "$FAKE_WIFI" in ap|noap|both) echo "wlp2s0:wifi" ;; esac ;;
    "-g WIFI-PROPERTIES.AP device show wlp2s0")
        if [ "$FAKE_WIFI" = noap ]; then echo no; else echo yes; fi ;;
    "-g WIFI-PROPERTIES.AP device show wlan"[01]) echo yes ;;
    "-g GENERAL.DRIVER device show wlp2s0") echo iwlwifi ;;
    "-g GENERAL.DRIVER device show wlan"[01]) echo mac80211_hwsim ;;
    "-g GENERAL.STATE device show "*)
        if [ "$(count state)" -le "${FAKE_UNREADY:-0}" ]; then echo "20 (unavailable)"; else echo "30 (disconnected)"; fi ;;
    "--wait 45 connection up emergency-info-hotspot")
        if [ "$(count up)" -le "${FAKE_UP_FAILS:-0}" ]; then
            echo "Error: Connection activation failed: No suitable device found for this connection." >&2
            exit 4
        fi ;;
esac
exit 0
EOF
for tool in systemctl nft rfkill; do
    printf '#!/usr/bin/env bash\necho "%s $*" >>"$CALLS"\nexit 0\n' "$tool" >"$BIN/$tool"
done
# nginx: "-t" passes unless FAKE_NGINX_BAD=1.
cat >"$BIN/nginx" <<'EOF'
#!/usr/bin/env bash
echo "nginx $*" >>"$CALLS"
[ "$1" = -t ] && [ "${FAKE_NGINX_BAD:-0}" = 1 ] && exit 1
exit 0
EOF
# A fake lib folder: the real hotspot.sh beside a start.sh that only records the call.
FAKELIB="$TMP/lib"
mkdir -p "$FAKELIB"
printf '#!/usr/bin/env bash\necho "start.sh $*" >>"$CALLS"\n' >"$FAKELIB/start.sh"
chmod +x "$BIN"/* "$FAKELIB/start.sh"

# run_hotspot NAME ARGS...: fresh folders, then run the script with the fakes. Sets OUT and RC.
run_hotspot() {
    CASE="$TMP/case-$1"
    shift
    rm -rf "$CASE"
    mkdir -p "$CASE/etc" "$CASE/run" "$CASE/dnsmasq"
    : >"$CALLS"
    rm -f "$CALLS.state" "$CALLS.up"
    if [ -n "${SETTINGS:-}" ]; then printf '%s\n' "$SETTINGS" >"$CASE/etc/settings"; fi
    OUT=$(PATH="$BIN:$PATH" CALLS="$CALLS" FAKE_WIFI="${FAKE_WIFI:-ap}" \
        INFO_PREPPER_ETC="$CASE/etc" INFO_PREPPER_RUN="$CASE/run" INFO_PREPPER_LIB="$FAKELIB" \
        INFO_PREPPER_DNSMASQ_DIR="$CASE/dnsmasq" INFO_PREPPER_NGINX_SNIPPET="$SNIPPET" \
        FAKE_UNREADY="${FAKE_UNREADY:-0}" FAKE_UP_FAILS="${FAKE_UP_FAILS:-0}" \
        HOTSPOT_WAIT_SECONDS="${WAIT:-0}" HOTSPOT_READY_SECONDS=5 HOTSPOT_RETRY_SECONDS=0 bash "$SCRIPT" "$@" 2>&1)
    RC=$?
}
status() { cat "$CASE/run/hotspot-status" 2>/dev/null; }

# ---- start: a laptop whose WiFi can make a hotspot ----------------------------------------------

SETTINGS='HOTSPOT_SSID="Family Info"' FAKE_WIFI=ap run_hotspot ap start
check "start succeeds with a hotspot-capable WiFi chip" '[ "$RC" -eq 0 ]' "$OUT"
check "status is running" '[ "$(status)" = running ]'
check "phone card switched on (hotspot-running)" '[ -e "$CASE/run/hotspot-running" ]'
check "pages rebuilt, keeping the Kiwix library" 'grep -qx "start.sh --pages-only" "$CALLS"' "$(cat "$CALLS")"
check "hotspot made on the WiFi device, in AP mode, kept in memory only" \
    'grep -q "^nmcli connection add save no type wifi ifname wlp2s0 con-name emergency-info-hotspot autoconnect no" "$CALLS" && grep -q "802-11-wireless.mode ap" "$CALLS"' "$(cat "$CALLS")"
check "WiFi name with a space stays one argument" 'grep -qx "  \[Family Info\]" "$CALLS"' "$(cat "$CALLS")"
check "open network: no password or security settings" '! grep -qiE "wifi-sec|psk|password|key-mgmt" "$CALLS"' "$(cat "$CALLS")"
check "NetworkManager shares DHCP and DNS on 10.42.0.1" \
    'grep -q "ipv4.method shared ipv4.addresses 10.42.0.1/24" "$CALLS"' "$(cat "$CALLS")"
check "2.4 GHz channel 6" 'grep -q "802-11-wireless.band bg 802-11-wireless.channel 6 " "$CALLS"'
check "every name leads to the laptop (dnsmasq)" 'grep -qx "address=/#/10.42.0.1" "$CASE/dnsmasq/emergency-info.conf"'
check "firewall loaded for the WiFi device" 'grep -q "^nft -f $CASE/run/hotspot.nft" "$CALLS" && grep -q "iifname \"wlp2s0\" drop" "$CASE/run/hotspot.nft"'
check "firewall passes nothing on to other networks" 'grep -q "oifname \"wlp2s0\" drop" "$CASE/run/hotspot.nft"'
check "nginx server for phones written and nginx reloaded" \
    '[ -f "$CASE/run/nginx-hotspot.conf" ] && grep -q "^systemctl reload nginx.service" "$CALLS"'
check "nginx config tested before the reload" \
    '[ "$(grep -n "^nginx -t" "$CALLS" | cut -d: -f1)" -lt "$(grep -n "^systemctl reload" "$CALLS" | cut -d: -f1)" ]'
NG="$CASE/run/nginx-hotspot.conf"
check "phones' server listens only on the hotspot address" \
    '[ "$(grep -c "listen 10.42.0.1:80" "$NG")" = 2 ] && ! grep -qE "listen (80|0\.0\.0\.0)" "$NG"'
check "short name and address serve the pages" 'grep -q "server_name info.lan 10.42.0.1;" "$NG" && grep -q "include $SNIPPET;" "$NG"'
check "a phone opening a PDF is sent to the reader page" \
    'grep -qF "if (\$info_prepper_pdf_viewer) { return 302 \$info_prepper_pdf_viewer; }" "$NG"'
check "any other name goes to the home page (portal, the default)" \
    'grep -q "return 302 http://info.lan/;" "$NG" && ! grep -q "^ *return 204;" "$NG"'
check "folder for phones that tapped \"Use my web browser\" is made, empty" \
    '[ -d "$CASE/run/phones" ] && [ -z "$(ls -A "$CASE/run/phones")" ]'
check "dnsmasq answers IPv6 and HTTPS look-ups itself" \
    'grep -qx "local=/#/" "$CASE/dnsmasq/emergency-info.conf" && grep -qx no-resolv "$CASE/dnsmasq/emergency-info.conf"'
check "https is refused at once, not left to time out" \
    'grep -q "iifname \"wlp2s0\" meta l4proto tcp reject with tcp reset" "$CASE/run/hotspot.nft"'

# ---- start: no hotspot possible -----------------------------------------------------------------

FAKE_WIFI=none run_hotspot nowifi start
check "no WiFi: exits 0 so the laptop still boots normally" '[ "$RC" -eq 0 ]' "$OUT"
check "no WiFi: status no-wifi, no phone card, no hotspot made" \
    '[ "$(status)" = no-wifi ] && [ ! -e "$CASE/run/hotspot-running" ] && ! grep -q "connection add" "$CALLS"'
check "no WiFi: pages rebuilt so the home page says why (DEV A5 2026-12-15)" 'grep -qx "start.sh --pages-only" "$CALLS"' "$(cat "$CALLS")"
FAKE_WIFI=noap run_hotspot noap start
check "WiFi that cannot make a hotspot: status no-ap, exit 0" '[ "$RC" -eq 0 ] && [ "$(status)" = no-ap ]' "$OUT"
check "WiFi that cannot make a hotspot: message suggests a USB WiFi adapter" 'grep -q "USB WiFi adapter" <<<"$OUT"'
check "WiFi that cannot make a hotspot: pages rebuilt" 'grep -qx "start.sh --pages-only" "$CALLS"' "$(cat "$CALLS")"
SETTINGS='HOTSPOT="off"' run_hotspot off start
check "HOTSPOT=off: nothing started" '[ "$RC" -eq 0 ] && [ "$(status)" = off ] && ! grep -q "^nmcli" "$CALLS"'
check "HOTSPOT=off: no page rebuild (nothing to warn about)" '! grep -q "start.sh" "$CALLS"' "$(cat "$CALLS")"

FAKE_UP_FAILS=3 run_hotspot upfails start
check "NetworkManager fails: exit 1, status failed" '[ "$RC" -eq 1 ] && [ "$(status)" = failed ]' "$OUT"
check "NetworkManager fails: asked three times, its error in the log" \
    '[ "$(grep -c "^nmcli --wait 45 connection up" "$CALLS")" = 3 ] && grep -q "try 3 of 3: .*No suitable device" <<<"$OUT"' "$OUT"
check "NetworkManager fails: pages rebuilt" 'grep -qx "start.sh --pages-only" "$CALLS"' "$(cat "$CALLS")"
check "NetworkManager fails: cleaned up (no phone card, no nginx server, no dnsmasq file)" \
    '[ ! -e "$CASE/run/hotspot-running" ] && [ ! -e "$CASE/run/nginx-hotspot.conf" ] && [ ! -e "$CASE/dnsmasq/emergency-info.conf" ] && grep -q "connection delete emergency-info-hotspot" "$CALLS"'
FAKE_NGINX_BAD=1 run_hotspot nginxbad start
check "nginx refuses the server: exit 1, server removed, no phone card" \
    '[ "$RC" -eq 1 ] && [ ! -e "$CASE/run/nginx-hotspot.conf" ] && [ ! -e "$CASE/run/hotspot-running" ]' "$OUT"

# ---- start: real laptops at boot (DEV's real stick 2026-12-17: the hotspot did not start) ---------

FAKE_UNREADY=3 run_hotspot unready start
check "WiFi not ready yet at boot: waits for NetworkManager, then starts" \
    '[ "$RC" -eq 0 ] && [ "$(status)" = running ] && [ "$(grep -c "^nmcli -g GENERAL.STATE device show wlp2s0" "$CALLS")" -ge 4 ]' "$OUT"
check "WiFi not ready yet: the hotspot is asked for only once it is ready" \
    '[ "$(grep -n "^nmcli -g GENERAL.STATE" "$CALLS" | tail -n1 | cut -d: -f1)" -lt "$(grep -n "^nmcli connection add" "$CALLS" | cut -d: -f1)" ]' "$(cat "$CALLS")"
FAKE_UP_FAILS=2 run_hotspot retry start
check "first two tries fail: the third starts the hotspot" \
    '[ "$RC" -eq 0 ] && [ "$(status)" = running ] && [ "$(grep -c "^nmcli --wait 45 connection up" "$CALLS")" = 3 ]' "$OUT"
FAKE_WIFI=both run_hotspot both start
check "pretend chips (mac80211_hwsim) listed first: the real WiFi gets the hotspot" \
    '[ "$RC" -eq 0 ] && grep -q "connection add .* ifname wlp2s0 " "$CALLS" && ! grep -q "ifname wlan" "$CALLS"' "$(cat "$CALLS")"
check "pretend chips next to real WiFi: a warning names vm-test.sh --wifi" 'grep -q "WARNING: a pretend WiFi chip" <<<"$OUT"' "$OUT"
WAIT=2 FAKE_WIFI=pretend run_hotspot pretend start
check "only pretend chips (the VM): waits for a real one, then uses the pretend one" \
    '[ "$RC" -eq 0 ] && [ "$(status)" = running ] && grep -q "ifname wlan0 " "$CALLS" && grep -q "only a pretend WiFi chip" <<<"$OUT"' "$OUT"
WAIT=2 FAKE_WIFI=noap run_hotspot noaponce start
check "WiFi that cannot make a hotspot is reported once, not every second" \
    '[ "$(grep -c "device wlp2s0 cannot make a hotspot" <<<"$OUT")" = 1 ]' "$OUT"
check "hotspot service allows time for the waits and three tries" \
    '[ "$(sed -n "s/^TimeoutStartSec=//p" "$REPO/phase2/rootfs/etc/systemd/system/emergency-info-hotspot.service")" -ge 300 ]'

# ---- settings ------------------------------------------------------------------------------------

SETTINGS='HOTSPOT_SSID="this name is far too long for any wifi network"
HOTSPOT_CHANNEL="14"
HOTSPOT_ADDRESS="10.42.0.300"
HOTSPOT_NAME="bad name"
HOTSPOT_PHONE_CHECK="maybe"' run_hotspot badsettings start
check "bad settings fall back to defaults (still starts)" '[ "$RC" -eq 0 ] && [ "$(status)" = running ]' "$OUT"
check "too-long WiFi name replaced by Emergency-Info" 'grep -qx "  \[Emergency-Info\]" "$CALLS" && grep -q "1 to 32" <<<"$OUT"'
check "bad channel, address, name and phone check replaced" \
    'grep -q "channel 6 " "$CALLS" && grep -q "10.42.0.1/24" "$CALLS" && grep -q "server_name info.lan" "$CASE/run/nginx-hotspot.conf"'

SETTINGS='HOTSPOT_PHONE_CHECK="online"
HOTSPOT_ADDRESS="192.168.50.1"
HOTSPOT_NAME="help.home"' run_hotspot online start
NG="$CASE/run/nginx-hotspot.conf"
check "HOTSPOT_PHONE_CHECK=online answers the phones' Internet checks" \
    'grep -A1 "location = /generate_204 {" "$NG" | grep -qx " *return 204;" && grep -q "hotspot-detect.html" "$NG"'
check "address and name are settings" \
    'grep -q "listen 192.168.50.1:80" "$NG" && grep -q "return 302 http://help.home/;" "$NG" && grep -qx "address=/#/192.168.50.1" "$CASE/dnsmasq/emergency-info.conf"'

# ---- stop ----------------------------------------------------------------------------------------

run_hotspot stop start
: >"$CALLS"
OUT=$(PATH="$BIN:$PATH" CALLS="$CALLS" INFO_PREPPER_ETC="$CASE/etc" INFO_PREPPER_RUN="$CASE/run" \
    INFO_PREPPER_LIB="$FAKELIB" INFO_PREPPER_DNSMASQ_DIR="$CASE/dnsmasq" bash "$SCRIPT" stop 2>&1); RC=$?
check "stop: hotspot removed, phone card hidden, pages rebuilt" \
    '[ "$RC" -eq 0 ] && [ "$(status)" = off ] && [ ! -e "$CASE/run/hotspot-running" ] && [ ! -e "$CASE/run/phones" ] && [ ! -e "$CASE/run/nginx-hotspot.conf" ] && grep -q "connection delete emergency-info-hotspot" "$CALLS" && grep -qx "start.sh --pages-only" "$CALLS"' "$OUT"

# ---- render, and the real nginx / nft where installed ----------------------------------------------

run_hotspot render render "$TMP/rendered" --address 127.0.0.2 --iface wlx00
check "render writes the three files and nothing else" \
    '[ "$RC" -eq 0 ] && [ -f "$TMP/rendered/nginx-hotspot.conf" ] && [ -f "$TMP/rendered/dnsmasq-emergency-info.conf" ] && [ -f "$TMP/rendered/hotspot.nft" ] && [ ! -s "$CALLS" ] && [ ! -e "$CASE/run/hotspot-status" ]' "$OUT"
run_hotspot renderbad render "$TMP/r2" --address 1.2.3
check "render refuses a bad address" '[ "$RC" -eq 2 ]'
run_hotspot usage
check "no command: usage, exit 2" '[ "$RC" -eq 2 ] && grep -q usage <<<"$OUT"'

if command -v nginx >/dev/null; then
    NGTMP="$TMP/nginx"
    mkdir -p "$NGTMP/logs"
    mime=/etc/nginx/mime.types
    [ -f "$mime" ] || mime="$NGTMP/mime.types"
    [ -f "$mime" ] || echo "types { text/html html; }" >"$mime"
    # The snippet includes "mime.types" relative to the config folder.
    cp "$mime" "$NGTMP/mime.types" 2>/dev/null || true
    sed "s|include mime.types;|include $NGTMP/mime.types;|" "$SNIPPET" >"$NGTMP/site.conf"
    for mode in portal online; do
        SETTINGS="HOTSPOT_PHONE_CHECK=\"$mode\"" run_hotspot "nginx-$mode" render "$NGTMP/$mode" --address 127.0.0.2
        # "nginx -t" also binds the ports; a high port lets it run without root (CI runs it both ways).
        sed -e "s|include $SNIPPET;|include $NGTMP/site.conf;|" -e "s|127.0.0.2:80\([; ]\)|127.0.0.2:18080\1|" \
            "$NGTMP/$mode/nginx-hotspot.conf" >"$NGTMP/$mode.conf"
        cat >"$NGTMP/nginx-$mode.conf" <<EOF
pid $NGTMP/nginx.pid;
error_log $NGTMP/logs/error.log;
events {}
http {
    access_log off;
    include $REPO/phase2/rootfs/etc/nginx/conf.d/emergency-info-pdf.conf;
    include $NGTMP/$mode.conf;
}
EOF
        out=$(nginx -t -p "$NGTMP" -c "$NGTMP/nginx-$mode.conf" 2>&1); rc=$?
        check "real nginx accepts the hotspot server ($mode)" '[ "$rc" -eq 0 ]' "$out"
    done
    # Run it: phones get PDFs in the reader page, not as a download (DEV's real test 2026-12-06: the phone
    # offered to download every PDF). The content, pages and PDF.js folders are moved into the temp folder.
    if command -v curl >/dev/null; then
        mkdir -p "$NGTMP/info/01-medical" "$NGTMP/www" "$NGTMP/pdfjs/build"
        printf '%%PDF-1.4\n%%sample\n' >"$NGTMP/info/01-medical/a b.pdf"
        # A stand-in for kiwix-serve: a library with a PDF inside, as in A Library of Knots.
        KNOTS="$NGTMP/kiwix/kiwix/content/zimgit-knots_en_2024-08"
        mkdir -p "$KNOTS/files"
        cp "$NGTMP/info/01-medical/a b.pdf" "$KNOTS/files/Knots (1).pdf"
        echo home >"$KNOTS/home.html"
        echo reader >"$NGTMP/www/pdf.html"
        echo "// pdf.js" >"$NGTMP/pdfjs/build/pdf.js"
        # As root, nginx's workers run as "nobody" and must be able to read the temp folder.
        [ "$(id -u)" -ne 0 ] || chmod -R a+rX "$TMP"
        sed -i -e "s|/srv/info/|$NGTMP/info/|" -e "s|/run/emergency-info/www|$NGTMP/www|" \
            -e "s|/usr/share/javascript/pdf/|$NGTMP/pdfjs/|" \
            -e "s|proxy_pass http://127.0.0.1:8080;|proxy_pass http://127.0.0.2:18081;|" "$NGTMP/site.conf"
        sed -i "\$i\\    include $NGTMP/mime.types; server { listen 127.0.0.2:18081; root $NGTMP/kiwix; }" \
            "$NGTMP/nginx-portal.conf"
        nginx -p "$NGTMP" -c "$NGTMP/nginx-portal.conf" 2>"$NGTMP/start.log"
        sleep 0.5
        ask() {   # ask ACCEPT PATH: "status location content-type content-disposition"
            curl -s -o /dev/null -H "Host: info.lan" -H "Accept: $1" \
                -w '%{http_code} %{redirect_url} %{content_type} %header{content-disposition}' "http://127.0.0.2:18080$2"
        }
        PDF="/files/01-medical/a%20b.pdf"
        got=$(ask "text/html,application/xhtml+xml,*/*;q=0.8" "$PDF")
        check "phone opening a PDF is sent to the reader page /pdf.html" \
            '[ "$got" = "302 http://info.lan:18080/pdf.html?file=$PDF text/html " ]' "$got"
        got=$(ask "*/*" "$PDF")
        check "the reader's own request gets the PDF itself (application/pdf, not a download)" \
            '[ "$got" = "200  application/pdf " ]' "$got"
        got=$(curl -s -o /dev/null -w '%{http_code}' -r 0-3 -H "Host: info.lan" "http://127.0.0.2:18080$PDF")
        check "the reader can read parts of the PDF (HTTP Range, 206)" '[ "$got" = 206 ]' "$got"
        got=$(ask "text/html" "$PDF?download=1")
        check "Save link (?download=1) downloads the PDF" '[ "$got" = "200  application/pdf attachment" ]' "$got"
        # PDFs inside a Kiwix library (DEV's phone test 2026-12-23: Knots and Post Disaster did not open).
        KPDF="/kiwix/content/zimgit-knots_en_2024-08/files/Knots%20(1).pdf"
        got=$(ask "text/html,application/xhtml+xml,*/*;q=0.8" "$KPDF")
        check "phone opening a PDF inside a Kiwix library is sent to the reader page" \
            '[ "$got" = "302 http://info.lan:18080/pdf.html?file=$KPDF text/html " ]' "$got"
        got=$(ask "*/*" "$KPDF")
        check "the reader gets the PDF inside a Kiwix library itself" '[ "$got" = "200  application/pdf " ]' "$got"
        got=$(ask "text/html" "$KPDF?download=1")
        check "Save link downloads the PDF inside a Kiwix library" \
            '[ "$got" = "200  application/pdf attachment" ]' "$got"
        got=$(curl -s -D - -o /dev/null -H "Host: info.lan" "http://127.0.0.2:18080$KPDF" | tr -d '\r')
        check "PDF answers from a Kiwix library vary by Accept" 'grep -qx "Vary: Accept" <<<"$got"' "$got"
        got=$(ask "text/html" "/kiwix/content/zimgit-knots_en_2024-08/home.html")
        check "other pages of a Kiwix library open as before" '[ "$got" = "200  text/html " ]' "$got"
        got=$(ask "text/html" "/pdfjs/build/pdf.js")
        check "PDF.js is served at /pdfjs/" '[ "${got%% *}" = 200 ]' "$got"
        got=$(curl -s -D - -o /dev/null -H "Host: info.lan" "http://127.0.0.2:18080$PDF" | tr -d '\r')
        check "PDF answers vary by Accept (no cached reader for the file, or file for the reader)" \
            'grep -qx "Vary: Accept" <<<"$got"' "$got"
        # "Use my web browser" (DEV 2026-12-23: info.lan "can't be reached" in the phone's browser): the phone's
        # Internet check leads to the home page until the button is tapped, then gets the answer it expects.
        PHONES="$TMP/case-nginx-portal/run/phones"
        mkdir -p "$PHONES"
        [ "$(id -u)" -ne 0 ] || chown nobody "$PHONES"
        probe() {   # probe HOST PATH [FROM]: "status location"
            curl -s -o /dev/null --interface "${3:-127.0.0.1}" -H "Host: $1" -w '%{http_code} %{redirect_url}' "http://127.0.0.2:18080$2"
        }
        got="$(probe connectivitycheck.gstatic.com /generate_204), $(probe info.lan /phone-state)"
        check "before the button: Internet check leads to the home page, button shown" \
            '[ "$got" = "302 http://info.lan/, 200 " ]' "$got"
        got=$(probe info.lan /use-browser)
        check "the button leads to the \"phone is ready\" page" '[ "$got" = "302 http://info.lan:18080/phone-online.html" ]' "$got"
        got="$(probe connectivitycheck.gstatic.com /generate_204), $(probe info.lan /phone-state)"
        check "after the button: Internet check passes, button hidden" '[ "$got" = "204 , 204 " ]' "$got"
        got=$(curl -s -H "Host: captive.apple.com" http://127.0.0.2:18080/hotspot-detect.html)
        check "after the button: an iPhone's check passes too" 'grep -q "<BODY>Success</BODY>" <<<"$got"' "$got"
        got=$(probe connectivitycheck.gstatic.com /generate_204 127.0.0.3)
        check "another phone still gets the sign-in window" '[ "$got" = "302 http://info.lan/" ]' "$got"
        nginx -p "$NGTMP" -c "$NGTMP/nginx-portal.conf" -s stop 2>/dev/null || true
    else
        echo "skip  real nginx PDF checks (curl not installed)"
    fi
else
    echo "skip  real nginx check (nginx not installed)"
fi
if command -v dnsmasq >/dev/null; then
    dnsmasq --conf-file="$TMP/rendered/dnsmasq-emergency-info.conf" --no-hosts --port=15353 --listen-address=127.0.0.1 \
        --bind-interfaces --user="$(id -un)" --pid-file="$TMP/dnsmasq.pid" 2>"$TMP/dnsmasq.log"
    sleep 0.3
    out=$(python3 - <<'EOF'
import socket, struct
def ask(name, kind):
    q = struct.pack(">6H", 1, 0x100, 1, 0, 0, 0) + b"".join(bytes([len(p)]) + p.encode() for p in name.split("."))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(3)
    s.sendto(q + b"\0" + struct.pack(">2H", kind, 1), ("127.0.0.1", 15353))
    r = s.recv(2000)
    return f"{r[3] & 15}/{struct.unpack('>H', r[6:8])[0]}"
print(*(ask(n, k) for n in ("info.lan", "www.google.com") for k in (1, 28, 65)))
EOF
    )
    check "real dnsmasq: an address for every name, a clean \"none\" for IPv6 and HTTPS look-ups" \
        '[ "$out" = "0/1 0/0 0/0 0/1 0/0 0/0" ]' "$out $(cat "$TMP/dnsmasq.log")"
    kill "$(cat "$TMP/dnsmasq.pid")" 2>/dev/null || true
else
    echo "skip  real dnsmasq check (dnsmasq not installed)"
fi
if command -v nft >/dev/null && [ "$(id -u)" -eq 0 ]; then
    out=$(nft -c -f "$TMP/rendered/hotspot.nft" 2>&1); rc=$?
    check "real nft accepts the firewall rules" '[ "$rc" -eq 0 ]' "$out"
else
    echo "skip  real nft check (needs nft and root)"
fi

# ---- wiring into the live system ----------------------------------------------------------------

ROOTFS="$REPO/phase2/rootfs"
check "hotspot service runs hotspot.sh start/stop" \
    'grep -q "^ExecStart=/usr/local/lib/emergency-info/hotspot.sh start$" "$ROOTFS/etc/systemd/system/emergency-info-hotspot.service" && grep -q "^ExecStop=/usr/local/lib/emergency-info/hotspot.sh stop$" "$ROOTFS/etc/systemd/system/emergency-info-hotspot.service"'
check "hotspot service enabled in chroot-setup.sh" 'grep -q "systemctl enable .*emergency-info-hotspot.service" "$REPO/phase2/chroot-setup.sh"'
check "laptop's nginx site picks up the hotspot server" \
    'grep -qx "include /run/emergency-info/nginx-hotspot\*.conf;" "$ROOTFS/etc/nginx/sites-available/emergency-info"'
check "hotspot.sh is executable" '[ -x "$SCRIPT" ]'
has_settings() {
    local s
    for s in HOTSPOT HOTSPOT_SSID HOTSPOT_CHANNEL HOTSPOT_ADDRESS HOTSPOT_NAME HOTSPOT_PHONE_CHECK; do
        grep -q "^$s=" "$ROOTFS/etc/emergency-info/settings" || return 1
    done
}
check "settings file has every hotspot setting" has_settings
check "packages-keep.txt keeps wpasupplicant and network-manager (the hotspot needs both)" \
    'grep -q "^wpasupplicant" "$REPO/phase2/packages-keep.txt" && grep -qE "^network-manager( |$)" "$REPO/phase2/packages-keep.txt"'
check "packages-add.txt has dnsmasq-base and nftables" \
    'grep -q "^dnsmasq-base" "$REPO/phase2/packages-add.txt" && grep -q "^nftables" "$REPO/phase2/packages-add.txt"'

echo
echo "$PASSED passed, $FAILED failed"
[ "$FAILED" -eq 0 ]
