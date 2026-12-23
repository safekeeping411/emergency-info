#!/usr/bin/env bash
# hotspot.sh: the Phase 3 open WiFi hotspot for the family's phones (emergency-info live system).
#
#   hotspot.sh start              start the hotspot (emergency-info-hotspot.service runs this at boot)
#   hotspot.sh stop               stop it and hide the phone card again
#   hotspot.sh render DIR [--address A] [--iface I]
#                                 only write the config files into DIR (used by tests and the test
#                                 container); changes nothing else
#
# What "start" does, with the settings from /etc/emergency-info/settings:
#   1. Finds a WiFi device that can make a hotspot (NetworkManager says WIFI-PROPERTIES.AP is yes).
#      None found: says so and stops without an error, so a laptop without a suitable WiFi chip still
#      boots to the home page (Phase 2 behaviour). A pretend chip (mac80211_hwsim, vm-test.sh --wifi) is
#      used only when no real one shows up in time. Then waits until NetworkManager has the device ready
#      (at boot it is "unavailable" for a few seconds while wpa_supplicant starts; asking for the hotspot
#      then fails at once), and asks up to HOTSPOT_UP_TRIES times (DEV's real laptop 2026-12-17).
#   2. Makes an OPEN hotspot (no password) with NetworkManager, in memory only (nothing saved; the live
#      system saves nothing anyway). "ipv4.method shared" makes NetworkManager run dnsmasq, which hands
#      phones an address (DHCP) and answers names (DNS). Our dnsmasq file makes EVERY name lead to the
#      laptop, so any web address a phone opens reaches the home page.
#   3. Firewall (nftables): from the hotspot, phones reach only DHCP, DNS and the web server (port 80),
#      and nothing is passed on to other networks. Read-only: nginx answers only GET and HEAD.
#   4. Adds the phones' server to nginx (/run/emergency-info/nginx-hotspot.conf) and reloads it.
#      A phone starts in its "Sign in to network" window. Until its Internet check passes, Android keeps
#      using mobile data for the normal browser, where info.lan does not exist ("This site can't be
#      reached"). The home page's "Use my web browser" button (/use-browser) notes the phone's address in
#      /run/emergency-info/phones/, and from then on that phone's checks get the answer they expect.
#   5. Creates /run/emergency-info/hotspot-running and rebuilds the pages, so the home page shows the
#      phone strip and phone.html (DEV A1 2026-12-04: hidden until the hotspot runs).
# The result is written to /run/emergency-info/hotspot-status: off, no-wifi, no-ap, failed or running.
#
# Real hardware is needed to test steps 1-3 (TODO.md); tests/test_hotspot.sh runs it with fake tools.
# Paths and tools can be changed with environment variables, for those tests only.

set -uo pipefail

ETC=${INFO_PREPPER_ETC:-/etc/emergency-info}
RUN=${INFO_PREPPER_RUN:-/run/emergency-info}
LIB=${INFO_PREPPER_LIB:-/usr/local/lib/emergency-info}
DNSMASQ_DIR=${INFO_PREPPER_DNSMASQ_DIR:-/etc/NetworkManager/dnsmasq-shared.d}
SNIPPET=${INFO_PREPPER_NGINX_SNIPPET:-/etc/nginx/snippets/emergency-info-site.conf}
NMCLI=${NMCLI:-nmcli}
NGINX=${NGINX:-nginx}
NGINX_USER=${NGINX_USER:-www-data}
SYSTEMCTL=${SYSTEMCTL:-systemctl}
NFT=${NFT:-nft}
RFKILL=${RFKILL:-rfkill}
WAIT_SECONDS=${HOTSPOT_WAIT_SECONDS:-30}   # how long to wait for the WiFi chip's driver at boot
READY_SECONDS=${HOTSPOT_READY_SECONDS:-30} # then how long to wait for NetworkManager to have it ready
UP_TRIES=${HOTSPOT_UP_TRIES:-3}            # how many times to ask NetworkManager for the hotspot
RETRY_SECONDS=${HOTSPOT_RETRY_SECONDS:-5}  # pause between those tries
PHONES="$RUN/phones"                         # one file per phone that tapped "Use my web browser"
PRETEND_DRIVER=mac80211_hwsim              # vm-test.sh --wifi's pretend chip

