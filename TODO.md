# TODO

Open work only, grouped by who does it. Add a new item (`- [ ]`) at the bottom of its group. When an item is
finished, delete it: git history and [DECISIONS.md](DECISIONS.md) are the record (DEV, 2026-12-09). If part of
a finished item is still open (a guess to confirm, a test to try), replace it with a new item for just that
part. Decisions and open guesses live in [DECISIONS.md](DECISIONS.md).

## DEV: hands-on tests and checks

Only DEV can do these: real sticks, real laptops and phones, or runs on the workstation. Report back in the project chat.

### Misc

- [ ] DEV: look at the redesigned pages on the real stick (laptop and phone, Day and Night) and list anything to change, the Street Map page included (restyled 2026-12-13: top bar, Day / Night, Text size; the map turns to its Night background when the page is at Night).
- [ ] DEV: check on the real stick that the Wikis and collections view shows each book's own logo (kiwix-serve illustration), not just its first letter.
- [ ] DEV: sticks booted before the `nopersistent` fix (2026-12-13) got an extra partition `writable` at the end that saved changes between boots. On each such stick run `sudo sgdisk -p /dev/sdX`; if it lists a partition 5 (4 with `--no-bios`), rebuild Mint and write it with `sudo phase2/write-tail.sh --yes --replace /dev/sdX` (or a make-stick run), which removes it. Then boot it twice: `sgdisk -p` should still list only 1-4.
- [ ] Change the boot up splash wording from "Everything   "   to "Everything ... from the bootable USB flash drive"
- [ ] Clean up the UI - what options does Firefox provide to allow minimalistic browser visual interference?
- [ ] Add app icon (currently stored in graphics/ folder)

### Bigger sticks (when the 128/256/512 GB sticks arrive)

