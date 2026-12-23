# Phase 2: the bootable live system

`build-mint.sh` turns the official Linux Mint 22.3 XFCE ISO into the emergency-info live system: a laptop
booted from the USB opens the emergency information home page by itself. The design is in
[PLAN.md](../PLAN.md#phase-2-bootable-linux-usb-to-browse-the-information).

**Status (2026-12-04):** a real build from the Mint 22.3 XFCE ISO boots in a UEFI virtual machine from a
disk image laid out like a 64 GB stick: GRUB on partition 2, the system on partition 3, `info_partition`
mounted read-only, the pages built, nginx serving them, and Firefox opening the home page maximized.
`write-tail.sh` writes a build into the empty end of a drive made by `usb/make-usb.sh`.

**Real stick (2026-12-06, DEV):** `make-usb.sh`, the content copy, `write-tail.sh` (`--check` all OK) and
`self_test.py` (PASS) on a real stick. One laptop booted it into the Emergency Info home page; another,
set to boot from USB (an Acer Aspire 5349 from 2011), silently skipped the stick and started its own disk:
its firmware is legacy BIOS only (no UEFI or Boot Mode setting), which the stick could not use then. Since
2026-12-06 the stick also has legacy BIOS boot (see "Legacy BIOS boot" below); a 64 GB stick boots the old BIOS laptop and a newer UEFI laptop (DEV, 2026-12-08). A 512 GB stick works completely, and Kiwix with real ZIM files works on a booted laptop (DEV, 2026-12-15). Not reported yet: real timings.
Offline tests use a fake miniature ISO (`tests/test_build_mint.sh`).

It never writes to a USB drive. It writes only into your build folder. `write-tail.sh` (below) puts the
result on the drive.

## Requirements

A Debian or Ubuntu workstation with `sudo`, Internet, about 15 GB free (measured 2026-12-07: 3 GB downloads, 8 GB kept layers, 2 GB output), and:

```
sudo apt install curl gnupg xorriso squashfs-tools
```

## Usage

```
phase2/build-mint.sh --root ~/info-build --dry-run     # check settings and tools, print the steps
sudo phase2/build-mint.sh --root ~/info-build          # build (the ISO download is about 3 GB, cached)
sudo phase2/build-mint.sh --root ~/info-build --fast   # TEST build: same system, packed with zstd (faster, bigger)
sudo phase2/build-mint.sh --root ~/info-build --clean  # forget the cached layers, build from nothing
```

Builds are incremental: a second build redoes only what changed since the last one (see
[Faster rebuilds](#faster-rebuilds-incremental-builds-and---fast) below).

`--root` is the same build folder as `content/stage.py --root` (or set `INFO_PREPPER_ROOT`). `--out DIR` (or
`INFO_PREPPER_OUT`) is the output folder, for example on another disk: `phase2/layers/`, `phase2/work/` and
`phase2/out/` below go under it instead of `<root>`, while the downloads in `<root>/phase2/cache/` stay with the
other downloads. Without `--out` it is `<root>`. Give `write-tail.sh` and `vm-test.sh` the same `--out` (they read
`<out>/phase2/out/`; `vm-test.sh` also puts its image and screenshots in `<out>/phase2/vm/`). Without `--root`/`--out`
or the variables, all three use the folders `make-stick.py` saved in `~/.config/emergency-info/config` (also under
`sudo`: they read the file of the user who ran `sudo`), and each prints the folders in use and where they came
from (`phase2/config.sh`). The script uses:

| Folder | What is in it |
|---|---|
| `<root>/phase2/cache/` | The Mint ISO and the Kiwix tools, downloaded once and kept: later builds reuse them (no second 3 GB download) and check their SHA-256 every time. Mint's `sha256sum.txt` and its signature `sha256sum.txt.gpg` are kept beside the ISO; the list is trusted only with a good signature from Mint's ISO signing key (key file `phase2/keys/linuxmint-iso-signing-key.asc`, fingerprint `27DE B156 44C6 B3CF 3BD7 D291 300F 846B A25B AE09` pinned in `build-mint.sh`, the one Mint's install guide prints). A cut-off ISO download resumes on the next run; a damaged download is deleted so the next run gets it fresh. Only a new `MINT_VERSION` downloads a new ISO. |
| `<out>/phase2/layers/` | Kept between builds (about 8 GB): `base/` the ISO's system, unpacked; `packages/` what the packages step changed (added and removed packages, GRUB). Each holds a `KEY`, the hash of the inputs it was made from. `--clean` deletes them. |
| `<out>/phase2/work/` | The system while it is being changed (the layers stacked with overlayfs, plus this build's own changes). Emptied at the end. |
| `<out>/phase2/out/esp/` | Files for partition 2 (EFI, FAT32): `EFI/BOOT/BOOTX64.EFI` (GRUB), `casper/vmlinuz`, `casper/initrd`, `prepper-boot.id`. |
| `<out>/phase2/out/live/` | Files for partition 3 (Linux, ext4): `casper/filesystem.squashfs` (the whole system), `.disk/`. |
| `<out>/phase2/out/BUILD-INFO.txt` | What was built from what, the sizes against the partition limits, the compression, which layers were reused, and how long it took. `BUILD-KEY` beside it is the hash of every input: a build with the same key stops at once. |

The build stops with an error if `esp/` or `live/` would fill more than 90% of its partition (1 GB and
6.5 GB), so the system always fits the 8 GB tail of a 64 GB drive.

To move to Mint 23, change `MINT_VERSION` at the top of `build-mint.sh`.

## What the build changes

Inside the Mint system image (`chroot-setup.sh` runs in it; never run it on your own computer):

- Adds the packages in [packages-add.txt](packages-add.txt) (**nginx**, web server with HTTP Range for the
  map page and PDFs; **libjs-pdf**, PDF.js for the phone PDF reader; **wmctrl**; **dnsmasq-base** and **nftables** for the Phase 3 hotspot; **libavcodec60** so Firefox plays the Khan Academy MP4 videos) from Mint's repositories, and Kiwix's official static **kiwix-serve** and
  **kiwix-manage** in `/opt/kiwix` (version and SHA-256 pinned in `build-mint.sh`).
- Strips everything in [packages-remove.txt](packages-remove.txt) (DEV, 2026-12-04: a smaller system that
  boots faster, with less to confuse people): the installer and disk tools (nobody can install over or
  format a laptop's disk), programs that need the Internet (software manager, updates, mail, chat,
  torrents), office, music, video and graphics programs, printing (DEV confirmed 2026-12-08: leave it out)
  and Windows sharing, and languages other than English. The libraries only they used go too.
- [packages-keep.txt](packages-keep.txt) lists what must stay (boot, desktop, Firefox, PDF and picture
  viewers, calculator, text editor, terminal, accessibility, Bluetooth, WiFi). The build stops if
  stripping would remove any of them.
- Edit the three lists to change what is on the laptop system; the build reports the result in
  `out/packages-installed.txt` and `out/packages-removed.txt`.
- Copies in everything under [rootfs/](rootfs/):

| File in the image | Job |
|---|---|
| `usr/local/lib/emergency-info/start.sh` | At boot: waits for `info_partition`, mounts it **read-only** at `/srv/info`, runs the page builder. |
| `usr/local/lib/emergency-info/build_pages.py` | Writes the home page, topic pages, PDF shelf, search page and Kiwix library into memory (`/run/emergency-info/`). Also `help.html` (the emergency cards) and `kids.html` (the children's books on usb512/usb1tb, from the home page's Kids card), and `wikisource.html` (Browse Wikisource, linked under Wikisource on the Wikipedia page). Missing folders show as "Not on this drive." |
| `usr/local/lib/emergency-info/search.js` | The search results page's script (see "Search" below). |
| `usr/local/lib/emergency-info/wikisource.js` | The Browse Wikisource page's script: authors and works by era, genre, nationality, subject and type from `05-wikipedia/wikisource-browse/` (content/wikisource_browse.py): `browse.json` names the categories, and each category's list comes from one of 64 `browse-NN.json` files, loaded when opened, each opening the Kiwix Wikisource book. |
| `usr/local/lib/emergency-info/ask.js`, `ask-data.json` | The "Ask a question" page's script and its word lists and emergency cards (see "Ask a question" below). |
| `usr/local/lib/emergency-info/embed-start.sh` | Starts the Ask page's small meaning model (llama.cpp `llama-server`, localhost port 8081), picking the program for the processor. |
| `usr/local/lib/emergency-info/pdf-viewer.js` | The phone PDF reader's script (`/pdf.html`, see "PDFs on phones" below). |
| `usr/local/lib/emergency-info/hotspot.sh` | Phase 3: the open WiFi hotspot for phones (see "The WiFi hotspot" below). |
| `etc/emergency-info/settings` | Settings: the Phase 3 hotspot (`HOTSPOT`, `HOTSPOT_SSID`, channel, address, name, phone check). |
| `etc/systemd/system/emergency-info-*.service` | Runs `start.sh`, then kiwix-serve (localhost port 8080), the meaning model (`embed-start.sh`) and the hotspot. |
| `etc/nginx/sites-available/emergency-info`, `etc/nginx/snippets/emergency-info-site.conf` | Serves the pages at `http://localhost/`, the drive at `/files/`, Kiwix at `/kiwix/`; GET and HEAD only, except POST on the one meaning-model address `/embed/v1/embeddings`. Localhost only, plus the hotspot address while the hotspot runs. |
| `etc/nginx/conf.d/emergency-info-pdf.conf` | PDFs on phones: which requests go to the reader page, and the Save links' download header. |
| `etc/udev/rules.d/90-emergency-info-hide.rules` | Keeps the desktop from mounting the drive's partitions read-write. |
| `etc/firefox/policies/policies.json` | Home page, no first-run pages, no bookmarks bar (home page and PDF shelf bookmarks in the Bookmarks menu). |
| `etc/xdg/autostart/`, `usr/local/lib/emergency-info/open-home.sh` | Opens Firefox maximized on the home page at login. |
| `etc/skel/Desktop/` | Desktop icons: **Home page**, **Browse files** (read-only), **Shut down**. |
| `usr/local/lib/emergency-info/session-setup.sh` | Trusts the desktop icons and turns off the screen lock. |
| `usr/share/plymouth/themes/emergency-info/`, `etc/skel/.config/xfce4/.../xfce4-desktop.xml` | Our boot splash and desktop wallpaper instead of Mint's; the pictures, and the boot menu's, come from [branding/](branding/README.md). |

### PDFs on phones

DEV's first real hotspot test (2026-12-06, usb64): phones offered to **download** every PDF instead of showing
it. nginx sends PDFs correctly (`Content-Type: application/pdf`, no `Content-Disposition`, HTTP Range), but
many phone browsers (Samsung Internet, Firefox for Android, Chrome on Android before 12 or in Incognito, the
"Sign in to network" window) do not show PDFs themselves. So on the phones' WiFi, nginx answers a **page
load** of `/files/....pdf` (`Accept: text/html,...`) with a redirect to `/pdf.html?file=/files/....pdf`, a
simple reader page: big Back, Smaller, Bigger and Save buttons and "Page 3 of 120", drawn with PDF.js from
Ubuntu's `libjs-pdf` (Apache-2.0, served at `/pdfjs/`; nothing from the Internet). It draws only the pages
near the screen and reads the PDF in parts (HTTP Range), so big books open fast on a phone. `#page=N` (from
search results) opens that page. The reader's own request (`Accept: */*`) gets the file. Every PDF on the
topic pages and the PDF shelf also has a **Save** link (`?download=1`, `Content-Disposition: attachment`).
PDFs **inside a Kiwix library** (`/kiwix/content/<library>/....pdf`) go to the same reader: the five "zimgit"
libraries (Knots, Post Disaster, Medical, Water, Food for Preppers) are lists of PDFs, and in DEV's phone test of
2026-12-23 they did not open.
The laptop itself is not redirected: Firefox shows PDFs with its own built-in viewer. Ubuntu's PDF.js copy
lacks the icons and English labels of PDF.js's own viewer page, which is why the reader page is ours.

**Secure Boot must be turned off** to boot the stick: its boot loader is not signed, and Secure Boot will
not be supported (DEV, 2026-12-08). START-HERE.pdf tells the family how to turn it off.

GRUB (UEFI with Secure Boot off, or legacy BIOS) waits 3 seconds and then starts the system. A second menu entry starts
it with safe graphics (`nomodeset`) for a laptop whose screen stays black (DEV confirmed this one fallback entry
2026-12-08). The kernel line has `noprompt`, so shutting down does not ask
people to remove a disc.

## The phone card

`build_pages.py` writes the "Use this on your phone" strip on the home page and `phone.html` only when it
is given a WiFi name (`--hotspot-ssid`), so both stay hidden until the hotspot runs (DEV, 2026-12-04).
`start.sh` passes the name from `/etc/emergency-info/settings` (`HOTSPOT_SSID`, `Emergency-Info`,
confirmed by DEV 2026-12-15) only when `/run/emergency-info/hotspot-running` exists, which `hotspot.sh` creates once the
hotspot is up (it then runs `start.sh --pages-only`, which rebuilds the pages and keeps the Kiwix library).

## The WiFi hotspot (Phase 3 groundwork)

`emergency-info-hotspot.service` runs `hotspot.sh start` after the pages and nginx are up. With the settings
in `/etc/emergency-info/settings` it:

1. finds a WiFi device that NetworkManager says can make a hotspot (`WIFI-PROPERTIES.AP`), waiting up to
   20 seconds for the driver. None: it says so in the log, writes `no-wifi` or `no-ap` to
   `/run/emergency-info/hotspot-status` and stops **without an error**, so the laptop still works as in Phase 2;
2. makes an **open** hotspot (no password) with NetworkManager, in memory only: 2.4 GHz channel 6, address
   `10.42.0.1`, `ipv4.method shared` (NetworkManager runs dnsmasq for DHCP and DNS). A dnsmasq file makes
   every name lead to the laptop;
3. loads a firewall (nftables): phones reach only DHCP, DNS and port 80, and nothing is passed on to other
   networks;
4. adds the phones' nginx server (`/run/emergency-info/nginx-hotspot.conf`): `http://info.lan/` and
   `http://10.42.0.1/` serve the same pages as the laptop; any other address is sent to the home page, so
   a phone's "Sign in to network" notice opens it (`HOTSPOT_PHONE_CHECK=portal`, **[GUESS]**), or with
   `online` the phones' Internet checks are answered so they stay on the WiFi quietly. In `portal`, the home
   page shows a phone a **Use my web browser** button: it opens `/use-browser`, nginx notes the phone's address
   in `/run/emergency-info/phones/`, and that phone's checks then pass. Without it Android keeps using mobile
   data for the normal browser, which then cannot find `info.lan`;
5. shows the phone strip and phone card.

`HOTSPOT="off"` in the settings never starts it. All values are **[GUESS]** until DEV confirms them.
`hotspot.sh render DIR` writes the three config files without touching anything (tests, test container).

Needs a real laptop and phones (not testable in the cloud): which WiFi chips can make a hotspot, whether
phones join and open the home page by themselves (Android, iPhone), and whether `portal` or `online`
works better.

## Search

The home page has a search box (shown when there is at least one Kiwix book). `search.html` asks
kiwix-serve once per topic, in the browser, and shows the results grouped **Medical help, Maps, Repair
guides, Food and gardening, Wikipedia**, five per topic with a "More results" link to Kiwix's own result
pages. Each topic searches all its books at once, including the `pdf-text-<topic>.zim` from
`stage.py index`, which comes first in its topic. A PDF text result also gets **Open the PDF at page N**,
read from the text page. Books of another language (the multilingual TED ZIMs) are asked separately,
because kiwix-serve refuses one search over mixed languages. PDF text ZIMs are not listed as books on the
home page or topic pages (the PDFs are).

## Ask a question

Stages A and B of [docs/ai-assistant.md](../docs/ai-assistant.md) (DEV A1 2026-12-08: "Build A and B now, C after
the first real stage.py index run. Stop there"). The home page has an **Ask** box above the search box; it opens
`ask.html?q=...`. Nothing on the page is written by a program: every answer is a passage copied word for word
from a book on the drive, with a **Read this page** link that opens the page and marks the passage (a text
fragment; Firefox and Chrome scroll to it), and for a PDF text result also **Open the PDF at page N**.

- **A: keyword answers (every laptop and phone).** `ask.js` drops filler words and adds book words for everyday
  ones ("throwing up" also looks for "vomiting"; `ask-data.json` `plainWords`). kiwix-serve only finds pages
  that hold every word searched for, so a whole question would find nothing: the page searches once with all
  the key words and once per key word, in Medical, Repair, Food and Wikipedia, and ranks pages by how many of
  the searches found them. It reads the best 4 pages per topic, cuts them into passages of whole sentences
  (about 80 words) and shows the 3 passages per topic holding most of the question's words. When no passage
  holds at least half of the key words it says "I could not find a clear answer", and with none at all "I could
  not find this in the books on this drive". A question naming an emergency (not breathing, heavy bleeding,
  choking, chest pain, stroke, poisoning, severe allergy, bad burn, seizure; `ask-data.json` `emergencies`)
  gets a red first-aid card at the top before any result. DEV confirmed the card text on 2026-12-08.
- **B: sorted by meaning (when the model runs).** `emergency-info-embed.service` runs `embed-start.sh`:
  llama.cpp's `llama-server` with the bge-small-en-v1.5 embedding model (MIT, 37 MB), on 127.0.0.1:8081, at a
  lower priority than Kiwix and the desktop. nginx passes POST `/embed/v1/embeddings` (and nothing else of
  llama-server) to it. The page sends the question and the passages it found, and sorts them within each topic
  by how close their meaning is to the question ("Answers sorted by meaning."). Without the model (a
  `build-mint.sh --no-embed` build), or if it takes longer than 20 seconds, the keyword order stays.
  `build-mint.sh` step 2b builds two static `llama-server` programs from llama.cpp's source at a pinned commit
  (one for any x86-64 processor, one for AVX2 processors; the laptop picks one) and checks the model's pinned
  SHA-256. **[GUESS: the llama.cpp build and the model have not run on a real laptop yet; speed unknown.]**

The test container has no model, so there the page shows stage A only.

## The home page

"Emergency Info" under the app icon, with the lines "No Internet needed. Everything here runs from the bootable USB flash drive.", then one
big tile per topic in priority order: **Medical help** (full width), **Maps**, **Repair guides**, **Food and
gardening**, **Wikipedia**, each with a one-line description and what it holds. A tile opens the content
itself when the topic holds just one thing, otherwise a topic page listing its Kiwix books and PDFs; every
page has a large "Back to home" link (DEV, 2026-12-04). A topic page starts with a yellow **Start here** row
of the 3 or 4 best things in that topic (manifest `start_here`, written to `<topic folder>/start-here.json` by
`stage.py link`; idea from Project NOMAD, 2026-12-08; the picks are **[GUESS]**). The home page is also kiwix-serve's welcome page, so
the home button inside Kiwix leads back to it. Topics missing from the drive share one short line under the
tiles ("Not on this drive: ..."). Above everything sits a red **Help now** row (DEV A1 2026-12-10): one button per
emergency card in `ask-data.json`, each opening its card on `help.html` (plain HTML, no script), plus **Look up a
medicine**, **Compare two medicines** and **Check medicines together** when the FDA labels book is on the drive
(also on the Medical page). The Maps page opens with a big **Open the street map** button. PDFs show the manifest's `title` and `about` (from `<topic folder>/titles.json`, written by `stage.py link`) instead of file names, and every page but the home page starts with a bar: Back to home and a search box.

## First real build (2026-12-04, in a cloud session)

| | Mint 22.3 XFCE as shipped | emergency-info build |
|---|---|---|
| Packages | 1,965 | 1,787 (180 removed, 2 added) |
| System image (`filesystem.squashfs`) | 2,575 MB | 2,026 MB |
| Unpacked system | 8,097 MB | 6,205 MB |
| EFI partition files | | 102 MB of 1,000 MB |

The build took 13 minutes on 4 cores, most of it compressing the system image.

## Faster rebuilds (incremental builds and `--fast`)

For testing, changing and re-testing the system (DEV, 2026-12-07). The build keeps two layers in
`<out>/phase2/layers/` (`<out>` is `--out`, default `<root>`) and stacks them with overlayfs, so a later build redoes only the steps whose inputs
changed:

| What changed since the last build | What the build redoes |
|---|---|
| Nothing (same ISO, lists, `rootfs/`, pictures, Kiwix tools, compression and scripts) | Nothing: "Already up to date" and stops (it still checks the ISO's SHA-256). |
| `rootfs/`, `branding/`, the Kiwix tools, `build-mint.sh` or `--fast` on/off | Copy in our files, `chroot-setup.sh configure` (services, splash, initrd), pack. |
| `packages-add.txt`, `packages-remove.txt`, `packages-keep.txt` or `chroot-setup.sh` | Also the packages step (`chroot-setup.sh packages`: install, GRUB, strip), from the unpacked ISO. |
| The ISO (a new Mint version or download) | Everything: old layers are deleted first. |

The packages step gets packages from Mint's servers, so a reused packages layer keeps the versions of the day
it was made (its date is in `BUILD-INFO.txt`). Use `--clean` to get the newest ones, for example before
making the drives to keep. If overlayfs cannot be used (a build folder on a file system without it, or a
path with `,` or `:`), every build is a full one, as before. Only one build runs at a time per build folder.

`--fast` packs with zstd (level 3) instead of xz. It is for test builds only: the system is the same, but the
image is bigger. A build without `--fast` packs with xz again (`make-stick.py` never uses `--fast`), and
`write-tail.sh` prints a note when it writes a `--fast` build.

Measured 2026-12-07 in a cloud session (4 cores, 15 GB memory), Mint 22.3, ISO already downloaded:

| Build | Time | System image |
|---|---|---|
| From nothing, before this change | 13 min 48 s | 2,029 MB (xz) |
| From nothing (`--clean`), now | 13 min 25 s (7 min 36 s of it packing) | 2,029 MB (xz) |
| Nothing changed | 18 s | (kept) |
| A `rootfs/` file changed | 8 min 30 s (7 min 34 s packing) | 2,029 MB (xz) |
| A `rootfs/` file changed, `--fast` | 1 min 15 s (34 s packing) | 2,310 MB (zstd), +14% |
| A package list changed, `--fast` | 4 min 35 s | 2,310 MB (zstd) |

The from-nothing build and the old one have the same 1,789 packages (180 removed), the same files in the
initrd, and the same files, sizes, modes and owners in the system image apart from two files that hold
times (`var/log/mintsystem.timestamps`, `var/lib/command-not-found/commands.db.metadata`). A `rootfs/`
change built incrementally differs from the from-nothing build only in the changed file.
`tests/test_build_mint.sh` checks with a fake ISO that every kind of incremental build gives the same output
as a clean build of the same inputs. The Mint 22.3 kernel reads zstd system images
(`CONFIG_SQUASHFS_ZSTD=y`).

## Try it in a virtual machine

`vm-test.sh` makes a sparse disk image file laid out like a finished 64 GB stick (partition 1
`info_partition` with a little sample content, partitions 2 and 3 filled from `out/`), boots it in QEMU with
UEFI firmware as a USB stick, and saves screenshots in `<out>/phase2/vm/` (`<out>` is `--out`, default `<root>`). It never touches a real disk.

```
sudo apt install qemu-system-x86 ovmf gdisk exfatprogs dosfstools e2fsprogs mtools rsync
sudo apt install virt-viewer   # SPICE window: copy and paste between the VM and your desktop
sudo phase2/vm-test.sh --root ~/info-build                       # tiny sample content
sudo phase2/vm-test.sh --root ~/info-build --content ~/info-build/staging/usb64/info_partition --size 64
sudo phase2/vm-test.sh --root ~/info-build --debug    # boot messages in <root>/phase2/vm/serial-*.log
sudo phase2/vm-test.sh --root ~/info-build --firmware bios   # only the legacy BIOS boot (default: both)
sudo phase2/vm-test.sh --root ~/info-build --menu-wait 60 --early 150   # also photograph the boot menu and splash
sudo phase2/vm-test.sh --root ~/info-build --no-boot                    # only make the image (<root>/phase2/vm/drive.img)
phase2/vm-test.sh --image ~/info-build/phase2/vm/drive.img --interactive   # use it: window or VNC (no sudo)
```

`--interactive` opens the virtual machine so you can use it with the mouse and keyboard, as on a laptop,
until you shut it down: a SPICE window (`remote-viewer`, apt `virt-viewer`) when there is a desktop (`DISPLAY` or
`WAYLAND_DISPLAY`), else a GTK (or SDL) window when `remote-viewer` or QEMU's SPICE is missing, else a
VNC screen on `127.0.0.1` port 5900 (or the next free port; `--display vnc` forces it). From another
computer: `ssh -L 5900:localhost:5900 you@workstation`, then open `localhost:5900` in a VNC viewer. Only the
SPICE window shares the clipboard (DEV A1 2026-12-19): copy text from the VM (a terminal's output, an error
message) and paste it into a bug report on your desktop, or the other way; drag a file onto the window to put it
in the VM's Downloads folder. `spice-vdagent` in the build (`packages-add.txt`) does that inside the VM; QEMU
talks to the window over a socket in the VM folder, not a network port. Closing the window turns the VM off. It boots
once, UEFI unless `--firmware bios`. `--image FILE` boots a disk image that is already a finished stick and
needs no root (run it as yourself so the window opens on your desktop; reading a root-owned image needs
`sudo chown` or sudo). The virtual machine has no network (`-nic none`). `--wifi` gives it a pretend WiFi
chip (Linux's `mac80211_hwsim`, loaded by adding `modules-load=mac80211_hwsim` to the image's boot menu), so
the hotspot starts on it and the home page shows the phone strip, as on a laptop with WiFi (checked
2026-12-08: NetworkManager made the hotspot and the strip appeared); no phone can join it. Without `--wifi`
you see a laptop without a usable WiFi chip. `make-stick.py --practice --boot` uses `--image`,
`--interactive` and `--wifi` on its practice image. `phase2/test-container.sh` shows the pages as a phone
gets them.

In the cloud session (no hardware acceleration) the desktop appeared after about 6 minutes and the home page
after about 10; on a workstation with `/dev/kvm` it should take well under a minute **[GUESS]**.

## Start-up timing log

The boot menu's third entry, **"Start-up timing log (for troubleshooting a slow start)"**, starts the same
system with the start-up messages on screen and switches on `emergency-info-bootlog.service`: about a minute
after the home page shows, it packs `systemd-analyze` (time, blame, critical chain, chart), the journal,
`dmesg`, disk and USB facts, a raw read-speed test and our own scripts' timing marks into one `.tar.gz` in
memory, and a **Save boot logs** desktop icon copies it to a second USB stick. A normal start does none of it.
Steps for a laptop, the suspected slow steps and what is in the file: [docs/boot-timing.md](../docs/boot-timing.md).

## If a laptop skips the stick

The boot partition holds only GRUB at the removable-media path `EFI/BOOT/BOOTX64.EFI` (64-bit UEFI), built
with `grub-mkstandalone` and **not signed**. A laptop's firmware skips the stick, often without a message,
when: Secure Boot is on; Fast Boot or "USB boot disabled" hides USB drives; it has 32-bit UEFI (some old
tablets; there is no `BOOTIA32.EFI`); or, for an old-style BIOS with no UEFI at all (most laptops from before
about 2013; **the cause on DEV's Acer Aspire 5349 from 2011** before legacy BIOS boot was added), the stick was
written with `--no-bios` or before 2026-12-06, the BIOS wants the protective MBR entry marked active (write with
`--bios-boot-flag`), or **[GUESS]** it cannot read far enough into a big USB drive. Family-facing steps
are in START-HERE.pdf section 4 and [docs/real-stick-test.md](../docs/real-stick-test.md) step 13.
The removable-media path and the menu are standard: the menu is embedded in `BOOTX64.EFI` (it finds
`prepper-boot.id` and reads `boot/grub/grub.cfg`), so firmware that can start any UEFI USB stick can start
this one. Other fixes are in [TODO.md](../TODO.md).

## Legacy BIOS boot

Added 2026-12-06 (DEV: "as long as it doesn't break the UEFI boot"). `chroot-setup.sh` makes, from the same
Mint GRUB, `out/bios/core.img` (`grub-mkimage -O i386-pc`, every module built in, the same embedded start-up
file as `BOOTX64.EFI`) and `out/bios/boot.img`. `write-tail.sh` puts the core image into partition 4
`prepper_bios` (GPT type EF02, 1 MiB, after partition 3) and the first 440 bytes of `boot.img` into the code
area of the drive's first sector, after filling in where the core image is, as `grub-bios-setup` does (the
offsets were compared with `grub-bios-setup` 2.12). Bytes 440-511 of that sector (disk signature, the
protective partition entry Windows and macOS read) are checked to be unchanged. Both GRUBs find partition 2
by `prepper-boot.id` and read the same `boot/grub/grub.cfg`, so the menu, the 3 seconds and the safe-graphics
entry are the same. UEFI firmware ignores the first sector's code on a GPT drive.

- `--bios-boot-flag` marks the protective entry "active" (some old BIOSes only start a drive with that mark;
  some UEFI laptops then refuse it). Off by default; every write sets it as asked. Not needed on DEV's laptops:
  a 64 GB stick written without it starts both his legacy-BIOS Acer and his UEFI laptop (2026-12-08).
- `--no-bios` writes UEFI only; with `--replace` it removes partition 4 and empties the code area.
- Tests: `tests/test_write_tail.sh` boots a written test stick in QEMU with SeaBIOS and with OVMF (real GRUB
  images, a test menu that prints to the serial port); `vm-test.sh --firmware both` boots a real build both ways.

## Write it to the drive

`write-tail.sh` adds three partitions in the empty end ("tail") of a drive made by `usb/make-usb.sh` and fills
them from `<root>/phase2/out/`, and writes GRUB's 440-byte legacy BIOS start-up code into the first sector
(see "Legacy BIOS boot"). It **never writes to `info_partition`**, so the content you copied stays as
it is, and content can be re-copied later without touching the boot system.

| Partition | GPT name | Format | Size | Contents |
|---|---|---|---|---|
| 2 | `prepper_boot` | FAT32, type EF00 (EFI system), label `PREPBOOT` | 1 GB (`ESP_MB`) | `out/esp/` |
| 3 | `prepper_live` | ext4, type 8300 | 6.5 GB (`LIVE_MB`) | `out/live/` |
| 4 | `prepper_bios` | none, type EF02 (BIOS boot) | 1 MiB (`BIOS_MIB`) | `out/bios/core.img` (not with `--no-bios`) |
| | unallocated | | about 0.5 GB on a 64 GB drive, about 24 GB on 128/256 GB | kept for persistence (TODO.md) |

The unallocated end stays empty: every boot menu entry says `nopersistent`, because Mint's start-up (casper)
otherwise makes an ext4 partition `writable` there on the first boot and saves changes in it. Builds before
2026-12-13 did that; `write-tail.sh --yes --replace` removes such a partition, and `--check` names it.

```
sudo apt install gdisk dosfstools mtools e2fsprogs
sudo phase2/write-tail.sh --root ~/info-build /dev/sdX            # dry run: checks, prints the commands
sudo phase2/write-tail.sh --root ~/info-build --yes /dev/sdX      # write (type /dev/sdX to confirm)
sudo phase2/write-tail.sh --root ~/info-build --check /dev/sdX    # later: is the drive's boot system this build? (does not compare partition 1)
sudo phase2/write-tail.sh --root ~/info-build --yes --replace /dev/sdX   # write a newer build over the old one
```

It needs `sudo` even for the dry run (to read the partition table); without `--yes` it changes nothing.
It refuses everything `usb/make-usb.sh` refuses (not a USB or removable drive, the system or build drive,
LVM/RAID/encryption, swap, mounted outside `/media`, `/run/media` or `/mnt`, under 58 GB or over 2200 GB,
loop devices without `--allow-loop`), and also:

- a partition table that is not a healthy GPT (`sgdisk -v`);
- partition 1 that is not an exFAT `info_partition` labelled `EMERGENCY` starting at 1 MiB;
- less than 32 GB after `info_partition` (8 GB on drives under 115 GB, 64 GB on drives of 400 GB and up), or any other partition, except
  partitions 2, 3 and 4 named `prepper_boot`, `prepper_live` and `prepper_bios` with `--replace` or `--check`;
- a build that is missing files, too big for its partition, contains symbolic links, or was made with
  `--skip-chroot` (a test build that does not boot).

Before writing it saves the old partition table in `<root>/phase2/gpt-backups/` (restore with
`sgdisk --load-backup=FILE /dev/sdX`), and unmounts the drive's partitions if the desktop mounted them. Both
partitions are filled without being mounted (`mcopy` for FAT32, `mkfs.ext4 -d` for ext4). It then checks
the result and stops with an error if anything is off: partition 1's GPT entry and its first and last MiB
are unchanged, the first sector's bytes 440-511 are unchanged and its code is this build's GRUB start-up code,
partition 4 holds this build's core image, the drive is still exFAT `EMERGENCY`, there are exactly partitions 1-4, `sgdisk -v`,
`fsck.vfat` and `e2fsck` are clean, and every file read back from the drive matches the build (SHA-256).

The GPT names are the ones `rootfs/etc/udev/rules.d/90-emergency-info-hide.rules` hides from the desktop.
GRUB finds partition 2 by the file `prepper-boot.id`; casper finds partition 3 by its `casper/` folder.
Practise on a disk image first, as in [usb/PRACTICE.md](../usb/PRACTICE.md) (`--allow-loop`).

## Tests

```
bash tests/test_write_tail.sh          # write-tail.sh: arguments, settings shared with the other scripts
sudo bash tests/test_write_tail.sh     # also writes fake builds to sparse images on loop devices
bash tests/test_build_mint.sh          # arguments, refusals, dry run
sudo bash tests/test_build_mint.sh     # also a full build from a fake miniature ISO (--skip-chroot)
python3 -m unittest tests.test_build_pages -v
bash tests/test_hotspot.sh             # hotspot.sh with fake nmcli; real nginx -t, and nft -c as root
```
