#!/usr/bin/env bash
# Tests for setup-dev.sh. Offline, no root, installs nothing: sudo, apt-get, curl and python3 are
# fakes in a temporary folder, and PATH holds only those fakes plus a few basic programs.
#
#   bash tests/test_setup_dev.sh
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"
SCRIPT="$REPO/setup-dev.sh"
PASS=0
FAIL=0
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT

ok() { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | sed 's/^/      /'; }

# ---- a fake machine ------------------------------------------------------------------------
# $T/base: links to the few real programs the script itself uses.
# $T/m/bin: the "installed" programs; fake apt-get adds to it.

mkdir -p "$T/base"
for p in bash dirname uname mktemp rm mkdir tar gzip sha256sum install basename cat env sed chmod cut grep tee; do
    real=""
    for d in /usr/bin /bin /usr/sbin /sbin; do [ -x "$d/$p" ] && { real="$d/$p"; break; }; done
    [ -n "$real" ] || real="$(command -v "$p")" || { echo "test needs $p"; exit 1; }
    ln -s "$real" "$T/base/$p"
done

# Map of apt package -> programs/files, read from the script's own --list output.
bash "$SCRIPT" --list > "$T/list.txt"
awk 'NR > 1 && NF >= 3 && $3 !~ /^\(/ { print $3, $2 }' "$T/list.txt" > "$T/pkgmap.txt"

