# PLAN

Plan for the offline information server, for DEV's review before building starts.
Items marked **[GUESS]** are proposals not yet agreed. Everything else was agreed with DEV.
Deferred work lives in [TODO.md](TODO.md). The Raspberry Pi / Internet-in-a-Box notes in
[Reference.md](Reference.md) are reference only, adapted here to a USB-based approach.

## Goal

A self-contained USB drive that gives access to important information when there is no Internet.

- **Users:**  single household, during a disaster. Not for sharing with neighbors or a wider group.
- **Simple and turnkey** for non-technical people. The only assumption is that they can boot a device from a USB.
- **Devices:** a mix of laptops. Phases 2 and 3 boot only Intel/AMD (x86-64) PCs. Apple-silicon Macs read the Phase 1 content directly.
- **USB size:** 128 GB minimum, 256 GB ideal.

## Content priority

Highest first:

1. Medical help
2. Maps
3. Repair guides
4. Food preparation
5. Wikipedia

Candidate sources are listed in Reference.md (Kiwix ZIM files such as WikiMed, iFixit and WikiHow,
OpenStreetMap, Ready.gov/FEMA PDFs, and so on). On a 128 GB drive, fill in priority order and choose
smaller editions (mini/nopic) of large collections such as Wikipedia if space runs short.

## Drive layout (all phases)

GPT partition table.

| Partition | Format | Purpose |
|---|---|---|
| `info_partition` | exFAT | All content. Readable on Windows, Mac and Linux. Drive label `EMERGENCY` (exFAT labels are at most 11 characters). Made by `usb/make-usb.sh`. |
| Tail: 32 GB unallocated at the end (8 GB on a 64 GB drive, 64 GB on 512 GB and bigger) | (empty in Phase 1) | Reserved for the Phase 2 boot and Linux partitions. |

Phase 2 fills the tail. The tail is 32 GB on 128 GB and 256 GB drives, 8 GB on 64 GB drives (profile
`usb64`, DEV 2026-12-02) and 64 GB on 512 GB and 1 TB drives (profiles `usb512`, `usb1tb`, 2026-12-06), so the Phase 2 system must fit in 8 GB (design: about 7.5 GB of partitions **[GUESS]**; see Phase 2). The Linux system reads `info_partition` natively, so content is never copied or converted.

Folder layout inside `info_partition`, by priority (decided 2026-12-02):

```
START-HERE.pdf
00-apps/        (Kiwix readers for Windows, Mac, Linux and Android)
01-medical/
02-maps/
03-repair/
04-food/
05-wikipedia/
CHECKSUMS.sha256
```

Every manifest item goes in one of these folders (`folders` in `content/manifest.yaml`).

## Build workflow

DEV builds everything on a Linux workstation.

1. Keep **one shared download store** on the workstation (`<root>/downloads/`), so each file is
   downloaded once, and **one staging folder per profile** (`<root>/staging/<profile>/info_partition/`)
   made of relative symlinks into the store, with a checksum file (DEV, 2026-12-02: symlinks, not hard
   links, so he can see what is going on). `content/stage.py` builds both; see content/README.md.
2. Since 2026-12-11 (DEV A1), `make-stick.py` builds a **drive image** first: a sparse file exactly as big as
   the drive picked (to the byte), partitioned and formatted by `make-usb.sh` on a loop device, filled with
   rsync (as below) and the boot system (`write-tail.sh`), and checked (`self_test.py`, every checksum;
   `write-tail.sh --check`) before the drive is touched. The image is kept per profile and exact size, so a
   second drive of that size needs only changed files copied.
   The rsync copy (into the image, or by hand into a drive):
   `rsync -rtvL --delete --modify-window=1 <root>/staging/<profile>/info_partition/ /media/<user>/EMERGENCY/`
   (exFAT has no symlinks, owners or permissions, and stores times with 2-second precision. Hence `-L` to
   copy the files the links point to, `-rt` instead of `-a`, and `--modify-window=1`.)
3. `usb/write_image.py` writes the image to the drive in one pass: the data in `info_partition` (its free
   space is skipped), every byte of the boot partitions, and the first and last MiB; the empty part of the
   tail is skipped. It reads every written byte back and compares it, which also catches a damaged or fake
   (smaller than it says) drive. On a drive this image was written to before, `--compare` reads each
   piece first and writes (and reads back) only the pieces that differ (DEV A1 2026-12-11).
4. Check the drive (`self_test.py --quick`, `write-tail.sh --check`); unmount cleanly before unplugging.

To change only the content of a finished drive, `make-stick.py --update` copies the changed files straight onto it
(DEV, 2026-12-23): see [docs/update-stick.md](docs/update-stick.md).

## START-HERE.pdf

Included at the top of `info_partition`. Source and build script: [usb/start-here/](usb/start-here/README.md). It covers:

- How to boot from the USB.
- Secure Boot: how to turn it off. We do **not** build Secure Boot support.
- Boot-menu keys by brand (for example F12, Esc, and Option on a Mac).
- What is on the drive and where to find it.

