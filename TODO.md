# TODO

Open work only. DEV's hand tests come first, grouped by where they run (DEV, 2026-12-15), so one sitting at
the workstation or one boot of the stick clears as many as possible. Every test run from a command line gives
the exact command to copy; a long test is split into numbered steps that say what to write down, so it can be
left running and picked up again (DEV, 2026-12-15). Add a new item (`- [ ]`) at the bottom of its group. When
an item is finished, delete it: git history and [DECISIONS.md](DECISIONS.md) are the record (DEV, 2026-12-09).
If part of a finished item is still open, replace it with a new item for just that part.

**Before any workstation command below**, open a terminal in the repo folder and run these once. They load the
build folder and output folder that `make-stick.py` saved, and the Python packages:

```
cd ~/emergency-info            # or wherever the repo is
. venv/bin/activate
. ~/.config/emergency-info/config
OUT="${INFO_PREPPER_OUT:-$INFO_PREPPER_ROOT}"; echo "root: $INFO_PREPPER_ROOT  out: $OUT"
```

Your usual way of working (DEV, 2026-12-15) is a practice image first, changes tried on it, and a real stick
only for the final good run. The tests below that write a real stick say so in their title.

## DEV: tests on the workstation

- [ ] **PDF search index, first real run** (long: hours with OCR **[GUESS]**). Covers three open numbers: each
      PDF text ZIM's size (today a guess of a quarter of the PDFs, plus the PDFs inside), the scanned-page count,
      and the street map search size and time per profile.
      1. Run it with a timer and keep the screen output in a file (you can walk away):
         ```
         time python3 content/stage.py index --profile all 2>&1 | tee ~/index-all.log
         ```
      2. When it ends, run:
         ```
         python3 content/totals.py --root "$INFO_PREPPER_ROOT" > ~/totals-real.txt
         ```
      3. Send back `~/index-all.log` (its "Total PDF text ZIMs" lines and the `real` time at the end) and
         `~/totals-real.txt`. A session then fixes `PDF_TEXT_RATIO` in content/totals.py and replaces the
         [GUESS]es in content/README.md and docs/search-recommendation.md. If usb1tb (every US street) takes
         too long, it drops to Northeast + Southeast + Midwest.
- [ ] **Bigger sticks, real stick** (long: hours per stick). 512 GB worked completely (DEV, 2026-12-15). Still
      to do: the 1 TB stick, which had trouble, and 128 GB and 256 GB sticks when you have them.
      1. Plug in the stick and run (pick the profile for its size: `usb128`, `usb256` or `usb1tb`):
         ```
         ./make-stick.py --profile usb1tb
         ```
      2. Answer the questions at the start, then walk away. To watch from another terminal:
         `tail -f "$INFO_PREPPER_ROOT"/work/make-stick/progress.log`
      3. If it fails, send the last 60 lines: `tail -n 60 "$INFO_PREPPER_ROOT"/work/make-stick/progress.log`
- [ ] **One-image build, timed** (long; three runs on the same size of stick). Shows that a second stick and a
      rewrite after a small change are much faster than the first.
      1. First stick: `./make-stick.py --profile usb64`. When it ends, write down three things from the
         screen: the image build time (step 7), the write and read-back times and MB/s (step 10), and the
         image's disk use printed at the very end.
      2. Second stick of the same size: same command. Write down how long steps 7 to 9 took (they should take
         only seconds to minutes).
      3. Make a small change (for example edit one line in `content/manifest.yaml` and put it back afterwards),
         plug the **first** stick back in and run the same command again. Step 10 should say "--compare" and
         how much differed; write down its time.
      4. Send back the notes and `"$INFO_PREPPER_ROOT"/work/make-stick/progress.log` (every step's time is in
         it, which also gives the real copy, build and write times the docs still guess).
- [ ] **Quick update on a real stick** (writes a real stick; time unknown, it depends on what is new). First real
      run of `--update`; use a finished stick you can afford to make again.
      1. Plug in the stick and preview (changes nothing; use the profile it was made with):
         ```
         ./make-stick.py --profile usb512 --update --dry-run
         ```
      2. Run it (add `--container` if you build that way), type the stick's name, and walk away once it downloads:
         ```
         ./make-stick.py --profile usb512 --update
         ```
      3. Write down the "To copy: ... To delete: ..." line, how long steps 6 and 7 took, and PASS or FAIL.
      4. Boot a laptop from the stick and open one book or PDF that changed.
      5. Send back the notes and, on a FAIL, `tail -n 60 "$INFO_PREPPER_ROOT"/work/make-stick/progress.log`.

## DEV: tests on a laptop booted from the stick

Boot a laptop from a finished stick. "Phone" means a phone on the stick's WiFi hotspot (`Emergency-Info`).