CON=emergency-info-hotspot                    # NetworkManager connection name
NFT_TABLE=info_prepper_hotspot
DEFAULT_SSID="Emergency-Info"

log() { echo "emergency-info-hotspot: $*" >&2; }

# ---- settings ----------------------------------------------------------------------------------

load_settings() {
    HOTSPOT="on"
    HOTSPOT_SSID="$DEFAULT_SSID"
    HOTSPOT_CHANNEL="6"
    HOTSPOT_ADDRESS="10.42.0.1"
    HOTSPOT_NAME="info.lan"
    HOTSPOT_PHONE_CHECK="portal"
    # shellcheck source=/dev/null
    [ -r "$ETC/settings" ] && . "$ETC/settings"

    # A bad value falls back to the default with a message, rather than leaving the family with no
    # hotspot because of a typo.
    local bytes
    bytes=$(printf '%s' "$HOTSPOT_SSID" | wc -c)
    if [ "$bytes" -lt 1 ] || [ "$bytes" -gt 32 ] || printf '%s' "$HOTSPOT_SSID" | LC_ALL=C grep -q '[[:cntrl:]]'; then
        log "HOTSPOT_SSID must be 1 to 32 letters without control characters; using $DEFAULT_SSID"
        HOTSPOT_SSID="$DEFAULT_SSID"
    fi
    case "$HOTSPOT_CHANNEL" in
        [1-9]|1[01]) ;;
        *) log "HOTSPOT_CHANNEL must be 1 to 11; using 6"; HOTSPOT_CHANNEL=6 ;;
    esac
    if ! valid_ipv4 "$HOTSPOT_ADDRESS"; then
        log "HOTSPOT_ADDRESS is not an IPv4 address; using 10.42.0.1"
        HOTSPOT_ADDRESS="10.42.0.1"
    fi
    case "$HOTSPOT_NAME" in
        ''|*[!a-z0-9.-]*|.*|*.) log "HOTSPOT_NAME must be letters, digits, dots and dashes; using info.lan"
                                HOTSPOT_NAME="info.lan" ;;
    esac
    case "$HOTSPOT_PHONE_CHECK" in
        portal|online) ;;
        *) log "HOTSPOT_PHONE_CHECK must be portal or online; using portal"; HOTSPOT_PHONE_CHECK=portal ;;
    esac
}

valid_ipv4() {
    local IFS=. part n=0
    case "$1" in *[!0-9.]*|'') return 1 ;; esac
    for part in $1; do
        [ -n "$part" ] && [ "$part" -le 255 ] || return 1
        n=$((n + 1))
    done
    [ "$n" -eq 4 ]
}

# ---- config files ------------------------------------------------------------------------------

