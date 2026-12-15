#!/usr/bin/env bash
# Builds the builder image for the rootless make-stick run (docs/rootless-build.md), as you, with podman.
#
#   bash phase2/builder/build.sh            build it unless an image with the same inputs exists; prints its name
#   bash phase2/builder/build.sh --tag      print the image name only (builds nothing)
#   bash phase2/builder/build.sh --rebuild  build it again even if it exists (to pick up Debian updates)
#
# The name is emergency-info-builder:<12 hex>, a hash of the Containerfile, the exFAT patch and
# requirements.txt: change any of them and the next run builds a new image; nothing else rebuilds it.
# Only those three files are sent to podman (a small temporary build folder), not the repo.
#
# INFO_PREPPER_BUILD_CA=FILE (only behind a TLS-inspecting proxy): trust FILE for the build's downloads.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../.." && pwd)
PODMAN=${PODMAN:-podman}
INPUTS=(phase2/builder/Containerfile phase2/builder/exfat-fuse.patch requirements.txt)

usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; }

mode=build
while [ $# -gt 0 ]; do
    case "$1" in
        --tag) mode=tag ;;
        --rebuild) mode=rebuild ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
done

hash=$(cd "$repo" && sha256sum "${INPUTS[@]}" | sha256sum | cut -c1-12)
image="localhost/emergency-info-builder:$hash"

if [ "$mode" = tag ]; then
    echo "$image"
    exit 0
fi

if ! command -v "$PODMAN" >/dev/null 2>&1; then
    echo "podman is not installed. Install it once with: bash setup-dev.sh --install" >&2
    exit 1
fi

if [ "$mode" = build ] && "$PODMAN" image exists "$image"; then
    echo "$image"
    exit 0
fi

ctx=$(mktemp -d "${TMPDIR:-/tmp}/emergency-info-builder.XXXXXX")
trap 'rm -rf "$ctx"' EXIT
for f in "${INPUTS[@]}"; do
    mkdir -p "$ctx/$(dirname "$f")"
    cp "$repo/$f" "$ctx/$f"
done

extra=()
if [ -n "${INFO_PREPPER_BUILD_CA:-}" ]; then
    [ -r "$INFO_PREPPER_BUILD_CA" ] || { echo "INFO_PREPPER_BUILD_CA: cannot read $INFO_PREPPER_BUILD_CA" >&2; exit 1; }
    extra=(-v "$(readlink -f -- "$INFO_PREPPER_BUILD_CA"):/run/build-ca.crt:ro"
           --build-arg CURL_CA_BUNDLE=/run/build-ca.crt --build-arg PIP_CERT=/run/build-ca.crt)
fi

echo "Building the builder image $image (a few minutes, once; later runs reuse it) ..." >&2
"$PODMAN" build --pull=missing "${extra[@]}" -f "$ctx/phase2/builder/Containerfile" -t "$image" "$ctx" >&2
echo "$image"
