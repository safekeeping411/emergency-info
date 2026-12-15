# Real-stick test checklist

A step-by-step first test on a **real USB stick and a real laptop**: make the drive, copy the content, build
and write the boot system, check it, boot a laptop, and report back. Every command is meant to be copied as
it is. Tick each box as you go.

The practice run on a pretend drive ([usb/PRACTICE.md](../usb/PRACTICE.md)) is the same steps without a
real stick. You do not have to do it first, but it is a safe way to see the output once.

**What this erases:** step 7 erases **the whole USB stick**. Nothing else on your computer is changed.
Use a stick that holds nothing you need.

**Results so far:** on 2026-12-08 DEV ran `usb/make-usb.sh` and `phase2/write-tail.sh` on a real **64 GB**
stick (`usb64`), and it works on three Linux hosts: his workstation, an old laptop (legacy BIOS) and a newer
laptop (UEFI). On 2026-12-15 DEV reported that a **512 GB** stick works completely and a **1 TB** stick had
trouble (not yet known what). 128 and 256 GB sticks are still untested; use this checklist again for them.

Times marked **[GUESS]** are estimates; please write down the real ones (see "What to report back").

## What you need

- [ ] The Linux workstation with this repo, Internet, and room for the build folder (about 300 GB for all
      profiles; about 100 GB for `usb128` alone **[GUESS]**).
- [ ] One USB stick: 64 GB, 128 GB or 256 GB. **USB 3** if you have one (much faster copy).
- [ ] One Intel or AMD laptop to boot (not an Apple-chip Mac). Phone and a pen, to note what you see.
- [ ] If the laptop runs Windows with **BitLocker** (most Windows 11 laptops do): your BitLocker recovery key.
      Changing Secure Boot (step 13) can make Windows ask for it at its next start. You find it at
      <https://aka.ms/myrecoverykey> under the Microsoft account the laptop uses.

## 1. Record everything you type and see

Open one terminal window and do every step in it. This keeps a full log you can send back:

```
mkdir -p ~/real-stick-test
script -a ~/real-stick-test/terminal.log
```

From here on everything in this window is saved. At the very end type `exit` to stop recording.

## 2. Get the newest code

```
cd ~/emergency-info          # or wherever you cloned the repo
git fetch origin
git checkout claude-project
git pull
git log --oneline -1       # write down the first word (the commit)
```

## 3. Tools and Python (skip if done before)

```
bash setup-dev.sh            # lists what is missing; changes nothing
bash setup-dev.sh --install  # installs what is missing (asks for your password)
. venv/bin/activate          # do this in every new terminal
```

- [ ] `setup-dev.sh` (without `--install`) now ends saying nothing is missing.

## 4. Set your folders and profile

Pick the profile that matches the stick: `usb64` for a 64 GB stick, `usb128` for 128 GB, `usb256` for 256 GB, `usb512` for 512 GB, `usb1tb` for 1 TB.

```
export INFO_PREPPER_ROOT="${USER_CHOICE_ROOT}/full-download"   # your build folder
PROFILE=usb128            # usb64, usb128, usb256, usb512 or usb1tb
STAGING="$INFO_PREPPER_ROOT/staging/$PROFILE"
```

Replace `${USER_CHOICE_ROOT}/full-download` with your real build folder if it is somewhere else. If you
open a new terminal later, run these three lines (and `. venv/bin/activate`) again.

## 5. Download the content (once; this is the long part)

```
python3 content/stage.py --root "$INFO_PREPPER_ROOT" download --profile "$PROFILE"
python3 content/stage.py --root "$INFO_PREPPER_ROOT" guide --profile "$PROFILE"   # hand steps: today none
python3 content/stage.py --root "$INFO_PREPPER_ROOT" index --profile "$PROFILE"   # makes the PDFs searchable
ls "$STAGING/info_partition"
```

- [ ] `ls` shows `START-HERE.pdf` (copied from `usb/start-here/` by `download`), `PROFILES.pdf`, `PERMISSIONS.txt`, `00-apps`, `01-medical` .. `05-wikipedia` and `CHECKSUMS.sha256`.

If a download stops (Internet drop, closed laptop lid), run the same command again: finished files are
kept and unfinished ones resume. Time: hours, depending on your Internet **[GUESS]**.

## 6. Build the boot system (once per build)

```
sudo phase2/build-mint.sh --root "$INFO_PREPPER_ROOT"
```