new_machine() {
    # new_machine OS_ID: a fresh fake machine with nothing installed.
    M="$T/m-$RANDOM$RANDOM"
    mkdir -p "$M/bin" "$M/files" "$M/home"
    : > "$M/log"
    printf 'ID=%s\n' "$1" > "$M/os-release"
    cat > "$M/bin/id" <<EOF
#!$T/base/bash
[ "\$1" = -u ] && { echo "\${FAKE_UID:-1000}"; exit 0; }
echo "uid=1000"
EOF
    cat > "$M/bin/sudo" <<EOF
#!$T/base/bash
echo "sudo \$*" >> "$M/log"
exec "\$@"
EOF
    cat > "$M/bin/apt-get" <<EOF
#!$T/base/bash
echo "apt-get \$*" >> "$M/log"
[ "\$1" = install ] || exit 0
shift
for pkg in "\$@"; do
    [ "\$pkg" = -y ] && continue
    while read -r p what; do
        [ "\$p" = "\$pkg" ] || continue
        case "\$what" in
            /*) mkdir -p "$M/files\$(dirname "\$what")"; : > "$M/files\$what" ;;
            "chrome/chromium") printf '#!$T/base/bash\n' > "$M/bin/chromium"; chmod +x "$M/bin/chromium" ;;
            *) printf '#!$T/base/bash\nexit 0\n' > "$M/bin/\$what"; chmod +x "$M/bin/\$what" ;;
        esac
    done < "$T/pkgmap.txt"
    [ "\$pkg" = python3-venv ] && : > "$M/venv-module"
done
exit 0
EOF
    cat > "$M/bin/curl" <<EOF
#!$T/base/bash
echo "curl \$*" >> "$M/log"
out=""; url=""
while [ \$# -gt 0 ]; do case "\$1" in -o) out="\$2"; shift 2 ;; --retry) shift 2 ;; -*) shift ;; *) url="\$1"; shift ;; esac; done
cat "\$url" > "\$out"
EOF
    chmod +x "$M/bin/"*
}

# python3 (with or without the venv module) is a fake too, installed by the "python3" package.
fake_python() {
    cat > "$M/bin/python3" <<EOF
#!$T/base/bash
if [ "\$1" = -c ]; then [ -e "$M/venv-module" ]; exit; fi
if [ "\$1" = -m ] && [ "\$2" = venv ]; then
    mkdir -p "\$3/bin"
    printf '#!$T/base/bash\n[ -e "%s/pins" ]\n' "\$3" > "\$3/bin/python"
    printf '#!$T/base/bash\necho "pip \$*" >> "$M/log"\n: > "%s/pins"\n' "\$3" > "\$3/bin/pip"
    chmod +x "\$3/bin/python" "\$3/bin/pip"
    exit 0
fi
exit 1
EOF
    chmod +x "$M/bin/python3"
}

# The user's own run of the printed pmtiles command, simulated.
user_installs_pmtiles() {
    mkdir -p "$M/home/.local/bin"
    printf '#!/bin/sh\necho pmtiles\n' > "$M/home/.local/bin/pmtiles"
    chmod +x "$M/home/.local/bin/pmtiles"
}

run() {
    # run ARGS...: runs setup-dev.sh on the fake machine $M; sets OUT and RC.
    OUT="$(env -i PATH="$M/bin:$T/base" HOME="$M/home" USER=dev FAKE_UID="${FAKE_UID:-1000}" \
        SETUP_DEV_VENV="$M/venv" SETUP_DEV_OS_RELEASE="$M/os-release" SETUP_DEV_FILE_ROOT="$M/files" \
        SETUP_DEV_BIN_DIR="$M/home/.local/bin" \
        bash "$SCRIPT" "$@" 2>&1)"
    RC=$?
}

expect() {
    # expect NAME RC REGEX
    if [ "$RC" -eq "$2" ] && printf '%s' "$OUT" | grep -qE -- "$3"; then ok "$1"
    else bad "$1" "exit $RC (wanted $2), wanted /$3/; output:
$(printf '%s' "$OUT" | tail -25)"; fi
}

# ---- arguments ---------------------------------------------------------------------------------

new_machine ubuntu
run --help;            expect "--help" 0 "Usage: bash setup-dev.sh"
run --bogus;           expect "unknown argument refused" 2 "unknown argument: --bogus"
run --with nonsense;   expect "unknown group refused" 2 'unknown group "nonsense"'
run --list;            expect "--list shows optional groups marked" 0 "vm\*.*qemu-system-x86"
FAKE_UID=0 run;        expect "refuses to run as root" 1 "not with sudo"

# ---- check mode changes nothing --------------------------------------------------------------

new_machine ubuntu
run
expect "check on an empty machine reports missing tools" 1 "MISSING +zimwriterfs +zim-tools"
expect "check prints one full install command" 1 "To install everything missing, copy and run this one command"
cmd_line="$(printf '%s\n' "$OUT" | grep '^sudo apt-get update && sudo apt-get install -y ')"
cmd_missing=""
for want in " zim-tools " " xorriso " "python3-venv " "bin/pip install -r " "go-pmtiles_1.31.2_Linux_x86_64.tar.gz" \
            "| sha256sum -c - " "tar -xzf /tmp/pmtiles.tar.gz -C "; do
    case "$cmd_line" in *"$want"*) ;; *) cmd_missing="$cmd_missing [$want]" ;; esac
done
if [ "$(printf '%s\n' "$cmd_line" | grep -c .)" -eq 1 ] && [ -z "$cmd_missing" ]; then
    ok "the one command covers apt packages, the venv and pmtiles"
else bad "the one command covers apt packages, the venv and pmtiles" "missing:$cmd_missing; got: $cmd_line"; fi
if [ ! -s "$M/log" ] && [ ! -e "$M/venv" ] && [ ! -e "$M/home/.local" ]; then ok "check mode installs and creates nothing"
else bad "check mode installs and creates nothing" "$(cat "$M/log")"; fi
if printf '%s' "$OUT" | grep -q "qemu"; then bad "optional vm group not checked by default"; else ok "optional vm group not checked by default"; fi
run --all
expect "--all checks the optional groups" 1 "\[vm\] \(optional\)"

new_machine fedora
run --install
expect "--install refused on a non-Debian system" 1 "Debian or Ubuntu only"
if [ ! -s "$M/log" ]; then ok "nothing run on a non-Debian system"; else bad "nothing run on a non-Debian system" "$(cat "$M/log")"; fi

# ---- install on Ubuntu -----------------------------------------------------------------------

new_machine ubuntu
fake_python
run --install
expect "install on Ubuntu leaves pmtiles to the user" 1 "Done, except pmtiles: run the command above"
printf '%s' "$OUT" | grep -q "^curl -fL -o /tmp/pmtiles.tar.gz https://github.com/protomaps/go-pmtiles/" \
    && ok "install prints the pmtiles command" || bad "install prints the pmtiles command"
apt_line="$(grep '^apt-get install' "$M/log" | head -1)"
missing_pkgs=""
for p in python3-venv rsync gdisk exfatprogs util-linux mount poppler-utils weasyprint pandoc fonts-dejavu-core \
         xorriso squashfs-tools dosfstools e2fsprogs mtools zim-tools tesseract-ocr shellcheck fdisk; do
    case " $apt_line " in *" $p "*) ;; *) missing_pkgs="$missing_pkgs $p" ;; esac
done
if [ -z "$missing_pkgs" ]; then ok "apt installs every required package"; else bad "apt installs every required package" "missing:$missing_pkgs; got: $apt_line"; fi
case " $apt_line " in *" qemu-system-x86 "*|*" podman "*|*" chromium "*) bad "optional packages and Ubuntu chromium not installed" "$apt_line" ;;
    *) ok "optional packages and Ubuntu chromium not installed" ;; esac
grep -q '^sudo apt-get update' "$M/log" && ok "apt runs through sudo" || bad "apt runs through sudo" "$(cat "$M/log")"
grep -q '^pip install .*requirements.txt' "$M/log" && ok "venv filled from requirements.txt" || bad "venv filled from requirements.txt" "$(cat "$M/log")"
if [ ! -e "$M/home/.local" ] && ! grep -q '^curl' "$M/log"; then ok "pmtiles never downloaded by the script (DEV A1 2026-12-05)"
else bad "pmtiles never downloaded by the script (DEV A1 2026-12-05)" "$(cat "$M/log")"; fi
printf '%s' "$OUT" | grep -q "Google Chrome" && ok "Ubuntu note points to Google Chrome" || bad "Ubuntu note points to Google Chrome"

user_installs_pmtiles
: > "$M/log"
run --install
expect "second install run succeeds once pmtiles is there" 0 "Done, except Chrome or Chromium"
if ! grep -qE '^(apt-get|sudo|curl|pip)' "$M/log"; then ok "second install run installs nothing again (idempotent)"
else bad "second install run installs nothing again (idempotent)" "$(cat "$M/log")"; fi
run
expect "check passes after install" 0 "All required tools are present"

run --install --all
expect "--install --all adds the optional groups" 0 "Done"
grep -qE '^apt-get install -y .*qemu-system-x86.*ovmf.*podman' "$M/log" && ok "optional packages installed with --all" \
    || bad "optional packages installed with --all" "$(cat "$M/log")"
[ -e "$M/files/usr/share/OVMF/OVMF_CODE_4M.fd" ] && ok "UEFI firmware file checked by path" || bad "UEFI firmware file checked by path"

# ---- install on Debian (chromium comes from apt) ---------------------------------------------

new_machine debian
fake_python
user_installs_pmtiles
run --install
expect "install on Debian succeeds" 0 "Done: all required tools are present"
grep -q '^apt-get install -y chromium$' "$M/log" && ok "Debian gets chromium from apt" || bad "Debian gets chromium from apt" "$(cat "$M/log")"
run --install
expect "nothing to install the second time" 0 "Nothing to install"

# ---- rootless group: podman and the USB udev rule (docs/rootless-build.md, DEV A1 2026-12-13) ----

new_machine debian
fake_python
user_installs_pmtiles
run --install
cat > "$M/bin/udevadm" <<EOF
#!$T/base/bash
echo "udevadm \$*" >> "$M/log"
EOF
chmod +x "$M/bin/udevadm"
RULE="$M/files/etc/udev/rules.d/70-emergency-info-usb.rules"
: > "$M/log"
run
expect "rootless group is not checked by default" 0 "All required tools are present"
printf '%s' "$OUT" | grep -q "\[rootless\]" && bad "rootless group is not checked by default" "$OUT" || ok "--all and the default leave the udev rule alone"
run --with rootless
expect "--with rootless reports the missing rule" 0 "MISSING +USB udev rule"
expect "--with rootless reports podman" 0 "MISSING +podman +podman +make-stick.py --container"
expect "check prints the rule in the install command" 0 "sudo tee /etc/udev/rules.d/70-emergency-info-usb.rules >/dev/null && sudo udevadm control --reload"
expect "missing subuid range: printed steps, no automatic pick" 0 "sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 dev"
[ ! -e "$RULE" ] && [ ! -s "$M/log" ] && ok "check mode writes no rule" || bad "check mode writes no rule" "$(cat "$M/log")"
# The printed command, run as is on the fake machine (its sudo, tee and udevadm are fakes; the rule lands under files/).
cmd="$(printf '%s\n' "$OUT" | sed -n '/copy and run this one command/,/^Or run:/p' | sed '1d;$d')"
cmd="printf${cmd#*&& printf}"                  # only the rule's part (the apt part comes before it)
mkdir -p "$(dirname "$RULE")" "$M/files/etc"
(cd "$M" && PATH="$M/bin:$T/base" bash -c "${cmd//\/etc\/udev/$M/files/etc/udev}") >/dev/null 2>&1
if [ -s "$RULE" ] && grep -qxF 'SUBSYSTEM=="block", ENV{DEVTYPE}=="disk|partition", ENV{ID_PATH}=="*-usb-*", TAG+="uaccess"' "$RULE"; then
    ok "the printed command writes the rule"; else bad "the printed command writes the rule" "$(cat "$RULE" 2>&1)"; fi
rm -f "$RULE"; : > "$M/log"
printf 'dev:100000:65536\n' > "$M/files/etc/subuid"
printf 'dev:100000:65536\n' > "$M/files/etc/subgid"
run --install --with rootless
expect "--install --with rootless succeeds" 0 "Done: all required tools are present"
grep -qE '^apt-get install -y .*podman.*uidmap.*passt' "$M/log" && ok "podman, uidmap and passt installed" || bad "podman, uidmap and passt installed" "$(cat "$M/log")"
grep -q '^sudo tee .*/etc/udev/rules.d/70-emergency-info-usb.rules$' "$M/log" && ok "rule written through sudo" || bad "rule written through sudo" "$(cat "$M/log")"
grep -q '^udevadm trigger --subsystem-match=block --action=change' "$M/log" && ok "rule applied to drives already plugged in" || bad "rule applied to drives already plugged in" "$(cat "$M/log")"
lines="$(grep -cv '^#' "$RULE")"
if [ "$lines" -eq 1 ] && grep -q 'ENV{ID_PATH}=="\*-usb-\*"' "$RULE" && ! grep -qE 'nvme|ata|ID_BUS|GROUP|MODE' "$RULE"; then
    ok "one rule line, USB disks only (no group, no mode)"; else bad "one rule line, USB disks only (no group, no mode)" "$(cat "$RULE")"; fi
printf '%s' "$OUT" | grep -q "subuid range for dev" && printf '%s' "$OUT" | grep -qE "ok +subuid range for dev" \
    && ok "subuid range found" || bad "subuid range found" "$OUT"
: > "$M/log"
run --install --with rootless
expect "second run: nothing to install" 0 "Nothing to install"
[ ! -s "$M/log" ] && ok "second run touches nothing (rule kept as is)" || bad "second run touches nothing (rule kept as is)" "$(cat "$M/log")"
printf '# changed\n' >> "$RULE"
run --with rootless
expect "a changed rule file is reported" 0 "MISSING +USB udev rule"

# ---- every tool the repo's scripts look for is in setup-dev.sh ------------------------------
# Programs the scripts test for (shell: "for tool in ...", need=(...), command -v; Python:
# shutil.which / run([...]) / Popen([...])). phase2/rootfs/ runs on the laptop, not the workstation.

# Ignored: always present on Debian/Ubuntu (bash, coreutils, tar, mount, udev), desktop helpers
# stage.py works without (xdg-*), and kiwix-* which build-mint.sh takes from the Kiwix download.
# systemctl and rfkill are only faked by test_hotspot.sh (they run on the laptop). podman-remote is only in the
# builder image (phase2/builder/Containerfile; fetch.kolibri_podman uses it there), never on the workstation.
IGNORE=" systemctl rfkill podman-remote bash git sha256sum dd od cmp truncate tar chroot mount umount udevadm xdg-open xdg-user-dir kiwix-serve kiwix-manage "
mapfile -t sh_files < <(cd "$REPO" && git ls-files '*.sh' | grep -v '^phase2/rootfs/')
mapfile -t py_files < <(cd "$REPO" && git ls-files '*.py' | grep -v '^phase2/rootfs/')
mapfile -t wanted < <(cd "$REPO" && {
    # Backslash-continued lines are joined first, so a long "for tool in" list is read whole.
    for f in "${sh_files[@]}"; do sed -e ':a' -e '/\\$/N; s/\\\n//; ta' "$f"; done \
        | grep -oE '^\s*for tool in [^;]+' | sed -E 's/.*for tool in //'
    grep -hoE '\bneed\+?=\([^)]*\)' "${sh_files[@]}" | sed -E 's/need\+?=\(//; s/\)//'
    grep -hoE 'command -v [a-z0-9._-]+' "${sh_files[@]}" | sed -E 's/command -v //'
    grep -hoE '(shutil\.which\(|run\(\[|Popen\(\[)"[a-z0-9._-]+"' "${py_files[@]}" | sed -E 's/.*"([^"]+)"/\1/'
} | tr ' ' '\n' | grep -E '^[a-z]' | sort -u)
listed="$(awk 'NR > 1 { print $2 }' "$T/list.txt")"
not_listed=""
for tool in "${wanted[@]}"; do
    case "$IGNORE" in *" $tool "*) continue ;; esac
    printf '%s\n' "$listed" | grep -qxF -- "$tool" || not_listed="$not_listed $tool"
done
if [ "${#wanted[@]}" -gt 20 ] && [ -z "$not_listed" ]; then ok "every tool the scripts check for is in setup-dev.sh (${#wanted[@]} found)"
else bad "every tool the scripts check for is in setup-dev.sh" "not listed:$not_listed (found ${#wanted[@]})"; fi

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
