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

- [ ] **Khan Academy pick and topo map sizes** (seconds). The map and house-number sizes are real since
      2026-12-15, but the Khan Academy pick was not in that list, and the two USGS topo sets came out about twice
      the size the USGS list gave (Camden-Burlington 1,363 MiB against 688 MB, all of New Jersey 7,491 MiB
      against 3,200 MB). Send back the output of:
      ```
      ls "$INFO_PREPPER_ROOT"/downloads/ | grep -i -E "khan|kolibri"
      du -s --apparent-size --block-size=1M "$INFO_PREPPER_ROOT"/downloads/*khan*
      ls "$INFO_PREPPER_ROOT"/downloads/map-topo-nj-all | wc -l
      ls "$INFO_PREPPER_ROOT"/downloads/map-topo-nj-all | head -5
      ```
      A session then puts the Khan size in the manifest (guessed at 19.6 GB) and finds out whether the topo
      folders hold extra files (then `stage.py cleanup` removes them) or the quads really are that big.
- [ ] **Boot partition sizes** (seconds). The docs guess about 1 GB for the EFI partition and 6.5 GB for Linux;
      they must stay within the 8 GB usb64 tail. Send back the partition table of your newest drive image:
      ```
      ls "$OUT"/images/ "$OUT"/work/make-stick/
      sgdisk -p "$OUT"/work/make-stick/practice-usb64.img      # or one of the images/*.img files listed
      ```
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
- [ ] **Medicine labels book, first real build** (long: downloads about 1.8 GB **[GUESS]**). The manifest guesses 300 MB.
      1. ```
         time python3 content/stage.py download --profile usb64 --only med-fda-drug-labels 2>&1 | tee ~/fda.log
         ls -l "$INFO_PREPPER_ROOT"/downloads/med-fda-drug-labels/
         ```
      2. Send back the `ls` line and the `real` time. Then open the book in Kiwix and look up a medicine you
         have at home and one situation page; say if anything looks wrong.
- [ ] **Link check from home** (minutes). The cloud got 403 from fema.gov, cisa.gov, aphis.usda.gov and
      static.e-publishing.af.mil (copies from archive.org and others are used today); the UC Irvine CERT copy and
      the Texas FEMA P-320 copy may move. It also times the check with all cores (it took about 5 min one at a
      time):
      ```
      time python3 content/stage.py check --profile all
      ```
      Send back the `real` time and the report it names at the end (`$INFO_PREPPER_ROOT/work/check-all.md`).
      A session then also replaces the `size_guess` sizes (phrasebooks, UMaine prints, police checklists).