- [ ] Wikis and collections: does each book show its own logo (Kiwix's picture), not just its first letter?
- [ ] Help now row, the Maps and Medical pages and the top bar: look at them on the laptop and a phone (first
      real boot after the redesign) and list anything to change.
- [ ] Text size: press it up to Extra large on the home, Medical and Help now pages, on the laptop and a phone,
      and say if anything is cut off or too big. Print the Help now page once and check it fits one sheet.
- [ ] Read the 48 PDF names and one-line descriptions on the topic pages and the PDF shelf, and list any to
      change; a session then edits `title`/`about` in content/manifest.yaml.
- [ ] Ask a question: ask a few household questions on the laptop and a phone. Does "Answers sorted by
      meaning." show, and how long does an answer take on the old and the newer laptop?
- [ ] Medicine labels book: try "Compare two medicines" and "Check medicines together" on the laptop and a phone.
      Then check a pair you know, for example ibuprofen and warfarin, and note what the check misses. (Tested
      only with made-up labels.)
- [ ] Grouped search on a **usb128** stick: search a few words and note the time per topic (the 127 GB English
      Wikipedia may be slow from USB).
- [ ] Street map, at close zoom near a state border: any small blank patches? (Possible where a detail region
      ends **[GUESS: rare]**.)
- [ ] Start-up timing log, best on the slow laptop: follow [docs/boot-timing.md](docs/boot-timing.md) steps 1-6
      (boot menu entry "Start-up timing log", stopwatch times, "Save boot logs" icon to a second stick) and
      send the `.tar.gz`; a session then names the slow steps and fixes them.
- [ ] Old Acer (legacy BIOS only) with the **512 GB** stick: does it boot? Its boot partitions sit over 400 GB
      into the drive and some old BIOSes cannot read that far **[GUESS]**. If it fails, old laptops need a
      64 GB stick (the boot partitions cannot move nearer the start).
- [ ] Any laptop with both UEFI and legacy (CSM) on may start the stick in legacy mode if its boot order prefers
      it. Harmless (same system); just note the laptop if you see it.
- [ ] **VM-check fixes, next practice boot** (about 20 minutes; the usb512 VM check of 2026-12-16 passed steps 1-22
      and found the fixes below; DECISIONS.md open guess 12). Pull claude-project, then
      `./make-stick.py --profile usb512 --practice --boot`, and check:
      1. No grey "Connection Established ... connected to the wifi network Emergency-Info" pop-up after start-up.
      2. Firefox: no puzzle piece right of Print, and no separate "Emergency Info — Mozilla Firefox" title bar
         above the tabs (the tabs and window buttons share one row; the 2026-12-16 rebuild still had it, now
         fixed by starting Firefox with its own title bar, [GUESS]: if the window looks odd, e.g. no buttons or
         a double border, say so).
      3. Home page at Text size Extra large: the search box shows the whole "Search or ask: how do I clean a cut?"
         (the buttons may sit under it).
      4. Help now page, Ctrl+P: the preview says 1 sheet.
      5. Search `tourniquet`: the Red Cross manual's result is named "Red Cross First Aid, CPR and AED: ..." or its
         own title, not "Psychological First Aid ..." (needs the index run that make-stick does).
      6. Home page, "Wikis and collections": a "Browse Wikisource by author or subject" line under Wikisource; and
         "How to use this drive (START-HERE.pdf)" above the footer and at the top of the PDF shelf: both open.
      7. Firefox: no bookmarks bar under the address bar.
      8. Medical page, Books: Medical Library, MedlinePlus and WikiMed come first, "Medicine books (Project
         Gutenberg)" near the end; Military Medicine shows a red-cross case icon, not cut-off text.
      9. Wikipedia page, Books: Wikipedia, Wiktionary and the other wikis first. Open Wikipedia: our start page
         with a search box (search `water purification`), "Open a random article" (DEV open guess 13) and
         "Open the book's own start page".
      10. Home page, "Wikis and collections": "wikiHow" (no slogan); the Gutenberg card says "Medicine", not
         "Project Gutenberg Library".
      11. Search `mercury`: no "(disambiguation)" result; band, film or album matches come last in a book.
      12. Browse Wikisource, filter `american`: "American ..." groups first, biggest first; "African-American
         ..." further down.
- [ ] **New look and Kids, on a real laptop and a phone** (about 15 minutes; passed in the VM 2026-12-16):
      1. Real laptop: boot splash, boot menu, desktop and Firefox toolbar as in the VM; note anything different.
      2. Phone on the hotspot: add the home page to the home screen; the app icon should be the shortcut's icon.
      3. Phone: open the Kids card and one book from each group; write down anything to change.