## Phase 1: USB that stores the information

Plain storage, no software.

- Partition the drive as above and format `info_partition` as exFAT.
- Stage content in priority order and rsync it over.
- Include Kiwix readers so people can open the ZIM files on their own devices: Windows, Mac, Linux
  and Android, in `00-apps/` (decided by DEV, 2026-12-02; see content/README.md).
- Done when: the drive opens on Windows, Mac and Linux, checksums pass, and START-HERE.pdf is readable.

## Phase 2: bootable Linux USB to browse the information

Design approved by DEV, 2026-12-03. Build script and tail write script (`phase2/write-tail.sh`) written 2026-12-04
([phase2/](phase2/README.md)); first real stick booted a laptop 2026-12-06, and a 512 GB stick works completely (DEV, 2026-12-15).

### Requirements

- A script on the workstation writes **only** the boot and Linux partitions into the tail (8, 32 or 64 GB), plus,
  for legacy BIOS boot, GRUB's 440-byte start-up code into the code area of the drive's first sector (DEV,
  2026-12-06). It never touches `info_partition`, the GPT or the first sector's partition entry. No full-disk ISO burn.
- Boots on Intel/AMD (x86-64) PCs with **UEFI** (Secure Boot turned off) or a **legacy BIOS** (added 2026-12-06,
  as long as UEFI keeps working: DEV's 2011 Acer Aspire 5349 has no UEFI). `write-tail.sh --no-bios` leaves the
  legacy parts out.
- On boot, opens a browser home page that links to the content by priority.
- Saves nothing between boots (persistence is in TODO.md).

### Base system: customized Linux Mint 22.3 XFCE live

- Start from the official Linux Mint 22.3 XFCE ISO (supported until 2029). DEV knows Mint XFCE and maintains
  it; Mint's Ubuntu kernels and firmware also cover more laptop hardware, WiFi chips included (needed for
  Phase 3). Debian live-build was the lighter alternative (**[GUESS]** about 1.5-2 GB against about 3 GB).
- A build script unpacks the ISO's squashfs image, adds our tools in a chroot, and packs it again. The ISO
  is a setting in the script, so moving to Mint 23 (due about Christmas 2026) is a one-line change.
- **Stripped** (DEV, 2026-12-04): everything the family does not need is removed for a smaller system that
  boots faster and has less to confuse people (installer, disk tools, office, media, Internet-only programs,
  printing, other languages); see [phase2/packages-remove.txt](phase2/packages-remove.txt).
