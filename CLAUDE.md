# CLAUDE.md

Guidance for Claude Code when working in this repository (cloud project threads and the developer's local Claude Code).
Read [README.md](README.md) first for the overview and file layout; this file covers
what you need to know to *change* things safely.
The developer shall be addressed as "The-Developer".

Items marked **[GUESS]** are not confirmed by The-Developer.

## Project Overview

emergency-info builds a self-contained USB drive that gives one household access to
important information during a disaster when there is no Internet. It is for that single household
only, not neighbors or a wider group, and must be turnkey for non-technical people: the only assumption
is that they can boot a laptop from a USB. Content priority, highest first: medical, maps, repair, food,
Wikipedia.

Three phases:

1. **Storage USB** (being built): an exFAT partition with all content, readable on Windows, Mac, Linux.
2. **Bootable USB** (built; first real laptop boot 2026-12-06): a small Linux system in the drive's tail (32 GB; 8 GB on a 64 GB drive, 64 GB on 512 GB and up) that boots Intel/AMD
   (x86-64, UEFI with Secure Boot off, or legacy BIOS since 2026-12-06) laptops into a browser home page. Saves nothing between boots.
3. **WiFi server USB** (not built): the booted laptop also runs an open (no password), read-only hotspot
   so phones reach the same home page; the screen shows an instruction card for connecting a phone.

Design: [PLAN.md](PLAN.md). Every decision, with date, reason and PR: [DECISIONS.md](DECISIONS.md). Deferred work: [TODO.md](TODO.md).
[Reference.md](Reference.md) (Raspberry Pi / Internet-in-a-Box notes) is reference only, not the target.

## Repo layout

| Path | What it is |
|---|---|
| `PLAN.md`, `TODO.md`, `README.md` | Plan, running TODO list, builder-facing readme. |
| `DECISIONS.md` | Every decision The-Developer made, by area, with date, reason, rejected options and PR. |
| `content/manifest.yaml` | Every content item, with profiles `usb64`, `usb128`, `usb256`, `usb512` and `usb1tb`. Field docs in `content/README.md`. |
| `content/totals.py` | Validates the manifest and prints size totals per profile, PDF text ZIMs included (estimated, or real with `--root`). |
| `content/stage.py` | Downloads content once into a shared store and builds per-profile staging folders of symlinks; writes `CHECKSUMS.sha256`; `check` (tests every link and printed page, writes a report; downloads nothing; `plan`, `download` (look-ups and files) and `check` run `--jobs` at once, default all cores, capped per site (a split download has its site to itself) and per Chrome copy by `fetch.LIMITS`), `manual`/`guide` (hand steps, pickup from ~/Downloads), `index` (PDF text ZIMs per category, via `content/pdf_index.py`), `cleanup`, `migrate`; `link` writes each topic's `titles.json` (PDF names from link texts kept in store.json `labels`, page order `n`) and first-page pictures in `<topic>/covers/` (DEV A1 2026-12-19). |
| `content/drug_reference.py`, `content/drug-pages/`, `tests/test_drug_reference.py` | FDA medicine labels ZIM (item `med-fda-drug-labels`): reads the openFDA parts as a stream, one page per ingredient, situation pages with home measures and herbs, "Compare two medicines" and "Check medicines together" pages (script `drug-pages/medtools.js`, reads the medicine pages in hidden frames); built by the `openfda` fetch kind. Tests use made-up labels; Node runs `medtools.js` where installed. |
| `content/kolibri_zim.py`, `content/kolibri2zim_pruned.py`, `tests/test_kolibri_zim.py` | Khan Academy household pick on usb512 (DEV A1 2026-12-10, fetch kind `kolibri`): prunes a Kolibri channel database to the `keep` topics, then kolibri2zim 1.2.1 runs in its podman image pinned by digest (`fetch.KOLIBRI_IMAGE`) through the wrapper (our database, and a lock: kolibri2zim's shared sqlite connection crashed 1 in 3 runs). Tests use a made-up channel and a fake podman. Research: `docs/khan-trim.md`. |
| `content/fetch.py`, `content/regions/` | Scripted fetchers for `latest_rule: {type: fetch}` items (get, page, print, crawl, npm, zip, usgs, pmtiles, organicmaps, openfda, kolibri, openaddresses, wikisource) and the GeoJSON regions they use (also the street-search regions, manifest `street_search` per profile). |
| `content/progress_log.py` | Detailed progress log (DEV A1 2026-12-14): `make-stick.py` sets `INFO_PREPPER_PROGRESS_LOG` to `<root>/work/make-stick/progress.log` (each run appended under a header, for `tail -f`); `log()` appends time-stamped lines, `Heartbeat` writes a "still running" report every 30 s; `stage.py` downloads and `index` write there too. Writes nothing when the variable is unset. Tests: `ProgressLog` in `tests/test_make_stick.py`, `test_stage.py`. |
| `content/map-viewer/`, `content/map_search.py`, `content/map_sample.py` | Street map page (MapLibre, copied to `02-maps/viewer/` by `stage.py link` with `maps.json`; its top bar and colours come from `/map-bar.js` and `/pages.css`, written by `build_pages.py` at every boot); place-name search files read from the .pmtiles files by `stage.py index` (`02-maps/search/`; rows carry a state from `content/regions/states.geojson`, so the page takes addresses like "Main St, Moorestown, NJ"; Portugal is in it as `PT`, with "Rua Augusta 12, Lisboa" addresses and English town names, DEV A1 2026-12-16; `map_page: jump:` gives the "US" / "Portugal" buttons); made-up "Sampleton" map files for tests and the container. Tests: `tests/test_map_search.py`, `tests/test_map_viewer.py` (Node runs `search.js` where installed), `tests/range_server.py` (Range-capable test server). |
| `content/address_index.py`, `tests/test_address_index.py` | House numbers (DEV A1 2026-12-13; item `map-house-numbers`, NJ PA NY ME, plus CT DE MD MA NH VT since 2026-12-15 and Portugal (`pt/countrywide`, state `PT`, `clean_street_pt`) since 2026-12-16, usb128 and up): the `openaddresses` fetch kind downloads OpenAddresses files into `work/openaddresses/` and this builds `02-maps/house-numbers/` (`addresses.pmtiles` zoom 16, drawn from zoom 17; `a-<state>-<letters>.tsv.gz` lookup files read by search.js `houseSearch`); `map_search.map_files` skips that folder and `stage.py link` writes its index into `maps.json` (`addresses`). Big PMTiles files use `map_search.PMTilesWriter` (leaf directories). Tests use made-up addresses (`map_sample.write_sample_addresses`). |
| `content/wikisource_browse.py`, `phase2/rootfs/usr/local/lib/emergency-info/wikisource.js`, `tests/test_wikisource_browse.py` | Browse Wikisource (item `wiki-wikisource-browse`, every profile, 2026-12-16): the `wikisource` fetch kind reads the "Explore Wikisource" category trees from the Wikimedia SQL dumps (DEV 2026-12-16; cached in `work/wikisource-dumps/`, rebuilt after 30 days; the MediaWiki API crawl is the fallback) into `05-wikipedia/wikisource-browse/categories.json.gz`; `stage.py index` step 3 keeps what is in the profile's Wikisource ZIM (`zimdump list`) in `browse.json` plus 64 `browse-NN.json` files; `build_pages.py` writes `wikisource.html` (row under Wikisource on the Wikipedia page). Tests use fake dumps, a fake API, a small real ZIM (zim-tools) and Node for the script. |
| `make-stick.py`, `tests/test_make_stick.py` | One command for the whole build (DEV A1-A8 2026-12-07), 11 steps: asks every question first (download y/n, drive, sudo password once; ticket renewed with `sudo -n -v`, `sudo -k` at the end; nothing as root before step 5; DEV A1 2026-12-11), then runs `setup-dev.sh`, `stage.py` (link, index; no full `verify` since 2026-12-11), `build-mint.sh` (in the background during steps 6-7 with `sudo -n`, log `<out>/work/make-stick/build-mint.log`, step 8 waits); then (DEV A1 2026-12-11) a sparse drive image of the picked drive's exact size (`<out>/images/<profile>-<bytes>.img`, kept per profile and size so repeat runs copy only changes; `--fresh-image` starts over) gets `make-usb.sh`, rsync, `write-tail.sh` and `self_test.py` on a loop device, then `usb/write_image.py` writes it to the drive and `self_test.py --quick` + `write-tail.sh --check` check the drive; progress in `<root>/work/make-stick/state.json`; `--dry-run`, `--practice` (steps 1-9 on `practice-<profile>.img`; `--size /dev/sdX|BYTES` makes it a stick's exact size, and a real run on that stick then writes it, DEV 2026-12-15), `--practice --boot` (then `vm-test.sh --image --interactive` on it); `--out DIR` / `INFO_PREPPER_OUT` (saved in the config) puts `phase2/{out,work,layers,vm}` and the images in another folder, downloads and staging stay in `--root`. Tests use a fake runner; root tests run a real `--practice` flow and the real-drive flow on a loop "drive" (`INFO_PREPPER_TEST_LOOP_DRIVE`, tests only) with a fake build. |
| `make-stick.py --update`, `stage.py download --refresh`, `docs/update-stick.md` | Updating a finished stick (DEV 2026-12-23): `--update` (class methods from `mount_stick` to `update_flow`, 7 steps of its own) compares the stick's `CHECKSUMS.sha256` with staging's (never file times), rsyncs only those files onto the mounted stick through a temporary folder, writes the list last, and reads the copied files back after a new mount; `work/make-stick/update-<serial>.json` keeps unfinished files. `--refresh ITEMS` fetches same-name files again. Tests: `Update` and `Practice.test_update_a_finished_stick_in_place` in `tests/test_make_stick.py`, `test_refresh_*` in `tests/test_stage.py`. |
| `usb/write_image.py`, `tests/test_write_image.py` | Writes a finished drive image to a USB drive in one pass (make-stick step 10): `info_partition` data only, boot partitions in full (holes zeroed with BLKZEROOUT), first and last MiB; reads every written byte back; `--compare` (a drive written from this image before) reads each piece first and writes and reads back only pieces that differ. Dry run unless `--yes` + typed device path; refuses non-USB, partitions, mounted/in-use drives, a size other than the image's; `--allow-loop` for tests. Standard library only. |
| `usb/probe_drive.py`, `tests/test_probe_drive.py` | Fake-drive check (DEV A33 2026-12-13): make-stick runs it right after the drive is picked (as root, or as you with `--container`; not again on a drive already written); about 30 spots of 1 MiB (first/last MiB, every 1/16, every power of two from 1 GiB) are read, written, read back with O_DIRECT and put back. Exit 1 = fake/damaged, run stops at step 6. Tests: pretend drives in memory (wrap, drop, I/O error), a loop device as root. |
| `usb/archive_image.py`, `usb/restore_image.py`, `tests/test_archive_image.py` | Archive drive images (DEV 2026-12-15): `pack` zstd-compresses an image as one stream into 4 GB chunks in `<to>/<profile>-<bytes>-<date>/` with `MANIFEST.json` (chunk and image SHA-256), `SHA256SUMS`, `README.txt` and `restore.py` (a copy of `restore_image.py`: stand-alone, stdlib + zstd; `verify [--full]`, `restore --img` (sparse, checked; prints dd steps) `[--write /dev/sdX]` (runs `probe_drive.py`, copied into the archive with `write_image.py`, before the unpack)). Standard image sizes per profile (`STANDARD_BYTES`, 60/120/240/480/940 GB) fit any stick of the class; `make-stick.py --practice --size standard` uses them. Pack takes make-stick's run lock and refuses an image whose boot menu loads the VM's pretend WiFi chip (`vm-test.sh --remove-wifi`, DEV 2026-12-17). |
| `usb/make-usb.sh` | Partitions and formats a USB (erases it). Dry run by default; `--image FILE` lays out a drive image file as a plain user (rootless build). See `usb/README.md`. |
| `phase2/builder/`, `tests/test_builder.sh` | Rootless build (docs/rootless-build.md, being built; progress checklist there): builder image (`Containerfile`, Debian 13 by digest, every build tool) built by `build.sh`, with exfat-fuse 1.4.0 + `exfat-fuse.patch` (plain FUSE for user namespaces, `offset=`/`size=` to mount partition 1 inside a drive image). |
| `phase2/build-mint.sh`, `phase2/chroot-setup.sh`, `phase2/rootfs/` | Phase 2: builds the live system from the Mint ISO into `<root>/phase2/out/{esp,live}` (never writes a USB); incremental: cached overlayfs layers in `<root>/phase2/layers/` keyed by input hashes (`--clean`, `--fast` = zstd test build); `chroot-setup.sh` has a `packages` and a `configure` phase; `keys/` holds Mint's ISO signing key (fingerprint pinned in `build-mint.sh`); `rootfs/` is copied into the image (boot-time page builder `build_pages.py`, search page `search.js`, Phase 3 hotspot `hotspot.sh`, phone card QR codes `qrmake.py` (standard library), systemd units, nginx, Firefox policies, desktop icons). See `phase2/README.md`. |
| `phase2/write-tail.sh`, `tests/test_write_tail.sh` | Writes `<root>/phase2/out/` into the drive's tail as partitions 2 `prepper_boot`, 3 `prepper_live` and 4 `prepper_bios` (legacy BIOS GRUB core) plus GRUB's 440-byte code in the first sector; never writes `info_partition`. Dry run by default; `--replace`, `--check`, `--no-bios`, `--bios-boot-flag`. Tests use loop devices and boot the test stick in QEMU (SeaBIOS and OVMF) where installed. |
| `phase2/test-container.sh`, `phase2/container/` | Podman test container: runs the laptop's page builder, kiwix-serve and nginx (from `phase2/rootfs/`) against sample or staged content, read-only; `--hotspot` adds the hotspot's nginx server on 127.0.0.2. Not boot, desktop or WiFi. See `phase2/container/README.md`. |
| `tests/test_make_sample.py`, `tests/test_podman_container.sh` | Sample content and Containerfile checks; script checks with a fake podman (`INFO_PREPPER_PODMAN_TEST=1` also runs the real container). |
| `tests/test_build_mint.sh`, `tests/test_build_pages.py` | Build script tests (root part: fake miniature ISO with `--skip-chroot`) and page builder tests. |
| `phase2/rootfs/usr/local/lib/emergency-info/ask.js`, `ask-data.json`, `embed-start.sh`, `tests/test_ask_page.py` | "Ask a question" page (docs/ai-assistant.md stages A and B, DEV A1 2026-12-08): passages copied word for word with links, emergency cards, sorted by meaning when `emergency-info-embed.service` (llama.cpp `llama-server` + bge-small, built by `build-mint.sh` step 2b from a pinned commit; `--no-embed`) runs. Node runs the script's tests where installed. |
| `phase2/rootfs/usr/local/lib/emergency-info/bootlog.sh`, `save-boot-logs.sh`, `tests/test_bootlog.sh`, `docs/boot-timing.md` | Start-up timing log (DEV 2026-12-10): boot menu entry 3 (`emergency-info.bootlog`) runs `emergency-info-bootlog.service`, which packs systemd-analyze, journal, dmesg, disk/USB facts, a read test and our `emergency-info-mark` journal lines into one `.tar.gz` in `/run/emergency-info/bootlog/`; the "Save boot logs" icon (only in that entry) copies it to a second stick. Suspected slow steps in `docs/boot-timing.md`. |
| `tests/test_vm_test.sh` | `phase2/vm-test.sh --interactive` / `--image` / `--wifi` tests with a fake QEMU (SPICE window with a fake remote-viewer, GTK/SDL window or VNC, no root). |
| `tests/test_hotspot.sh` | `hotspot.sh` tests with fake nmcli/nginx/nft; real `nginx -t`, and `nft -c` as root, where installed. |
| `tests/test_stage.py` | Offline `stage.py` tests (fake manifest, local web server). |
| `tests/test_pdf_index.py` | `stage.py index` tests with PDFs made in the test (zimsearch checks results; OCR test needs tesseract). |
| `tests/test_fetch.py` | Offline tests of every fetcher kind and of `manual`/`guide` (fake sites, fake Chrome and `pmtiles`). |
| `tests/test_make_usb.sh` | `make-usb.sh` tests; the root part uses a sparse image on a loop device. |
| `tests/test_readme_reference.py` | Guards README.md's command reference (DEV A1 2026-12-11): every long option each command's `--help` defines, every `stage.py` subcommand, and every tracked script with a command line has an entry. Add a new option or script there. |
| `tests/test_usb_readme.py` | Guards `usb/README.md`: commands use `$INFO_PREPPER_ROOT` and `$STAGING` (DEV A1 2026-12-05). |
| `usb/PRACTICE.md` | Step-by-step practice run on a sparse image / loop device before a real drive. |
| `docs/mobile-direct.md` | Research: phones and tablets plugged straight into the drive (Android, USB-C and Lightning iPhone/iPad), with DEV's phone test checklist. Nothing built. |
| `docs/real-stick-test.md` | The-Developer's checklist for the first real stick and laptop boot, with exact commands and a report template. |
| `tests/test_start_here.py` | Guards START-HERE.md section 4 (booting works; the silent-skip checklist) and the same steps in `docs/real-stick-test.md`. |
| `usb/self_test.py` | Read-only self-test of a finished drive (layout, folders, START-HERE.pdf, PROFILES.pdf, checksums, free space); `--only-copied LOG` re-reads only files an rsync log lists (make-stick `--practice` on a kept image). |
| `tests/test_totals.py` | `totals.py` tests: profile tail rule, every profile fits with 10% free. |
| `tests/test_self_test.py` | `self_test.py` tests; the layout tests use loop devices and need root. |
| `requirements.txt` | Pinned Python packages for `venv/` (workstation and CI). `tests/test_requirements.py` guards it. |
| `setup-dev.sh`, `tests/test_setup_dev.sh` | Workstation setup: checks every tool and prints one command that installs all missing ones (default, changes nothing); `--install` installs apt packages and `venv/`; `pmtiles` is never downloaded, only its command printed (DEV A1 2026-12-05); `--all` adds optional `vm`/`container`/`tests` groups. The test (fake apt/sudo/curl) fails if a script checks for a tool missing from its `ITEMS` list. |
| `.github/workflows/ci.yml`, `.github/actions/setup/` | CI: six parallel jobs and the summary job `checks`; helper scripts in `.github/scripts/`. |
| `usb/start-here/`, `usb/build-start-here.sh` | Source and build script for `START-HERE.pdf`; rebuild after any edit to `START-HERE.md` or `style.css` (CI runs `--check`: source hash in the PDF's Keywords, as for PROFILES.pdf). |
| `graphics/`, `graphics/make_icons.py`, `usb/drive-icon/`, `tests/test_make_icons.py` | The app icon (DEV A3 2026-12-15): `icon_512px.png` is the source; `make_icons.py` writes the browser/top-bar/phone icons beside `build_pages.py`, the desktop icon in `usr/share/pixmaps/`, and the drive icons `autorun.ico` + `VolumeIcon.icns` that `stage.py link` puts at the top of the drive with `autorun.inf`. The boot splash takes it via `phase2/branding/render.sh`. |
| `usb/build_profiles.py`, `usb/profiles/`, `tests/test_profiles.py` | `PROFILES.pdf` (every drive size side by side, landscape), generated from the manifest with `totals.py` numbers; `PROFILES.md` is generated, never edited. Rebuild after any manifest change: `python3 usb/build_profiles.py`; CI runs `--check` (Markdown compare + source hash in the PDF's Keywords). |
| `.claude/commands/handoff.md` | The `/handoff` command (step 6 of the working method). |

## Checks (same as CI, whose job `checks` sums up the six parallel jobs)

Run these before opening a PR, with the venv active (`bash setup-dev.sh --install`, or `python3 -m venv venv &&
venv/bin/pip install -r requirements.txt`, then `. venv/bin/activate`). Also needs `shellcheck`, `gdisk`, `exfatprogs`,
`fdisk`, `poppler-utils`, `rsync`, `zim-tools`, `tesseract-ocr` from apt.

```
shellcheck --severity=warning usb/make-usb.sh tests/test_make_usb.sh   # CI checks every *.sh and sh/bash shebang file
bash tests/test_make_usb.sh                # refusal and argument checks, no root
sudo bash tests/test_make_usb.sh           # also partitions a sparse image on a loop device
python3 .github/scripts/check_md_links.py  # relative Markdown links (offline)
python3 .github/scripts/check_data_files.py  # YAML and CSV syntax
python3 -m unittest discover -s tests -v   # stage.py and self_test.py tests (offline)
sudo venv/bin/python -m unittest discover -s tests -p 'test_self_test.py' -v   # self-test layout checks on loop devices (sudo drops the venv from PATH)
python3 content/totals.py                  # after any manifest change; update totals in content/README.md
python3 usb/build_profiles.py --check      # after any manifest change; without --check it rebuilds PROFILES.md/.pdf
bash usb/build-start-here.sh --check       # after any START-HERE.md or style.css change; without --check it rebuilds the PDF
bash tests/test_build_mint.sh && sudo bash tests/test_build_mint.sh   # Phase 2 build script (fake ISO; needs xorriso, squashfs-tools)
bash tests/test_podman_container.sh        # Podman test container script (fake podman)
bash tests/test_builder.sh                 # rootless builder image script (fake podman; INFO_PREPPER_PODMAN_TEST=1 as a plain user builds it)
bash tests/test_hotspot.sh && sudo bash tests/test_hotspot.sh   # Phase 3 hotspot script (fake nmcli)
bash tests/test_vm_test.sh                 # vm-test.sh --interactive/--image (fake QEMU)
bash tests/test_write_tail.sh && sudo bash tests/test_write_tail.sh   # Phase 2 tail write (loop images; needs dosfstools, mtools)
bash tests/test_setup_dev.sh               # setup-dev.sh (fake apt, sudo, curl; installs nothing)
sudo venv/bin/python -m unittest discover -s tests -p 'test_make_stick.py' -v   # make-stick.py --practice and the real-drive flow on loop images
sudo venv/bin/python -m unittest discover -s tests -p 'test_write_image.py' -v  # usb/write_image.py on a loop device
sudo venv/bin/python -m unittest discover -s tests -p 'test_probe_drive.py' -v  # usb/probe_drive.py on a loop device
INFO_PREPPER_PODMAN_TEST=1 python3 -m unittest tests.test_make_stick.ContainerPracticeReal -v   # as a plain user: rootless make-stick --practice --container (builds the builder image)
```

## Key design facts

- **Drive layout:** GPT. Partition 1 is exFAT, GPT partition name `info_partition`, volume label
  `EMERGENCY` (exFAT labels are at most 11 characters). The tail stays unallocated for Phase 2: **32 GB (32,000,000,000 bytes,
  decimal)** on drives of 115 GB and up, **8 GB** on smaller ones (profile `usb64`), **64 GB** on drives of
  400 GB and up (`usb512`, `usb1tb`). The rule lives in
  `usb/make-usb.sh` and `phase2/write-tail.sh` (`RESERVE_GB_*`, `SMALL_GB`, `HUGE_GB`) and `content/stage.py` (`phase2_reserve_gb`, used by
  `totals.py` and `self_test.py`), and in `reserved_tail_gb` per profile in the manifest; change them together. The label lives in two places: `LABEL` in `usb/make-usb.sh`
  and `DRIVE_LABEL` in `content/stage.py`; change both together.
- **Phase 2 must never touch `info_partition`.** It writes only the boot, Linux and BIOS boot partitions into the
  tail (no full-disk ISO burn), so it must fit in 8 GB, and should refuse a drive whose partition 1 is not
  `info_partition` or whose tail is not empty. The one exception outside the tail (DEV, 2026-12-06, legacy
  BIOS): the first sector's 440-byte code area, plus the "active" flag byte only with `--bios-boot-flag`;
  bytes 440-511 otherwise stay unchanged and `write-tail.sh` checks it. Since 2026-12-11 `make-stick.py` runs
  `make-usb.sh` and `write-tail.sh` on a drive image (loop device) and `usb/write_image.py` writes the whole
  checked image to the drive; the layout on the drive is the same.
- **Output folder (DEV 2026-12-09):** `--out` / `INFO_PREPPER_OUT` (default: the build folder) holds
  `phase2/out`, `phase2/work`, `phase2/layers`, `phase2/vm`, the drive images `images/<profile>-<bytes>.img` and `work/make-stick/practice-*.img`; `make-stick.py`,
  `build-mint.sh`, `write-tail.sh` and `vm-test.sh` all take it. `phase2/cache` (Mint ISO), `downloads/`,
  `staging/`, `state.json`, `gpt-backups/` and `build.lock` stay under `--root`.
- **Saved folders (DEV A1 2026-12-10):** only `make-stick.py` writes `~/.config/emergency-info/config`
  (`INFO_PREPPER_ROOT=`, `INFO_PREPPER_OUT=`); `stage.py` (`config_file`, `pick_root`) and the three phase2 scripts
  (`phase2/config.sh`, which finds the `sudo` caller's file) read it as the last fallback after `--root`/`--out`
  and the variables, and print the folder in use and its source on stderr. Tests set `XDG_CONFIG_HOME` to a temp folder.
- **Build workflow:** one build folder (`stage.py --root`, `INFO_PREPPER_ROOT`) on The-Developer's Linux
  workstation: `downloads/<item-id>/` is the shared store (each file downloaded once), and
  `staging/<profile>/info_partition/` holds **relative symlinks** into it (The-Developer chose symlinks over
  hard links, 2026-12-02) plus a real `CHECKSUMS.sha256`; `work/` holds partial downloads and `store.json`.
  Copy with `rsync -rtvL --delete --modify-window=1 <root>/staging/<profile>/info_partition/ /media/<user>/EMERGENCY/`
  (`-L` turns links into real files; exFAT has no owners, permissions or symlinks and 2-second timestamps),
  verify checksums, unmount. Anything that reads a staging folder must follow symlinks.
  A finished stick's content can be updated in place (`make-stick.py --update`).
- **Profiles:** `usb64` (Simple English Wikipedia only), `usb128` (English Wikipedia top 1M, no pictures)
  and `usb256` (full English Wikipedia with pictures). Simple English Wikipedia is on usb64 only (DEV 2026-12-13). `usb512` is usb256
  plus Wiktionary, Wikiquote/Wikispecies, 25 Gutenberg classes, more Stack Exchange, a Kiwix kids pack (TED-Ed and
  Book Dash on usb1tb only), a trimmed Khan Academy (household pick, 19.6 GB) and WikiHow (keep at least 15% free
  there for growth, DEV 2026-12-23); `usb1tb` is usb512 plus all of Gutenberg, the Khan Academy ZIM,
  Crash Course, Wikibooks, 8 LibreTexts college textbooks, Army pubs and Learning Self-Reliance (20% free too). Wikisource is the picture
  (maxi) build on usb128 and up, no pictures on usb64; no Wikiversity anywhere (DEV A1 2026-12-10).
  Keep about 10% of usable space free.
- **Regions (DEV A1 2026-12-16):** the US (household in Camden/Burlington NJ) and Portugal (mainland, Madeira,
  Azores) on the same drive. All content is for an English-speaking reader: Portugal gets maps, house numbers
  and English sources only, no Portuguese-language ZIMs. The laptop shows its own clock (no fixed time zone).
- `stage.py` never writes to a USB; its `usb` command only prints commands. Fetchers must not log in, fill
  forms, answer CAPTCHAs or get past paywalls. Requests use the honest User-Agent (`fetch.USER_AGENT`) first;
  a site that refuses it (403/429/500/503; 500 since 2026-12-20) may be asked once more in a **site-friendly** way (DEV, 2026-12-07):
  only where robots.txt allows, after a pause, within `fetch.LIMITS`, with a browser User-Agent, Accept,
  Referer and cookies, and headless Chrome for a JavaScript check page (`fetch.polite_text`,
  `polite_download`). Never hammer a site. Still refused: the file becomes a `guide` step. Kiwix file names change,
  so never hard-code dated names; use `latest_rule` (see `content/README.md`).
- Kiwix does not serve loose PDFs, and street maps need a web server with HTTP Range support, so
  Phase 2/3 need a "PDF shelf" page and a map page.

## Safety rules for sessions

- **Never run `usb/make-usb.sh` or `make-stick.py` (without `--dry-run` or `--practice`; `--update` too) against a real disk.** Use the dry run (no `--yes`), or sparse image
  files on loop devices with `--allow-loop`, as `tests/test_make_usb.sh` does. The same goes for any
  future Phase 2 script or self-test script that writes to or inspects disks.
- **Never download the real drive content** (`stage.py download` without a test manifest, multi-GB ZIMs,
  map extracts). Use the fake manifest and local web server in `tests/test_stage.py` and `tests/test_fetch.py`.
  Build inputs (the Mint ISO, the Kiwix tools) may be downloaded in a session when The-Developer asks for a real
  build or boot test (DEV, 2026-12-04); tests and CI stay offline (fake ISO). Note that
  `stage.py plan` makes one network request per file **[GUESS: fine for a quick check, but not needed]**.
- Do not run `rsync --delete` or `umount` against anything outside a temp folder.
- Never commit downloaded content, staging folders, ZIMs, map extracts or secrets.

## Conventions

- Mark anything unconfirmed as **[GUESS]** in docs, the manifest (`size_guess`, `guess:`) and replies.
- Add deferred ideas and later work to the bottom of the matching group in `TODO.md`; delete an item when it is done (git history and DECISIONS.md are the record; DEV 2026-12-09).
- When The-Developer decides something (an A1 answer, an INSTRUCTION, a choice between options), append it to
  the right section of `DECISIONS.md` in the same PR, starting with a status tag (`[DEV]`, `[DEV + GUESS]`,
  `[GUESS]`): date, decision, reason, rejected options, PR. Mark inferences **[GUESS]** and add each new guess
  to the open-guess index at the top of `DECISIONS.md` (with a suggested answer); remove it there once DEV
  confirms it.
- Keep shell scripts shellcheck-clean (`--severity=warning`) (`make-usb.sh` uses `set -euo pipefail`); destructive
  scripts default to a dry run and require typed confirmation.
- Sizes are decimal (1 GB = 1,000,000,000 bytes), matching USB labels and the manifest.
- Keep relative Markdown links valid; CI checks them.
- Write for non-technical end users in anything that goes on the drive (START-HERE.pdf, home pages).

## Working method (Wave discipline)

**Branch workflow**

- `main` <- `claude-project` <- thread branches. Each thread branches from `claude-project` and opens
  a PR into `claude-project` (never into `main`) when its task is done.
- The-Developer merges every PR himself, including `claude-project` into `main`. Do not merge. No auto-merge
  (private repo on GitHub's free plan). CI runs on every PR into `claude-project` and `main`.
- Ask The-Developer before pushing, merging or opening a PR unless he already asked for it.

**TODO.md** (repo root) lists open deferred ideas and later work only (`- [ ]`).
Read it at the start of a session. Add new items at the bottom of their group; when one is done, delete it (DEV 2026-12-09);
if part of it is still open for The-Developer (a guess to confirm, a test to try), replace it with a new item for that part.

1. **Understand** — read the real current state. Never edit from recall.
   Ask clarifying questions before a design or implementation, **one at a time**: number them Q1, Q2, ...
   (restarting at Q1 for each new question; each part of a multi-part question gets its own number) and end
   each with a suggested reply in The-Developer's format, e.g. `Suggested: A1 - ...`.
2. **Plan** — state the change list, affected files, and test plan before editing.
3. **Edit** — smallest correct change; assert each anchor matches exactly once.
4. **Verify** — run every command in *Checks* above that applies to what changed.
5. **Prove** — add a regression guard that *would have failed* before the fix, and quantify the impact in the
   units this project actually has (GB per profile from `totals.py`, item counts, test counts). Never invent
   a number; unknown is written as unknown or **[GUESS]**.
6. **Hand off** — run `/handoff` (`.claude/commands/handoff.md`): it runs the checks, rewrites the snapshot
   block under *Current plan and next actions* in place and updates `TODO.md`. Report numbers that moved
   (for example profile totals) so stale baselines are not trusted.

## Tech Stack & Architecture

- **Python 3** (in `venv/`, packages pinned in `requirements.txt`) scripts using only the standard library plus **PyYAML** (`content/stage.py`, `content/totals.py`,
  `.github/scripts/`). Downloads go through **curl**; files of 1 GB and up through **aria2c** (4 connections) when it is installed, else curl.
- **Bash** for disk work (`usb/make-usb.sh`) with `sgdisk` (gdisk), `mkfs.exfat` (exfatprogs) and util-linux.
- **pandoc + WeasyPrint** build `START-HERE.pdf` from Markdown (`usb/build-start-here.sh`).
- **Content:** Kiwix ZIM files, PDFs, PMTiles maps, Kiwix reader installers; listed in `content/manifest.yaml`.
- **CI:** GitHub Actions, six jobs at once (`lint`, `usb`, `write-tail`, `make-stick`, `rootless`, `unittest`) and a job `checks` that passes only if all six did (`.github/workflows/ci.yml`; venv set-up in `.github/actions/setup`; DEV A1 2026-12-13).
- **Planned, not built:** Phase 2 is a customized Linux Mint 22.3 XFCE live system (design approved 2026-12-03,
  see PLAN.md): `kiwix-serve` (official static build) and nginx (HTTP Range), pages built at boot into tmpfs,
  `info_partition` mounted read-only by partlabel. Phase 3 hotspot groundwork: NetworkManager "shared" mode
  (`hotspot.sh`), confirmed by The-Developer 2026-12-08; worked on a real phone and laptop 2026-12-06.

## Development Rules & Constraints

- **Dependencies:** the build machine is Debian/Ubuntu. Python packages come from `requirements.txt` (exact
  `==` pins, today only PyYAML) installed into `venv/` (`python3 -m venv venv`; git-ignored); CI installs the
  same file. System tools stay on `apt`: `python3-venv`, `curl`, `aria2` (optional), `rsync`, `gdisk`, `exfatprogs`, `fdisk`,
  `poppler-utils`, `zim-tools`, `tesseract-ocr`, `shellcheck`, `pandoc`, `weasyprint`. Run Python under `sudo` as `sudo venv/bin/python ...`.
  A new tool a script needs goes into `ITEMS` in `setup-dev.sh` too (`tests/test_setup_dev.sh` checks this).
  Keep Python scripts to the standard library plus PyYAML; ask The-Developer before adding a package.
  `tests/test_requirements.py` fails if a script imports a third-party module not pinned in `requirements.txt`.
- **No web app yet.** Phase 2/3 pages must work fully offline: static files, no CDN links, no build step.
- **CLI:** parse arguments with `argparse` (Python) or a plain `case` loop (bash); destructive commands
  default to a dry run.
- **Testing:** every fix or feature gets a test in `tests/`: `unittest` for Python (`tests/test_*.py`,
  also runnable with pytest) and bash tests for shell scripts (`tests/test_*.sh`). Tests stay offline and
  never touch a real disk.

## Keeping this file accurate

Keep this file small. When a claim here turns out wrong, *replace* it with the
corrected one (a clause plus the commit hash is enough); don't append a
retraction beside it.

## Current plan and next actions (2026-12-07, from claude-project at fbce7b9)

<!-- handoff:start -->
No handoff yet in this repository.
<!-- handoff:end -->

