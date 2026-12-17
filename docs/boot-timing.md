# Start-up timing log: finding what makes the stick start slowly

DEV asked (2026-12-10): which steps of the stick's start-up make it slow, with log traces he can send back.
This page lists the suspects (read from the code, in start-up order), then says how to record a timing log
on a real laptop and what is in it.

## Suspected slow steps, in start-up order

**[code]** means read from this repository's code; **[GUESS]** means not measured yet. The log below is
there to turn the guesses into numbers.

| # | Step | Why it may be slow | How the log shows it |
|---|---|---|---|
| 1 | Laptop firmware, USB detection | Not ours. Some laptops spend 5-15 s finding USB drives **[GUESS]**. | `systemd-analyze time` "firmware" (UEFI only); stopwatch. |
| 2 | Boot menu | Waits 3 s for a choice (`GRUB_TIMEOUT=3`) and loads its picture and fonts **[code]**. | Stopwatch only. |
| 3 | GRUB loads the kernel and the initrd from partition 2 | On **legacy BIOS** GRUB reads through the old BIOS disk calls, often at 1-5 MB/s **[GUESS]**; our initrd is rebuilt by `mkinitramfs` with Plymouth and casper **[code]**, size not yet measured. Likely a big part of the start on DEV's 2011 Acer **[GUESS]**. | `systemd-analyze time` "loader" (UEFI only); `disks.txt`; stopwatch from Enter to the first text. |
| 4 | Kernel and initrd: casper finds and mounts the system | casper (`boot=casper`) checks block devices for the live system and mounts the squashfs from partition 3 **[code]**; it may look inside the big exFAT partition too **[GUESS]**. | `systemd-analyze time` "kernel" (includes the initrd), `dmesg.txt`. |
| 5 | Everything read from the system image | The image is **xz**-packed with **1 MB blocks** (`COMP_FULL` in `build-mint.sh`) **[code]**: each first read of a file unpacks up to 1 MB with xz. On an old 2-core laptop and a USB 2 port that may slow every program start (desktop, Firefox) **[GUESS: strong suspect]**. | `read-speed.txt` (raw stick speed), `usb.txt` (USB 2 or 3), `systemd-blame.txt`, `boot-chart.svg`. |
| 6 | `emergency-info-pages.service` (start.sh, build_pages.py) | **The desktop waits for it** (`Before=display-manager.service`) **[code]**. It waits up to 30 s for `info_partition`, mounts the exFAT partition, walks every file on the drive, then runs `kiwix-manage add` **once per ZIM, one after another**, each a new program that opens the ZIM over USB **[code]**. With dozens of ZIMs this is the **prime suspect** **[GUESS]**. | Marks `start.sh: ...`, one `timing: kiwix-manage add NAME: N s` line per ZIM and `timing: scan / Kiwix library / pages` in `summary.txt`; `systemd-blame.txt`. |
| 7 | Desktop: LightDM autologin and XFCE | Many programs read from the xz image (step 5) **[GUESS]**. | `systemd-critical-chain.txt`; mark `open-home.sh: begin (desktop is up)`. |
| 8 | Firefox first start | Every start is a first start (nothing is saved), so Firefox makes a new profile each time; its large library is read from the xz image **[GUESS: 10-30 s on old laptops]**. `open-home.sh` first waits for the web server **[code]**. | Marks `starting Firefox`, `Firefox window open`, `home page shown`. |
| 9 | `kiwix-serve` | Starts after the pages and opens the library's ZIMs; the home page does not wait for it, but Kiwix links fail until it answers **[code]**. | Marks `kiwix-start.sh: starting`, `bootlog: Kiwix answered first at N s`. |
| 10 | Phase 3 hotspot | Waits up to 30 s for the WiFi chip, up to 30 s for NetworkManager to have it ready and up to three tries of 45 s for the hotspot, then rebuilds the pages (walks the drive again) **[code]**. Does not hold up the desktop, but uses the stick and processor at the same time. | `emergency-info-services.txt`, `systemd-blame.txt`. |
| 11 | Meaning model (`emergency-info-embed.service`) | Loads a 37 MB model at low priority **[code]**; may compete on a 2-core laptop **[GUESS: small]**. | `systemd-blame.txt`. |
| 12 | Mint's own services | NetworkManager, ModemManager, timers and others **[GUESS]**. | `systemd-blame.txt`. |
| 13 | Little memory | The live system keeps every change in memory; a 4 GB laptop may run short **[GUESS]**. | `system.txt` (`free -m`). |

## Recording a timing log on a laptop