- Tools added:
  - **kiwix-serve**: Kiwix's official static x86-64 build of kiwix-tools (newer than the Debian/Ubuntu package).
  - **nginx** (from Mint's packages): serves the home page, the PDF shelf and the map page, with HTTP Range
    support for PMTiles.
  - The boot-time page builder and its systemd units (below).
  - Offline map page: on the drive (`02-maps/viewer/`, from `content/map-viewer/` and the pinned MapLibre,
    pmtiles.js and Protomaps style files; no CDN), with place-name search files made by `stage.py index`
    (`02-maps/search/`, read from the map files; DEV 2026-12-08). Street detail grows Northeast, then
    Southeast, then west as drives get bigger.

### Tail layout (same on every stick)

| Partition | Size | Format | Purpose |
|---|---|---|---|
| 1 `info_partition` | rest of drive | exFAT | Content (Phase 1). Never written by Phase 2. |
| 2 EFI system partition | 1 GB (`ESP_MB`) | FAT32 | GRUB at the removable path `EFI/BOOT/BOOTX64.EFI`, kernel and initrd. |
| 3 Linux system | 6.5 GB (`LIVE_MB`) | ext4 | The customized Mint live image (squashfs). |
| 4 BIOS boot `prepper_bios` | 1 MiB | none (type EF02) | GRUB's legacy BIOS core image (2026-12-06). The first sector's code area points at it. |
| unallocated | ~24 GB on 128/256 GB sticks, ~0.5 GB on 64 GB, ~56.5 GB on 512 GB and up | none | Left empty for persistence (TODO.md) and growth. |

Partitions 2 to 4 total 7.5 GB (7,501,512,704 bytes), so they fit the 8 GB `usb64` tail. The sizes are fixed in
`phase2/write-tail.sh` and `build-mint.sh`, which refuse a build that fills more than 90% of either partition;
confirmed on DEV's usb512 practice image with `sgdisk -p` (2026-12-20).

### Phase 2 write script (workstation)

- Writes only partitions 2, 3 and 4 into the tail and adds their GPT entries, and (legacy BIOS) the 440-byte code
  area of the first sector; checks that the rest of that sector (disk signature, protective entry) is unchanged.
  The "active" flag on the protective entry, which some old BIOSes want and some UEFI laptops reject, is off
  unless `--bios-boot-flag` is given **[GUESS: off is right for most laptops; DEV's Acer test decides]**.
- Refuses a drive whose partition 1 is not `info_partition`, or whose tail (8, 32 or 64 GB) is not empty.
- Reuses the `usb/make-usb.sh` safety checks: USB only, not the system disk, dry run by default, typed
  confirmation, `--allow-loop` for practice on a loop image.
- Built as [phase2/write-tail.sh](phase2/write-tail.sh) (2026-12-04): saves a GPT backup first, fills both
  partitions without mounting them, then proves `info_partition` was not touched and reads every file back.
  `--replace` writes a newer build over the old one; `--check` compares a drive with the build.

### What happens at boot

1. GRUB (UEFI or legacy BIOS; both read the same menu from partition 2) starts the live system after 3 seconds. A second entry starts it with safe graphics for a
   laptop whose screen stays black (DEV confirmed 2026-12-08).
2. A systemd unit mounts `info_partition` **read-only** by GPT partition name
   (`/dev/disk/by-partlabel/info_partition`, exFAT, `ro,nosuid,nodev,noexec`) at a fixed path.
3. A page builder scans the six folders and writes into memory (tmpfs), never to the drive:
   - the **home page** "Emergency Info" (DEV, 2026-12-04): five big tiles by priority, Medical help full width,
     then Maps, Repair guides, Food and gardening, Wikipedia; a tile opens the content directly (or a short
     list page when a topic holds several books), and every page has a Back to home link;
   - the **PDF shelf**, listing every PDF by folder (opened in Firefox's built-in PDF viewer);
   - the **Kiwix library** file for all ZIMs found.
   Missing folders or files show as "not on this drive" instead of broken links. The same system works with
   every profile (usb64, usb128, usb256, usb512, usb1tb), and re-rsynced content needs no tail rebuild.
   **[GUESS: under 10 seconds.]**
4. kiwix-serve and nginx start, listening on localhost only in Phase 2.
5. The desktop logs in automatically (no password) and Firefox opens the home page maximized.

### Desktop

- Normal Mint XFCE desktop, **not a kiosk**: if the browser closes or a file opens elsewhere, people still
  have a visible way back and a way to shut down. Content is read-only and nothing is saved, so nothing
  can break.
- Desktop icons: **Home page**, **Browse files** (read-only), **Shut down**.

### Designed for Phase 3

- nginx adds a server on the hotspot address while the hotspot runs (kiwix-serve stays on localhost behind
  nginx); the pages stay the same. Groundwork built, see [phase2/README.md](phase2/README.md).
- The phone instruction strip ("Use this on your phone") is already on the home page but hidden until the
  hotspot runs (DEV, 2026-12-04); the WiFi name is one setting (`HOTSPOT_SSID`, `Emergency-Info`, DEV confirmed 2026-12-08).

## Phase 3: bootable USB that makes any laptop a WiFi information server

Builds on Phase 2.

- The laptop starts an **open WiFi hotspot** (no password).
- Access is **read-only**.
- The laptop screen shows both the browser home page and a short **instruction card** on how to connect a
  phone to the hotspot.
- Phones that join get the same home page.
- Saves nothing between boots.
- A second access control for admin or user-specific features comes later (TODO.md).
- **Built (2026-12-04; works on DEV's real phone and laptop 2026-12-06; tool confirmed by DEV 2026-12-08):** NetworkManager makes the open hotspot
  (no hostapd: NetworkManager is already on Mint and its "shared" mode brings DHCP and DNS), in memory only,
  2.4 GHz channel 6, `10.42.0.1`; every name leads to the laptop; a firewall lets phones reach only the web
  server; the phone card appears once it runs. A laptop whose WiFi cannot make a hotspot just works as in
  Phase 2. Details: [phase2/README.md](phase2/README.md), "The WiFi hotspot". Needs a real laptop and phones.
- **[GUESS]** Later: a QR code on the instruction card for joining the WiFi and opening the page.
- **[GUESS]** Risk: some laptop WiFi chips cannot run a hotspot. START-HERE.pdf should say so, and a
  cheap USB WiFi adapter can be a fallback.

## Open questions

- ~~Exact content list and sizes for 128 GB and 256 GB drives.~~ Done: see [content/README.md](content/README.md) and `content/manifest.yaml`.
- ~~Which Linux base and tools to use for Phase 2.~~ Decided 2026-12-03: customized Linux Mint 22.3 XFCE (see Phase 2).
- ~~Which tools to use for the Phase 3 hotspot.~~ Decided 2026-12-08: NetworkManager "shared" mode, not hostapd (DEV confirmed; worked on real hardware 2026-12-06).
- Search across all content: approach approved 2026-12-04 (Kiwix search + PDF text ZIMs built at staging time + results grouped by priority), see [docs/search-recommendation.md](docs/search-recommendation.md); `stage.py index` and the Phase 2/3 search page are built; map place names are searched on the street map page (2026-12-08). An "Ask a question" page (plain-words questions,
  answers copied word for word from the books, sorted by a small meaning model when it runs) is built (DEV A1
  2026-12-08, stages A and B of [docs/ai-assistant.md](docs/ai-assistant.md)); stage C waits in TODO.md.