- [ ] **Phone help** (about 10 minutes; DEV A4-A6 2026-12-15):
      1. On a laptop with no working WiFi (`make-stick.py --practice --boot` gives the VM a pretend WiFi chip, so the
         box does not show there): the home page should show a yellow box "Phones cannot connect to this laptop:
         this laptop has no WiFi that works here..." near the top. Note the wording you want.
      2. On a laptop with WiFi: press **Phone** in the top bar. Point an **Android** phone's camera at the first
         square code: does it offer to join `Emergency-Info`, and does it join? Then the second code: does it
         open the home page? Repeat with an **iPhone**.
      3. Print the phone card once (Ctrl+P): are both codes sharp and do they still scan from paper?
      4. Read the new "Phones and tablets" lines at the end of section 4 of START-HERE.pdf and note anything to change.
- [ ] **info.lan in the phone's own browser** (about 5 minutes; needs a stick or image built after 2026-12-23):
      1. Android phone, **mobile data on**: forget `Emergency-Info` in the WiFi settings, join it again and open the
         "Sign in to network" window. The home page should start with "On a phone? Use your own web browser".
      2. Tap **Use my web browser**. Write down what happens to the window (closes by itself, or stays).
      3. Open Chrome and go to `http://10.42.0.1`, then `info.lan`. If one fails, write down the small grey code on the
         error page.
      4. Turn the phone's WiFi off and on. Does it rejoin, what does it ask, and does `info.lan` still open?
      5. Repeat 1 to 4 with an iPhone (the window should show **Done** after step 2).
