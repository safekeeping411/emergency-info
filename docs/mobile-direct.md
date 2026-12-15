# Phones and tablets plugged straight into the drive

Research write-up, 2026-12-09 (thread "Explore phone and tablet use of the stick"). **Nothing here is built.**
Decided so far (DEV, 2026-12-09): Lightning iPhones and the Lightning iPad use the laptop's WiFi hotspot, not a
cable (A2); this stays a research doc until DEV has tested a phone and the tablet, then START-HERE.pdf gets a
phone section (A3). **Same approach on Android and Apple (DEV A1, 2026-12-09):** each device gets a one-time
setup step that installs every app it needs (section 4a), and the stick only feeds content those apps can
open from the stick. The content should be the same content the booted laptop's hotspot offers (section 5a). It answers: can a family phone or tablet read the EMERGENCY drive with a cable, with no
laptop and no hotspot, and what would that take? Items marked **[GUESS]** are not verified; web facts were
checked on 2026-12-09 (sources at the end).

The household's devices (DEV, 2026-12-09): **USB-C Android phones, a USB-C iPad, older Lightning iPhones and a
Lightning iPad.**

## Short answer

| Device | Can it read the drive? | What it needs | Biggest risk |
|---|---|---|---|
| USB-C Android phone | **Yes, likely** for PDFs and ZIMs | USB-C to USB-A adapter (or a USB-C stick); Kiwix *standalone* app; Android 13+ or a Samsung for exFAT | Phone offers to **format** the drive if it cannot read it; brands other than Samsung/Pixel unknown |
| USB-C iPad | **Yes, likely** for PDFs; ZIMs **[GUESS]** | USB-C adapter; Kiwix from the App Store, installed **before** a disaster | Unknown whether iPadOS shows partition 1 of our 4-partition drive |
| Lightning iPhone | **Only with mains or strong battery power** | Apple *Lightning to USB 3 Camera Adapter* + a 12 W+ charger plugged into it; Kiwix needs iOS 17.6 | "Accessory requires too much power"; older iPhones cannot run current Kiwix |
| Lightning iPad | Same as Lightning iPhone | Same adapter and charger | Same |

Street maps on the drive (`.pmtiles`) and the laptop's home page, search page and Ask page **do not work**
on a plugged-in phone: they need the laptop's web server. Organic Maps, installed now with the states
downloaded, is the phone's map. Booting and hosting the hotspot are laptop-only, always.

## 1. What the phone sees on the drive

The drive is GPT with up to four partitions: 1 `info_partition` (exFAT, label `EMERGENCY`, type 0700 "basic
data"), and after Phase 2: 2 `prepper_boot` (FAT32, EFI system, type EF00), 3 `prepper_live` (ext4, type
8300), 4 `prepper_bios` (BIOS boot, type EF02).

