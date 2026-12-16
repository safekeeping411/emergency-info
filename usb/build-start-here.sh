#!/usr/bin/env bash
# Build START-HERE.pdf from usb/start-here/START-HERE.md.
#
# Needs pandoc and WeasyPrint (Debian 12+ / Ubuntu 22.04+):
#   sudo apt install pandoc weasyprint fonts-dejavu-core
#
# Usage:
#   usb/build-start-here.sh            # writes usb/start-here/START-HERE.pdf
#   usb/build-start-here.sh OUT.pdf    # writes somewhere else
#   usb/build-start-here.sh --check    # CI: fails if START-HERE.pdf is out of date
#
# The built PDF is committed to the repo, so you only need this after editing
# the Markdown or the CSS. Copy the PDF to the top of the staging folder.
#
# Like PROFILES.pdf (usb/build_profiles.py), the PDF carries the sha256 of the
# Markdown and the CSS it was built from in its Keywords field, because two
# WeasyPrint runs never give the same bytes. --check needs only pdfinfo
# (poppler-utils) and sha256sum.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
src_dir="$here/start-here"
src="$src_dir/START-HERE.md"
css="$src_dir/style.css"
pdf="$src_dir/START-HERE.pdf"
stamp_prefix="source-sha256-"

# Same hash as build_profiles.source_hash: sha256 of Markdown, a NUL byte, CSS.
source_hash() {
  { cat "$src"; printf '\0'; cat "$css"; } | sha256sum | cut -d' ' -f1
}

if [ "${1:-}" = "--check" ]; then
  if ! command -v pdfinfo >/dev/null 2>&1; then
    echo "pdfinfo is missing: sudo apt install poppler-utils" >&2
    exit 1
  fi
  want="$(source_hash)"
  have=""
  if [ -f "$pdf" ]; then
    have="$(pdfinfo "$pdf" 2>/dev/null | grep -o "${stamp_prefix}[0-9a-f]\{64\}" | head -n 1 || true)"
    have="${have#"$stamp_prefix"}"
  fi
  if [ "$have" != "$want" ]; then
    echo "OUT OF DATE: usb/start-here/START-HERE.pdf was not built from the current START-HERE.md and style.css" >&2
    echo "Run: bash usb/build-start-here.sh (needs pandoc and weasyprint) and commit usb/start-here/START-HERE.pdf." >&2
    exit 1
  fi
  echo "OK: usb/start-here/START-HERE.pdf matches START-HERE.md and style.css."
  exit 0
fi

case "${1:-}" in
  -*) echo "Unknown option: $1 (usage: build-start-here.sh [--check | OUT.pdf])" >&2; exit 2 ;;
esac
out="${1:-$pdf}"

missing=()
for tool in pandoc weasyprint; do
  command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Missing: ${missing[*]}" >&2
  echo "Install with: sudo apt install pandoc weasyprint fonts-dejavu-core" >&2
  exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Markdown -> one standalone HTML file -> PDF.
pandoc "$src" --from markdown --to html5 --standalone \
  --css "$css" --embed-resources --metadata "keywords=${stamp_prefix}$(source_hash)" \
  --output "$tmp/START-HERE.html"
weasyprint --quiet "$tmp/START-HERE.html" "$out"

echo "Wrote $out"
if command -v pdfinfo >/dev/null 2>&1; then
  pages="$(pdfinfo "$out" | awk '/^Pages:/ {print $2}')"
  echo "Pages: $pages (target: 3 = two pages of guide + one notes page)"
fi
