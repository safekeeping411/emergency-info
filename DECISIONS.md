# DECISIONS

Every project decision, by area, oldest first within each area. Each entry gives the date, the decision,
the reason when known, options turned down when known, and the PR. Status tags: **[DEV]** decided by the
developer; **[DEV + GUESS]** decided, with parts marked [GUESS] still to confirm; **[GUESS]** not confirmed.


## Open guesses

1. Firefox's toolbar layout, set as a default preference in `phase2/rootfs/etc/firefox/policies/policies.json`,
   shows as planned on the booted stick. Suggested: A1 - yes, checked in the "New look" boot test in TODO.md.
2. The Mac shows the drive icon (`.VolumeIcon.icns`) on the exFAT drive. Suggested: A2 - it does not; fine,
   Windows is what matters.
3. The practice image is made at the stick's exact size with `--practice --size /dev/sdX`, and the real run on that
   stick writes it. Suggested: A3 - yes, keep `--size`.
4. On a spinning build disk, step 4's background index runs 2 at a time (`ionice -c3`, `nice`) and make-stick
   prints the `bfq` switch command when the disk uses another scheduler. Suggested: A4 - yes, keep it if the next
   run's log shows the copy well above 10 MB/s also without switching to bfq.
5. The fake-drive check (`usb/probe_drive.py`) puts back what it wrote, runs as root before the downloads, and is
   not run again on a drive already written. Suggested: A5 - yes, as built.
6. The Kids card and page (Look, 2026-12-15): last card in "By topic", not in the top bar; Gutenberg "Fiction
   and children's books" and Simple English Wikipedia left off the Kids page. Suggested: A6 - yes, as built.
7. No real stick sold as "64/128/256/512 GB" or "1 TB" is smaller than its standard archive size (60, 120, 240,
   480, 940 GB), so an archived image fits any of them. Suggested: A7 - yes; restore refuses a smaller one anyway.
8. Browse Wikisource (Content, 2026-12-16): on every profile; linked under Wikisource on the Wikipedia page and
   on the home page's Wikis card (DEV 2026-12-16), no card of its own; the filter box searches category names only (titles go to the Kiwix search).
   Suggested: A8 - yes, as built.
9. make-stick step 3 asks "Continue? y/n" only above 20 GB to download (`--ask-above`). Suggested: A9 - yes,
   20 GB.
10. Portugal (Content, 2026-12-16): the English source is the UK government's travel advice for Portugal (all
   pages, printed to one PDF); the Help now page lists 112, SNS 24 808 24 24 24 and CIAV 800 250 250; search
   also finds towns by their English names ("Lisbon"). Suggested: A10 - yes, as built.
11. The laptop's clock (Look, 2026-12-16): read as local time, so most Windows laptops show the right local time
   and Macs and Linux laptops show UTC. Suggested: A11 - yes; check it on your laptop in the boot test.
12. The fixes from the usb512 VM check (Look, 2026-12-16) work on the next build: no "Connection Established"
   pop-up, no puzzle piece, tabs in the title bar, the whole example text in the home search box at Extra large,
   and Help now prints on one sheet in Firefox (checked in Chromium only). Suggested: A12 - yes, seen in the next
   `--practice --boot`.
13. The big English Wikipedia books (top 1M, Simple English) have the same Kiwix start page
   ("User:The other Kiwix guy/Landing") as the full one, so they open our start page too, and kiwix-serve's
   `/random?content=` opens a random article (Look, 2026-12-16). Suggested: A13 - yes, seen in the next
   `--practice --boot`.
14. The hotspot that phones could not see on DEV's real laptop (Phase 3, 2026-12-17) was made on the VM's pretend
   WiFi chip, left in the boot menu by `--practice --boot`. Suggested: A14 - confirmed when `cat /proc/cmdline` on
   that stick shows `modules-load=mac80211_hwsim`, or the hotspot works with a stick written from a cleaned image.
15. The VM clipboard (Build, 2026-12-19): with `spice-vdagent` in the next build, copy and paste work both ways in
   `vm-test.sh --interactive`'s SPICE window, and a dropped file lands in the VM's Downloads folder; the package
   is small and idle on a real laptop. Suggested: A15 - yes, seen in the next `--practice --boot`.
16. `info.lan` "can't be reached" in the phone's own browser (Phase 3, 2026-12-23) because Android keeps mobile data
   for normal apps until the WiFi's Internet check passes; "Use my web browser" makes it pass. A second cause, for
   the name only: Chrome's "Use secure DNS" is set to a provider on DEV's phone. Suggested: A16 -
   yes, once the phone test in TODO.md works with mobile data on.
