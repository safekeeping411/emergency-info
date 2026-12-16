#!/usr/bin/env bash
# Tests for phase2/build-mint.sh. Offline: never downloads the real Mint ISO or Kiwix tools.
#
#   bash tests/test_build_mint.sh        argument, refusal and dry-run checks (no root)
#   sudo bash tests/test_build_mint.sh   also a full build from a FAKE miniature Mint ISO with
#                                        --skip-chroot, and the incremental (cached layers) builds
#                                        checked against clean ones (needs xorriso, squashfs-tools, zstd)

set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SCRIPT="$REPO/phase2/build-mint.sh"
TMP=$(mktemp -d)
trap 'rm -rf --one-file-system "$TMP"' EXIT
export XDG_CONFIG_HOME="$TMP/no-config"   # never your own saved make-stick.py settings
PASSED=0
FAILED=0

ok() { PASSED=$((PASSED + 1)); printf 'ok    %s\n' "$1"; }
bad() { FAILED=$((FAILED + 1)); printf 'FAIL  %s\n' "$1"; [ -z "${2:-}" ] || printf '%s\n' "$2" | sed 's/^/      /'; }

# expect NAME EXIT-CODE GREP-PATTERN -- command...
expect() {
    local name="$1" want="$2" pattern="$3" out rc
    shift 4
    out=$("$@" 2>&1); rc=$?
    if [ "$rc" -ne "$want" ]; then
        bad "$name (exit $rc, wanted $want)" "$out"
    elif [ -n "$pattern" ] && ! grep -qE -- "$pattern" <<<"$out"; then
        bad "$name (output lacks /$pattern/)" "$out"
    else
        ok "$name"
    fi
}

# ---- no root -----------------------------------------------------------------------------------

expect "help" 0 "Usage: sudo phase2/build-mint.sh" -- bash "$SCRIPT" --help
expect "needs --root" 1 "give your build folder" -- env -u INFO_PREPPER_ROOT bash "$SCRIPT" --dry-run
expect "unknown argument" 1 "unknown argument: --bogus" -- bash "$SCRIPT" --root "$TMP/r" --bogus
expect "refuses / as root" 1 "cannot be /" -- bash "$SCRIPT" --root / --dry-run
expect "bad hash" 1 "not a SHA-256 hash" -- bash "$SCRIPT" --root "$TMP/r" --iso-sha256 abc --dry-run
expect "missing ISO file" 1 "ISO not found" -- bash "$SCRIPT" --root "$TMP/r" --iso "$TMP/none.iso" --dry-run
expect "--download-only is in the help" 0 "--download-only" -- bash "$SCRIPT" --help
expect "--no-embed is in the help" 0 "--no-embed" -- bash "$SCRIPT" --help
expect "dry run builds llama.cpp at the pinned commit" 0 "build llama.cpp b[0-9]+ \(commit [0-9a-f]{40}\)" \
    -- bash "$SCRIPT" --root "$TMP/r" --dry-run
expect "dry run with --no-embed has no meaning model" 0 "no meaning model" -- bash "$SCRIPT" --root "$TMP/r" --dry-run --no-embed
expect "--llama-dir without the programs is refused" 1 "llama-server-base missing" \
    -- bash "$SCRIPT" --root "$TMP/r" --llama-dir "$TMP" --dry-run
expect "missing embedding model file" 1 "embedding model not found" \
    -- bash "$SCRIPT" --root "$TMP/r" --embed-model "$TMP/none.gguf" --dry-run
expect "bad embedding model hash" 1 "not a SHA-256 hash" -- bash "$SCRIPT" --root "$TMP/r" --embed-sha256 xyz --dry-run
expect "the model download is pinned by revision and SHA-256" 0 "" -- bash -c \
    "grep -Eq '^EMBED_MODEL_URL=\"https://huggingface.co/[^\"]+/resolve/[0-9a-f]{40}/' '$SCRIPT' && grep -Eq '^EMBED_PINNED_SHA256=\"[0-9a-f]{64}\"' '$SCRIPT' && grep -Eq '^LLAMA_COMMIT=\"[0-9a-f]{40}\"' '$SCRIPT'"
expect "llama.cpp source must be the pinned commit" 0 "not the pinned" -- grep -n 'not the pinned \$LLAMA_COMMIT' "$SCRIPT"
expect "dry run lists the steps" 0 "pack it \(xz\) into $TMP/r/phase2/out/live/casper/filesystem.squashfs" \
    -- bash "$SCRIPT" --root "$TMP/r" --dry-run
expect "dry run uses INFO_PREPPER_ROOT" 0 "$TMP/env/phase2/work/rootfs" \
    -- env INFO_PREPPER_ROOT="$TMP/env" bash "$SCRIPT" --dry-run
expect "--out: output, work and layers go there" 0 "pack it \(xz\) into $TMP/o/phase2/out/live/casper/filesystem.squashfs" \
    -- bash "$SCRIPT" --root "$TMP/r" --out "$TMP/o" --dry-run
expect "--out: layers in the output folder" 0 "unpack the ISO's system image into $TMP/o/phase2/layers/base" \
    -- bash "$SCRIPT" --root "$TMP/r" --out "$TMP/o" --dry-run
expect "--out: the ISO download stays in the build folder" 0 "get $TMP/r/phase2/cache/linuxmint" \
    -- bash "$SCRIPT" --root "$TMP/r" --out "$TMP/o" --dry-run
expect "INFO_PREPPER_OUT works like --out" 0 "stack the layers at $TMP/eo/phase2/work/rootfs" \
    -- env INFO_PREPPER_OUT="$TMP/eo" bash "$SCRIPT" --root "$TMP/r" --dry-run
expect "refuses / as --out" 1 "--out cannot be /" -- bash "$SCRIPT" --root "$TMP/r" --out / --dry-run
expect "--out is in the help" 0 "--out DIR" -- bash "$SCRIPT" --help
# Saved settings (phase2/config.sh, DEV A1 2026-12-10): the last fallback after --root/--out and the variables.
CFG="$TMP/cfg/emergency-info/config"
mkdir -p "$(dirname "$CFG")"
printf '# written by make-stick.py\nINFO_PREPPER_ROOT=%s\n  INFO_PREPPER_OUT = %s\n' "$TMP/saved" "$TMP/savedout" >"$CFG"
saved() { env -u INFO_PREPPER_ROOT -u INFO_PREPPER_OUT XDG_CONFIG_HOME="$TMP/cfg" "$@"; }
expect "config: saved build folder used and named" 0 "Build folder in use \(INFO_PREPPER_ROOT\): $TMP/saved   \(from $CFG\)" \
    -- saved bash "$SCRIPT" --dry-run