- [ ] It ends with `Done. Output in ...`. Time: about 15 to 30 minutes plus the download **[GUESS]**.

**The Linux Mint ISO (about 3 GB) is downloaded only once.** It is kept in
`$INFO_PREPPER_ROOT/phase2/cache/` and every later build reuses it: you will see
`already downloaded, not downloading again`. Its SHA-256 is checked on every build against Mint's published
list, whose signature from Mint's signing key is checked first. If a download was cut off, the next run resumes it; if the file is ever damaged, the build deletes it
and tells you to run again, and only then is it downloaded fresh. It is downloaded again only when the Mint
version in `build-mint.sh` changes (for example to Mint 23). Do not delete the `phase2/cache` folder.

Optional, before using a stick: boot the build in a virtual machine (needs `bash setup-dev.sh --install --all`):
`sudo phase2/vm-test.sh --root "$INFO_PREPPER_ROOT"`. Screenshots land in `$INFO_PREPPER_ROOT/phase2/vm/`.

## 7. Find the stick's name, then partition it (erases the stick)

Before plugging the stick in, list the drives:

```
lsblk -o NAME,SIZE,TRAN,RM,MODEL
```

Plug the stick in and run the same command again. The **new** line with `usb` in the TRAN column and the
stick's size is your stick, for example `sdb`. Set it (use your letter, the whole drive, no number):

```
DEV=/dev/sdX              # for example /dev/sdb, NOT /dev/sdb1
lsblk -o NAME,SIZE,TRAN,RM,MODEL "$DEV"    # check: right size and model?
```

Dry run (changes nothing):

```
usb/make-usb.sh --staging "$INFO_PREPPER_ROOT" "$DEV"
```

- [ ] It shows your stick's model and size, a profile that matches `$PROFILE`, and ends with
      `DRY RUN finished`.

Now for real. It asks you to type the device path (for example `/dev/sdb`):

```
sudo usb/make-usb.sh --yes --staging "$INFO_PREPPER_ROOT" "$DEV"
```

- [ ] It ends with `OK: GPT, 1 partition, exFAT, partition name info_partition, label EMERGENCY, ...`.

## 8. Copy the content

Unplug the stick and plug it in again. Your desktop opens it as `EMERGENCY`. Then:

```
MNT=/media/$USER/EMERGENCY
findmnt "$MNT"            # must show exfat and your stick, for example /dev/sdb1
rsync -rtvnL --delete --modify-window=1 "$STAGING/info_partition/" "$MNT/"   # preview, writes nothing
rsync -rtvL  --delete --modify-window=1 "$STAGING/info_partition/" "$MNT/"   # copy
sync
```

Keep both trailing slashes. Time: roughly 15 to 45 minutes for `usb128`, 1 to 3 hours for `usb256`
**[GUESS]**; `sync` can take minutes too, wait for it.

## 9. Self-test the content

```
python3 usb/self_test.py --staging "$STAGING" "$MNT"
```

- [ ] The last line says `RESULT: PASS`. (Free space WARN is fine; note it.) If the layout line says it
      "could not read everything", run `sudo venv/bin/python usb/self_test.py --staging "$STAGING" "$MNT"`.

## 10. Write the boot system into the stick's tail

This never writes to the content partition. Dry run first (changes nothing; needs your password):

```
sudo phase2/write-tail.sh --root "$INFO_PREPPER_ROOT" "$DEV"
```

- [ ] It shows your stick, partition 1 `info_partition`, the build, and ends with `DRY RUN finished`.

For real (it unmounts the stick itself; type the device path when asked):

```
sudo phase2/write-tail.sh --root "$INFO_PREPPER_ROOT" --yes "$DEV"
```

- [ ] It ends with `ALL OK. Phase 2 build ... is in the tail of /dev/sdX; info_partition was not touched.`
      Note how long the "Checking the drive" part took.

Then the read-only check, as a second opinion:

```
sudo phase2/write-tail.sh --root "$INFO_PREPPER_ROOT" --check "$DEV"
```

- [ ] Every line is `OK:`, except two `--` lines: partition 1 is not compared (content may change after
      writing, so only a write run checks partition 1), and the first sector's "active" flag (normally *off*).

## 11. Self-test again (the content must be unchanged)

Unplug the stick and plug it in again. Your desktop may also show a drive called `PREPBOOT` or
`prepper_live`: leave them alone. Then:

```
python3 usb/self_test.py --staging "$STAGING" "$MNT"
```