# nginx: the phones' server. Asked by the short name or the address, it serves the same pages as the
# laptop. Any other name (a phone opening some web site, or its "is there Internet?" check) is sent to
# the home page, or, with HOTSPOT_PHONE_CHECK=online, the phones' checks get the answer they expect.
#
# A phone that tapped "Use my web browser" has a file named after its address in $PHONES. nginx makes that
# file itself: it is the access log of /use-browser, so no other program is needed.
render_nginx() {
    local addr=$1 seen="-f $PHONES/\$remote_addr"
    cat <<EOF
# Written by hotspot.sh while the emergency-info hotspot runs; removed when it stops.
server {
    listen $addr:80;
    server_name $HOTSPOT_NAME $addr;
    # A phone that opens a PDF gets the in-page viewer (conf.d/emergency-info-pdf.conf says why).
    if (\$info_prepper_pdf_viewer) { return 302 \$info_prepper_pdf_viewer; }
    # The home page asks this whether to show the "Use my web browser" button: "new" is yes, 204 is no.
    location = /phone-state {
        add_header Cache-Control "no-store";
        default_type text/plain;
$(phone_waits '        ' "$seen" 204)
        return 200 "new";
    }
    location = /use-browser {
        access_log $PHONES/\$remote_addr;
        add_header Cache-Control "no-store";
        return 302 /phone-online.html;
    }
    include $SNIPPET;
}

server {
    listen $addr:80 default_server;
    server_name _;
    # The phones' Internet checks. [GUESS: list]
EOF
    local path type answer
    # Android and Chrome; iPhone, iPad and Mac (two); Windows (two); Firefox.
    while IFS='|' read -r path type answer; do
        echo "    location = $path {"
        [ -z "$type" ] || echo "        default_type $type;"
        phone_waits '        ' "$seen" "$answer"
        [ "$HOTSPOT_PHONE_CHECK" = online ] || echo "        return 302 http://$HOTSPOT_NAME/;"
        echo "    }"
    done <<'EOF'
/generate_204||204
/gen_204||204
/hotspot-detect.html|text/html|200 "<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
/library/test/success.html|text/html|200 "<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
/connecttest.txt|text/plain|200 "Microsoft Connect Test"
/ncsi.txt|text/plain|200 "Microsoft NCSI"
/success.txt|text/plain|200 "success\n"
EOF
    cat <<EOF
    location / { return 302 http://$HOTSPOT_NAME/; }
}
EOF
}

# phone_waits INDENT TEST ANSWER: the nginx line that gives ANSWER to a phone that tapped "Use my web
# browser" (or, with HOTSPOT_PHONE_CHECK=online, to every phone).
phone_waits() {
    if [ "$HOTSPOT_PHONE_CHECK" = online ]; then
        echo "$1return $3;"
    else
        echo "$1if ($2) { return $3; }"
    fi
}

# dnsmasq (run by NetworkManager for the hotspot): every name is the laptop.
render_dnsmasq() {
    local addr=$1
    cat <<EOF
# Written by emergency-info hotspot.sh: every name leads to this laptop while the hotspot runs.
address=/#/$addr
# "address" covers only IPv4 questions. Phones also ask for IPv6 and HTTPS records; dnsmasq passed those on to
# a server that is not there, so they got an error or no answer. Now: "this name has none", at once.
local=/#/
no-resolv
EOF
}

# nftables: from the hotspot, only DHCP, DNS and the web server; nothing passed on to other networks.
render_nft() {
    local iface=$1
    cat <<EOF
# Written by emergency-info hotspot.sh. Phones on the hotspot reach only DHCP, DNS and the web server.
table inet $NFT_TABLE {
    chain input {
        type filter hook input priority -10; policy accept;
        iifname "$iface" ct state established,related accept
        iifname "$iface" udp dport { 53, 67 } accept
        iifname "$iface" tcp dport { 53, 80 } accept
        iifname "$iface" icmp type echo-request accept
        # Refuse other connections (https, secure DNS) at once, so a phone does not wait for a timeout.
        iifname "$iface" meta l4proto tcp reject with tcp reset
        iifname "$iface" drop
    }
    chain forward {
        type filter hook forward priority -10; policy accept;
        iifname "$iface" meta l4proto tcp reject with tcp reset
        iifname "$iface" drop
        oifname "$iface" drop
    }
}
EOF
}

# ---- NetworkManager ----------------------------------------------------------------------------

# The first real WiFi device that can make a hotspot. Sets FOUND_WIFI (any WiFi device seen), AP_DEV
# and PRETEND_DEV (the first pretend chip that can, used only when no real one shows up in time).
# Each device that cannot is reported once.
find_ap_device() {
    local dev type ap driver
    FOUND_WIFI=""
    AP_DEV=""
    PRETEND_DEV=""
    while IFS=: read -r dev type; do
        [ "$type" = wifi ] || continue
        FOUND_WIFI=yes
        ap=$("$NMCLI" -g WIFI-PROPERTIES.AP device show "$dev" 2>/dev/null | head -n1)
        if [ "$ap" != yes ]; then
            case " $NO_AP_SEEN " in
                *" $dev "*) ;;
                *) log "WiFi device $dev cannot make a hotspot"; NO_AP_SEEN="$NO_AP_SEEN $dev" ;;
            esac
            continue
        fi
        driver=$("$NMCLI" -g GENERAL.DRIVER device show "$dev" 2>/dev/null | head -n1)
        if [ "$driver" = "$PRETEND_DRIVER" ]; then
            [ -n "$PRETEND_DEV" ] || PRETEND_DEV=$dev
            continue
        fi
        AP_DEV=$dev
        return 0
    done < <("$NMCLI" -t -f DEVICE,TYPE device status 2>/dev/null)
    return 1
}