expect "config: saved output folder used and named" 0 "Output folder in use \(INFO_PREPPER_OUT\): $TMP/savedout   \(from $CFG\)" \
    -- saved bash "$SCRIPT" --dry-run
expect "config: saved output folder gets the build" 0 "pack it \(xz\) into $TMP/savedout/phase2/out/live/casper/filesystem.squashfs" \
    -- saved bash "$SCRIPT" --dry-run
expect "config: --root beats the saved folder" 0 "Build folder in use \(INFO_PREPPER_ROOT\): $TMP/r   \(from --root\)" \
    -- saved bash "$SCRIPT" --root "$TMP/r" --dry-run
expect "config: INFO_PREPPER_ROOT beats the saved folder" 0 "$TMP/env   \(from INFO_PREPPER_ROOT\)" \
    -- saved env INFO_PREPPER_ROOT="$TMP/env" bash "$SCRIPT" --dry-run
expect "config: --out beats the saved output folder" 0 "$TMP/o   \(from --out\)" \
    -- saved bash "$SCRIPT" --out "$TMP/o" --dry-run
expect "no saved output folder: the build folder" 0 "Output folder in use \(INFO_PREPPER_OUT\): $TMP/r   \(from the build folder\)" \
    -- bash "$SCRIPT" --root "$TMP/r" --dry-run
printf '# INFO_PREPPER_ROOT=%s\n' "$TMP/saved" >"$TMP/cfg/emergency-info/config"
expect "config: a commented-out setting is not used" 1 "give your build folder.*$CFG" -- saved bash "$SCRIPT" --dry-run
expect "config file is read, never run" 0 "" -- bash -c "! grep -qE '^[[:space:]]*(\\.|source)[[:space:]]' '$REPO/phase2/config.sh'"
if [ "$(id -u)" -eq 0 ]; then
    expect "config: under sudo, the file of the user who ran sudo" 0 "^/nonexistent/.config/emergency-info/config$" \
        -- env -u XDG_CONFIG_HOME SUDO_USER=nobody HOME=/root bash -c ". '$REPO/phase2/config.sh'; info_prepper_config_file"
else
    expect "config: without root, SUDO_USER is ignored" 0 "^$TMP/h/.config/emergency-info/config$" \
        -- env -u XDG_CONFIG_HOME SUDO_USER=nobody HOME="$TMP/h" bash -c ". '$REPO/phase2/config.sh'; info_prepper_config_file"
fi
if [ ! -e "$TMP/saved" ] && [ ! -e "$TMP/savedout" ] && [ ! -e "$TMP/r" ] && [ ! -e "$TMP/env" ] && [ ! -e "$TMP/o" ] && [ ! -e "$TMP/eo" ]; then ok "dry run creates nothing"; else bad "dry run created files"; fi
if [ "$(id -u)" -ne 0 ]; then
    expect "refuses without root" 1 "run with sudo" -- bash "$SCRIPT" --root "$TMP/r"
fi
expect "8 GB tail setting check exists" 0 "ESP_MB \+ LIVE_MB" -- grep -n 'ESP_MB + LIVE_MB' "$SCRIPT"

# The grub.cfg must point at the same files the script puts on the EFI partition.
expect "grub.cfg kernel path matches esp/ layout" 0 "" -- bash -c \
    "grep -q 'linux /casper/vmlinuz' '$SCRIPT' && grep -q 'esp/casper/vmlinuz' '$SCRIPT' && grep -q 'initrd /casper/initrd' '$SCRIPT' && grep -q '\"\$OUT/esp/casper/initrd\"' '$SCRIPT'"
# casper makes a "writable" persistence partition at the end of the boot drive unless told not to: every
# boot entry must say nopersistent (a practice image booted in the VM grew a partition 5, 2026-12-13).
expect "every boot entry's kernel line says nopersistent" 0 "" -- bash -c \
    "grep -q '^KERNEL_ARGS=\"[^\"]*\\bnopersistent\\b' '$SCRIPT' && grep -q '^BOOTLOG_ARGS=\"[^\"]*\\bnopersistent\\b' '$SCRIPT' && [ \$(grep -c 'linux /casper/vmlinuz \\\$\\(KERNEL\\|BOOTLOG\\)_ARGS' '$SCRIPT') -eq 3 ]"
# The partition names hidden from the desktop are the ones the README gives the write script.
expect "udev rule hides info_partition" 0 "info_partition" -- \
    grep -h 'ID_PART_ENTRY_NAME' "$REPO/phase2/rootfs/etc/udev/rules.d/90-emergency-info-hide.rules"

# No package that must stay may match a removal pattern, and every list entry is a plausible name.
read_list() { sed 's/#.*//' "$REPO/phase2/$1" | awk 'NF {print $1}'; }
clash=""
while read -r keep; do
    while read -r pat; do
        # shellcheck disable=SC2053  # $pat is a shell pattern on purpose
        [[ "$keep" == $pat ]] && clash+="$keep (matches $pat) "
    done < <(read_list packages-remove.txt)
done < <(read_list packages-keep.txt)
if [ -z "$clash" ]; then ok "packages-keep.txt and packages-remove.txt do not overlap"; else bad "keep/remove overlap: $clash"; fi
for list in packages-add.txt packages-keep.txt packages-remove.txt; do
    if read_list "$list" | grep -qvE '^[a-z0-9*][a-z0-9.+*-]*$'; then
        bad "$list has an entry that is not a package name or pattern" "$(read_list "$list" | grep -vE '^[a-z0-9*][a-z0-9.+*-]*$')"
    else
        ok "$list entries look like package names"
    fi
done
while read -r add; do
    if read_list packages-keep.txt | grep -qx "$add"; then ok "added package $add is protected"; else bad "added package $add missing from packages-keep.txt"; fi
done < <(read_list packages-add.txt)

# ---- boot splash, boot menu and wallpaper (phase2/branding/) -----------------------------------