- [ ] `RESULT: PASS` again, and the layout line mentions the Phase 2 partitions (three since 2026-12-06).

## 12. Unplug safely

```
cd ~/emergency-info && sync && umount "$MNT"
```

Unmount `PREPBOOT` and `prepper_live` too if the desktop opened them (eject them in the file manager), then
unplug.

## 13. Boot a laptop from the stick

1. With the laptop **off**, plug in the stick.
2. Turn Secure Boot **off** in the laptop's firmware settings (often F2, Del or F10 right after power on;
   look for "Secure Boot" under Security or Boot). Save and exit.
3. Open the boot menu right after power on and pick the stick, often listed as `UEFI: <stick name>`
   (older laptops: `USB HDD: <stick name>`; see section 13a).
   Common keys: Dell and Lenovo F12, HP Esc then F9, Acer F12, ASUS Esc or F8, MSI F11. From Windows you can
   also use Settings > System > Recovery > Advanced startup > Restart now > Use a device.
4. Watch and write down:
   - [ ] A short menu appears for about 3 seconds, then the system starts by itself.
   - [ ] Seconds from choosing the stick to the desktop: ____ ; to the home page: ____
   - [ ] Firefox opens full screen on **Emergency Info** with the five tiles.
   - [ ] **Medical help**: open a book (Kiwix) and a PDF. Both open and are readable.
   - [ ] **Wikipedia**: open an article; use the search box on the home page (try "burn").
   - [ ] **Maps** tile: what does it show? (The street map page is not built yet; note what you see.)
   - [ ] "Back to home" works on every page you tried.
   - [ ] Desktop icons: **Home page**, **Browse files** (opens the stick read-only), **Shut down** works.
   - [ ] The laptop's own WiFi, keyboard, touchpad and sound work (note any that do not).
5. If the screen stays black: restart, and in the short menu pick the second entry (safe graphics). Note
   whether that one works.
