#!/usr/bin/env bash
# test-container.sh: try the laptop's software (Phase 2) in a Podman container, without a USB or reboot.
#
# Builds an image from phase2/container/Containerfile with the laptop's own files (phase2/rootfs/) and
# Kiwix tools (the version pinned in phase2/build-mint.sh), mounts a content folder READ-ONLY at
# /srv/info as the laptop mounts info_partition, and runs the page builder, kiwix-serve and nginx.
# Open the printed address in a browser. Works rootless (as your own user). See phase2/container/README.md.
#
# Not tested here: booting, partitions, the desktop, Firefox autostart, the hotspot (phase2/vm-test.sh).

set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
IMAGE=localhost/emergency-info-test
NAME=emergency-info-test
PORT=8088
CONTENT=""
WORK="${XDG_CACHE_HOME:-$HOME/.cache}/emergency-info-test"
HOTSPOT=0
ACTION=run
PODMAN="${PODMAN:-podman}"

usage() {
    cat <<EOF
Usage: phase2/test-container.sh [options]

Builds the test image (quick after the first time), then starts the container and prints the address
to open. With no --content it uses a small made-up sample, written fresh to --work on every run.

Options:
  --content DIR   Content folder to serve, read-only: a staging folder such as
                  <root>/staging/usb128/info_partition (its downloads/ links are followed), or a
                  mounted drive such as /media/<user>/EMERGENCY. Default: the sample.
  --port N        Port on this computer (127.0.0.1 only). Default: $PORT.
  --hotspot       Show the phone strip and phone card, as when the Phase 3 hotspot runs.
  --work DIR      Where the sample content and the Kiwix tools download go. Default: $WORK.
  --check         Start, test every page type with curl, print PASS or FAIL, stop. Exit 1 on failure.
  --stop          Stop the container.
  --build-only    Build the image and the sample, start nothing.
  -h, --help      This help.

Logs: podman logs -f $NAME
EOF
}

die() { echo "test-container.sh: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --content) CONTENT="${2:?--content needs a folder}"; shift 2 ;;
        --port) PORT="${2:?--port needs a number}"; shift 2 ;;
        --work) WORK="${2:?--work needs a folder}"; shift 2 ;;
        --hotspot) HOTSPOT=1; shift ;;
        --check) ACTION=check; shift ;;
        --stop) ACTION=stop; shift ;;
        --build-only) ACTION=build; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown option: $1" ;;
    esac
done

case "$PORT" in
    ''|*[!0-9]*) die "--port must be a number, not '$PORT'" ;;