17. The quick update's safety rules (Build, 2026-12-23): your own files on the stick stay, DELETE is typed when more
   than 5% of the stick would go, and a run stops if it would delete over 1 GB more than it showed. Suggested: A17 -
   yes, as built.

## Build (make-stick)

- **[DEV]** 2026-12-15: hints that tell you to run a command again give the whole command, ready to copy and
  paste (`python3 <repo>/content/stage.py --root <build folder> download --profile <profile>`, same for
  `guide`). Reason: DEV could not paste "run `download` again, or `guide --profile usb512`" after the usb512
  `--container` run failed. PR: this thread's PR (fix Khan Academy download in `--container`).
- **[DEV]** 2026-12-15: approved making `make-stick.py --container` (rootless) the default and removing the sudo
  ticket keeper, once DEV's real-stick `--container` test passes (`--practice --container` already passed).
  PR #5.
- **[DEV + GUESS]** 2026-12-15: the finished practice image is what the real run writes to the stick (DEV picked
  this TODO idea). [GUESS: done with `make-stick.py --practice --size /dev/sdX` (or a byte count), which makes the
  practice image the stick's exact size; a real run on a stick of exactly that size uses the practice image at
  step 6 (step 8 rewrites the boot system, which also undoes `--boot`'s pretend-WiFi boot menu). Rejected:
  growing a nominal-size practice image to the stick (a stick smaller than the nominal size could not take it,
  and the boot partitions must sit at the drive's end).] PR: this thread's practice-to-stick PR.
- **[DEV + GUESS]** 2026-12-15: step 7's copy into the practice image ran at 10.7 MB/s on DEV's usb512 `--container`
  run because step 4's background index read the build folder's laptop hard disk (sde, ST1000LM024) with every
  core at once: 25 processes waiting on the disk, 63% of CPU time in I/O wait (vmstat, top). The exFAT FUSE path
  copies at about 430 MB/s in the cloud, so it is not the limit. Change: on a spinning build disk the index runs
  2 at a time with idle disk priority (`ionice -c3 -t nice -n 10`), and the progress log gives step 7's copy
  speed, load and disk waits every 30 s. DEV measured it on the running build: with the disk switched from
  mq-deadline to bfq (which honours the idle priority) and the index processes reniced, the copy went from
  10.7 to 72 MB/s. So make-stick prints the one-line bfq switch when a spinning build disk has bfq available but
  not in use; it never changes the setting itself. [GUESS: the 2-job limit alone helps without bfq.] Rejected:
  tuning exfat-fuse (already 128 KiB writes). PR #10.
- **[DEV]** 2026-12-15: the checksum check (`stage.py verify`, `self_test.py`, make-stick step 9) shows progress
  against the whole job: every 30 s a line on the screen and in the progress log with files and GB done of the
  total, the percent, the speed over the last 30 s, the time so far and the time left (from the average speed so
  far). The old "[GUESS: about 30 MB/s to 100 MB/s]" text is gone. Reason: DEV saw only one "hashing X" line per
  big file and could not tell how far the check had got. Rejected: a line per file (too many on usb512). PR: this
  thread's checksum-progress PR.
- **[DEV + GUESS]** 2026-12-15 (from DEV A33 2026-12-13, picked now): fake-drive check. Right after the drive's
  name is typed, `usb/probe_drive.py` writes and reads back marked data at about 30 spots of 1 MiB (first and last
  MiB, every 1/16 of the drive, every power of two from 1 GiB) and stops the run at step 6 if any comes back wrong,
  so a fake drive is caught before the downloads and build instead of at step 10's read-back. Reason: a fake stick
  would silently waste a 9-hour build. [GUESS: it puts back what was on every spot, so it changes nothing on the
  drive (DEV's A33 only said "write and read back"); the power-of-two spots catch the common wrap-around fakes; it
  runs as root (or as you with `--container`) before the downloads, the one root command before step 5; it is
  not run again on a drive already written.] Rejected: f3probe (a new tool to install, minutes not seconds);
  filling the whole drive (hours). PR: this thread's fake-stick PR.
- **[DEV + GUESS]** 2026-12-15: archive finished drive images in checked chunks (`usb/archive_image.py pack`,
  `verify`, `restore`; DEV picked all of the proposed choices): zstd compression of the image as one stream, cut into
  4 GB chunks (under FAT32's file limit and most cloud upload limits), a `MANIFEST.json` with each chunk's and the
  whole image's SHA-256, a plain folder that DEV syncs (no upload by the tool), and a stand-alone `restore.py`
  (standard library plus zstd) saved in every archive folder. Restore checks every chunk and the whole image,
  makes a sparse .img and prints the dd steps (find the stick with lsblk, cmp, `sgdisk -e`), or writes the stick
  itself with `--write` (typed device path, then PR 13's fake-stick check `probe_drive.py`, copied into the
  archive folder, before anything is unpacked; reads the whole image back after writing). Rejected: an upload to a cloud service (rclone),
  no compression (a usb512 image is mostly empty space), 1 GB chunks (`--chunk-size 1G` is there for slow links).
  PR: this thread's archive PR.
- **[DEV + GUESS]** 2026-12-15: an archived image goes on any stick at least its size, so each profile has a
  standard image size a little under the smallest stick of its class: usb64 60 GB, usb128 120 GB, usb256 240 GB,
  usb512 480 GB, usb1tb 940 GB (`make-stick.py --practice --size standard`). DEV accepted the unused space on
  bigger sticks and usb256's smaller free margin at 240 GB (about 7% free with today's totals, not 10%). On a
  bigger stick the partitions sit where they were and the rest stays unused; restore moves the backup GPT to the
  stick's end (`sgdisk -e`); a smaller stick is refused before anything is unpacked. [GUESS: real "N GB" sticks
  are never under these sizes (make-usb.sh's notes: 61-64, 123-128, 480-512 GB).] Rejected: growing exFAT to the
  stick (the boot partitions sit right after it). PR: this thread's archive PR.
- **[DEV]** 2026-12-16: `restore.py restore --write /dev/sdX` without `--img` unpacks the chunks straight onto
  the stick, with no .img file in between (each chunk and the whole image checked on the way, then the stick read
  back). Reason: the .img first took about 350 GB on the busy output disk and one more full read. Rejected:
  keeping the .img step mandatory. A damaged chunk leaves the stick half written (copy the chunk, run again).
  PR: this thread's streaming-restore PR.
- **[DEV + GUESS]** 2026-12-16: step 3 of `make-stick.py` asks "Continue? y/n" only when there is more than
  20 GB to download (`--ask-above GB`, default 20; `0` always asks); a smaller download shows its size, time
  and "Stopping is safe" line and starts. The time estimate says "under 1 min" instead of "about 0 min".
  Reason: DEV found the question for an 87 MB top-up one question too many. Rejected: never asking; keeping
  the question always. [GUESS: 20 GB is the threshold; DEV picked "ask only for big downloads", the number is
  Claude's.] PR: this thread's download-prompt PR.
- **[DEV]** 2026-12-16: the practice image moves from `<out>/work/make-stick/practice-<profile>.img` to
  `<out>/images/<profile>.img` (option A: real-stick images stay `images/<profile>-<bytes>.img`); an existing
  practice image is moved to the new name on the next run, so nothing is copied again. Rejected: one image per
  profile for practice and real runs (option B). Not built yet: after the usb512 VM checks. PR: later.
- **[DEV + GUESS]** 2026-12-19: `vm-test.sh --interactive` shares the clipboard with your desktop, for copying
  bug details out of the VM. A SPICE window (`remote-viewer`, apt `virt-viewer`, in setup-dev.sh's `vm` group) is
  the default when there is a desktop and QEMU has SPICE (Q1, A1 - A); GTK, SDL and VNC stay with `--display` and
  have no clipboard. Reason: QEMU leaves its GTK clipboard out of standard builds ("experimental, may hang"), and
  SPICE also takes files dragged in. `spice-vdagent` goes into `phase2/packages-add.txt`, so every build has it
  (Q2, A1 - A); it is idle on a laptop. [GUESS: about 0.2 MB, and it does nothing without the VM's SPICE channel.]
  Rejected: clipboard on VNC only (B), SPICE plus VNC clipboard (C), spice-vdagent only in VM test builds. PR: this one.
- **[DEV]** 2026-12-20: no clean-up of the extra "writable" partition on sticks booted before the `nopersistent`
  fix (2026-12-13). Reason: every stick handed out is rewritten with the current build, and a make-stick write
  replaces the whole partition table. Rejected: checking and fixing each old stick with `write-tail.sh --replace`.
  PR: #32.
- **[DEV]** 2026-12-21 (Q1, A1): at step 6, a drive that is neither empty nor an emergency-info drive (it has
  partitions or a file system) shows what is on it (each partition's file system, label, size, used space, mount)
  and needs its model name typed (case and spaces ignored; `ERASE sdX` when it has no model) instead of `sdX`.
  Reason: any USB disk of 58 GB to 2.2 TB is listed like a stick, and since PR #32 make-stick unmounts the picked
  drive by itself, so "it is mounted" no longer stops a wrong pick (DEV asked what protects a backup drive).
  Rejected: keep the `sdX` confirmation for every drive. PR: #33.
- **[DEV + GUESS]** 2026-12-23: updating a stick after content changes (DEV picked "refresh option, written procedure
  and a one-command quick update"). `stage.py download --refresh ITEMS` fetches files again whose name did not change
  (before, 57 of usb512's 140 items could stay old without a word), keeping the old copy until the new one is
  complete. `make-stick.py --update` copies only the changed files straight onto a finished stick; the full run
  stays the way to change the boot system. [GUESS: the checksum lists, not file times, say what changed; files you
  added to the stick yourself stay; it asks for the stick's name before the downloads, and for the word DELETE when
  more than 5% of the stick would go; it stops if the downloads would then delete over 1 GB more than you were
  shown.] Rejected: the refresh option alone; written steps only. PR: this thread's stick-update PR.

## Look (boot splash, home page, browser)

- **[DEV]** 2026-12-15: the boot splash, shutdown splash, boot menu background, wallpaper and home page top bar
  say "No Internet needed. Everything here runs from the bootable USB flash drive." (was "Everything here is
  stored on this laptop."). Reason: the content and system run from the drive, not the laptop. PR: this
  thread's look PR.
- **[DEV + GUESS]** 2026-12-15: the app icon (`graphics/icon_512px.png`) goes on the browser tab (favicon), the
  phone "add to home screen" icon, the desktop "Home page" icon, the home page top bar (replacing the shield),
  the drive icon on Windows (`autorun.inf` + `autorun.ico`) and Mac (`.VolumeIcon.icns`), and the boot splash,
  boot menu and wallpaper. `graphics/make_icons.py` makes every copy. [GUESS: the Mac drive icon may not show on
  exFAT.] PR: this thread's look PR.
- **[DEV + GUESS]** 2026-12-15: Firefox gets a trimmed toolbar, not kiosk mode: tabs, Back, Forward, Reload,
  Home, address bar, zoom, Print, Downloads, and the bookmarks bar with our two links (dropped 2026-12-16,
  below); no account, Firefox
  View, extensions, sidebar, separate search box, new-tab tiles, suggestions or AI features. The address bar
  searches our own search page. Rejected: kiosk mode (no address bar or tabs; our top bar would be the only
  way around). [GUESS: the toolbar layout pref `browser.uiCustomization.state` set as a default holds across
  Firefox versions.] PR: this thread's look PR.

- **[GUESS]** 2026-12-15: a **Kids** card on the home page (last in "By topic", purple, compact like
  "Encyclopedia and wikis") opens `kids.html`, which gathers the children's books by their Kiwix name wherever
  their folder is: Vikidia, Book Dash, Prunelle ("Read and look things up"); Khan Academy (household pick or
  whole), TED kids, TED-Ed ("Lessons and videos"); PhET, K-12 LibreTexts ("Science and school books"). The card
  shows only when one of them is on the drive (usb512, usb1tb); with one book it opens that book. The books also
  stay in the Wikipedia list and the collections view. A line on the page links to Medical help for a hurt or
  sick child. Not in the top bar. Left out: Project Gutenberg "Fiction and children's books" (mostly grown-up
  fiction) and Simple English Wikipedia (usb64 only, written for learners, not children). Reason: TODO idea
  "kids' content lands in `05-wikipedia/` today". Rejected: a new `06-kids/` folder (DEV 2026-12-08: no new
  top-level folder). PR: this thread's Kids tile PR.

- **[DEV]** 2026-12-16: "How to use this drive (START-HERE.pdf)" is linked at the bottom of the home page and at
  the top of the PDF shelf. Reason: the usb512 VM check found no page linked the drive's guide (a phone on the
  hotspot could not reach it). PR: this thread's VM-check fixes PR.
- **[DEV]** 2026-12-16: Browse Wikisource also gets a line right under Wikisource on the home page's Wikis card
  ("Browse Wikisource by author or subject", not counted as a book). Reason: DEV could not find the page again
  in the VM. PR: this thread's VM-check fixes PR.
- **[GUESS]** 2026-12-16, from DEV's usb512 VM screenshots: the network icon's "Connection Established" pop-ups
  are off (it read as if the laptop joined someone's WiFi); Firefox hides the extensions button and draws its
  tabs in the window title bar (DEV: "the area at the top ... is wasted space"); the home search box wraps its
  buttons under it rather than cutting off its example, now "Search or ask: how do I clean a cut?"; Help now
  prints at 9pt with 10 mm margins so the nine cards and the Portugal line fit one sheet. PR: this thread's
  VM-check fixes PR. The rebuild still showed xfwm4's title bar ("tabs in the title bar" alone does not hide it
  under xfwm4, Mozilla bug 1681356), so `open-home.sh` starts Firefox with `MOZ_GTK_TITLEBAR_DECORATION=client`
  (Firefox draws its own window buttons in the tab row). Rejected: xfwm4's "hide the title of maximized windows",
  which would take the buttons off every maximized window. PR: this thread's title bar PR.
- **[DEV]** 2026-12-16: Firefox stays a normal window, not full screen or kiosk; the Help now page gets one line,
  "On the laptop: press F11 for full screen, and F11 again to go back" (not printed). Reason: full screen hides
  Back, the tabs our PDFs and maps open in, and the bottom panel, with no visible way out. Rejected: full screen
  by default; the tip in START-HERE.pdf too. PR: this thread's title bar PR.
- **[DEV + GUESS]** 2026-12-16 (DEV's "yes" to the usb512 VM check polish list b-n): Project Gutenberg classes are
  named "Medicine books (Project Gutenberg)" (just "Medicine" on the Gutenberg card); "wikiHow" without its
  slogan; our own Wikisource description (Kiwix's says "an library"); Military Medicine shows our Medical icon
  (Kiwix's picture is cut-off text); topic pages list the most useful books first (`BOOK_ORDER` in
  `build_pages.py`: Medical starts with the Medical Library, MedlinePlus, WikiMed and the medicine labels,
  Project Gutenberg last; the Wikipedia page lists its wikis first, biggest first); search hides Wikipedia
  disambiguation and category pages and moves matches like "(band)", "(film)" or "(novel)" to the end of a
  book's results; the big English Wikipedia books (full, top 1M, Simple) open a start page of ours (a search box
  for that book, a random article, and Kiwix's own start page) instead of "User:The other Kiwix guy/Landing";
  the Browse Wikisource filter shows names starting with the word first, then the biggest groups; Firefox shows no
  bookmarks bar (both links are on the pages; the two bookmarks stay in the Bookmarks menu). [GUESS: the top 1M
  and Simple English books have the same Kiwix landing page as the full one.] Rejected: keeping Kiwix's names
  and pictures as they are. PR: this thread's VM-check polish PR.

- **[DEV]** 2026-12-19 (DEV's answers A1 to Q1-Q5 on PDF titles): PDFs without a real Title of their own get one
  from the page they were downloaded from: the link's text (Hesperian, gov.uk), and with `folders` the heading above
  the links names each folder ("en dvc 2025" becomes "Disabled Village Children"); kept in `work/store.json`
  (`labels`) by `stage.py download` and `plan`, which re-read the listing pages without downloading again. A `get` or
  `print` entry may carry `title` (the 8 USDA canning PDFs); else the biggest heading on the first page. Hesperian's
  "3 A woman's body" shows as "Chapter 3: A woman's body", and a book's PDFs keep the page's order (front matter,
  chapters, glossary, index) when most of them were named from the page or manifest; others stay A to Z (Q5 A).
  A folder of 3 or more PDFs is folded under its heading and description ("Show the 27 PDFs"), on the topic pages
  and the All PDF guides page; typing in the filter box opens a folded list that has a match and clearing it folds
  it again (Q2 A). Every PDF row and folder heading shows a small picture of the first page, drawn once per PDF by
  `stage.py link` with `pdftoppm` into `<topic>/covers/` (Q3 C). The PDF search shows "Chapter 3: A woman's body
  in pregnancy · A Book for Midwives, page 12" (Q4 A). Rejected: titles only from the first page (Q1 B), every
  title by hand in the manifest (Q1 C), covers for folder headings only (Q3 A), A to Z chapters. PR: this thread's
  PDF titles PR.

## Working method

- **[DEV]** 2026-12-15: TODO.md lists DEV's hand tests by where they run: on the workstation, on a laptop booted
  from the stick, and on other computers and phones (stick not booted). Every test run from a command line
  gives the exact command to copy, and a long test is split into numbered steps that say what to write down,
  because each step runs long and DEV walks away. Reason: makes a testing sitting efficient and easy to pick up
  again. PR #4.
- **[DEV]** 2026-12-15: DEV's usual build loop is a `make-stick.py --practice` image first, changes tried on it,
  and a real stick only for the final good run. A TODO idea asks to write the practice image itself to the
  stick. PR #4.

- **[DEV + GUESS]** 2026-12-16: **the booted laptop shows the laptop's own clock** (DEV A1, with Portugal as a
  second region), not New York time: `chroot-setup.sh` sets the UTC zone, reads the hardware clock as local time
  (`/etc/adjtime` LOCAL) and masks `systemd-timesyncd`, so the laptop's clock is never changed. [GUESS: right on
  most Windows laptops, UTC on Macs and Linux laptops.] Rejected: keeping New York time with a "Lisbon time" line
  (suggested), picking a zone at boot (no way to know where the laptop is offline). PR: this thread's Portugal PR.

## Phase 3 (WiFi hotspot)

- **[DEV]** 2026-12-15: START-HERE.pdf now has the phone steps (join `Emergency-Info`, stay connected, open
  info.lan or scan the codes, the USB WiFi adapter hint), and the "coming later" box is gone. It stays three pages:
  the section 4 booting text was made shorter to make room. PR: this thread's PR.
- **[DEV]** 2026-12-15: when the hotspot could not start (`hotspot-status` `no-wifi`, `no-ap` or `failed`), the
  home page shows a yellow box that says why, with the USB WiFi adapter hint ("AP mode"). It does not show when
  the family turned the hotspot off (`HOTSPOT="off"`). `hotspot.sh` rebuilds the pages after a failure.
  PR: this thread's PR.
- **[DEV]** 2026-12-15: two QR codes on the phone card only (join the WiFi; open the home page), not on the
  home page's phone strip. They are drawn at boot by our own standard-library encoder (`qrmake.py`, checked
  against the python-qrcode package and a decoder). Reason: no new Python package on the laptop. PR: this
  thread's PR.

- **[DEV]** 2026-12-15: the hotspot's WiFi name stays `Emergency-Info` (`HOTSPOT_SSID`). It worked on DEV's
  phones and laptops, including the other kind of phone and more laptops. PR #4.

- **[DEV + GUESS]** 2026-12-17: phones saw no `Emergency-Info` network on DEV's real laptop, although the home
  page showed the phone strip and QR codes (DEV Q1: b). DEV wrote the stick with `restore_image.py` from an
  archive packed by make-stick's image after `--practice --boot`. [GUESS: cause: `vm-test.sh --wifi` had added
  `modules-load=mac80211_hwsim` to the image's boot menu for good, so the laptop loaded the pretend WiFi chip and
  the hotspot was made on it.] Now `vm-test.sh --wifi` takes it out again when the VM is closed, `--remove-wifi`
  cleans an older image, and `archive_image.py pack` refuses an image whose boot menu still has it. Also `hotspot.sh` waits for NetworkManager to have the WiFi
  device ready before asking for the hotspot (at boot it is "unavailable" while wpa_supplicant starts, and a
  request then fails at once), asks up to three times with NetworkManager's error in the journal, prefers a real
  WiFi chip to `vm-test.sh --wifi`'s pretend one (`mac80211_hwsim`), waits 30 s instead of 20 s for the chip and
  allows 360 s for the service. `packages-keep.txt` keeps `wpasupplicant`; the boot log (menu entry 3) gains
  `wifi.txt`. Rejected: a "Start WiFi" button (not needed if start-up works). PR: this thread's hotspot PR.
- **[GUESS]** 2026-12-23: DEV reported that `info.lan` gives "This site can't be reached" in the phone's browser while
  the sign-in window works. The home page now shows a phone a **Use my web browser** button, after which that
  phone's Internet checks get the answer they expect (`hotspot.sh`, `/run/emergency-info/phones/`), so the phone
  uses the WiFi for its browser. [GUESS: cause, read in Android's NetworkMonitor and CaptivePortalLogin source, not
  yet seen on a phone.] Also: dnsmasq answers IPv6 and HTTPS look-ups with "none" instead of an error, and https is
  refused at once. DEV's phone the same day (Private DNS Automatic): in airplane mode with WiFi on, `http://10.42.0.1`
  opened and the name did not, so the phone pages, START-HERE.pdf and the second QR code give the number first.
  Chrome's code was `DNS_PROBE_FINISHED_NO_INTERNET`. [GUESS: Chrome's "Use secure DNS" is set to a provider, so it
  never asks the laptop; desktop Chromium set that way gives the same code and still opens the number. The laptop
  cannot fix that.] Not chosen: `HOTSPOT_PHONE_CHECK=online` for every phone (no sign-in window, and Android then
  asks whether to keep a WiFi with "limited" Internet). PR: this thread's PR.

## Content (manifest)

- **[DEV]** 2026-12-20 (Q1, A1): an HTTP 500 gets the same one site-friendly, browser-like retry as 403, 429 and
  503 (`fetch.REFUSED_STATUS`). Reason: nps.gov's Appalachian Trail maps page answered 500 to this program at
  DEV's home but opened in a browser, and stopped make-stick at step 3 twice. Same PR: a failed look-up of an
  `into:` entry whose files from the last download are still in the store is a NOTE, not a stop. Rejected:
  leaving 500 as a plain failure. PR: #32.
- **[DEV]** 2026-12-16: the FDA medicine labels book (`med-fda-drug-labels`) is 28 MB in the manifest, as the
  booted usb512 practice image showed, not the 300 MB guess (every profile 0.27 GB smaller). Whether 28 MB is the
  whole book is a TODO check. PR: this thread's VM-check polish PR.
- **[DEV]** 2026-12-15: the FCC rules item (47 CFR Parts 97 and 95) downloads through govinfo's link service
  (`https://www.govinfo.gov/link/cfr/47/97?link-type=pdf`), which redirects to the newest yearly CFR edition,
  so no one has to bump the year. Rejected: bumping the year by hand each edition. PR: this thread's PR.
- **[DEV]** 2026-12-15: WikiHow stays on usb512 and usb1tb after a re-check. Kiwix still lists no current
  wikiHow build, the 2023-03 archive file is unchanged (51.26 GB), and usb512 keeps 20.4% free with the real
  map sizes. It is the first item to drop if the real Khan Academy size pushes usb512 under 20% free.
  PR: this thread's PR.
- **[DEV + GUESS]** 2026-12-15: house numbers (`map-house-numbers`, usb128 and up) now cover CT, DE, MD, MA, NH
  and VT as well as NJ, PA, NY and ME (DEV: "work the house numbers for CT, DE, MD, MA, NH and VT"). Statewide
  OpenAddresses files for CT, MD, MA, NH and VT; Delaware's three county files (Kent, New Castle, Sussex),
  because OpenAddresses' Delaware statewide run of 2026-12-11 has no house numbers in it (all 532 k rows fail
  the number check). `download` builds the stored folder again when the list of sources changes, and a source
  with no usable address is a WARNING whose state stays out of the page's list. Size 385 MB **[GUESS: 251 MB
  measured plus 8.5 M addresses at the same bytes per address]**; usb512 keeps 20.4% free (1.7 GB above the
  20% line). Rejected: Delaware statewide (no numbers); the MD county files (newer, but 23 files for the same
  state). PR: this thread's PR.
- **[GUESS]** 2026-12-16: **Browse Wikisource** (TODO later idea from DEV A1 2026-12-10; DEV picked it 2026-12-15).
  New item `wiki-wikisource-browse` on every profile (each has a Wikisource ZIM), fetch kind `wikisource`
  (content/wikisource_browse.py): the category trees under the main page's "Explore Wikisource" links (Authors and
  Works by era, genre, nationality, subject and type) read with the MediaWiki API, breadth first, 3 levels below
  each, at most 4000 categories, one request a second with `maxlag=5`, the honest User-Agent and no browser-like
  retry (robots.txt keeps crawlers off `/w/`). `stage.py index` step 3 keeps only the authors and works in the
  profile's Wikisource ZIM (`zimdump list`) in `browse.json`. On the laptop, `wikisource.html` + `wikisource.js`
  show one category at a time (#c=..., so Back works), with a filter box that looks through every author and
  work on the first view; linked as a row right under the Wikisource book on the Wikipedia page. Size about
  10 MB **[GUESS]**. Rejected: the Wikimedia SQL dumps (`categorylinks`, `page`, `linktarget`: hundreds of MB to
  download and a schema that changed in 2025); one HTML page per category (thousands of small files, each
  taking a whole exFAT cluster); filtering at boot (the boot has no list of a ZIM's pages without reading it).
  PR: this thread's Browse Wikisource PR. (The API part was replaced the same day, next entry.)
- **[DEV]** 2026-12-16: **Browse Wikisource reads the Wikimedia SQL dumps, cached**. DEV's first real build sat
  on the API crawl for over half an hour with no sign of progress ("there has to be a better way"; "yes, the
  dumps plus the cache"). The `wikisource` fetch kind now downloads `categorylinks`, `linktarget` and `page`
  from dumps.wikimedia.org/enwikisource/latest/ (320 MB on 2026-12-01, kept in `work/wikisource-dumps/<date>/`)
  and reads them locally: every category below the roots, no depth or 4000 cap (12,054 categories, 313,095
  authors and works, 612 s, 0.6 GB memory in the cloud). The lists are stored as `categories.json.gz` (14 MB)
  and built again only when 30 days old (`max_age_days`). Because the full lists are 72 MB as JSON, `index`
  now writes `browse.json` (category names and counts) plus 64 `browse-NN.json` files, and the page loads one
  per category; the filter box looks through category names only, with a link to the Kiwix search for titles
  **[GUESS]**. Long builds now also log what they are doing to the progress log. Kept: the API crawl as a
  fallback (an `api.php` URL). Rejected: keeping the API crawl as the default (1 request/s, an hour or more,
  429 in the cloud); one 72 MB file for the page (too slow on a phone). PR: 19.
- **[DEV + GUESS]** 2026-12-16: **Portugal is a second region on the same drive**, next to the US (DEV A1s in the
  Portugal thread): maps, house numbers and Portuguese emergency information; pages stay in English, and every
  piece of content is for an English-speaking reader (no Portuguese-language ZIMs). New items on every profile:
  `map-streets-portugal-z15` (Protomaps zoom 15, about 600 MB **[GUESS]**) and `map-terrain-portugal` (about
  250 MB **[GUESS]**), covering the mainland, Madeira and the Azores (`content/regions/portugal.geojson`, Natural
  Earth, public domain); `rep-portugal-safety` (UK government travel advice for Portugal printed to PDF, OGL v3).
  `map-house-numbers` adds OpenAddresses `pt/countrywide` (INE, CC BY 4.0, 5.9 M rows, about a third without a
  number; +60 MB **[GUESS]**) on usb128 and up, like the US. The map page keeps opening on Camden/Burlington and
  gets "US" and "Portugal" buttons beside the search box (manifest `map_page: jump:`). Search takes Portuguese
  addresses ("Rua Augusta 12, Lisboa", "Rua das Flores, 12, Lisboa, Portugal"; towns are in "PT" from
  `states.geojson`) and English town names ("Lisbon"). Help now: "Call 911 (112 in Portugal)" and a line with
  112, SNS 24 and the CIAV poison line. Totals (`totals.py`): about 0.9 GB more per profile; usb512 keeps 20.2%
  free, usb64 19%, usb128 21%, usb256 13%, usb1tb 24%. Rejected: a separate Portugal build; Portuguese
  Wikipedia and other Portuguese ZIMs (2-25 GB, not readable for the household); house numbers on usb64; a
  Lisbon start view. PR: this thread's Portugal PR.
- **[DEV]** 2026-12-22: whole-US street maps with house numbers are wanted on usb128 and up, as a TODO.md item for
  later ("Add it to the TODO.md for 128 GB and up"); nothing built yet. Reason for leaving out usb64: the
  zoom 15 US street map would use all its free space. Sizes, sources and known gaps are in the TODO item.
  PR: this thread's PR.
- **[DEV]** 2026-12-23: usb512 gets 16 more Project Gutenberg subjects, picked by DEV from all 36: music (M),
  American literature (PS), German/Dutch/Scandinavian (PT), Slavic (PG), Greek and Roman (PA), general (PN),
  Middle Eastern (PJ), Indian and Persian (PK), East Asian/African/Pacific (PL) and Celtic (PB) literature, Native
  American languages and Esperanto (PM), and the language classes PE, PC, PF, PD and P. The 9 already there stay:
  25 subjects, 71.4 GB, about 31,000 titles (Project Gutenberg's catalog, not counted in the ZIMs). usb512's
  free-space line goes from 20% to 15%, with 2.2 GB of it held for the whole-US house numbers. `totals.py`:
  347.9 to 368.9 GB, 90.1 to 69.1 GB free (21% to 16%; 15.3% with the hold). Not picked (usb1tb only): history,
  fine arts, English literature, general works, religion and philosophy, social sciences, French/Italian/Spanish
  literature, bibliography, political science, law, Hungarian and Finnish literature. This replaces the 20% line
  in the 2026-12-15 WikiHow entry above. PR: this thread's PR.
