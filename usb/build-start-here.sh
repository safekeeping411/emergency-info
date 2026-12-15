#!/usr/bin/env bash
# Build START-HERE.pdf from usb/start-here/START-HERE.md.
#
# Needs pandoc and WeasyPrint (Debian 12+ / Ubuntu 22.04+):
#   sudo apt install pandoc weasyprint fonts-dejavu-core
#
# Usage:
#   usb/build-start-here.sh            # writes usb/start-here/START-HERE.pdf
#   usb/build-start-here.sh OUT.pdf    # writes somewhere else
#
# The built PDF is committed to the repo, so you only need this after editing
# the Markdown or the CSS. Copy the PDF to the top of the staging folder.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
src_dir="$here/start-here"
src="$src_dir/START-HERE.md"
css="$src_dir/style.css"
out="${1:-$src_dir/START-HERE.pdf}"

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
  --css "$css" --embed-resources --output "$tmp/START-HERE.html"
weasyprint --quiet "$tmp/START-HERE.html" "$out"

echo "Wrote $out"
if command -v pdfinfo >/dev/null 2>&1; then
  pages="$(pdfinfo "$out" | awk '/^Pages:/ {print $2}')"
  echo "Pages: $pages (target: 3 = two pages of guide + one notes page)"
fi