esac
[ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "--port must be 1 to 65535"
if [ -n "$CONTENT" ]; then
    [ -d "$CONTENT" ] || die "content folder not found: $CONTENT"
    CONTENT=$(cd "$CONTENT" && pwd)
fi
# The sample is rewritten on every run: only ever delete a folder this script made (make_sample.py
# leaves a marker file in it).
SAMPLE="$WORK/sample"
if [ -z "$CONTENT" ] && [ "$ACTION" != stop ] && [ -d "$SAMPLE" ] && [ -n "$(ls -A "$SAMPLE")" ] \
    && [ ! -f "$SAMPLE/.emergency-info-sample" ]; then
    die "$SAMPLE is not a sample folder made by this script; not deleting it. Choose another --work."
fi
command -v "$PODMAN" >/dev/null || die "podman not found. Install it with: sudo apt install podman"

if [ "$ACTION" = stop ]; then
    "$PODMAN" rm -f -t 5 "$NAME" >/dev/null 2>&1 && echo "Stopped $NAME." || echo "$NAME was not running."
    exit 0
fi

# ---- image -------------------------------------------------------------------------------------

# The Kiwix version and its SHA-256 come from build-mint.sh, so the container and the laptop match.
kiwix_setting() {
    sed -n "s/^$1=\"\(.*\)\"$/\1/p" "$REPO/phase2/build-mint.sh" | head -n1
}
KIWIX_VERSION=$(kiwix_setting KIWIX_VERSION)
KIWIX_SHA256=$(kiwix_setting KIWIX_PINNED_SHA256)
[ -n "$KIWIX_VERSION" ] && [ -n "$KIWIX_SHA256" ] || die "no KIWIX_VERSION / KIWIX_PINNED_SHA256 in phase2/build-mint.sh"
KIWIX_URL="https://download.kiwix.org/release/kiwix-tools/kiwix-tools_linux-x86_64-${KIWIX_VERSION}.tar.gz"

# Built every run: podman reuses its cached layers, so this takes seconds unless phase2/rootfs/ or
# phase2/container/ changed, and the container always runs the files in this checkout.
KIWIX_DIR="$WORK/kiwix"
KIWIX_TAR=$(basename "$KIWIX_URL")
mkdir -p "$KIWIX_DIR"
if [ ! -f "$KIWIX_DIR/$KIWIX_TAR" ]; then
    echo "Downloading $KIWIX_URL..."
    curl -fsSL --retry 3 -o "$KIWIX_DIR/$KIWIX_TAR.part" "$KIWIX_URL"
    mv "$KIWIX_DIR/$KIWIX_TAR.part" "$KIWIX_DIR/$KIWIX_TAR"
fi
echo "$KIWIX_SHA256  $KIWIX_DIR/$KIWIX_TAR" | sha256sum -c --quiet - \
    || { rm -f "$KIWIX_DIR/$KIWIX_TAR"; die "wrong SHA-256 for $KIWIX_TAR (deleted; run again)"; }
echo "Building the test image $IMAGE (Ubuntu 24.04, nginx, kiwix-tools $KIWIX_VERSION)..."
"$PODMAN" build -t "$IMAGE" -f "$REPO/phase2/container/Containerfile" \
    --build-context "kiwix=$KIWIX_DIR" \
    --build-arg "KIWIX_TAR=$KIWIX_TAR" --build-arg "KIWIX_SHA256=$KIWIX_SHA256" "$REPO"

# ---- content -----------------------------------------------------------------------------------

mounts=()
USER_CONTENT=$CONTENT
if [ -z "$CONTENT" ]; then
    CONTENT="$SAMPLE"
    # Written fresh every run (a second or two), so it always matches make_sample.py.
    echo "Writing the sample content into $CONTENT..."
    rm -rf "$CONTENT"
    mkdir -p "$CONTENT"
    # --userns=keep-id: files come out owned by you, not by a container user id.
    "$PODMAN" run --rm --userns=keep-id -v "$CONTENT:/out" "$IMAGE" sample /out
else
    # A staging folder holds relative links up to <root>/downloads/. Mounted at /srv/info, those links
    # climb to / and then into downloads/, so mount the store at /downloads too.
    if [ -d "$CONTENT/../../../downloads" ] && [ "$(basename "$(dirname "$(dirname "$CONTENT")")")" = staging ]; then
        mounts+=(-v "$(cd "$CONTENT/../../../downloads" && pwd):/downloads:ro")
    fi
fi
mounts+=(-v "$CONTENT:/srv/info:ro")

[ "$ACTION" = build ] && { echo "Image and content ready."; exit 0; }

# ---- run ---------------------------------------------------------------------------------------

"$PODMAN" rm -f -t 5 "$NAME" >/dev/null 2>&1 || true
"$PODMAN" run -d --rm --name "$NAME" -p "127.0.0.1:$PORT:80" -e "HOTSPOT=$HOTSPOT" \
    "${mounts[@]}" "$IMAGE" serve >/dev/null

URL="http://127.0.0.1:$PORT/"
for _ in $(seq 60); do
    curl -fs -o /dev/null "$URL" && break
    if ! "$PODMAN" container exists "$NAME"; then
        die "the container stopped. See the messages above, or run it again and check: podman logs $NAME"
    fi
    sleep 0.5
done
curl -fs -o /dev/null "$URL" || { "$PODMAN" logs "$NAME" >&2 || true; die "no answer from $URL"; }

if [ "$ACTION" = run ]; then
    echo
    echo "Ready. Open $URL in a browser."
    echo "Content (read-only): $CONTENT"
    echo "Logs: podman logs -f $NAME    Stop: phase2/test-container.sh --stop"
    exit 0
fi

# ---- check -------------------------------------------------------------------------------------

fails=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; fails=$((fails + 1)); }
# expect DESCRIPTION URL-PATH PATTERN [curl options]: the page answers and contains PATTERN.
expect() {
    local what=$1 path=$2 pattern=$3 body
    shift 3
    if body=$(curl -fsS "$@" "http://127.0.0.1:$PORT$path" 2>&1) && grep -q -- "$pattern" <<<"$body"; then
        pass "$what"
    else
        fail "$what ($path)"
    fi
}

