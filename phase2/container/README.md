# Test the laptop software in a Podman container

Try the home page, topic pages, PDF shelf and Kiwix books on your workstation in a few seconds, without
copying to a USB stick and rebooting a laptop. The container runs the same files the laptop runs after
boot ([phase2/rootfs/](../rootfs/)) with the same Kiwix tools version (pinned in
[build-mint.sh](../build-mint.sh)), on Ubuntu 24.04, which Linux Mint 22.3 is built on.

## One-time setup

```
sudo apt install podman curl
```

It runs as your own user (rootless); no `sudo` is needed after that. **[GUESS: rootless was not tried in
the cloud session, whose sandbox has no network device for rootless containers; it ran there as root.]**

## Use it

From the repo root:

```
phase2/test-container.sh                 # sample content; open http://127.0.0.1:8088/
phase2/test-container.sh --hotspot       # also show the phone strip and phone card (Phase 3 look)
phase2/test-container.sh --content ~/prep/staging/usb128/info_partition   # your real staging folder
phase2/test-container.sh --content /media/$USER/EMERGENCY                  # a finished drive
phase2/test-container.sh --check         # start, test every page type, print PASS/FAIL, stop
phase2/test-container.sh --stop
podman logs -f emergency-info-test         # page builder, kiwix-serve and nginx messages
```

The first run downloads the Ubuntu base image, a few Ubuntu packages and the Kiwix tools (once, checked
against the pinned SHA-256, kept in `~/.cache/emergency-info-test/kiwix/`). Later runs rebuild the image
from cache in seconds, so edits to `phase2/rootfs/` show up on the next run.

- **Sample content** is made up (a few one-page PDFs and three tiny ZIM files that say "Sample"), written
  fresh to `~/.cache/emergency-info-test/sample/` on every run by [make_sample.py](make_sample.py). Nothing
  is downloaded for it. It has the drive's folder layout and is picked to show every tile type: a topic
  page (medical, repair, food, and maps with the street map page), and a tile that opens its one book
  in Kiwix (Wikipedia). The street map sample is two made-up map files of an invented town, "Sampleton",
  with its place-name search; the map libraries are not in the sample, so the map page loads but draws
  no map there (try `--content` with a staged folder for that).
- **Your own content** is mounted read-only, as the laptop mounts `info_partition`. A staging folder's
  links into `<root>/downloads/` are followed (the script also mounts `downloads/` read-only).
- The address is `127.0.0.1` only, so nobody else on your network can reach it. `--port N` changes the
  port.

## What it tests, and what it does not

| Tested in the container | Only on a real laptop or in the VM test ([vm-test.sh](../vm-test.sh)) |
|---|---|
| Page builder: home page, topic pages, PDF shelf, search page, phone card | Booting (UEFI, GRUB), the tail partitions |
| kiwix-serve: library, books, full-text search | Mounting `info_partition` by its partition name |
| nginx: `/files/`, HTTP Range (PDFs, maps), `/kiwix/` proxy | Desktop, autologin, icons, Firefox opening by itself |
| Read-only content mount | WiFi hotspot hardware (Phase 3): NetworkManager, dnsmasq, firewall |
| Hotspot nginx server (`--hotspot`, on 127.0.0.2) | Phones joining the hotspot |

`--check` tests: the home page and every link on it, the medical topic page, the PDF shelf, a PDF Range
request (HTTP 206), the content folder listing, the phone PDF reader (`/pdf.html`, its script, PDF.js at
`/pdfjs/`) and a Save link (download header), every Kiwix book, Kiwix full-text search (sample only),
the search page and script, a grouped topic search across a book and a PDF text ZIM (sample only), and
with `--hotspot` the phone card and the hotspot's nginx server (`info.lan` serves the home page, any other
address is sent there, a phone opening a PDF gets the reader page while the reader gets the file, POST is
refused). The sample has PDF text ZIMs for medical and repair. The grouped
results themselves are drawn by `search.js` in a browser; open `/search.html?q=wound` to see them.

## Files

| File | What it is |
|---|---|
| [../test-container.sh](../test-container.sh) | The one command: builds the image, writes the sample, runs and checks. |
| [Containerfile](Containerfile) | The image: Ubuntu 24.04, nginx, Python, Kiwix tools, the laptop's files. Its only change from the laptop: nginx listens on all container addresses instead of 127.0.0.1, so podman can publish the port. |
| [entrypoint.sh](entrypoint.sh) | Runs what the laptop's boot services run: `start.sh` (pages), `kiwix-start.sh`, nginx. |
| [make_sample.py](make_sample.py) | Writes the sample content. |

Tests: [tests/test_make_sample.py](../../tests/test_make_sample.py) (offline) and
[tests/test_podman_container.sh](../../tests/test_podman_container.sh) (offline with a fake podman;
`INFO_PREPPER_PODMAN_TEST=1` also builds and checks the real container).