6. **If the laptop skips the stick and starts Windows (or its own Linux) with no message**, the firmware
   did not accept the stick. A laptop made before about 2013 (Windows 7 era) usually has an old-style
   BIOS with no UEFI: its setup screen's Boot section is only a list of devices, with no "Boot Mode",
   "UEFI" or "Secure Boot" setting (seen 2026-12-06 on an Acer Aspire 5349 from 2011). Sticks written
   before 2026-12-06 could not start on those at all; since then the stick also has legacy BIOS boot
   code: follow section 13a. On a newer laptop, check these in the firmware settings, one at a time,
   and try again after each:
   - **Secure Boot** is *Disabled*: the stick's boot loader is not signed, and many laptops skip an
     unsigned one without saying so.
   - **Boot mode**: *UEFI*, "UEFI and Legacy" and "Legacy only" / "CSM only" should all work now (the
     last two use the stick's legacy BIOS code). Note which one the laptop was set to.
   - **Fast Boot** (or "Quick Boot") is *Disabled* and **USB boot** is *Enabled*. Some laptops ignore USB
     drives while Fast Boot is on.
   - In the one-time boot menu, prefer the entry that starts with **UEFI:** and names the stick. If it is
     listed twice (**UEFI:** and a plain "USB HDD"), try the other entry too and note which worked.
   - Use a USB port on the laptop itself, not a hub or dock. Try a USB 2 (black) port if there is one.
   - If none of these help, note the laptop's make and model, its firmware (BIOS) version from the setup
     screen, and what each setting was. That laptop may need a fix in the boot partition (TODO.md).
7. After shutting down, turn Secure Boot back on if you want Windows exactly as before.

Repeat step 13 on a second laptop if you have one: different makes often behave differently.

## 13a. Older laptops (legacy BIOS), and the UEFI laptop again

Since 2026-12-06 the stick can also start laptops with an old-style (legacy) BIOS, such as the Acer
Aspire 5349. `write-tail.sh` adds a tiny fourth partition `prepper_bios` (1 MiB, at the end of the
Phase 2 partitions) and writes GRUB's 440-byte start-up code into the drive's first sector. Your
content partition is not touched; the first sector's partition entry, which tells Windows and Macs this
is a GPT drive, stays as it is. **[GUESS until you try it]** it works on real old laptops: it boots in
QEMU's legacy BIOS (SeaBIOS) and UEFI (OVMF) firmware.

1. Build again (the build now makes `out/bios/`), then rewrite the tail of your tested stick. The dry run
   first, then for real:
   ```
   sudo phase2/build-mint.sh --root "$INFO_PREPPER_ROOT"
   sudo phase2/write-tail.sh --root "$INFO_PREPPER_ROOT" --replace "$DEV"
   sudo phase2/write-tail.sh --root "$INFO_PREPPER_ROOT" --yes --replace "$DEV"
   ```
   - [ ] The dry run lists partition 4 `prepper_bios` and "GRUB's 440-byte start-up code"; the `"active"
         flag` line says *off*.
   - [ ] The write ends with `ALL OK`, including `first sector: disk signature and GPT protective entry
         unchanged` and `partition 4 holds this build's GRUB core image`.
2. Run `--check` (section 10) and `self_test.py` (section 11) again: all OK and PASS.
3. **The UEFI laptop that worked before** (do this first, so you know UEFI still works): boot it as in
   section 13.
   - [ ] It still reaches the home page.
   - [ ] Does its boot menu now list the stick twice (`UEFI:` and `USB HDD` / `Legacy`)? If so, try both
         entries and note whether each reaches the home page.
4. **The Acer Aspire 5349** (or any laptop with a device-list-only Boot page): with the stick plugged in,
   turn it on and press **F2** for the setup screen. On the **Boot** page, move the USB drive (often
   `USB HDD: <stick name>`) to the top (Acer: select it, then F6 to move up; the keys are shown on the
   right), then **F10** to save and restart. (Or enable *F12 Boot Menu* on the *Main* page, save, restart
   and press **F12** to pick the stick once.)
   - [ ] A plain text menu with two "Emergency information" entries appears for about 3 seconds.
   - [ ] Seconds to the home page: ____ . Medical book, PDF and search work, as in section 13.
   - [ ] If it shows `GRUB` and stops, or an error: take a photo of the screen.
   (2026-12-08: DEV's Acer and UEFI laptop both started a usb64 stick written without the flag.)
5. **Only if the Acer still skips the stick:** some old BIOSes only start a USB drive whose first-sector
   entry is marked "active". Rewrite with that mark and try again:
   ```
   sudo phase2/write-tail.sh --root "$INFO_PREPPER_ROOT" --yes --replace --bios-boot-flag "$DEV"
   ```
   - [ ] The Acer starts the stick now? yes/no
   - [ ] **Then boot the UEFI laptop again**: some UEFI laptops refuse a stick with that mark. Does it
         still start? yes/no
   A later write without `--bios-boot-flag` takes the mark off again.
6. To go back to UEFI only (as before 2026-12-06): `--yes --replace --no-bios` removes partition 4 and the
   start-up code.
7. Windows or Mac (section 14) once more: `EMERGENCY` shows, no "format disk" message.

**Bigger sticks:** on a 64 GB stick the boot partitions sit about 55 GB into the drive; on 128 and 256 GB
sticks they sit near the end (over 100 GB in). **[GUESS]** A few old BIOSes cannot read that far into a USB
drive. When the bigger sticks arrive, repeat step 4 with one of them and report the result.

## 14. Check the stick on Windows or a Mac (optional)

- [ ] Plug it into a Windows PC or a Mac: a drive `EMERGENCY` appears, and `START-HERE.pdf` opens.
- [ ] No message asks to **format** a disk. If Windows asks, click **Cancel** and report it.

## 15. Stop the recording

In the terminal window from step 1 type `exit`. The log is `~/real-stick-test/terminal.log`.

## What to report back

Copy this into the project chat and fill it in:

```
Real-stick test
- Commit (step 2):
- Stick: brand/model, size, USB 2 or 3; profile:
- Laptop(s): make/model; boot menu key used:
- Times: download ___, build ___, copy ___, write-tail write ___ + check ___, boot to home page ___
- self_test before write-tail: PASS/WARN/FAIL; after: PASS/WARN/FAIL
- write-tail --check: all OK? yes/no
- Boot: menu shown? desktop? home page? Kiwix book? PDF? search? Back to home? Shut down?
- Safe graphics entry needed? yes/no/not tried
- WiFi/keyboard/touchpad/sound on the laptop: ok / problems:
- Windows/Mac: EMERGENCY shows? any "format disk" message?
- Legacy BIOS (13a): Acer starts the stick? with --bios-boot-flag? UEFI laptop still OK (both entries)?
- Anything confusing or broken (with a phone photo if you can):
```

If any command stopped with `ERROR:` or a check said `FAIL`, copy those lines too; the full log is in
`~/real-stick-test/terminal.log` if asked.
