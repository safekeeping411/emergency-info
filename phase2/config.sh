# shellcheck shell=bash
# Saved build settings for the phase2 scripts (DEV A1 2026-12-10). Sourced by build-mint.sh, write-tail.sh
# and vm-test.sh; not run on its own.
#
# make-stick.py saves the build folder (INFO_PREPPER_ROOT) and the output folder (INFO_PREPPER_OUT) in
# ~/.config/emergency-info/config. These scripts only READ that file, as the last fallback after --root/--out
# and the environment variables; only make-stick.py writes it. content/stage.py (config_file, read_config)
# finds and reads the same file the same way.

# The config file's path: $XDG_CONFIG_HOME first. Under sudo (which drops XDG_CONFIG_HOME and may set HOME to
# /root), the file of the user who ran sudo.
info_prepper_config_file() {
    local base="${XDG_CONFIG_HOME:-}" home="${HOME:-}" user_home=""
    if [ -z "$base" ]; then
        if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then
            user_home=$(getent passwd "$SUDO_USER" | cut -d: -f6) || user_home=""
            [ -z "$user_home" ] || home="$user_home"
        fi
        base="$home/.config"
    fi
    printf '%s/emergency-info/config\n' "$base"
}

# Print the value of KEY from the config file (the last uncommented KEY=VALUE line), or nothing. The file is
# read line by line, never sourced.
info_prepper_config_get() {
    local want="$1" file line key value result=""
    file=$(info_prepper_config_file)
    [ -r "$file" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in *=*) ;; *) continue ;; esac
        key="${line%%=*}"
        key="${key#"${key%%[![:space:]]*}"}"; key="${key%"${key##*[![:space:]]}"}"
        case "$key" in \#*) continue ;; esac
        [ "$key" = "$want" ] || continue
        value="${line#*=}"
        value="${value#"${value%%[![:space:]]*}"}"; value="${value%"${value##*[![:space:]]}"}"
        result="$value"
    done < "$file"
    printf '%s' "$result"
}

# Fill ROOT / OUT_ROOT from the config file where --root/--out and the environment left them empty, and set
# ROOT_SRC / OUT_SRC to the file's path when they came from it.
info_prepper_pick_folders() {
    local file
    file=$(info_prepper_config_file)
    if [ -z "$ROOT" ]; then
        ROOT=$(info_prepper_config_get INFO_PREPPER_ROOT)
        [ -z "$ROOT" ] || ROOT_SRC="$file"
    fi
    if [ -z "$OUT_ROOT" ]; then
        OUT_ROOT=$(info_prepper_config_get INFO_PREPPER_OUT)
        [ -z "$OUT_ROOT" ] || OUT_SRC="$file"
    fi
}

# Say which folders are in use and where each came from (on stderr, as make-stick.py words it).
info_prepper_say_folders() {
    printf 'Build folder in use (INFO_PREPPER_ROOT): %s   (from %s)\n' "$ROOT" "$ROOT_SRC" >&2
    printf 'Output folder in use (INFO_PREPPER_OUT): %s   (from %s)\n' "$OUT_ROOT" "$OUT_SRC" >&2
}