# NetworkManager's state number for a device: 10 unmanaged, 20 unavailable, 30 disconnected, 100 connected.
device_state() {
    local state
    state=$("$NMCLI" -g GENERAL.STATE device show "$1" 2>/dev/null | head -n1)
    state=${state%% *}
    case "$state" in ''|*[!0-9]*) echo 0 ;; *) echo "$state" ;; esac
}

# Wait until NetworkManager has the device ready (state 30 or more). A hotspot asked for earlier fails
# at once with "device not available". Gives up quietly after READY_SECONDS and tries anyway.
wait_device_ready() {
    local dev=$1 state waited=0
    while :; do
        state=$(device_state "$dev")
        [ "$state" -ge 30 ] && return 0
        if [ "$state" -eq 10 ]; then
            log "$dev is not managed by NetworkManager; asking it to manage it"
            "$NMCLI" device set "$dev" managed yes >/dev/null 2>&1 || true
        fi
        if [ "$waited" -ge "$READY_SECONDS" ]; then
            log "$dev is still not ready after $READY_SECONDS s (NetworkManager state $state); trying anyway"
            return 0
        fi
        sleep 1
        waited=$((waited + 1))
    done
}

# Ask NetworkManager for the hotspot, up to UP_TRIES times. Its error goes into the journal.
bring_up() {
    local try=1 err
    while :; do
        if err=$("$NMCLI" --wait 45 connection up "$CON" 2>&1 >/dev/null); then
            return 0
        fi
        log "try $try of $UP_TRIES: NetworkManager could not start the hotspot on $AP_DEV: ${err:-no message}"
        [ "$try" -lt "$UP_TRIES" ] || return 1
        try=$((try + 1))
        sleep "$RETRY_SECONDS"
        wait_device_ready "$AP_DEV"
    done
}

set_status() {
    mkdir -p "$RUN"
    echo "$1" >"$RUN/hotspot-status"
}

rebuild_pages() {
    "$LIB/start.sh" --pages-only || log "could not rebuild the pages"
}

reload_nginx() {
    "$SYSTEMCTL" reload nginx.service 2>/dev/null || "$NGINX" -s reload 2>/dev/null \
        || log "could not reload nginx"
}

# An empty folder that nginx's workers can write in: which phones tapped "Use my web browser".
fresh_phones() {
    rm -rf -- "$PHONES"
    mkdir -p "$PHONES"
    chown "$NGINX_USER" "$PHONES" 2>/dev/null || log "could not give $PHONES to $NGINX_USER"
}

remove_hotspot() {
    "$NMCLI" connection down "$CON" >/dev/null 2>&1 || true
    "$NMCLI" connection delete "$CON" >/dev/null 2>&1 || true
    "$NFT" delete table inet "$NFT_TABLE" >/dev/null 2>&1 || true
    rm -f "$DNSMASQ_DIR/emergency-info.conf"
    if [ -e "$RUN/nginx-hotspot.conf" ]; then
        rm -f "$RUN/nginx-hotspot.conf"
        reload_nginx
    fi
}