expect "home page" / "Emergency Info"
# Every link on the home page (tiles open a topic page or the topic's one item) must answer.
while read -r link; do
    code=$(curl -s -L -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT$link")
    if [ "$code" = 200 ]; then pass "home page link $link"; else fail "home page link $link gave $code"; fi
done < <(curl -fsS "$URL" | grep -o 'href="/[^"]*"' | sed 's/^href="//; s/"$//' | sort -u)
expect "topic page: medical" /medical.html "Back to home"
expect "Kids page" /kids.html "Back to home"
expect "Browse Wikisource page" /wikisource.html "Back to home"
expect "PDF shelf" /pdfs.html ".pdf"
pdf_path=$(curl -fsS "$URL"pdfs.html | grep -o 'href="/files/[^"]*\.pdf"' | head -n1 | sed 's/^href="//; s/"$//')
if [ -n "$pdf_path" ]; then
    code=$(curl -s -o /dev/null -w '%{http_code}' -r 0-99 "http://127.0.0.1:$PORT$pdf_path")
    if [ "$code" = 206 ]; then pass "PDF with HTTP Range (206): $pdf_path"; else fail "PDF Range request gave $code: $pdf_path"; fi
else
    fail "no PDF link on the PDF shelf"
fi
expect "content folder listing" /files/ "01-medical"
# Phones: the PDF reader page, PDF.js behind it, and the Save links (download, not shown).
expect "phone PDF reader page" /pdf.html 'id="pages"'
expect "phone PDF reader script" /pdf-viewer.js "pdfjsLib"
expect "PDF.js (libjs-pdf) at /pdfjs/" /pdfjs/build/pdf.js "pdfjsLib"
if [ -n "$pdf_path" ]; then
    if curl -fsSI "http://127.0.0.1:$PORT$pdf_path?download=1" | grep -qi '^content-disposition: attachment'; then
        pass "Save link downloads the PDF"
    else
        fail "Save link: no Content-Disposition: attachment ($pdf_path?download=1)"
    fi
fi
# Kiwix: every book on the topic pages opens, and full-text search finds words inside the books.
books=$(for page in medical maps repair food wikipedia; do curl -fsS "$URL$page.html" 2>/dev/null; done; curl -fsS "$URL")
books=$(grep -o 'href="/kiwix/viewer#[^"]*"' <<<"$books" | sed 's/^href="\/kiwix\/viewer#//; s/"$//' | sort -u || true)
if [ -n "$books" ]; then
    for book in $books; do
        expect "Kiwix book opens: $book" "/kiwix/content/$book/" "<title>" -L
    done
    if [ -z "$USER_CONTENT" ]; then
        expect "Kiwix full-text search (sample word 'wound')" \
            "/kiwix/search?books.name=sample_medicine_2026-12&pattern=wound" "Bleeding" -L
    fi
else
    echo "SKIP  Kiwix (no ZIM file in the content)"
fi
# Street map page (content/map-viewer/, 02-maps/viewer/ on the drive): page, list of map files, HTTP Range
# on a .pmtiles file (the page reads the maps in pieces) and the place-name search files.
if curl -fsS -o /dev/null "http://127.0.0.1:$PORT/files/02-maps/viewer/index.html"; then
    expect "street map page" /files/02-maps/viewer/index.html 'id="map"'
    expect "street map: list of map files" /files/02-maps/viewer/maps.json '.pmtiles'
    map_path=$(curl -fsS "http://127.0.0.1:$PORT/files/02-maps/viewer/maps.json" | grep -o '"\.\./[^"]*\.pmtiles"' | head -n1 | tr -d '"')
    map_path=/files/02-maps/${map_path#../}
    got=$(curl -s -r 0-6 "http://127.0.0.1:$PORT$map_path" -w ' %{http_code}')
    if [ "$got" = "PMTiles 206" ]; then pass "street map file with HTTP Range (206): $map_path"; else fail "street map Range request gave '$got': $map_path"; fi
    expect "street map: place-name search index" /files/02-maps/search/index.json '"shards"'
    if [ -z "$USER_CONTENT" ]; then
        code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/files/02-maps/search/k-hospital.tsv.gz")
        if [ "$code" = 200 ]; then pass "street map: nearest-hospital file"; else fail "street map: k-hospital.tsv.gz gave $code"; fi
    fi
    if ! curl -fsS "$URL" | grep -q 'class="mapbutton"'; then fail "no street map button on the home page"; fi
else
    echo "SKIP  street map page (not in the content)"
fi
# Whole-drive search: the page and its script are served; the grouped results are filled in by
# search.js in the browser (one kiwix-serve request per topic, as below).
expect "search page" /search.html 'id="books"'
expect "search script" /search.js "books.name="
if [ -n "$books" ] && ! grep -q 'class="search"' <(curl -fsS "$URL"); then
    fail "no search box on the home page"
fi
if [ -z "$USER_CONTENT" ] && [ -n "$books" ]; then
    expect "search across a topic's books, XML (Medical: book + PDF text)" \
        "/kiwix/search?format=xml&pageLength=5&books.name=pdf-text-medical&books.name=sample_medicine_2026-12&pattern=wound" \
        "pdf-text-medical/d0001-p0001.html" -L
    expect "PDF text page links to the PDF at its page" \
        "/kiwix/content/pdf-text-medical/d0001-p0001.html" "/files/01-medical/hesperian/sample-where-there-is-no-doctor.pdf#page=1" -L
fi
if [ "$HOTSPOT" = 1 ]; then
    expect "phone card" /phone.html "WiFi"
    # The hotspot's nginx server (hotspot.sh render, on 127.0.0.2 in the container): asked by its name it
    # serves the home page; any other name is sent to the home page. Asked from inside the container.
    hotspot_get() {
        "$PODMAN" exec "$NAME" python3 -c '
import http.client, sys
c = http.client.HTTPConnection("127.0.0.2", 80, timeout=5)
c.request("GET", sys.argv[2], headers={"Host": sys.argv[1], "Accept": sys.argv[3]})
r = c.getresponse()
print(r.status, r.getheader("Location") or "", "Emergency Info" in r.read().decode("utf-8", "replace"))
' "$1" "$2" "${3:-*/*}" 2>/dev/null
    }
    got=$(hotspot_get info.lan /)
    if [ "$got" = "200  True" ]; then pass "hotspot: http://info.lan/ is the home page"; else fail "hotspot: info.lan gave '$got'"; fi
    got=$(hotspot_get connectivitycheck.gstatic.com /generate_204)
    if [ "$got" = "302 http://info.lan/ False" ]; then pass "hotspot: any other web address leads to the home page"; else fail "hotspot: other address gave '$got'"; fi
    # A phone opening a PDF (a page load: "Accept: text/html,...") gets the reader page; the reader's own
    # request ("Accept: */*") gets the PDF.
    if [ -n "$pdf_path" ]; then
        got=$(hotspot_get info.lan "$pdf_path" "text/html,application/xhtml+xml,*/*;q=0.8")
        if [ "$got" = "302 http://info.lan/pdf.html?file=$pdf_path False" ]; then
            pass "hotspot: a phone opening a PDF gets the reader page"
        else
            fail "hotspot: PDF page load gave '$got'"
        fi
        got=$(hotspot_get info.lan "$pdf_path")
        if [ "$got" = "200  False" ]; then pass "hotspot: the reader gets the PDF itself"; else fail "hotspot: reader's PDF request gave '$got'"; fi
    fi
    got=$("$PODMAN" exec "$NAME" python3 -c '
import http.client
c = http.client.HTTPConnection("127.0.0.2", 80, timeout=5)
c.request("POST", "/files/", body="x", headers={"Host": "info.lan"})
print(c.getresponse().status)' 2>/dev/null)
    if [ "$got" = 403 ]; then pass "hotspot: read-only (POST refused with 403)"; else fail "hotspot: POST gave '$got'"; fi
fi

"$PODMAN" rm -f -t 5 "$NAME" >/dev/null 2>&1 || true
if [ "$fails" -gt 0 ]; then
    echo "$fails check(s) failed."
    exit 1
fi
echo "All checks passed."