BR="$REPO/phase2/branding"
# The pictures are made from the one SVG at the sizes the build expects (render.sh).
png_size() { python3 -c 'import struct,sys; d=open(sys.argv[1],"rb").read(24); assert d[:8]==b"\x89PNG\r\n\x1a\n"; print("%dx%d" % struct.unpack(">II", d[16:24]))' "$1" 2>/dev/null; }
for want in splash.png:1920x1080 shutdown.png:1920x1080 grub-background.png:1024x768 wallpaper.png:3840x2160; do
    f=${want%%:*}; size=${want#*:}
    got=$(png_size "$BR/$f")
    if [ "$got" = "$size" ]; then ok "branding $f is a ${size} PNG"; else bad "branding $f is '${got:-not a PNG}', wanted $size"; fi
    if grep -q "render $f " "$BR/render.sh"; then ok "render.sh makes $f"; else bad "render.sh does not make $f"; fi
done
if grep -q 'Emergency Info' "$BR/emergency-info.svg" && grep -q 'Everything here runs from the bootable USB flash drive.' "$BR/emergency-info.svg" && grep -q 'href="app-icon.png"' "$BR/emergency-info.svg"; then
    ok "branding SVG has the home page title and line"
else
    bad "branding SVG lacks the home page title or line"
fi
# Our own artwork only: nothing in it points at Mint's pictures or themes.
mint_refs=$(grep -rlE 'mint-logo|mint-artwork|backgrounds/linuxmint|backdrops/linuxmint' "$BR" \
    "$REPO/phase2/rootfs/usr/share/plymouth" "$REPO/phase2/rootfs/etc/skel/.config" 2>/dev/null)
if [ -z "$mint_refs" ]; then ok "branding uses no Mint artwork"; else bad "branding points at Mint artwork" "$mint_refs"; fi
# GRUB: the fonts the theme names are the ones chroot-setup.sh makes, and their modules are built in
# (GRUB looks for other modules on the EFI partition, which has none).
for font in "DejaVu Sans Regular 18:-s 18 -o /tmp/emergency-info-grub-fonts/dejavu-sans-18.pf2" \
            "DejaVu Sans Bold 20:-s 20 -o /tmp/emergency-info-grub-fonts/dejavu-sans-bold-20.pf2"; do
    if grep -q "\"${font%%:*}\"" "$BR/grub-theme.txt" && grep -q -- "${font#*:}" "$REPO/phase2/chroot-setup.sh"; then
        ok "GRUB theme font '${font%%:*}' is made by chroot-setup.sh"
    else
        bad "GRUB theme font '${font%%:*}' is not made by chroot-setup.sh"
    fi
done
# Clock (DEV A1 2026-12-16): the laptop's own time, not New York's (Portugal is a second region), and no time
# sync that would change the laptop's clock.
cs="$REPO/phase2/chroot-setup.sh"
if grep -qxF "printf '0.0 0 0.0\\n0\\nLOCAL\\n' > /etc/adjtime" "$cs" && grep -q '^echo Etc/UTC > /etc/timezone$' "$cs" \
   && grep -q '^systemctl mask systemd-timesyncd.service$' "$cs" && ! grep -q 'America/New_York' "$cs"; then
    ok "the clock shows the laptop's own time (hardware clock as local time, no time sync)"
else
    bad "chroot-setup.sh does not leave the laptop's clock as it is"
fi
# No "Connection Established ... connected to the wifi network Emergency-Info" pop-up when the hotspot starts
# (DEV VM check 2026-12-16): nm-applet's notifications are off by a schema override that configure compiles.
ov="$REPO/phase2/rootfs/usr/share/glib-2.0/schemas/90_emergency-info.gschema.override"
if [ -f "$ov" ] && grep -qx '\[org.gnome.nm-applet\]' "$ov" && grep -qx 'disable-connected-notifications=true' "$ov" \
   && grep -qx 'disable-disconnected-notifications=true' "$ov" \
   && grep -q '^glib-compile-schemas /usr/share/glib-2.0/schemas$' "$cs"; then
    ok "no network pop-ups when the hotspot starts (nm-applet notifications off)"
else
    bad "the network icon still pops up 'Connection Established' when the hotspot starts"
fi
# Firefox toolbar (DEV VM check 2026-12-16): the extensions (puzzle piece) button hides, as no extension is installed.
if python3 -c 'import json,sys; p=json.load(open(sys.argv[1]))["policies"]["Preferences"]; sys.exit(p["extensions.unifiedExtensions.button.always_visible"]["Value"] is not False)' \
     "$REPO/phase2/rootfs/etc/firefox/policies/policies.json" 2>/dev/null; then
    ok "Firefox hides the extensions (puzzle piece) button"
else
    bad "Firefox still shows the extensions (puzzle piece) button"
fi
# ... and draws its tabs in the window's title bar, one row less above the page (DEV VM check 2026-12-16).
if python3 -c 'import json,sys; p=json.load(open(sys.argv[1]))["policies"]["Preferences"]; sys.exit(p["browser.tabs.inTitlebar"]["Value"] != 1)' \
     "$REPO/phase2/rootfs/etc/firefox/policies/policies.json" 2>/dev/null; then
    ok "Firefox puts its tabs in the title bar"
else
    bad "Firefox keeps a separate title bar above its tabs"
fi
# ... which under xfwm4 takes Firefox's own (client-side) window decoration (DEV VM check 2026-12-16).
if grep -q '^MOZ_GTK_TITLEBAR_DECORATION=client firefox ' "$REPO/phase2/rootfs/usr/local/lib/emergency-info/open-home.sh"; then
    ok "open-home.sh starts Firefox with its own title bar"
else
    bad "open-home.sh starts Firefox under xfwm4's title bar"
fi
# ... and shows no bookmarks bar: its two links are on the pages themselves (DEV VM check n, 2026-12-16).
if python3 -c 'import json,sys; p=json.load(open(sys.argv[1]))["policies"]; sys.exit(p["DisplayBookmarksToolbar"] != "never" or p["Preferences"]["browser.toolbars.bookmarks.visibility"]["Value"] != "never" or any(b["Placement"] == "toolbar" for b in p["Bookmarks"]))' \
     "$REPO/phase2/rootfs/etc/firefox/policies/policies.json" 2>/dev/null; then
    ok "Firefox shows no bookmarks bar"
else
    bad "Firefox still shows the bookmarks bar"
fi
mods=$(sed -n 's/^GRUB_MODULES="\(.*\)"$/\1/p' "$REPO/phase2/chroot-setup.sh")
for m in font png gfxmenu gfxterm all_video; do
    if grep -qw "$m" <<<"$mods"; then ok "GRUB has module $m built in"; else bad "GRUB lacks built-in module $m (the theme cannot load)"; fi
done
expect "grub.cfg loads the theme only if its font loads" 0 "" -- \
    grep -q 'if loadfont \\\$prefix/themes/emergency-info/dejavu-sans-18.pf2; then' "$SCRIPT"
# Plymouth: the theme file name matches its folder (the initrd hook needs <name>/<name>.plymouth).
pt="$REPO/phase2/rootfs/usr/share/plymouth/themes/emergency-info"
if grep -qx 'ModuleName=script' "$pt/emergency-info.plymouth" \
   && grep -qx "ScriptFile=/usr/share/plymouth/themes/emergency-info/emergency-info.script" "$pt/emergency-info.plymouth" \
   && [ -s "$pt/emergency-info.script" ]; then
    ok "Plymouth theme emergency-info is complete"
else
    bad "Plymouth theme emergency-info is incomplete"
fi
for f in splash.png shutdown.png; do
    if grep -q "\"$f\"" "$pt/emergency-info.script"; then ok "Plymouth script shows $f"; else bad "Plymouth script does not use $f"; fi
done
expect "wallpaper setting points at the installed picture" 0 "" -- bash -c \
    "grep -q '/usr/share/backgrounds/emergency-info/wallpaper.png' '$REPO/phase2/rootfs/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml' && grep -q 'usr/share/backgrounds/emergency-info/wallpaper.png' '$SCRIPT'"
# Regression guard: a build without its pictures is refused before anything is downloaded.
mkdir -p "$TMP/norepo"
cp -a "$REPO/phase2" "$TMP/norepo/phase2"
rm -f "$TMP/norepo/phase2/branding/splash.png"
expect "refuses a build with a branding picture missing" 1 "missing .*branding/splash.png" -- \
    bash "$TMP/norepo/phase2/build-mint.sh" --root "$TMP/r" --dry-run

# ---- root: fake ISO build ----------------------------------------------------------------------

if [ "$(id -u)" -ne 0 ]; then
    printf '\nSKIP  fake ISO build (run with sudo)\n'
elif ! command -v xorriso >/dev/null || ! command -v mksquashfs >/dev/null; then
    printf '\nSKIP  fake ISO build (needs xorriso and squashfs-tools)\n'
else
    # A miniature "Mint ISO": casper/filesystem.squashfs with /etc/linuxmint/info, a kernel, an
    # initrd and .disk/casper-uuid-generic.
    mkdir -p "$TMP/fake/sys/etc/linuxmint" "$TMP/fake/sys/tmp" "$TMP/fake/iso/casper" "$TMP/fake/iso/.disk"
    echo "RELEASE=22.3" > "$TMP/fake/sys/etc/linuxmint/info"
    # The --skip-chroot packages step removes this folder (as stripping removes packages' files).
    mkdir -p "$TMP/fake/sys/usr/share/doc/emergency-info-skip-chroot-removes"
    echo doc > "$TMP/fake/sys/usr/share/doc/emergency-info-skip-chroot-removes/README"
    # A device node, a setuid file and a file owned by www-data (33), as Mint's image has: a fake-root build
    # (rootless container) must keep all three exactly (docs/rootless-build.md step 2a).
    mksquashfs "$TMP/fake/sys" "$TMP/fake/iso/casper/filesystem.squashfs" -quiet -no-progress \
        -p "dev d 755 0 0" -p "usr/bin d 755 0 0" -p "var d 755 0 0" -p "dev/console c 600 0 0 5 1" -p "dev/fake-disk b 660 0 6 8 0" \
        -p "usr/bin/setuid-test f 4755 0 0 echo setuid" -p "var/www-owned f 640 33 33 echo www" >/dev/null
    echo kernel > "$TMP/fake/iso/casper/vmlinuz"
    echo initrd > "$TMP/fake/iso/casper/initrd.gz"
    echo 1234-uuid > "$TMP/fake/iso/.disk/casper-uuid-generic"
    xorriso -as mkisofs -R -J -quiet -o "$TMP/fake.iso" "$TMP/fake/iso" 2>/dev/null
    mkdir -p "$TMP/fake/kiwix/kiwix-tools_linux-x86_64-9.9.9"
    for t in kiwix-serve kiwix-manage; do
        printf '#!/bin/sh\necho %s\n' "$t" > "$TMP/fake/kiwix/kiwix-tools_linux-x86_64-9.9.9/$t"
        chmod +x "$TMP/fake/kiwix/kiwix-tools_linux-x86_64-9.9.9/$t"
    done
    tar -czf "$TMP/kiwix.tar.gz" -C "$TMP/fake/kiwix" kiwix-tools_linux-x86_64-9.9.9
    iso_sha=$(sha256sum "$TMP/fake.iso" | cut -d' ' -f1)
    kiwix_sha=$(sha256sum "$TMP/kiwix.tar.gz" | cut -d' ' -f1)
    # A fake meaning model and llama-server programs (the real ones are built from source on the
    # workstation; tests stay offline).
    mkdir -p "$TMP/llama"
    for v in base avx2; do printf '#!/bin/sh\necho llama-server %s\n' "$v" > "$TMP/llama/llama-server-$v"; done
    chmod +x "$TMP/llama/llama-server-base" "$TMP/llama/llama-server-avx2"
    echo "fake gguf" > "$TMP/embed.gguf"
    embed_sha=$(sha256sum "$TMP/embed.gguf" | cut -d' ' -f1)
    EMB=(--llama-dir "$TMP/llama" --embed-model "$TMP/embed.gguf" --embed-sha256 "$embed_sha")
    base=(bash "$SCRIPT" --root "$TMP/b" --iso "$TMP/fake.iso" --kiwix-tar "$TMP/kiwix.tar.gz"
          --kiwix-sha256 "$kiwix_sha" "${EMB[@]}" --skip-chroot)

    expect "wrong ISO checksum is refused" 1 "SHA-256 does not match" -- \
        "${base[@]}" --iso-sha256 "$(printf '0%.0s' {1..64})"
    expect "fake build succeeds" 0 "Done. Output in" -- "${base[@]}" --iso-sha256 "$iso_sha"
    out="$TMP/b/phase2/out"
    for f in esp/EFI/BOOT/BOOTX64.EFI esp/casper/vmlinuz esp/casper/initrd esp/prepper-boot.id \
             live/casper/filesystem.squashfs live/casper/filesystem.size live/.disk/casper-uuid-generic \
             BUILD-INFO.txt; do
        if [ -s "$out/$f" ]; then ok "output has $f"; else bad "output lacks $f"; fi
    done
    for f in packages-installed.txt packages-removed.txt; do   # empty with --skip-chroot
        if [ -f "$out/$f" ]; then ok "output has $f"; else bad "output lacks $f"; fi
    done
    expect "BUILD-INFO says the chroot was skipped" 0 "SKIPPED" -- cat "$out/BUILD-INFO.txt"
    expect "BUILD-INFO names the meaning model" 0 "^embed: +embed.gguf \(sha256 $embed_sha\); llama-server given" -- cat "$out/BUILD-INFO.txt"
    expect "wrong embedding model checksum is refused" 1 "SHA-256 does not match" -- \
        "${base[@]}" --iso-sha256 "$iso_sha" --embed-sha256 "$(printf '0%.0s' {1..64})"
    expect "--no-embed build succeeds" 0 "Done. Output in" -- \
        bash "$SCRIPT" --root "$TMP/ne" --iso "$TMP/fake.iso" --iso-sha256 "$iso_sha" --kiwix-tar "$TMP/kiwix.tar.gz" \
        --kiwix-sha256 "$kiwix_sha" --no-embed --skip-chroot
    ne_listing=$(unsquashfs -l "$TMP/ne/phase2/out/live/casper/filesystem.squashfs" 2>/dev/null)
    if grep -q "squashfs-root/opt/llama" <<<"$ne_listing"; then bad "--no-embed image has /opt/llama"; else ok "--no-embed image has no /opt/llama"; fi
    if grep -q "squashfs-root/usr/local/lib/emergency-info/ask.js\$" <<<"$ne_listing"; then
        ok "--no-embed image still has the Ask page (keyword order)"
    else
        bad "--no-embed image lacks the Ask page"
    fi
    expect "BUILD-INFO says the meaning model was left out" 0 "^embed: +left out \(--no-embed\)" -- cat "$TMP/ne/phase2/out/BUILD-INFO.txt"
    rm -rf --one-file-system "$TMP/ne"
    if ! grep -qE '^ *0 +0 +4294967295 *$' /proc/self/uid_map; then
        # Run in a user namespace (unshare --map-root-user --map-auto, or rootless podman): the fake-root path.
        expect "fake root: build in a user namespace uses the cached layers and keeps the device nodes aside" 0 \
            "fake root: 2 device node\(s\) kept aside" -- "${base[@]}" --iso-sha256 "$iso_sha" --clean
        if grep -qE "^layers: +none" "$out/BUILD-INFO.txt"; then
            bad "fake root: overlayfs layers used (userxattr)" "$(cat "$out/BUILD-INFO.txt")"
        else
            ok "fake root: overlayfs layers used (userxattr)"
        fi
    fi
    listing=$(unsquashfs -l "$out/live/casper/filesystem.squashfs" 2>/dev/null)
    special=$(unsquashfs -lln "$out/live/casper/filesystem.squashfs" 2>/dev/null)
    for want in 'crw------- 0/0 5, 1 .* squashfs-root/dev/console$' 'brw-rw---- 0/6 8, 0 .* squashfs-root/dev/fake-disk$' \
                '-rwsr-xr-x 0/0 .* squashfs-root/usr/bin/setuid-test$' '-rw-r----- 33/33 .* squashfs-root/var/www-owned$'; do
        if grep -qE -- "$want" <<<"$(tr -s ' ' <<<"$special")"; then
            ok "image keeps the ISO's owners, modes and device nodes: ${want##* }"
        else
            bad "image keeps the ISO's owners, modes and device nodes: ${want##* }" "$(grep -E 'console|fake-disk|setuid-test|www-owned' <<<"$special")"
        fi
    done
    for f in usr/local/lib/emergency-info/build_pages.py etc/systemd/system/emergency-info-pages.service \
             etc/nginx/sites-available/emergency-info etc/firefox/policies/policies.json \
             etc/skel/Desktop/shut-down.desktop opt/kiwix/kiwix-serve opt/kiwix/kiwix-manage \
             usr/local/lib/emergency-info/ask.js usr/local/lib/emergency-info/ask-data.json \
             usr/local/lib/emergency-info/embed-start.sh etc/systemd/system/emergency-info-embed.service \
             opt/llama/llama-server-base opt/llama/llama-server-avx2 opt/llama/models/embed.gguf opt/llama/ABOUT.txt; do
        if grep -q "squashfs-root/$f\$" <<<"$listing"; then ok "image has /$f"; else bad "image lacks /$f"; fi
    done
    for f in usr/share/plymouth/themes/emergency-info/splash.png usr/share/plymouth/themes/emergency-info/shutdown.png \
             usr/share/plymouth/themes/emergency-info/emergency-info.plymouth usr/share/backgrounds/emergency-info/wallpaper.png \
             etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml; do
        if grep -q "squashfs-root/$f\$" <<<"$listing"; then ok "image has /$f"; else bad "image lacks /$f"; fi
    done
    for f in theme.txt background.png select_c.png dejavu-sans-18.pf2 dejavu-sans-bold-20.pf2; do
        if [ -s "$out/esp/boot/grub/themes/emergency-info/$f" ]; then ok "boot menu theme has $f"; else bad "boot menu theme lacks $f"; fi
    done
    if cmp -s "$out/esp/boot/grub/themes/emergency-info/background.png" "$BR/grub-background.png"; then
        ok "boot menu background is phase2/branding/grub-background.png"
    else
        bad "boot menu background differs from phase2/branding/grub-background.png"
    fi
    expect "grub.cfg keeps the 3-second menu with all three entries and the theme" 0 "" -- bash -c \
        "c='$out/esp/boot/grub/grub.cfg'; grep -qx 'set timeout=3' \"\$c\" && grep -q 'set theme=\$prefix/themes/emergency-info/theme.txt' \"\$c\" && [ \$(grep -c '^menuentry' \"\$c\") -eq 3 ] && grep -q 'nomodeset' \"\$c\""
    expect "grub.cfg: all three entries start with nopersistent (no partition made on the stick)" 0 "" -- bash -c \
        "c='$out/esp/boot/grub/grub.cfg'; [ \$(grep -c '^    linux .* nopersistent ' \"\$c\") -eq 3 ]"
    # The start-up timing entry (docs/boot-timing.md): last, so the default stays the normal start; shows
    # the start-up messages (no quiet/splash) and switches the timing log on.
    expect "grub.cfg: start-up timing entry is last, without quiet/splash, with emergency-info.bootlog" 0 "" -- bash -c \
        "c='$out/esp/boot/grub/grub.cfg'; l=\$(grep '^    linux ' \"\$c\" | tail -n1); grep -q 'emergency-info.bootlog' <<<\"\$l\" && ! grep -qE 'quiet|splash' <<<\"\$l\" && [ \$(grep -c 'emergency-info.bootlog' \"\$c\") -eq 1 ] && grep -qx 'set default=0' \"\$c\""
    if grep -q 'squashfs-root/etc/systemd/system/multi-user.target.wants/emergency-info-bootlog.service$' <<<"$listing" \
       && grep -q 'squashfs-root/usr/local/share/emergency-info/save-boot-logs.desktop$' <<<"$listing"; then
        ok "image switches the start-up timing service on and carries the Save boot logs icon"
    else
        bad "image lacks the start-up timing service link or the Save boot logs icon"
    fi
    if grep -qE "squashfs-root/tmp/(chroot-setup.sh|emergency-info-lists|emergency-info-vmlinuz|emergency-info-grub-fonts|initrd)\$" <<<"$listing"; then
        bad "image still holds the build's /tmp/chroot-setup.sh"
    else
        ok "build leftovers removed from the image"
    fi
    if [ -z "$(ls -A "$TMP/b/phase2/work")" ]; then ok "work folder emptied"; else bad "work folder not emptied"; fi

    # Regression guard: never delete through a mount. With something mounted inside the work folder
    # (as /dev or /proc are during the chroot step), the build must refuse instead of rm -rf.
    mkdir -p "$TMP/b/phase2/work/rootfs/proc"
    mount -t tmpfs tmpfs "$TMP/b/phase2/work/rootfs/proc"
    touch "$TMP/b/phase2/work/rootfs/proc/keep-me"
    expect "refuses to clean a work folder with a mount inside" 1 "still mounted under" -- \
        "${base[@]}" --iso-sha256 "$iso_sha"
    if [ -e "$TMP/b/phase2/work/rootfs/proc/keep-me" ]; then ok "mounted files untouched"; else bad "deleted files through a mount"; fi
    umount "$TMP/b/phase2/work/rootfs/proc"

    # ---- incremental builds (cached layers, 2026-12-07) -----------------------------------------
    # A copy of phase2/ stands in for the developer's checkout, so the tests can change its package
    # lists and rootfs files. Every incremental result is checked against a clean build of the same
    # inputs: same files, modes, owners, link targets and contents in the image and the output folder
    # (only the build id and times may differ).
    image_listing() {   # everything about the files in a squashfs except their times
        local d
        d=$(mktemp -d -p "$TMP")
        unsquashfs -q -d "$d/x" "$1" >/dev/null
        (cd "$d/x" && find . -printf '%P %y %m %U %G %s %l\n' | LC_ALL=C sort
         find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum)
        rm -rf "$d"
    }
    out_listing() {     # the output folder, without the build id, the build report and the image
        (cd "$1" && find . -type f ! -name BUILD-INFO.txt ! -name prepper-boot.id ! -name filesystem.squashfs \
             ! -name grub.cfg -print0 | LC_ALL=C sort -z | xargs -0 sha256sum
         grep -v '^# Boot menu' esp/boot/grub/grub.cfg)
    }
    same_as_clean() {   # name incremental-root: a clean build of the same inputs gives the same output
        local name="$1" inc="$2/phase2/out" clean="$TMP/clean-$RANDOM"
        rm -rf "$clean"
        if ! out=$("${inc_build[@]}" --root "$clean" --iso-sha256 "$iso_now" --clean 2>&1); then
            bad "$name: clean build failed" "$out"; return
        fi
        if diff <(image_listing "$inc/live/casper/filesystem.squashfs") \
                <(image_listing "$clean/phase2/out/live/casper/filesystem.squashfs") >"$TMP/diff" \
           && diff <(out_listing "$inc") <(out_listing "$clean/phase2/out") >>"$TMP/diff"; then
            ok "$name: output matches a clean build"
        else
            bad "$name: output differs from a clean build" "$(head -20 "$TMP/diff")"
        fi
        rm -rf --one-file-system "$clean"
    }
    image_has() { unsquashfs -l "$1/phase2/out/live/casper/filesystem.squashfs" 2>/dev/null | grep -q "squashfs-root/$2\$"; }
    image_cat() { unsquashfs -cat "$1/phase2/out/live/casper/filesystem.squashfs" "$2" 2>/dev/null; }

    inc_repo="$TMP/increpo"
    mkdir -p "$inc_repo"
    cp -a "$REPO/phase2" "$inc_repo/phase2"
    inc_build=(bash "$inc_repo/phase2/build-mint.sh" --iso "$TMP/fake.iso" --kiwix-tar "$TMP/kiwix.tar.gz"
               --kiwix-sha256 "$kiwix_sha" "${EMB[@]}" --skip-chroot)
    iso_now="$iso_sha"
    ir="$TMP/inc"
    expect "first build makes both layers" 0 "starting fresh.*" -- "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    expect "first build made the packages layer" 0 "packages made" -- cat "$ir/phase2/out/BUILD-INFO.txt"
    if [ -s "$ir/phase2/layers/base/KEY" ] && [ -s "$ir/phase2/layers/packages/KEY" ] \
       && [ ! -e "$ir/phase2/layers/base/iso/casper/filesystem.squashfs" ]; then
        ok "layers kept in phase2/layers (without a second copy of the ISO's image)"
    else
        bad "layers not kept" "$(ls -R "$ir/phase2/layers" 2>&1 | head)"
    fi
    if image_has "$ir" usr/share/doc/emergency-info-skip-chroot-removes; then
        bad "a folder removed in the packages layer is back in the image"
    else
        ok "a folder removed in the packages layer stays removed (overlay whiteout)"
    fi
    id1=$(cat "$ir/phase2/out/esp/prepper-boot.id")
    expect "unchanged inputs: already up to date" 0 "Already up to date" -- "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    if [ "$(cat "$ir/phase2/out/esp/prepper-boot.id")" = "$id1" ]; then ok "up-to-date run kept the output"; else bad "up-to-date run changed the output"; fi
    if [ -z "$(ls -A "$ir/phase2/work")" ]; then ok "up-to-date run leaves the work folder empty"; else bad "up-to-date run left files in work/"; fi
    same_as_clean "first build" "$ir"

    # A rootfs change redoes only the configure and pack steps.
    echo "changed by the test" > "$inc_repo/phase2/rootfs/etc/emergency-info/test-change"
    expect "rootfs change: unpacked ISO reused" 0 "already unpacked \(same ISO\)" -- \
        "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    expect "rootfs change: packages layer reused" 0 "unpacked ISO reused, packages reused" -- cat "$ir/phase2/out/BUILD-INFO.txt"
    if [ "$(image_cat "$ir" etc/emergency-info/test-change)" = "changed by the test" ]; then
        ok "rootfs change is in the image"
    else
        bad "rootfs change missing from the image"
    fi
    same_as_clean "after a rootfs change" "$ir"
    rm "$inc_repo/phase2/rootfs/etc/emergency-info/test-change"
    "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now" >/dev/null 2>&1
    if image_has "$ir" etc/emergency-info/test-change; then bad "a file deleted from rootfs stays in the image"; else ok "a file deleted from rootfs leaves the image"; fi

    # A package list change redoes the packages layer, but not the unpacking.
    echo "# changed by the test" >> "$inc_repo/phase2/packages-add.txt"
    expect "package list change: packages layer made again" 0 "making the packages layer" -- \
        "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    expect "package list change: unpacked ISO reused" 0 "unpacked ISO reused, packages made" -- cat "$ir/phase2/out/BUILD-INFO.txt"
    if image_cat "$ir" var/lib/emergency-info-skip-chroot/package-lists.txt | grep -q "# changed by the test"; then
        ok "package list change reached the image"
    else
        bad "image still built from the old packages layer"
    fi
    same_as_clean "after a package list change" "$ir"

    # A chroot-setup.sh change redoes the packages layer too.
    echo "# changed by the test" >> "$inc_repo/phase2/chroot-setup.sh"
    expect "chroot-setup.sh change: packages layer made again" 0 "making the packages layer" -- \
        "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"

    # --fast: zstd, marked as a test build; the next normal build packs with xz again.
    expect "--fast build succeeds" 0 "TEST BUILD \(--fast\)" -- "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now" --fast
    if unsquashfs -s "$ir/phase2/out/live/casper/filesystem.squashfs" 2>/dev/null | grep -q 'Compression zstd'; then
        ok "--fast packs with zstd"
    else
        bad "--fast did not pack with zstd"
    fi
    expect "normal build after --fast is not 'up to date'" 0 "6. Pack" -- "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    if unsquashfs -s "$ir/phase2/out/live/casper/filesystem.squashfs" 2>/dev/null | grep -q 'Compression xz'; then
        ok "normal build packs with xz (the real drive's setting)"
    else
        bad "normal build after --fast did not pack with xz"
    fi
    same_as_clean "after a --fast build" "$ir"

    # Without overlayfs every build is a full one, with the same result.
    nr="$TMP/nooverlay"
    expect "build without overlayfs succeeds" 0 "full build" -- \
        env INFO_PREPPER_NO_OVERLAY=1 "${inc_build[@]}" --root "$nr" --iso-sha256 "$iso_now"
    if diff <(image_listing "$ir/phase2/out/live/casper/filesystem.squashfs") \
            <(image_listing "$nr/phase2/out/live/casper/filesystem.squashfs") >"$TMP/diff"; then
        ok "build without overlayfs gives the same image"
    else
        bad "build without overlayfs gives another image" "$(head -20 "$TMP/diff")"
    fi
    rm -rf --one-file-system "$nr"

    # --clean starts from nothing.
    expect "--clean deletes the cached layers" 0 "deleting the cached layers" -- \
        "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now" --clean
    expect "--clean makes both layers again" 0 "unpacked ISO made, packages made" -- cat "$ir/phase2/out/BUILD-INFO.txt"

    # A new ISO starts fresh.
    echo "RELEASE=22.3 (second fake)" > "$TMP/fake/sys/etc/linuxmint/info"
    mksquashfs "$TMP/fake/sys" "$TMP/fake/iso/casper/filesystem.squashfs" -noappend -quiet -no-progress >/dev/null
    xorriso -as mkisofs -R -J -quiet -o "$TMP/fake2.iso" "$TMP/fake/iso" 2>/dev/null
    inc_build[3]="$TMP/fake2.iso"   # the --iso value
    iso_now=$(sha256sum "$TMP/fake2.iso" | cut -d' ' -f1)
    expect "new ISO: starts fresh" 0 "new ISO or first build: starting fresh" -- \
        "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    if [ "$(image_cat "$ir" etc/linuxmint/info)" = "RELEASE=22.3 (second fake)" ]; then
        ok "new ISO's system is in the image"
    else
        bad "image still holds the old ISO's system"
    fi
    same_as_clean "after a new ISO" "$ir"

    # One build at a time per build folder.
    exec 8>"$ir/phase2/build.lock"
    flock -n 8
    expect "a second build at the same time is refused" 1 "already running" -- \
        "${inc_build[@]}" --root "$ir" --iso-sha256 "$iso_now"
    exec 8>&-
    rm -rf --one-file-system "$ir"

    # --out (DEV 2026-12-09): output, work and layers go to the output folder; the build folder keeps
    # only the downloads (phase2/cache) and the lock.
    expect "build with --out" 0 "Done. Output in $TMP/o/phase2/out" -- "${base[@]}" --root "$TMP/r2" --out "$TMP/o" --iso-sha256 "$iso_sha"
    if [ -s "$TMP/o/phase2/out/live/casper/filesystem.squashfs" ] && [ -s "$TMP/o/phase2/layers/base/KEY" ] \
       && [ -d "$TMP/o/phase2/work" ] && [ ! -e "$TMP/r2/phase2/out" ] && [ ! -e "$TMP/r2/phase2/layers" ] \
       && [ ! -e "$TMP/r2/phase2/work" ]; then
        ok "--out: output, layers and work only in the output folder"
    else
        bad "--out: files in the wrong folder" "$(find "$TMP/r2" "$TMP/o" -maxdepth 2 2>&1)"
    fi
    expect "--out: second run is up to date" 0 "Already up to date" -- "${base[@]}" --root "$TMP/r2" --out "$TMP/o" --iso-sha256 "$iso_sha"
    rm -rf --one-file-system "$TMP/r2" "$TMP/o"

    # The ISO is downloaded once into <root>/phase2/cache and reused by later builds (DEV asked,
    # 2026-12-06). A file:// "mirror" stands in for Mint's; its sha256sum.txt gives the hash.
    mirror="$TMP/mirror/22.3"
    iso_name="linuxmint-22.3-xfce-64bit.iso"
    mkdir -p "$mirror"
    cp "$TMP/fake.iso" "$mirror/$iso_name"
    printf '%s *%s\n' "$iso_sha" "$iso_name" > "$mirror/sha256sum.txt"
    # A throwaway signing key stands in for Mint's (pinned by fingerprint, like the real one).
    gnupg="$TMP/gnupg"; mkdir -m 700 "$gnupg"
    gpg --homedir "$gnupg" --batch --quiet --passphrase '' --quick-gen-key "Test Mint <t@example.invalid>" ed25519 sign never 2>/dev/null
    gpg --homedir "$gnupg" --batch --quiet --passphrase '' --quick-gen-key "Not Mint <n@example.invalid>" ed25519 sign never 2>/dev/null
    test_fpr=$(gpg --homedir "$gnupg" --with-colons --fingerprint "Test Mint" | awk -F: '$1 == "fpr" {print $10; exit}')
    gpg --homedir "$gnupg" --armor --export "$test_fpr" > "$TMP/test-key.asc"
    sign() { rm -f "$mirror/sha256sum.txt.gpg"; gpg --homedir "$gnupg" --batch --quiet --local-user "$1" --detach-sign -o "$mirror/sha256sum.txt.gpg" "$mirror/sha256sum.txt"; }
    sign "Test Mint"
    cached="$TMP/d/phase2/cache/$iso_name"
    dl=(env INFO_PREPPER_MINT_MIRROR="file://$TMP/mirror" INFO_PREPPER_MINT_KEY="$TMP/test-key.asc"
        INFO_PREPPER_MINT_KEY_FPR="$test_fpr" bash "$SCRIPT" --root "$TMP/d"
        --kiwix-tar "$TMP/kiwix.tar.gz" --kiwix-sha256 "$kiwix_sha" "${EMB[@]}" --skip-chroot)
    # --download-only (make-stick.py step 3) fetches the ISO and stops before building anything.
    expect "--download-only downloads the ISO and stops" 0 "Downloads done \(--download-only\)" -- "${dl[@]}" --download-only
    if [ -f "$cached.done" ] && [ ! -e "$TMP/d/phase2/out" ] && [ ! -e "$TMP/d/phase2/work" ]; then
        ok "--download-only cached the ISO and built nothing"
    else
        bad "--download-only built something or did not cache the ISO"
    fi
    rm -f "$cached" "$cached.done"
    expect "first build downloads the ISO into the cache" 0 "downloading $iso_name" -- "${dl[@]}"
    if cmp -s "$cached" "$TMP/fake.iso" && [ -f "$cached.done" ]; then ok "cached ISO complete and marked done"; else bad "ISO not cached"; fi
    mv "$mirror/$iso_name" "$TMP/mirror-iso.bak"   # a second download would now fail
    expect "second build reuses the cached ISO (no download)" 0 "already downloaded, not downloading again" -- "${dl[@]}"
    printf 'x' >> "$cached"
    expect "a corrupt cached ISO is refused" 1 "bad download was deleted" -- "${dl[@]}"
    if [ ! -e "$cached" ] && [ ! -e "$cached.done" ]; then ok "corrupt cached ISO deleted"; else bad "corrupt cached ISO kept"; fi
    mv "$TMP/mirror-iso.bak" "$mirror/$iso_name"
    head -c 100000 "$TMP/fake.iso" > "$cached"     # an interrupted download: part of the file, no .done
    expect "an interrupted download resumes and builds" 0 "Done. Output in" -- "${dl[@]}"
    if cmp -s "$cached" "$TMP/fake.iso"; then ok "resumed ISO matches"; else bad "resumed ISO differs"; fi
    rm -f "$cached"                                  # .done left behind without the file
    expect "a missing ISO with a stale done marker is downloaded again" 0 "downloading $iso_name" -- "${dl[@]}"
    expect "BUILD-INFO says the signature was checked" 0 "signature checked against key $test_fpr" -- \
        cat "$TMP/d/phase2/out/BUILD-INFO.txt"

    # Regression guards: Mint's sha256sum.txt is trusted only with a good signature from the pinned
    # key (before 2026-12-06 any list the mirror served was believed).
    sums_cache="$TMP/d/phase2/cache/sha256sum-22.3.txt"
    cp "$mirror/sha256sum.txt" "$TMP/sums.good"; cp "$mirror/sha256sum.txt.gpg" "$TMP/sums.good.gpg"
    printf '%s *%s\n' "$(printf 'f%.0s' {1..64})" "$iso_name" > "$mirror/sha256sum.txt"   # list changed after signing
    expect "a changed sha256sum.txt is refused" 1 "does not carry a good signature" -- "${dl[@]}"
    if cmp -s "$sums_cache" "$TMP/sums.good"; then ok "saved list kept after a bad download"; else bad "bad list replaced the saved one"; fi
    sign "Not Mint"                                  # a good signature, but from another key
    expect "a list signed by another key is refused" 1 "does not carry a good signature" -- "${dl[@]}"
    cp "$TMP/sums.good" "$mirror/sha256sum.txt"; rm -f "$mirror/sha256sum.txt.gpg"
    expect "an unsigned list falls back to the saved signed pair" 0 "using the pair saved on an earlier run" -- "${dl[@]}"
    printf 'x' >> "$sums_cache"
    expect "a damaged saved list is refused" 1 "saved $sums_cache does not carry a good signature" -- "${dl[@]}"
    rm -f "$sums_cache" "$sums_cache.gpg"
    expect "no list and no saved copy is refused" 1 "could not download Mint's sha256sum.txt and sha256sum.txt.gpg" -- "${dl[@]}"
    cp "$TMP/sums.good.gpg" "$mirror/sha256sum.txt.gpg"
    expect "wrong pinned fingerprint is refused" 1 "is not Mint's signing key" -- \
        env INFO_PREPPER_MINT_MIRROR="file://$TMP/mirror" INFO_PREPPER_MINT_KEY="$TMP/test-key.asc" \
        INFO_PREPPER_MINT_KEY_FPR="$(printf 'A%.0s' {1..40})" bash "$SCRIPT" --root "$TMP/d" \
        --kiwix-tar "$TMP/kiwix.tar.gz" --kiwix-sha256 "$kiwix_sha" "${EMB[@]}" --skip-chroot

    # The real key file in the repo carries the pinned fingerprint.
    real_fpr=$(sed -n 's/^MINT_KEY_FPR="${INFO_PREPPER_MINT_KEY_FPR:-\([0-9A-F]*\)}"$/\1/p' "$SCRIPT")
    got_fpr=$(gpg --homedir "$gnupg" --batch --with-colons --show-keys "$REPO/phase2/keys/linuxmint-iso-signing-key.asc" 2>/dev/null \
              | awk -F: '$1 == "fpr" {print $10; exit}')
    if [ "$real_fpr" = 27DEB15644C6B3CF3BD7D291300F846BA25BAE09 ] && [ "$got_fpr" = "$real_fpr" ]; then
        ok "repo key file is Mint's ISO signing key ($real_fpr)"
    else
        bad "repo key file fingerprint '$got_fpr' vs pinned '$real_fpr'"
    fi
fi

printf '\n%d passed, %d failed\n' "$PASSED" "$FAILED"
[ "$FAILED" -eq 0 ]