- [ ] Test `usb/make-usb.sh` on real 64 GB, 128 GB and 256 GB sticks, then check the drive opens on Windows, a Mac and Linux (64 GB done 2026-12-06 and opened on Linux; 2026-12-08 DEV: the 64 GB stick works on three Linux hosts, his workstation, the old BIOS laptop and the newer UEFI laptop. Still to do: 128, 256 and 512 GB when DEV's 512 GB stick arrives, and Windows and a Mac)
- [ ] Phase 2: run `phase2/write-tail.sh` on a real 64 GB and a 128/256 GB stick (dry run, `--yes`, `--check`), then boot a real laptop from it; check `usb/self_test.py` still passes on the same drive (first real stick done 2026-12-06: `--check` OK, self-test PASS, booted laptop 2; stick size not reported; 2026-12-08 DEV: done on a real 64 GB stick, works on his workstation, the old BIOS laptop and the newer UEFI laptop, so only the 128/256 GB stick is still to do)
- [ ] Legacy BIOS on 128/256/512 GB sticks: the boot partitions sit over 100 GB into the drive; [GUESS] some old BIOSes cannot read that far into a USB drive. Test the Acer with a bigger stick when it arrives. If it fails, the fallback is a 64 GB stick for old laptops (the Phase 2 partitions cannot move nearer the start without moving `info_partition`)

### Laptops, phones and the workstation

- [ ] Phase 2: boot a real laptop, and test Kiwix with real ZIM files (the VM test drive had only sample PDFs; real laptops booted the stick 2026-12-06 and 2026-12-08)
- [ ] DEV: on a real laptop, rebuild (`build-mint.sh`), write the tail again (`write-tail.sh --replace`) and check: the boot menu shows the blue picture with both lines readable and still starts by itself after 3 seconds; the safe-graphics line still boots; the boot splash shows "Emergency Info" (not the Mint logo) and fills the screen; the desktop wallpaper is the blue picture. Report the laptop model and anything cut off or unreadable
- [ ] DEV: open the street map on the laptop and on a phone over the hotspot: does the search find your street, town and nearest hospital; are the buttons big enough
- [ ] DEV: on the real maps, try addresses like "12 Main St, Moorestown, NJ", "Main St, Moorestown, NJ" and "Farmington, ME" (address search, 2026-12-10); report a street found in the wrong town or not found (DEV A17 2026-12-13: a street counts as in a town within 15 km of a city's middle, 10 km of a town's, 6 km of a village's, 5 km otherwise; a miss may mean those distances need changing)
- [ ] Search: try the grouped search on a real usb128 drive and note the time per topic on a real laptop (the 127 GB English Wikipedia ZIM may be slow from USB)
- [ ] Laptops with both UEFI and legacy (CSM) on may now start the stick in legacy mode if their boot order prefers it; harmless (same system), but note it if seen
- [ ] DEV: run `./make-stick.py --profile usb64 --dry-run`, then `--practice`, then a real stick, and report: anything unclear in the questions, the real download and build times (the estimate is a [GUESS] at 50/200 Mbit/s), and whether a desktop pop-up appeared when the drive was formatted
- [ ] DEV: make one real drive with the one-image build (2026-12-11): `./make-stick.py --profile usb64` (or larger); report the image build time (step 7), the write and read-back times and MB/s from step 10, and the image's disk use printed at the end. Then make a second drive of the same size and check steps 7-9 take only seconds to minutes. Then run it again on the **same** drive after a small change: step 10 should say "--compare" and report how much differed; note its time against the first full write (2026-12-11 speed-ups)
- [ ] DEV: try `./make-stick.py --profile usb64 --practice --boot` on the workstation and report how long the home page takes with /dev/kvm, and whether the window size and mouse feel right
- [ ] DEV: on the workstation, try the incremental build once: `sudo phase2/build-mint.sh --root <root>` twice (the second says "Already up to date"), then change a file in `phase2/rootfs/` and build with `--fast`; report the times from `out/BUILD-INFO.txt` (cloud: 18 s and 1 min 15 s)
- [ ] DEV: try the output folder once: `./make-stick.py --profile usb64 --practice --out <folder on another disk>`; check that `<folder>/phase2/out` and the practice image land there, `~/.config/emergency-info/config` now has `INFO_PREPPER_OUT=`, and the build folder holds only downloads, staging and `phase2/cache`. Moving to a new output folder rebuilds the boot system once (about 13 min); the old folder's `phase2/` can be deleted by hand
- [ ] First real `stage.py download` on the workstation: check the printed pages' quality, and that `pmtiles extract --region` accepts the GeoJSON in content/regions/
- [ ] Run `stage.py migrate --from <old staging>` on DEV's real old staging folder: dry run first, check the `left` list, then `--yes`, then `download` for each profile
- [ ] Run `bash setup-dev.sh` then `bash setup-dev.sh --install` on the workstation once (only fake apt was tested in the cloud; the printed pmtiles command was run for real)
- [ ] Try `phase2/test-container.sh` rootless on the workstation (the cloud session could only run it as root: no /dev/net/tun for rootless networking)
- [ ] Gap items: run `stage.py check` from the workstation; the cloud got 403 from fema.gov, cisa.gov, aphis.usda.gov and static.e-publishing.af.mil (archive.org and other copies are used), and the UC Irvine CERT copy and the Texas FEMA P-320 copy may move. Then replace the `size_guess` sizes (phrasebooks, UMaine prints, police checklists) with real ones
- [ ] DEV: confirm ncvec.org now downloads at home with the browser-like retry (PR #58); otherwise fetch the pools with `stage.py guide` (split out of the done ncvec.org item)
- [ ] DEV: after the next `stage.py index`, open `01-medical/pdf-text-medical.zim` in the Kiwix app on a Windows laptop, a Mac and an Android phone, search "burn", open a result and press "Open the PDF": does the PDF open (Windows: the "Save or Open file" box, then Open file; Android: expected the same kind of box; Mac: expected inside the Kiwix window), and at which page? The cloud tested only Kiwix for Linux 2.5.1 (same program as Windows) and kiwix-serve
- [ ] DEV: delete `<root>/work/replaced/` now and then, after checking a refreshed file (nothing cleans it up yet)
- [ ] DEV: in the medicine labels book, try "Compare two medicines" and "Check medicines together" in each Kiwix reader from 00-apps (Windows, Mac, Linux, Android) and on the laptop and a phone over the hotspot. Tested only in kiwix-serve 3.5 with Chromium (directly and inside its viewer), made-up labels. Note any reader where the pickers do nothing (no JavaScript) or the side-by-side shows two whole pages instead of a table (the reader would not let the page read the label pages). Then check a real pair you know, e.g. ibuprofen and warfarin, and what the check misses
- [ ] Ask a question page (stages A and B, phase2/README.md "Ask a question"): the emergency cards are confirmed (DEV, 2026-12-08); on a real build, ask a few household questions on the laptop and on a phone, and note whether "Answers sorted by meaning." shows and how long it takes on the old and the newer laptop
- [ ] First real `build-mint.sh` with the meaning model: step 2b builds llama.cpp from source (needs `sudo apt install git cmake g++ make`); report the build time and any error from `<root>/phase2/cache/llama-build-*.log`
- [ ] Confirm that the SSID is "Emergency-Info" (`HOTSPOT_SSID` in phase2/rootfs/etc/emergency-info/settings; split out of the done hotspot-running item, which called the name a guess)
- [ ] Phase 3: try the hotspot with the other kind of phone and on more laptops: it was tested on DEV's own phone and his second laptop (2026-12-06), but the plan named both Android and iPhone, and which laptop WiFi chips can make a hotspot is still unknown (split out of the done hotspot test item)
- [ ] DEV: build the Khan Academy pick (`wiki-kids-khan-household`, usb512): `sudo apt install podman` (or `bash setup-dev.sh --with container`), then `stage.py download --profile usb512` (or only that item); after the next `build-mint.sh` (adds `libavcodec60`), open a video and an exercise in the booted laptop's Firefox, on a phone over the hotspot and in Kiwix on Windows (mp4 there is a [GUESS]; content/README.md "The Khan Academy pick")
- [ ] DEV: start a real laptop (best the slow one) with the boot menu's "Start-up timing log" entry, note the stopwatch times, save the log with the Save boot logs icon to a second stick and send the `.tar.gz` back ([docs/boot-timing.md](docs/boot-timing.md)); a session then names the slow steps and fixes them
- [ ] DEV: start a real `make-stick.py` run (stick plugged in), answer the questions at the start, walk away; say whether it ever stopped for a password or a pop-up (and the pop-up's title, DEV A36 2026-12-13: DEV sends it if one still shows)
- [ ] Rootless make-stick on the workstation (docs/rootless-build.md): `bash setup-dev.sh --install --with rootless` (one sudo), log out and in; if earlier runs used sudo, the first `--container` run stops at step 1 and prints one `sudo chown -R "$USER:" ...` for the folders they left owned by root (run it once); plug in a stick and check `getfacl /dev/sdX` lists you; then `./make-stick.py --profile usb64 --practice --container` (no password asked), and a real stick with `./make-stick.py --profile usb64 --container`. Send the end of each log; note whether a locked screen during an overnight run still lets step 10 write (the rule's access is "while logged in at the desktop" **[GUESS]**)

## Real numbers to record after DEV's runs

Sizes and times that are still guessed. A session updates the docs once DEV's runs give the real numbers.

- [ ] Replace the guessed map sizes in content/manifest.yaml with real numbers from `pmtiles extract --dry-run` (topo quads are real since 2026-12-03, from the USGS API)
- [ ] Real sizes of the Southeast zoom 15 street map (`pmtiles extract --dry-run`); re-check usb128 free space (now 21% by guessed sizes)
- [ ] usb64: re-check the fit once the guessed map sizes are real; if it drops under 10% free, drop Wikisource first, then Wikivoyage
- [ ] Phase 2: replace the guessed tail partition sizes (~1 GB EFI, ~6.5 GB Linux) with real numbers after the first build; must stay within the 8 GB usb64 tail
- [ ] Search: first real `stage.py index --profile all` on the workstation: note each PDF text ZIM's size, the scanned-page count and the run time in docs/search-recommendation.md and content/README.md (sizes are a guess today); run `python3 content/totals.py --root "$INFO_PREPPER_ROOT"` and, if the real sizes are far from a quarter of the PDFs, change `PDF_TEXT_RATIO` in content/totals.py
- [ ] First real `stage.py index` run with the PDFs inside (`embed_pdfs`): check each text ZIM is about its PDFs' size plus the text, and fix the totals.py estimate (it adds the PDFs' full size) if not
- [ ] First real `stage.py index` run: write down the map search size (MB) and time per profile in content/README.md and replace the [GUESS]es; if usb1tb (every US street) takes too long, drop it to Northeast + Southeast + Midwest
- [ ] First real build of `med-fda-drug-labels` on the workstation: write down its ZIM size and build time in content/README.md and the manifest (now a [GUESS] of 300 MB); open it in Kiwix and check a medicine you have at home and a situation page
- [ ] Time `stage.py check --profile all` at home with the default `--jobs` (all cores since 2026-12-13) (was about 5 min one at a time) and note it in content/README.md
- [ ] DEV: first real `stage.py download` with parallel downloads (2026-12-13): note the time against an earlier one-at-a-time run, and whether the screen (a "started" line per file, a block per finished file) is clear enough
- [ ] Real-stick test: record the real times (copy, build, write-tail read-back, boot) in the docs where they are [GUESS] (split out of the done real-stick test item; first pass 2026-12-06)
- [ ] First real build of `map-house-numbers` (usb128 and up): write down the folder's size (manifest says 0.4 GB, a guess) and the build time (guess about 8 minutes) in content/README.md and the manifest; re-check usb512 stays at 20% free
- [ ] First real build of the Khan Academy pick: write down its ZIM size (manifest says 19.6 GB, a guess) and build time in content/README.md and the manifest; re-check usb512 stays at 20% free

## Waiting on DEV's decision

Open choices. Session guesses waiting on DEV are numbered, with suggested answers, at the top of [DECISIONS.md](DECISIONS.md) ("Open guesses"; today 50).

- [ ] Rootless build: after DEV's workstation test passes, make `--container` the default and remove the sudo ticket keeper (docs/rootless-build.md item 7; DEV A65 2026-12-13).

## Build work

Work a session can do without new decisions from DEV.

- [ ] Ask a question, stage C "meaning search" (docs/ai-assistant.md; DEV A1 2026-12-08): waits on the first real `stage.py index --profile all` run, whose text sizes decide how big the passage vectors get (now 0.3-0.6 GB per profile, [GUESS]). Then: cut the medical, repair and food PDFs (and the medicine labels) into passages on the workstation, store one vector per passage with the same bge-small model, ship them read-only, search them on the laptop. Stages D and E are not planned (DEV: "Stop there")
- [ ] Update START-HERE.md section 4 (booting) and the "coming later" box when Phase 2 and Phase 3 ship (Phase 2 part done in PR #49; the WiFi part is still to do)
- [ ] Phase 3: show on the home page when the hotspot could not start (`/run/emergency-info/hotspot-status` is `no-wifi`, `no-ap` or `failed`), with the USB WiFi adapter hint; START-HERE.pdf too
- [ ] Phase 3: QR codes on the phone card (join the WiFi; open the home page), made offline without a new Python package
- [ ] Street map: at the edge of a detail region, zoom 14 and up can leave small blank patches where the region file has a tile at zoom 13 but not all its zoom 14 children [GUESS: rare, mostly at state borders]; check on the real maps
- [ ] usb512: re-check WikiHow (archive only, 2023 build, no checksum published) and whether Kiwix starts building it again; re-check the fit once map sizes are real (keep 20% free; drop WikiHow first)
- [ ] FCC rules item uses the CFR 2025 edition link; bump the year (or write a govinfo `page` rule) when a newer edition is out
- [ ] DEV: plug the 64 GB stick straight into a USB-C Android phone and the USB-C iPad and run the phone test checklist in [docs/mobile-direct.md](docs/mobile-direct.md) section 8 (never tap Format or Erase); report device models, versions and results
- [ ] DEV: set up each family phone and tablet ahead of time with the checklists in [docs/mobile-direct.md](docs/mobile-direct.md) section 4a (Kiwix, Organic Maps with the 10 states, auto-remove settings off); report any step that did not match the device
- [ ] After DEV's phone and tablet test: add the phone section to START-HERE.pdf (draft in docs/mobile-direct.md section 7, DEV A3 2026-12-09), including the list of hotspot-only features (section 5a, DEV A2 2026-12-09), and replace the [GUESS] items in docs/mobile-direct.md with the test results (DEV A15 2026-12-13: the phone test settles them)
- [ ] DEV: look at the Help now row, the Maps and Medical pages and the top bar on a real laptop and phone (first real boot after PR #95)
- [ ] DEV: on a real laptop and phone, press Text size up to Extra large on the home, Medical and Help now pages and say if anything is cut off or too big; print the Help now page once and check it fits one sheet on your printer (2026-12-13)
- [ ] DEV: after the first real `stage.py link` and boot, read the 48 PDF names and one-line descriptions on the topic pages and the PDF shelf, and list any to change (DEV A1 2026-12-10); a session then edits `title`/`about` in content/manifest.yaml
- [ ] Flaky test seen once: `tests/test_write_image.py` `Plan.test_compare_writes_only_what_differs` failed in CI on PR #127 (2026-12-13; `--compare` wrote only the changed zeroed chunk, not the changed byte in partition 1), while 5 local runs and claude-project's CI passed. Find out whether `--compare` can miss a changed piece (the read-back in `verify_ranges` would still catch it on a real drive) or the test races the page cache

## Ideas and later

Deferred on purpose or only if needed.

- [ ] Add persistence to the bootable USB to retain bookmarks and other user persistent information. Persistence could use the ~24 GB left unallocated in the 32 GB tail on 128/256 GB sticks (see PLAN.md Phase 2 tail layout) (two earlier items merged)
- [ ] Add a second access control for admin or user-specific features on the Phase 3 server
- [ ] Fake-stick probe (DEV A33 2026-12-13: later): right after the drive's name is typed (step 6), write and read back a few MiB at its start, middle and end, so a fake drive (smaller than it says) is caught before the long image build instead of at step 10's read-back
- [ ] Phase 2/3 home page: kids' content lands in `05-wikipedia/` today; consider a "Kids" tile or topic page on usb512/usb1tb
- [ ] Phase 2: optional fixes for picky firmware, only if a real laptop needs them: a 32-bit `BOOTIA32.EFI` for old 32-bit-UEFI tablets. (The protective MBR "boot" flag now exists as `write-tail.sh --bios-boot-flag`, off by default; not needed on DEV's laptops, 2026-12-08.)
- [ ] Street map: "where am I" (phone GPS) needs a secure (https) page, which the open hotspot does not have; look at a local certificate or a manual "I am here" pin later
- [ ] START-HERE.pdf: the same CI up-to-date check as PROFILES.pdf (source hash in the PDF's Keywords), so an edit to START-HERE.md without a rebuild fails CI (today only `tests/test_start_here.py` looks for a few words in the PDF)
- [ ] `make-stick.py --practice`: one rsync per top-level folder in parallel for the first (or `--fresh-image`) copy; about 2x faster in the cloud with exfat-fuse (2026-12-09), not measured on a kernel exFAT driver or a spinning disk. Repeat practice runs already copy only changes (kept image).
- [ ] Revisit auto-merge for thread PRs into claude-project if the repo goes public or moves to GitHub Pro (skipped 2026-12-02 because the private free plan does not allow it; split out of the done auto-merge item)
- [ ] "Browse Wikisource" page (DEV A1 2026-12-10, later): the "Explore Wikisource" links (authors and works by era, genre, nationality, type, subject) are plain text in the Kiwix ZIM because it leaves out Category: and Wikisource: pages. Build our own page at build time from Wikisource's category lists, each entry opening the book in Kiwix; size a few MB **[GUESS]**
- [ ] Street map Terrain background: try it on a real drive (Northeast terrain file) and say whether the height colors and shading are too strong or too faint (2026-12-10, built with made-up sample terrain only; opacity 0.6, shading 0.4 **[GUESS]**). Terrain covers the Northeast only; elsewhere it looks like Street
- [ ] House numbers for more states (DEV 2026-12-10: NJ, PA, NY, ME first, "other states later"): add their OpenAddresses sources to `map-house-numbers` (CT, DE, MD, MA, NH, VT statewide files where they exist); re-check sizes and the 20% free rule on usb512