- **Android:** checked in Android's own source (vold `Disk.cpp`, main branch): on a GPT disk it makes a
  visible volume **only for "basic data" partitions** (type EBD0A0A2..., which is sgdisk's 0700). So Android
  shows `EMERGENCY` (partition 1) and ignores the boot, Linux and BIOS partitions. That is exactly what we want.
  If the exFAT cannot be mounted, Android shows a "USB drive not supported" notice with a **Format** button.
  Formatting from there wipes the **whole drive**, including the boot partitions **[GUESS: from how vold
  formats a public disk; not tried]**.
- **iPhone / iPad:** Apple does not document multi-partition drives. Forum reports disagree: one says iPadOS
  needs a single partition, another shows an iPad Pro reading two partitions of one drive while an iPhone read
  neither. **[GUESS]** iPadOS/iOS shows partition 1 and may also show the small FAT32 boot partition (it can
  read FAT). The ext4 and BIOS partitions should be invisible. **This is the first thing to test** (checklist
  below). iOS 18 and later can also erase drives in Files, so the same "never erase" warning applies.
- **Writes:** both systems mount the drive read-write. A phone may add hidden folders (Android `LOST.DIR`,
  Apple `.Spotlight-V100`, `.fseventsd`, `.Trashes`) **[GUESS which ones]**. `usb/self_test.py` lists files not in
  `CHECKSUMS.sha256` as "not checked", not as a failure, so this is cosmetic. Pulling the stick out without
  ejecting can leave the exFAT "dirty"; laptops repair it. **[GUESS]** a read-only drive would need a hardware
  write-protect switch, which most USB sticks lack.

## 2. Android (USB-C)

**Connecting:** a USB-C phone with "USB On-The-Go" (nearly every Android phone from the last several years
**[GUESS]**) reads a USB-A stick through a small USB-C to USB-A adapter, or a dual USB-C/USB-A stick directly.
A flash stick draws little power (well under the phone's OTG supply **[GUESS]**); a phone at 20% battery can
still read for a while. The phone should show a notification "USB drive" and the drive appears in the Files
app as `EMERGENCY` or the stick's brand name **[GUESS which]**.

**exFAT:** Samsung phones have read exFAT for years (Samsung licensed it). Google Pixels read exFAT since
Android 13 (Android 12L failed on a Pixel 6 Pro, Android 13 worked). Other brands get it from Android 13's
open-source code; forum reports for Pixel 5/7 Pro are mixed. **[GUESS: any Android 13+ phone reads our drive;
must be tested on each family phone.]**

**Kiwix (ZIM files):** there are two Android versions of Kiwix:

| | Play Store Kiwix | Kiwix "standalone" (`org.kiwix.kiwixmobile.standalone`) |
|---|---|---|
| Where from | Google Play | download.kiwix.org, F-Droid, IzzyOnDroid, **already on the drive** in `00-apps/android/` (item `app-kiwix-android`, 99 MB, v4.0.1) |
| Open a ZIM on the stick | Only by **copying or moving** it into the app's folder on the phone (Google's Android 11+ rule). Copying a 3 GB ZIM is slow; a 23 GB or 127 GB Wikipedia does not fit on most phones | **Opens it in place** with the file picker. Kiwix 3.8 added "read ZIM files from USB-OTG stick"; 3.14 fixed it on more devices |
| Risk | Open bug (#5332, Nov 2026): a **Move** from some sources can delete the original after a zero-byte copy. On our drive that would delete a file from the stick | Needs "Install unknown apps" once |

Both can be installed side by side (different package names). **Recommendation: put the standalone Kiwix on
every Android phone now**, from the drive or from F-Droid/IzzyOnDroid. Installing it later from the drive
works offline: tap the `.apk` in Files, allow "Install unknown apps" for Files, Install. Minimum Android 7.1
(SDK 25). The PDF text ZIMs, the medicine labels book and the PDFs embedded in them should then work as in
Kiwix on a laptop **[GUESS; TODO item already asks DEV to test this on Android]**.

**PDF files:** Chrome for Android opens PDFs itself since 2025 (first Android 15, spreading to Android 12+).
Samsung phones open them in their own viewer or Samsung Notes **[GUESS]**. If a phone has no PDF viewer, an
offline APK would help: **MuPDF viewer** from F-Droid (16 MB, Android 5.0+, AGPL) is the smallest well-known
one. It is **not** on the drive today.

**Organic Maps (street maps):** until 2026-12-09 the drive carried the F-Droid Organic Maps APK plus the 10
states' `.mwm` files in `02-maps/phone/` (2.3 GB, every profile). **Dropped (DEV A3, 2026-12-09)** for these reasons:
- Map files must go into `Android/data/app.organicmaps/files/<date>/` and must match the app's map version
  exactly. Android 11+ blocks file managers from `Android/data`, so on current phones this side-loading
  **probably does not work at all [GUESS, untested]**.
- An F-Droid APK cannot install over a Play Store Organic Maps (different signature), so a phone that already
  has the Play version gets "App not installed" **[GUESS: standard Android behavior]**.
- So the only reliable path is the one START-HERE already gives: **install Organic Maps now and download the
  states in the app.** That is now the only path; the drive no longer carries Organic Maps files.

**What else works:** browsing folders, opening PDFs, opening ZIMs in Kiwix. **What does not:** the `.pmtiles`
street maps (`02-maps/streets`, `02-maps/viewer`) need an HTTP server with Range support; the laptop's home
page, search, map and Ask pages are built at boot and are not on `info_partition` at all. Video ZIMs (usb512,
usb1tb) play in Kiwix **[GUESS]**.

## 3. iPad with USB-C

**Connecting:** USB-C iPads read USB sticks with a plain USB-C to USB-A adapter or a USB-C stick, and supply
enough power for a flash stick (a Kiwix developer confirmed a USB-C model "reads a USB stick easily with any
kind of adapter", Dec 2026). The drive shows in **Files > Browse > Locations**.

**exFAT:** supported by Files since iPadOS 13/14 (exFAT, FAT32, HFS+, APFS; not NTFS). One 2020 report said
Windows-formatted exFAT failed on iPadOS 13 but Mac-formatted worked; our drive is formatted by Linux
`mkfs.exfat` **[GUESS: fine on current iPadOS]**.

**PDFs:** Files opens PDFs itself (Quick Look). Nothing to install.

**Kiwix:** App Store only (free, v3.19.0, needs **iPadOS 17.6+**). Apple allows no app install from a file in
the US, so **Kiwix must be installed before a disaster**; there is nothing to put in `00-apps` for Apple
devices. Kiwix opens ZIMs "from anything the Files app supports, which includes a USB drive" (maintainer,
issue #156). Whether it **reads in place or copies** the file onto the iPad is not documented; issue #1833
(external drives, open, milestone 3.20.0) has not tested it yet. **[GUESS: it opens in place via a bookmark,
and the drive must stay plugged in.]** Video ZIMs need iPadOS 17+ and Kiwix 3.4+.

**Organic Maps:** App Store (needs iPadOS 15+). There is no way to add `.mwm` map files on iOS, so: install
now, download the states now.

### 3a. Can the iPad app be downloaded once and kept on the drive, like the Mint ISO?

DEV asked this on 2026-12-09. **Short answer: no, not in a way that works offline in the US.** Install Kiwix
(and Organic Maps) on the iPad now and keep it installed; that copy *is* the offline copy.

| Route | Works for us? | Why |
|---|---|---|
| Keep an `.ipa` file on the drive and tap it | **No** | iPadOS has no way to install an app from a file in Files. App Store apps are encrypted to the buyer's Apple ID and are not offered as files |
| Alternative app stores / install from a website | **No (US)** | Apple allows them only in the EU (website installs too), Japan (iOS 26.2) and Brazil; not the US. They also install over the Internet |
| TestFlight beta of Kiwix | **No** | Needs the Internet to install, and each build stops working after 90 days |
| Apple Configurator on a Mac | **No** | Pushes App Store apps through Apple Business/School Manager (online). Apple says even in-house apps it installs offline need an Internet connection to launch and work. Needs a Mac anyway |
| Build Kiwix from its open source code with Xcode and install it | **No** | Needs a Mac; with a free Apple account the app stops opening after 7 days, with a paid one ($99/year) after a year **[GUESS: Apple's long-standing provisioning limits]** |
| Reinstall from the iPad's own purchase history or a backup | **No** | Re-downloading from "Purchased" needs the App Store; a restore from backup re-downloads apps |

**What to do instead (proposal, not decided):**
- Install Kiwix and Organic Maps on the iPad now and update them while the Internet works.
- Turn **off** *Settings > Apps > App Store > Offload Unused Apps*. With it on, iPadOS may silently remove an app
  it thinks is unused (keeping only its data), and putting it back needs the Internet **[GUESS: exact menu path
  differs between iPadOS versions]**.
- Optional: keep a small ZIM on the iPad itself (for example WikiMed, 1.9 GB) so medical help works even with
  no drive and no laptop. Not proposed for anything bigger.

**What the iPad can do with no app at all:**
- **Files** opens the drive and shows **PDFs** (Quick Look), pictures, and plain text. That covers every PDF on
  the drive (47 items on usb128, plus START-HERE.pdf and PROFILES.pdf).
- **ZIM files cannot be opened** without a Kiwix app. (Kiwix also has a web version, the Kiwix JS PWA, which
  works offline in Safari after being added to the Home Screen once **with Internet**, and opens a ZIM through a
  file picker. **[GUESS: untested whether iPad Safari can open a multi-GB ZIM from the USB drive that way.]**
  It is a backup to the real app, not a replacement.)
- **HTML pages on the drive** (for example the map viewer in `02-maps/viewer/`) **[GUESS]** open only as a
  preview in Files; scripts and links between files generally do not work, so the street map and search pages
  stay laptop-only.
- Any **video** files would play in Files; today our videos are inside ZIMs, so they need Kiwix.

## 4. Lightning iPhones and the Lightning iPad

**Connecting:** needs Apple's **Lightning to USB 3 Camera Adapter** (has a USB-A socket *and* a Lightning
charging socket). A Lightning port gives a USB stick only about 100 mA, so most sticks fail with
"Cannot Use Accessory: requires too much power". A Kiwix developer hit exactly this on 1 Dec 2026 with the
Apple adapter. The fix Apple's support text gives (quoted in forums): plug a **12 W or stronger charger** (20 W+
recommended) into the adapter's Lightning socket. A weak power bank may not be enough. The cheaper *Lightning
to USB Camera Adapter* (no charging socket) needs a powered USB hub instead. **[GUESS: which sticks work
without power; assume none.]**

So in a power cut, a Lightning device reads the drive only from a strong power bank or a car charger.
**Decided (DEV A2, 2026-12-09): Lightning devices use the laptop's WiFi hotspot.** No extra copies in the
Files app and no separate phone stick are planned for them. The facts below stay for reference.

**iOS version limits:** current Kiwix needs **iOS 17.6** (iPhone XS/XR and newer). iPhone 8 and X stop at
iOS 16, iPhone 7 and 6s at iOS 15 **[GUESS from Apple's published support lists; check each phone's
Settings > General > About]**. On those, the App Store may offer "the last compatible version" of Kiwix if
the Apple ID got it before **[GUESS]**. Organic Maps needs iOS 15, so it runs on more of the older iPhones.
Files and its PDF viewer work on iOS 13+.

## 4a. Set up the phones and tablets now, so they are ready months later

Yes: the plan for every phone and tablet is to **set it up now, while the Internet works**, so that months
later it only needs the drive plugged in (or the laptop's WiFi). Nothing on the drive has to change.

**Do installed apps keep working offline for months?** Yes. A free app installed from the App Store or Play
Store does not need to check in to keep opening **[GUESS: true for Kiwix and Organic Maps, both free with no
account; not tested for months offline]**. If an app is later removed from the store, the copy already on the
device keeps working; it just cannot be reinstalled. Organic Maps keeps its downloaded states and may show an
"update maps" notice that can be ignored.

**What can undo the setup:**

| Risk | Apple | Android | Prevention |
|---|---|---|---|
| The device removes an unused app by itself | "Offload Unused Apps" | Play Store "auto-archive" when storage runs low **[GUESS: Android 15+ and newer Play Store]** | Turn it off (checklists below); open each app every few months |
| Someone deletes the app or "frees up space" | yes | yes | Put the apps in a folder named **Emergency** on the home screen |
| A system update stops the app working | Rare **[GUESS]** | Rare **[GUESS]** | Update apps after a system update, open them once |
| An app's file permission is reset after months unused | n/a | Android 11+ resets permissions of unused apps **[GUESS whether this includes Kiwix's "All files" access]** | Re-allowing works offline; turn off "Pause app activity if unused" for Kiwix |
| Phone replaced or reset | yes | yes | Repeat the checklist on the new device |

### Checklist: iPad (USB-C), and the Lightning iPhones and iPad

1. Update iPadOS/iOS. Kiwix needs **17.6 or later**; if the device cannot get it, Kiwix will not install
   (the device still reads PDFs and uses the hotspot).
2. App Store: install **Kiwix** and **Organic Maps**.
3. Organic Maps: download New Jersey, Pennsylvania, New York, Delaware, Maryland, Connecticut, New Hampshire,
   Massachusetts, Vermont and Maine (about 2.3 GB, the size of the same map files on 2026-12-03, plus Rhode Island). Check free space first.
4. *Settings > Apps > App Store*: turn **off** "Offload Unused Apps" **[GUESS: path in iPadOS/iOS 18+;
   older: Settings > App Store]**.
5. Put Kiwix, Organic Maps and Files in an **Emergency** folder on the home screen.
6. USB-C iPad: buy a USB-C to USB-A adapter (or a USB-C stick) and keep it with the drive. Test once (section 8).
7. Lightning devices: nothing more (they use the laptop's WiFi, DEV A2). Optional: the Apple Lightning to USB 3
   Camera Adapter plus a 12 W charger.
8. Optional: inside Kiwix, download WikiMed (1.9 GB) onto the device, so medical help works with no drive.
9. Every few months: open both apps once, accept updates while the Internet works.

### Checklist: Android phones (USB-C)

1. Update Android (13 or later is best for reading exFAT; Samsung is fine on older versions).
2. Play Store: install **Organic Maps** and download the same 10 states.
3. Install the **standalone Kiwix** (it opens ZIM files straight from the drive): from the drive's
   `00-apps/android/` (tap the `.apk`, allow "Install unknown apps" for Files) or from F-Droid/IzzyOnDroid.
   Open it once and allow file access ("All files access"). The Play Store Kiwix may stay, but do not use it
   for the drive.
4. *Play Store > profile > Settings > General*: turn **off** "Automatically archive apps" **[GUESS: menu name]**.
   In *Settings > Apps > Kiwix*: turn **off** "Pause app activity if unused".
5. Put Kiwix, Organic Maps and Files in an **Emergency** folder.
6. Keep a USB-C to USB-A adapter with the drive (or use a USB-C stick). Test once (section 8).
7. Check that Chrome (or another app) opens a PDF from the drive; if not, install a PDF viewer now.
8. Every few months: open both apps once.

## 5a. The rule, and same content as the hotspot (DEV A1)

**Rule:** a phone or tablet is set up once with its apps (section 4a). After that, the stick supplies only
content those apps open **from the stick**. Content an app cannot take from the stick does not count as phone
content, whatever folder it sits in.

**Organic Maps judged by this rule:** Organic Maps cannot load the drive's `.mwm` map files from the stick on
either platform. On iPhone/iPad there is no way at all; on Android they would have to be copied into the app's
private folder, which Android 11+ blocks **[GUESS until DEV's test, step 9]**. So the 10 states come from the
setup step (downloaded inside the app), not from the stick, and the 2.3 GB `02-maps/phone/` item
(`map-organic-maps-android`) **failed the rule** and was **dropped from every profile (DEV A3, 2026-12-09)**,
freeing 2.3 GB on each.

**What the laptop hotspot offers, and what a plugged-in phone or tablet gets.** "USB-C devices" means the
Android phones and the USB-C iPad; Lightning devices use the hotspot (DEV A2).

| Hotspot feature | Plugged-in USB-C phone/tablet | App | Same as hotspot? |
|---|---|---|---|
| Home page with topic tiles | **No.** It is built in the laptop's memory at boot and is not on the stick. The phone sees the folders `01-medical` ... `05-wikipedia` instead | Files | No: folders, not tiles |
| Books (Kiwix ZIMs: WikiMed, iFixit, Wikipedia, ...) | Yes, one book at a time | Kiwix (standalone on Android; App Store on iPad) | Yes, same files |
| PDFs (PDF shelf, phone PDF reader) | Yes | Files + Chrome/Samsung viewer (Android); Files (iPad) | Yes, same files; the phone's own viewer instead of our reader page |
| Topo and park map PDFs | Yes | same as PDFs | Yes |
| Search across all books of a topic at once | **No.** Kiwix on a phone searches inside the open book **[GUESS: no multi-book search in Kiwix Android/iOS]** | Kiwix | Partly |
| PDF text search (`pdf-text-<topic>.zim`, with the PDFs inside) | Yes, as a book | Kiwix | Yes **[GUESS: "Open the PDF" untested on Android/iPad, TODO item]** |
| Street map page + place-name search (`.pmtiles`) | **No.** Needs the laptop's web server | Organic Maps instead, maps from the setup step | No: different map data, not from the stick |
| Ask a question page | **No.** Needs the laptop's server and meaning model | none | No |
| Medicine labels book, Compare two / Check together | Yes, inside the FDA labels book | Kiwix | Yes **[GUESS: the pages' script runs in Kiwix's reader; TODO item]** |
| Videos (usb512, usb1tb, inside ZIMs) | Yes | Kiwix (iPad needs iPadOS 17+) | Yes **[GUESS]** |
| START-HERE.pdf, PROFILES.pdf, PERMISSIONS.txt | Yes | Files | Yes |
| Phone instruction card (join the WiFi) | Not needed | none | n/a |

**Hotspot-only features (DEV A2, 2026-12-09: hotspot-only is fine).** These need the laptop's web server, so a
phone or tablet gets them only by joining the laptop's WiFi, never with a cable:

- the **home page** with topic tiles (and the "Use this on your phone" card);
- **search across all books** of a topic at once (the search box on the home page);
- the **street map page** with place-name search (the drive's `.pmtiles` maps);
- the **Ask a question** page;
- the **medicine tools as linked from the home page**. The same Compare two / Check together pages *inside*
  the FDA medicine labels book should still work in Kiwix on a plugged-in device **[GUESS; TODO item]**.

Nothing is planned to bring these to plugged-in devices. START-HERE.pdf gets this list with its phone section
(TODO.md, after DEV's phone and tablet test).

## 5. What can never work on a phone

- **Booting** the drive's Linux system: phones do not boot from USB.
- **Hosting the hotspot** for others: that is the laptop's job (Phase 3).
- **Street map page, search page, Ask page, medicine compare from the home page:** they need the laptop's web
  server. The medicine compare/check pages *inside* the FDA labels ZIM should work in Kiwix **[GUESS]**.
- **Installing iPhone/iPad apps from the drive.**

## 6. Can a phone read the Phase 1 content unchanged?

Mostly yes, on Android and USB-C iPads: the drive needs **no change** for PDFs and ZIMs. Files of 4 GB+ are
fine because the drive is exFAT. What is missing is guidance, not data. Possible additions, none approved:

| Possible addition | Size | Helps |
|---|---|---|
| MuPDF viewer APK in `00-apps/android/` | 16 MB | Old Android phones without a PDF viewer |
| A "phone" page in START-HERE.pdf (below) | ~0 | Everyone |
| A simple `phone.html` list of links at the top of the drive | ~0 | **[GUESS]** limited: Files previews HTML but local links often do not open |
| ~~Drop `map-organic-maps-android`~~ | -2.3 GB | **Done 2026-12-09 (DEV A3)** |

## 7. A phone section for START-HERE.pdf (draft, not added: DEV A3, after his phone and tablet test)

> **Using a phone or tablet with this drive**
> *Easiest:* start a laptop from this drive and join its WiFi (section 4). *No laptop?* Plug the drive in:
> - **Android (USB-C):** use the small USB-C adapter. Open **Files**, tap the drive. PDFs open with a tap.
>   For `.zim` files use the **Kiwix** app with the *blue "standalone"* icon **[GUESS wording]**.
>   No Kiwix? Tap `00-apps/android/kiwix...apk` and allow the install.
> - **iPad with USB-C:** use the adapter. Open **Files > Browse**, tap EMERGENCY. Open `.zim` files from inside
>   the Kiwix app (install it now; it cannot be installed later without Internet).
> - **iPhone or iPad with Lightning:** you need the Apple camera adapter **and** a charger plugged into it.
> - **If the phone says the drive is "not supported" or offers to Format or Erase it: tap Cancel.** Formatting
>   deletes everything.
> - Street maps: use **Organic Maps** on the phone (download the states now). The drive's street maps need a laptop.

## 8. Phone test checklist (for DEV, with the current 64 GB stick)

For each device: model, Android/iOS version, adapter used, result.

1. Plug in. Does the drive appear? Under what name? Any "not supported / format" prompt? (Do **not** tap Format.)
2. How many drives appear (iPad/iPhone: is the small boot partition shown too)?
3. Open `START-HERE.pdf` and one PDF in `01-medical`. Does it open, or download/ask for an app?
4. Android: open `01-medical/...wikimed...zim` in Play Store Kiwix (does it ask to copy/move? **tap Cancel**)
   and in standalone Kiwix (does it open in place?). Search "burn".
5. iPad/iPhone: in Kiwix, open the same ZIM from Files. Does it copy (watch iPad storage) or open in place?
   Unplug the drive: does Kiwix complain?
6. Open `05-wikipedia/...simple...zim`, search, follow 5 links: speed acceptable?
7. Optional (Lightning devices use the hotspot, DEV A2): Lightning without power (expect "too much power"), then with a charger in the adapter.
8. Android: install `00-apps/android/*.apk` with no Internet (airplane mode). Steps the family would struggle with?
9. (Dropped: the Organic Maps map files are no longer on the drive, DEV A3.)
10. Eject properly, then put the drive back in a laptop and run `usb/self_test.py`: still PASS? Any new hidden files?
11. Battery: note % before and after 15 minutes of reading.

## Sources (checked 2026-12-09)

- Android vold, which GPT types become volumes: <https://android.googlesource.com/platform/system/vold/+/refs/heads/main/model/Disk.cpp>
- exFAT on Pixel with Android 13: <https://www.esper.io/blog/android-dessert-bites-27-exfat-on-pixel-532176849>, <https://www.androidpolice.com/pixel-android-13-exfat-support-history/>
- Kiwix Android README (Play vs standalone, Android 11 rule, min version): <https://github.com/kiwix/kiwix-android>; releases: <https://github.com/kiwix/kiwix-android/releases>; move bug: <https://github.com/kiwix/kiwix-android/issues/5332>
- Kiwix Apple README and App Store listing (3.19.0, iOS 17.6+): <https://github.com/kiwix/kiwix-apple>, <https://apps.apple.com/us/app/kiwix/id997079563>; issues <https://github.com/kiwix/kiwix-apple/issues/156>, <https://github.com/kiwix/kiwix-apple/issues/1833>
- Installing iPad apps without the App Store: alternative stores <https://www.macrumors.com/2025/11/05/ios-26-2-third-party-app-stores-japan/>, <https://heise.de/-11070764>; Apple Configurator <https://support.apple.com/guide/deployment/depb45db6241/web>, <https://support.apple.com/guide/apple-configurator-mac/cadf1802aed>; Kiwix JS PWA <https://github.com/kiwix/kiwix-js-pwa>
- Organic Maps App Store (iOS 15+): <https://apps.apple.com/us/app/organic-maps-offline-map-gps/id1567437057>; offline map files: <https://github.com/orgs/organicmaps/discussions/8380>
- iPad/iPhone external drives, formats, power: <https://www.macstories.net/stories/ios-and-ipados-13-the-macstories-review/7>, <https://discussions.apple.com/thread/255125037>, <https://discussions.apple.com/thread/254779066>, <https://www.macrumors.com/2024/06/24/ipados-18-format-external-drives/>
- Chrome for Android PDF viewer: <https://www.androidauthority.com/google-chrome-native-pdf-reader-3547778/>
- MuPDF viewer on F-Droid: <https://f-droid.org/en/packages/com.artifex.mupdf.viewer.app/>