The stick needs a system built from this version or later (`sudo phase2/build-mint.sh`, then
`sudo phase2/write-tail.sh --yes --replace` or `make-stick.py`). Use a normal build, not `--fast`: `--fast`
packs the image with zstd instead of xz, which changes the timing being measured.

1. Have a stopwatch (a phone) ready. Plug in the stick and switch the laptop on.
2. When the blue boot menu shows, press the **down arrow** until **"Start-up timing log (for troubleshooting a
   slow start)"** is marked, then press **Enter**. (The menu starts the normal entry after 3 seconds; if it does,
   switch off and try again.) This entry shows the start-up messages instead of the splash picture.
3. With the stopwatch, note: power on to boot menu; Enter to the first text; to the desktop; to the home page.
4. Wait **one minute** after the home page shows. The log is made in memory then.
5. Plug in a **second USB stick** (any stick; not the emergency drive), wait 5 seconds, then double-click the
   **Save boot logs** icon on the desktop. It says where it saved `emergency-info-boot-<date>-<time>.tar.gz`.
6. Send that file and the stopwatch times back in the project chat.

A normal start (the first menu entry) does none of this: no log service, no icon, no extra work. The log is
never written to the emergency drive; it stays in memory until it is saved to the second stick, and is gone
at shutdown. Someone at a terminal can also make one at any time with
`sudo /usr/local/lib/emergency-info/bootlog.sh collect` (it prints where the `.tar.gz` is).

## What is in the log

One folder `boot-<date>-<time>/`, packed as one `.tar.gz` (a few hundred KB **[GUESS]**):

| File | What it holds |
|---|---|
| `summary.txt` | The numbers to read first: time per stage, our marks with seconds since power-on, the Kiwix library time per ZIM, the 20 slowest units, stick read speed, USB speed, processor and memory. |
| `marks.txt` | Every `emergency-info-mark` line from our scripts (`start.sh`, `kiwix-start.sh`, `open-home.sh`, `bootlog.sh`), seconds since power-on. |
| `systemd-time.txt`, `systemd-blame.txt`, `systemd-critical-chain.txt`, `boot-chart.svg` | `systemd-analyze time`, `blame`, `critical-chain` (default and `graphical.target`) and `plot` (open the SVG in a browser). |
| `systemd-units.txt` | Failed units, unfinished jobs, status of our services, the display manager and NetworkManager. |
| `emergency-info-services.txt`, `journal.txt`, `dmesg.txt` | Our services' log, the whole start-up journal (seconds since power-on) and kernel messages. |
| `disks.txt`, `usb.txt`, `read-speed.txt` | `lsblk`, `findmnt`, `df`; `lsusb -t` and the stick's USB link speed; raw read speed of partitions 3 and 1 (64 MB in a row and 200 scattered 4 KB reads, past the cache). |
| `wifi.txt` | Why the phones' WiFi hotspot did or did not start: its status, `rfkill list`, NetworkManager's view of each network device (driver, state, whether it can make a hotspot) and the NetworkManager and wpa_supplicant journal. |
| `content.txt` | Number of ZIM, PDF and other files, and each ZIM's size. |
| `system.txt` | Kernel, boot options, processor (`lscpu`), memory (`free -m`). |
| `Xorg.0.log`, `lightdm.log`, `casper.log` | Copied when present. |

The journal holds the laptop's hardware names and its WiFi chip's address; the log is for this household only.

## How it works

- Boot menu entry (`BOOTLOG_ARGS` in `phase2/build-mint.sh`): `boot=casper noprompt emergency-info.bootlog
  log_buf_len=4M`: no `quiet splash`, so the messages show; a bigger kernel message buffer so `dmesg` keeps the
  whole start-up. Not `debug` (systemd would log everything and slow the start it measures).
- `emergency-info-bootlog.service` runs only with `emergency-info.bootlog` on the kernel command line
  (`ConditionKernelCommandLine`). Nothing waits for it. It runs `bootlog.sh watch`: notes when the web server
  and Kiwix first answer, waits for systemd to finish and for the home page title in the Firefox window (up to
  10 minutes each), waits 15 s, then runs `bootlog.sh collect` into `/run/emergency-info/bootlog/`.
- Our scripts note their steps with `logger -t emergency-info-mark` on every start (one journal line each);
  `build_pages.py` logs `timing:` lines (per ZIM, and scan / library / pages).
- `session-setup.sh` puts the **Save boot logs** icon on the desktop only for the timing entry;
  `save-boot-logs.sh` copies the `.tar.gz` to the first writable stick under `/media/<user>/` other than
  `EMERGENCY`.
- Tests: `tests/test_bootlog.sh` (fake systemd tools, sparse files), `tests/test_build_mint.sh` (menu entry,
  service link in the image), `tests/test_build_pages.py` (timing lines).