- [ ] **Browse Wikisource** (about 5 minutes; after the first real download and an index run). On the Wikipedia
      page, a "Browse Wikisource" row sits right under Wikisource. Open it:
      1. (Groups and the `american` filter passed in the VM, 2026-12-16.) Open "Authors by nationality", then a
         country: the authors open in the Wikisource book.
      2. Back (the browser's) returns to the list you came from.
      3. On the first view, type `american` in the Filter box: categories such as "American authors" show,
         plus a link that searches the Wikisource book for the word.
      4. Repeat on a phone on the hotspot. Note anything slow (each category loads one file of about 1 MB
         **[GUESS]**) or any list you want added or dropped.
- [ ] **WiFi hotspot at start-up, on the laptop where it failed** (about 10 minutes; DEV 2026-12-17: phones saw no
      network). The stick must come from an image without the VM's pretend WiFi chip: run
      `bash phase2/vm-test.sh --image "$INFO_PREPPER_OUT"/work/make-stick/practice-usb512.img --remove-wifi`, pack
      a new archive and restore it (an older archive keeps the pretend chip; `archive_image.py pack` now refuses one).
      1. Boot the stick. Wait 2 minutes after the home page shows. Does the phone strip show, and does a phone
         see `Emergency-Info`?
      2. If not: open a Terminal and run `cat /run/emergency-info/hotspot-status; journalctl -b --no-pager -u
         emergency-info-hotspot | tail -n 30`; paste both in a thread.
      3. For the full picture, restart, pick boot menu entry 3 (start-up timing log), use "Save boot logs" to copy
         the `.tar.gz` to a second stick; `wifi.txt` in it says why.
- [ ] **Laptop clock, on a real laptop** (a minute; the VM showed UTC, as expected there). Look at the clock in the
      corner of the screen and write down what it shows, the real local time, and whether the laptop normally runs
      Windows (DEV A1 2026-12-16: the clock shows the laptop's own time).
- [ ] **PDFs inside the Kiwix libraries, on a phone** (about 5 minutes; needs an image built after the 2026-12-23 fix;
      passed in an emulated Android browser with a small test library, not on a real phone).
      1. Phone on the hotspot, in the "Sign in to network" window: open Repair, then "A Library of Knots", and tap
         any guide. It should open in the reader with "Page 1 of N". Press **Back**: the list of knots shows again.
      2. The same with "Post Disaster Resource Library", and with "Water Treatment Library" on the Medical page.
      3. Write down the phone model, and any guide that does not open.

## Waiting on DEV's decision

Open choices. Session guesses waiting on DEV are numbered, with suggested answers, at the top of [DECISIONS.md](DECISIONS.md) ("Open guesses").



## Build work

Work a session can do without new decisions from DEV.

- [ ] Ask a question, stage C "meaning search" (docs/ai-assistant.md; DEV A1 2026-12-08): waits on the first real `stage.py index --profile all` run, whose text sizes decide how big the passage vectors get (now 0.3-0.6 GB per profile, [GUESS]). Then: cut the medical, repair and food PDFs (and the medicine labels) into passages on the workstation, store one vector per passage with the same bge-small model, ship them read-only, search them on the laptop. Stages D and E are not planned (DEV: "Stop there")
- [ ] After DEV's phone and tablet test: add the phone section to START-HERE.pdf (draft in docs/mobile-direct.md section 7, DEV A3 2026-12-09), including the list of hotspot-only features (section 5a, DEV A2 2026-12-09), and replace the [GUESS] items in docs/mobile-direct.md with the test results (DEV A15 2026-12-13: the phone test settles them)
- [ ] Rootless build: make `--container` the default and remove the sudo ticket keeper (docs/rootless-build.md item 7). Approved by DEV 2026-12-15; DEV's real-stick `--container` test passed 2026-12-21 (usb64, 62 GB Kingston), so this is ready
- [ ] Practice image name (DEV A1 2026-12-16, option A; after the usb512 VM checks): `<out>/images/<profile>.img`
      instead of `<out>/work/make-stick/practice-<profile>.img`; real-stick images stay `images/<profile>-<bytes>.img`;
      move an existing practice image to the new name on the next run (nothing copied again); update the docs that
      name the old path.
- [ ] `make-stick.py --practice --size standard` replaces the kept stick-size practice image (one practice image
      per profile). If DEV archives often, keep the standard one as its own file (`practice-<profile>-standard.img`).
- [ ] ePub books download instead of opening in the browser (DEV, Kids page test on usb512, 2026-12-20; PDFs open
      fine). Firefox has no ePub viewer, so a book in ePub needs an offline reader page served by nginx (for
      example foliate-js or epub.js copied in, no CDN) that the links open instead. DEV A1 2026-12-20: every
      Prunelle book (`wiki-kids-prunelle`, ePubs inside its ZIM) does it; start there.
- [ ] **Whole-US street maps with house numbers, usb128 and up** (DEV 2026-12-22; not usb64: the zoom 15 US map
      alone would use all its free space). usb256 and up already draw every US street, and usb1tb is set to search
      them all; house numbers cover 10 states and Portugal. Checked 2026-12-22 against the OpenAddresses run list:
      1. `map-house-numbers`: add the other 40 states and DC, about 126 M addresses with a number, 3.8 GB to
         download, 1.8-2.0 GB more on the drive **[GUESS: from the bytes per address of DEV's builds]**.
         Use the statewide sources, except where there is none (AL, CA, GA, HI, IL, LA, NV), it has no house numbers
         (NE) or it is much smaller than the county files (MI): use the county files there. FL is
         `us/fl/statewide2` (2022; `us/fl/statewide` is from 2020), MS is three sources (east, west, partial).
      2. `fetch.openaddresses_sources` keeps one run per source name, but OH, WV and MN list two runs under one
         name: keep both for OH and WV, the newer one for MN. Add a test.
      3. `street_search: [us.geojson]` on usb128, usb256 and usb512 (usb1tb has it).
      4. usb128: `map-streets-us-z15` (17.3 GB) in place of its z13 US, Northeast and Southeast street maps.
      5. Free space after, estimated: usb128 about 12%, usb256 13%, usb512 15.3%, usb1tb 23%, without the
         street search files (size not measured yet). usb512's rule is 15% (DEV 2026-12-23, 2.2 GB held for this;
         `test_usb512_keeps_fifteen_percent_free` counts it, so take the hold out there when this is built):
         measure it before writing that stick.
      6. Known gaps: MO (1.9 M addresses for 2.8 M homes), SD (its statewide file is from 2020), KS and HI are thin;
         the AL and LA county files cover about 85% of the people. Wisconsin: 1.1 M of 3.6 M rows fail
         OpenAddresses' number check; look at why. Say in the docs which states are thin.
      7. Workstation time: an hour or more for the house numbers, several hours for the street search **[GUESS]**.

## Ideas and later

Deferred on purpose or only if needed.

- [ ] Add persistence to the bootable USB to retain bookmarks and other user persistent information. Persistence could use the ~24 GB left unallocated in the 32 GB tail on 128/256 GB sticks (see PLAN.md Phase 2 tail layout) (two earlier items merged)
- [ ] Add a second access control for admin or user-specific features on the Phase 3 server
- [ ] Phase 2: optional fixes for picky firmware, only if a real laptop needs them: a 32-bit `BOOTIA32.EFI` for old 32-bit-UEFI tablets. (The protective MBR "boot" flag now exists as `write-tail.sh --bios-boot-flag`, off by default; not needed on DEV's laptops, 2026-12-08.)
- [ ] Street map: "where am I" (phone GPS) needs a secure (https) page, which the open hotspot does not have; look at a local certificate or a manual "I am here" pin later
- [ ] `make-stick.py --practice`: one rsync per top-level folder in parallel for the first (or `--fresh-image`) copy; about 2x faster in the cloud with exfat-fuse (2026-12-09), not measured on a kernel exFAT driver or a spinning disk. Repeat practice runs already copy only changes (kept image).
- [ ] Revisit auto-merge for thread PRs into claude-project if the repo goes public or moves to GitHub Pro (skipped 2026-12-02 because the private free plan does not allow it; split out of the done auto-merge item)