- [ ] **Old sticks with an extra "writable" partition** (minutes per stick). Sticks booted before the
      `nopersistent` fix (2026-12-13) got a partition at the end that saved changes between boots.
      1. Plug in the stick and find its name (the size tells you which): `lsblk -d -o NAME,SIZE,MODEL,TRAN`
      2. `sudo sgdisk -p /dev/sdX` (your stick's name for sdX). Only partitions 1-4 listed: nothing to do.
      3. A partition 5 (4 with `--no-bios`): `sudo phase2/write-tail.sh --yes --replace /dev/sdX` removes it.
      4. Boot it twice, then run step 2 again: it should still list only 1-4.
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
- [ ] **Rootless build, real stick** (long). `--practice --container` worked (DEV, 2026-12-15); the real stick is
      still to do. When it passes, a session makes `--container` the default (see Build work).
      1. Plug in the stick and check that you may write it without sudo: `getfacl /dev/sdX` should list your
         user name (find sdX with `lsblk -d -o NAME,SIZE,MODEL,TRAN`). If not: log out and back in once.
      2. `./make-stick.py --profile usb64 --container` (no password should be asked).
      3. Send back `tail -n 60 "$INFO_PREPPER_ROOT"/work/make-stick/progress.log`, and say whether the screen
         was locked during step 10 (the write may need you logged in at the desktop **[GUESS]**).
- [ ] **Practice image to real stick** (long: one practice run, then the write to the stick). A practice
      image made at the stick's exact size is the one the real run writes, so the real run copies only what
      changed since the practice run (PR "write the practice image to the stick").
      1. Plug in the stick you will use. Find its name (sdX): `lsblk -d -o NAME,SIZE,TRAN,MODEL`
      2. Practice at its exact size (it only reads the stick's size; nothing is written to it):
         ```
         ./make-stick.py --profile usb512 --practice --size /dev/sdX --container
         ```
         Step 6 should say "exactly the size of sdX (... bytes; nothing is written to it)". Write down the
         time of step 7. Later practice runs keep that size without `--size`.
      3. When you are happy with it, the real run on the same stick:
         ```
         ./make-stick.py --profile usb512 --container
         ```
         Step 6 should say "It is your practice image", step 7 should copy almost nothing, and step 10 writes the
         stick. Write down the times of steps 7, 9 and 10.
      4. Send back the notes, `tail -n 80 "$INFO_PREPPER_ROOT"/work/make-stick/progress.log`, and the copy
         speed lines from step 2's practice run (the index now gives way to the copy on a hard disk; it ran at
         10.7 MB/s before):
         ```
         grep -E "MB/s of new data|computer: load" "$INFO_PREPPER_ROOT"/work/make-stick/progress.log | tail -n 40
         ```
- [ ] **Checksum check progress lines** (long: reads every file of the profile once). The checksum check
      (make-stick step 9 on a new image, `stage.py verify`) now prints a line every 30 seconds with files and
      GB done of the total, the percent, the speed now, the time so far and the time left (PR "whole-job
      progress for the checksum check").
      1. Check the staging folder the same way step 9 checks the image (reads every file; nothing is written):
         ```
         cd ~/emergency-info && . venv/bin/activate
         python3 content/stage.py --root "$INFO_PREPPER_ROOT" verify --profile usb512
         ```
      2. Every 30 seconds a line like `progress: 37 of 1204 files, 41.20 GB of 380.00 GB (11%), 85.3 MB/s now,
         9:12 so far, about 1:06:00 left` should appear. Write down the first "about ... left" and the real
         time it took (the last line says "took ...").
      3. The same lines are in the progress log while a make-stick run is checking:
         ```
         grep "checksums progress" "$INFO_PREPPER_ROOT"/work/make-stick/progress.log | tail -n 5
         ```
      4. Send back the notes from step 2 (they replace the old 30-100 MB/s guess).
- [ ] **Fake-drive check on a real stick** (about 1 minute; new in the fake-stick PR). It writes about 30 spots
      of 1 MiB and puts back what was there, so the stick's content is unchanged.
      1. Plug in a stick you can spare. Find its name (sdX): `lsblk -d -o NAME,SIZE,TRAN,MODEL`
      2. Run the check by itself (type `/dev/sdX` when it asks):
         ```
         cd ~/emergency-info && sudo venv/bin/python usb/probe_drive.py --yes /dev/sdX
         ```
         It should end with `OK: /dev/sdX kept all NN test spots`. Write down how many seconds it took.
      3. If the stick had files on it, check they still open.
      4. On the next real run (`./make-stick.py --profile <profile> --container`), right after you type the
         drive's name, it should print "Checking that /dev/sdX really holds ... GB" and go on to the downloads.
      5. Send back the times and anything that looked wrong. (If you ever buy a suspiciously cheap big stick,
         step 2 on it should end with `FAIL: ... it wraps around` or `... was not kept`.)
- [ ] **Clean up replaced files now and then** (seconds). Refreshed downloads move the old copy to
      `work/replaced/`, and nothing deletes it yet. After you have checked a refreshed file:
      ```
      du -sh "$INFO_PREPPER_ROOT"/work/replaced/ && ls "$INFO_PREPPER_ROOT"/work/replaced/
      rm -r "$INFO_PREPPER_ROOT"/work/replaced/
      ```
- [ ] **House numbers for CT, DE, MD, MA, NH and VT, first build** (about 20 minutes: 0.28 GB to download, then
      a rebuild of all ten states, about 12 minutes **[GUESS]**). The house-number folder already in your store
      is built again by itself, because its list of sources changed.
      1. Download and build (leave it running):
         ```
         python3 content/stage.py download --profile all --only map-house-numbers 2>&1 | tee ~/house-numbers.log
         ```
      2. Check the log. The first line for the item should say `in store, build again (new sources: ...)`, and
         every source should have a count of addresses. There should be no `WARNING` line (a WARNING means
         OpenAddresses' newest run of that source has no house numbers, as Delaware's statewide file does now):
         ```
         grep -E "build again|addresses|WARNING" ~/house-numbers.log
         ```
      3. Write down the size and the states:
         ```
         du -s --apparent-size --block-size=1M "$INFO_PREPPER_ROOT"/downloads/map-house-numbers/
         python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d['states'], d['count'])" "$INFO_PREPPER_ROOT"/downloads/map-house-numbers/house-numbers/index.json
         ```
      4. Send back the output of steps 2 and 3. A session puts the real size in the manifest (guessed at 385 MB)
         and re-checks usb512's 20% free (1.7 GB above the line with the guess).
- [ ] **Kids page on your usb512 staging folder** (about 5 minutes, no stick needed). The home page has a new
      Kids card (usb512 and usb1tb) that opens one page with the children's books.
      1. Start the test container on the staged content:
         ```
         bash phase2/test-container.sh --content "$INFO_PREPPER_ROOT"/staging/usb512/info_partition
         ```
      2. Open the address it prints (http://127.0.0.1:8088/). The Kids card should be last in "By topic" and say
         "6 books" on usb512 (Vikidia, Prunelle, Khan Academy household pick, TED kids, PhET, K-12 LibreTexts;
         usb1tb adds Book Dash and TED-Ed) **[GUESS: the count is from the manifest, not a real build]**.
      3. Open it. Write down any book you want added (for example Project Gutenberg "Fiction and children's
         books", left out because it is mostly grown-up fiction) or taken off, and any wording to change.
      4. Stop the container: `bash phase2/test-container.sh --stop`.
- [ ] **Archive a drive image and restore it to a stick** (DEV 2026-12-15; about 3-5 hours, mostly unattended).
      Needs zstd (`sudo apt install zstd`), an archive folder with room (a usb512 image packs to roughly its
      content size, about 350 GB [GUESS]) and a spare stick of the same class. Do not start it while a
      make-stick run is going: pack refuses then.
      1. Make the standard-size practice image (hours if everything is copied; the size is new, so it is):
         ```
         ./make-stick.py --profile usb512 --practice --size standard
         ```
         Write down that it says "the usb512 standard size, 480,000,000,000 bytes" and PASS. Note: this
         replaces your kept practice image (there is one practice image per profile), so your next
         `--practice --size /dev/sdX` run for a real stick copies everything again.
      2. Pack it (about 1-2 hours on a hard disk [GUESS]); put your archive folder in place of the path:
         ```
         mkdir -p /media/$USER/ARCHIVE/emergency-info
         python3 usb/archive_image.py pack "$OUT"/work/make-stick/practice-usb512.img --to /media/$USER/ARCHIVE/emergency-info
         ```
         Write down the time, the number of chunks and the size on the "Done" line.
      3. Check the archive as a later reader would (about 30-60 minutes):
         ```
         A=$(ls -d /media/$USER/ARCHIVE/emergency-info/usb512-480000000000-* | tail -n 1); echo "$A"
         python3 "$A"/restore.py verify --full
         ```
      4. Restore and write the spare stick (plug it in after the first lsblk; about 2-3 hours):
         ```
         lsblk -d -o NAME,SIZE,TRAN,MODEL,SERIAL
         python3 "$A"/restore.py restore --img "$OUT"/restored-usb512.img
         sudo python3 "$A"/restore.py restore --img "$OUT"/restored-usb512.img --write /dev/sdX
         ```
         (`/dev/sdX`: the stick's line from lsblk.) Write down the stick's size in bytes, the time and whether it
         ended with "The stick holds exactly the image".
      5. Boot a laptop from that stick and check the home page, a map and a Wikipedia page open. Then delete
         `"$OUT"/restored-usb512.img`. Send back the notes from steps 1-5.
- [ ] **Browse Wikisource, first real download** (about 15 minutes: 320 MB of Wikimedia dumps, then about
      10 minutes reading them). The progress log shows each pass (`fetch: Wikisource category lists: ...`).
      1. Download, then index one profile:
         ```
         time python3 content/stage.py download --profile usb64 --only wiki-wikisource-browse 2>&1 | tee ~/wikisource.log
         python3 content/stage.py index --profile usb64 --no-ocr --no-maps 2>&1 | grep -i wikisource
         ```
      2. The download log should end with `... categories, ... authors and works`; the index line says how many
         of them are in your Wikisource book (`... of ... authors and works are in wikisource_en_all_nopic_...`).
         A small first number (say under half) means the Kiwix book names its pages differently **[GUESS]**.
      3. Run the download line again: it should say the item is already in the store (the lists are kept for
         30 days) and finish in seconds.
      4. Send back the `real` times, those lines and
         `du -sL --apparent-size --block-size=1K "$INFO_PREPPER_ROOT"/staging/usb64/info_partition/05-wikipedia/wikisource-browse/`.
         A session then puts the real size in the manifest (85 MB guessed).
- [ ] **Portugal, first real download** (DEV A1 2026-12-16; about 20-40 minutes **[GUESS]**, mostly the two
      map extracts; needs `pmtiles`).
      1. Download the four items (the house numbers are built again because Portugal joins their list):
         ```
         time python3 content/stage.py download --profile usb128 --only map-streets-portugal-z15,map-terrain-portugal,rep-portugal-safety,map-house-numbers 2>&1 | tee ~/portugal.log
         ```
      2. Send back the `real` time, the line `pt/countrywide: ... addresses` from the log, and the sizes:
         ```
         du -sL --apparent-size --block-size=1K "$INFO_PREPPER_ROOT"/downloads/map-streets-portugal-z15 "$INFO_PREPPER_ROOT"/downloads/map-terrain-portugal "$INFO_PREPPER_ROOT"/downloads/rep-portugal-safety "$INFO_PREPPER_ROOT"/downloads/map-house-numbers
         ```
         A session then puts the real sizes in the manifest (600, 250, 1 and 445 MB guessed) and checks usb512
         still keeps 20% free.
      3. Open `"$INFO_PREPPER_ROOT"/downloads/rep-portugal-safety/portugal-travel-advice.pdf`: every section
         (safety, health, getting help) should be there, not just the first page.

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
- [ ] **New look** (one boot of a practice image in the VM, then one real laptop; about 15 minutes). Build a
      practice image with the change, then:
      1. `python3 make-stick.py --practice --boot` (runs the build, then opens the VM window).
      2. Boot splash, boot menu and desktop: the app icon above "Emergency Info", and the two lines "No Internet
         needed." / "Everything here runs from the bootable USB flash drive." Note anything cut off.
      3. Firefox: the toolbar should show only Back, Forward, Reload, Home, the address bar, zoom, Print and
         (after a download) Downloads, with the bookmarks bar "Emergency information" and "PDF books" below it.
         No account button, Firefox View, extensions puzzle piece, sidebar or separate search box
         **[GUESS: the toolbar layout is set as a default; a Firefox version change may reset it]**. Write down
         anything else still on screen that you want gone.
      4. Type `burn` in the address bar and press Enter: it should open our search page with results (not a
         "Hmm. We're having trouble" page). Open a new tab: it should be blank.
      5. The browser tab and the top bar of the home page show the app icon; the desktop "Home page" icon is the
         app icon.
      6. On a phone on the hotspot: add the home page to the home screen; the app icon should be the shortcut's icon.
- [ ] **Phone help** (about 10 minutes; DEV A4-A6 2026-12-15):
      1. In the VM from the "New look" test (it has no WiFi): the home page should show a yellow box "Phones cannot
         connect to this laptop: this laptop has no WiFi that works here..." near the top. Note the wording you want.
      2. On a laptop with WiFi: press **Phone** in the top bar. Point an **Android** phone's camera at the first
         square code: does it offer to join `Emergency-Info`, and does it join? Then the second code: does it
         open the home page? Repeat with an **iPhone**.
      3. Print the phone card once (Ctrl+P): are both codes sharp and do they still scan from paper?
      4. Read the new "Phones and tablets" lines at the end of section 4 of START-HERE.pdf and note anything to change.
- [ ] **House numbers for the six new states on the map** (about 5 minutes; after the "House numbers for CT, DE,
      MD, MA, NH and VT, first build" test, on a usb128 or bigger practice image: `python3 make-stick.py --practice --boot`).
      1. Open the street map and search each address below. The pin should land on the building, with no
         "not on this drive" note **[GUESS: these state capitol addresses are in the address lists]**:
         `210 Capitol Ave, Hartford, CT`; `411 Legislative Ave, Dover, DE`; `100 State Circle, Annapolis, MD`;
         `24 Beacon St, Boston, MA`; `107 N Main St, Concord, NH`; `115 State St, Montpelier, VT`.
      2. Zoom in to street level (zoom 17) in one of those towns: small house numbers should show on the houses.
      3. Search `12 Main St, Providence, RI` (Rhode Island is not added): the note should say "House numbers for
         Rhode Island are not on this drive (only CT, DE, MA, MD, ME, NH, NJ, NY, PA, PT, VT)". Write down any
         address that put the pin in the wrong place.
- [ ] **Kids card and page** (about 5 minutes, a usb512 or usb1tb stick; DEV TODO idea 2026-12-15):
      1. On the laptop, the home page's "By topic" view should end with a purple **Kids** card ("Learn, read and
         play (for children)"). Press it.
      2. The Kids page lists the books under "Read and look things up", "Lessons and videos" and "Science and
         school books". Open one book from each group: each should open in Kiwix.
      3. Type `math` in the Filter box: only matching books stay.
      4. Press **Night**, then **Text size** up to Extra large: note anything cut off.
      5. Repeat steps 1-2 on a phone on the hotspot.
      6. Write down anything to change (the card's words, the groups, books to add or drop).
- [ ] **Browse Wikisource** (about 5 minutes; after the first real download and an index run). On the Wikipedia
      page, a "Browse Wikisource" row sits right under Wikisource. Open it:
      1. Two groups, Authors and Works, each with By era, By genre, ... Open "Authors by nationality", then a
         country: the authors open in the Wikisource book.
      2. Back (the browser's) returns to the list you came from.
      3. On the first view, type `american` in the Filter box: categories such as "American authors" show,
         plus a link that searches the Wikisource book for the word.
      4. Repeat on a phone on the hotspot. Note anything slow (each category loads one file of about 1 MB
         **[GUESS]**) or any list you want added or dropped.
- [ ] **Portugal on the street map** (about 10 minutes, a usb128 or bigger stick built after the download above):
      1. Open the street map. Beside the search box, press **Portugal**: the map flies to mainland Portugal.
         Zoom out to see Madeira and the Azores, then zoom into Lisbon: streets show, and town names are in
         English where there is one (Lisbon, not Lisboa).
      2. Search `Lisbon`, then `Porto`: each finds the city.
      3. Search `Rua Augusta 24, Lisboa` and `Rua das Flores, 12, Porto`: the pin should go on the house
         (or the nearest number, with a note). Write down any address that put the pin in the wrong place.
      4. Press **Terrain** while looking at Portugal: hills shade there as they do in the Northeast.
      5. Press **US**: the map returns to Camden/Burlington.
      6. Open **Help now**: the line under "Call 911" lists Portugal's 112, SNS 24 and poison numbers.
      7. Look at the clock in the corner of the screen and write down what it shows, the real local time, and
         whether the laptop normally runs Windows (DEV A1 2026-12-16: the clock shows the laptop's own time).

## DEV: tests on other computers and phones (stick not booted)

- [ ] Plug the stick into a **Windows** laptop and a **Mac**: does the EMERGENCY drive open, and do a PDF and
      START-HERE.pdf open? (Linux works.) Also note the drive's icon and name (DEV A3 2026-12-15): Windows should
      show the app icon and "Emergency Info" in This PC (from `autorun.inf`); the Mac may show it from
      `.VolumeIcon.icns` **[GUESS: likely not on exFAT; the Mac needs a "custom icon" flag exFAT cannot keep]**.
- [ ] Kiwix app (from `00-apps/`) on Windows, a Mac and an Android phone: open
      `01-medical/pdf-text-medical.zim`, search "burn", open a result and press "Open the PDF". Does the PDF
      open, and at which page? (Windows: expected a "Save or Open file" box, then Open file; Android: expected
      the same kind of box; Mac: expected inside the Kiwix window.) This needs the index run above first.
- [ ] Same Kiwix apps: in the medicine labels book, do "Compare two medicines" and "Check medicines together"
      work? Note any app where the pickers do nothing or the side-by-side shows two whole pages instead of a table.
- [ ] Phones straight on the stick: plug the 64 GB stick into a USB-C Android phone and the USB-C iPad and
      follow the checklist in [docs/mobile-direct.md](docs/mobile-direct.md) section 8 (never tap Format or
      Erase); send device models, versions and results.
- [ ] Set up each family phone and tablet ahead of time with the checklists in
      [docs/mobile-direct.md](docs/mobile-direct.md) section 4a (Kiwix, Organic Maps with the 10 states,
      auto-remove settings off); report any step that did not match the device.

## Waiting on DEV's decision

Open choices. Session guesses waiting on DEV are numbered, with suggested answers, at the top of [DECISIONS.md](DECISIONS.md) ("Open guesses"; none today). Nothing is waiting today.


## Build work

Work a session can do without new decisions from DEV.

- [ ] Ask a question, stage C "meaning search" (docs/ai-assistant.md; DEV A1 2026-12-08): waits on the first real `stage.py index --profile all` run, whose text sizes decide how big the passage vectors get (now 0.3-0.6 GB per profile, [GUESS]). Then: cut the medical, repair and food PDFs (and the medicine labels) into passages on the workstation, store one vector per passage with the same bge-small model, ship them read-only, search them on the laptop. Stages D and E are not planned (DEV: "Stop there")
- [ ] usb512 fit: once the real Khan Academy size is in the manifest (workstation test above), run `python3 content/totals.py`; if usb512 drops under 20% free, take WikiHow off usb512 first (re-checked 2026-12-15: still no new Kiwix build, archive file unchanged, 20.4% free)
- [ ] After DEV's phone and tablet test: add the phone section to START-HERE.pdf (draft in docs/mobile-direct.md section 7, DEV A3 2026-12-09), including the list of hotspot-only features (section 5a, DEV A2 2026-12-09), and replace the [GUESS] items in docs/mobile-direct.md with the test results (DEV A15 2026-12-13: the phone test settles them)
- [ ] Rootless build: make `--container` the default and remove the sudo ticket keeper (docs/rootless-build.md item 7). Approved by DEV 2026-12-15; do it once DEV's real-stick `--container` test (workstation tests above) passes
- [ ] `make-stick.py --practice --size standard` replaces the kept stick-size practice image (one practice image
      per profile). If DEV archives often, keep the standard one as its own file (`practice-<profile>-standard.img`).

## Ideas and later

Deferred on purpose or only if needed.

- [ ] Add persistence to the bootable USB to retain bookmarks and other user persistent information. Persistence could use the ~24 GB left unallocated in the 32 GB tail on 128/256 GB sticks (see PLAN.md Phase 2 tail layout) (two earlier items merged)
- [ ] Add a second access control for admin or user-specific features on the Phase 3 server
- [ ] Phase 2: optional fixes for picky firmware, only if a real laptop needs them: a 32-bit `BOOTIA32.EFI` for old 32-bit-UEFI tablets. (The protective MBR "boot" flag now exists as `write-tail.sh --bios-boot-flag`, off by default; not needed on DEV's laptops, 2026-12-08.)
- [ ] Street map: "where am I" (phone GPS) needs a secure (https) page, which the open hotspot does not have; look at a local certificate or a manual "I am here" pin later
- [ ] `make-stick.py --practice`: one rsync per top-level folder in parallel for the first (or `--fresh-image`) copy; about 2x faster in the cloud with exfat-fuse (2026-12-09), not measured on a kernel exFAT driver or a spinning disk. Repeat practice runs already copy only changes (kept image).
- [ ] Revisit auto-merge for thread PRs into claude-project if the repo goes public or moves to GitHub Pro (skipped 2026-12-02 because the private free plan does not allow it; split out of the done auto-merge item)