do_start() {
    load_settings
    case "$HOTSPOT" in
        on|yes|true|1) ;;
        *) log "HOTSPOT is \"$HOTSPOT\" in $ETC/settings; not starting the hotspot"
           set_status off
           exit 0 ;;
    esac

    "$RFKILL" unblock wifi >/dev/null 2>&1 || true
    "$NMCLI" radio wifi on >/dev/null 2>&1 || true
    local waited=0
    NO_AP_SEEN=""
    until find_ap_device; do
        if [ "$waited" -ge "$WAIT_SECONDS" ] && [ -n "$PRETEND_DEV" ]; then
            log "only a pretend WiFi chip ($PRETEND_DRIVER, from vm-test.sh --wifi) on this computer; using $PRETEND_DEV"
            AP_DEV=$PRETEND_DEV
            break
        fi
        if [ "$waited" -ge "$WAIT_SECONDS" ]; then
            if [ -n "$FOUND_WIFI" ]; then
                log "no WiFi device on this laptop can make a hotspot; phones cannot connect (a USB WiFi adapter may help)"
                set_status no-ap
            else
                log "no WiFi device found; phones cannot connect"
                set_status no-wifi
            fi
            rebuild_pages     # the home page says why phones cannot connect
            exit 0
        fi
        sleep 1
        waited=$((waited + 1))
    done
    if [ -n "$PRETEND_DEV" ] && [ "$AP_DEV" != "$PRETEND_DEV" ]; then
        log "WARNING: a pretend WiFi chip ($PRETEND_DRIVER) is loaded too; this stick's boot menu was changed by vm-test.sh --wifi"
    fi
    wait_device_ready "$AP_DEV"
    log "making the open WiFi \"$HOTSPOT_SSID\" on $AP_DEV (channel $HOTSPOT_CHANNEL, $HOTSPOT_ADDRESS)"

    remove_hotspot
    mkdir -p "$DNSMASQ_DIR" "$RUN"
    render_dnsmasq "$HOTSPOT_ADDRESS" >"$DNSMASQ_DIR/emergency-info.conf"
    # Open network: no wifi-sec settings at all. "save no" keeps it in memory only.
    if ! "$NMCLI" connection add save no type wifi ifname "$AP_DEV" con-name "$CON" autoconnect no \
            ssid "$HOTSPOT_SSID" 802-11-wireless.mode ap 802-11-wireless.band bg \
            802-11-wireless.channel "$HOTSPOT_CHANNEL" \
            ipv4.method shared ipv4.addresses "$HOTSPOT_ADDRESS/24" ipv6.method disabled >/dev/null \
        || ! bring_up; then
        log "NetworkManager could not start the hotspot on $AP_DEV"
        remove_hotspot
        set_status failed
        rebuild_pages
        exit 1
    fi

    render_nft "$AP_DEV" >"$RUN/hotspot.nft"
    "$NFT" -f "$RUN/hotspot.nft" || log "WARNING: could not load the hotspot firewall ($RUN/hotspot.nft)"

    fresh_phones
    render_nginx "$HOTSPOT_ADDRESS" >"$RUN/nginx-hotspot.conf"
    if ! "$NGINX" -t >/dev/null 2>&1; then
        log "nginx refused the hotspot server ($RUN/nginx-hotspot.conf)"
        remove_hotspot
        set_status failed
        rebuild_pages
        exit 1
    fi
    reload_nginx

    touch "$RUN/hotspot-running"
    set_status running
    rebuild_pages
    log "hotspot running: phones join \"$HOTSPOT_SSID\" (no password) and open http://$HOTSPOT_NAME/"
}

do_stop() {
    load_settings
    remove_hotspot
    rm -f "$RUN/hotspot-running" "$RUN/hotspot.nft"
    rm -rf -- "$PHONES"
    set_status off
    rebuild_pages
}

do_render() {
    local dir=${1:?render needs a folder} addr="" iface="wlan0"
    shift
    while [ $# -gt 0 ]; do
        case "$1" in
            --address) addr=${2:?--address needs a value}; shift 2 ;;
            --iface) iface=${2:?--iface needs a value}; shift 2 ;;
            *) log "unknown option: $1"; exit 2 ;;
        esac
    done
    load_settings
    [ -n "$addr" ] || addr=$HOTSPOT_ADDRESS
    valid_ipv4 "$addr" || { log "--address is not an IPv4 address: $addr"; exit 2; }
    mkdir -p "$dir"
    render_nginx "$addr" >"$dir/nginx-hotspot.conf"
    render_dnsmasq "$addr" >"$dir/dnsmasq-emergency-info.conf"
    render_nft "$iface" >"$dir/hotspot.nft"
}

case "${1:-}" in
    start) do_start ;;
    stop) do_stop ;;
    render) shift; do_render "$@" ;;
    *) echo "usage: hotspot.sh start | stop | render DIR [--address A] [--iface I]" >&2; exit 2 ;;
esac
