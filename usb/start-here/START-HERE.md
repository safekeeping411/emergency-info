---
pagetitle: "START HERE: Emergency Information Drive"
lang: en-US
---

<!--
Source for START-HERE.pdf, which sits at the top of the EMERGENCY drive (info_partition).
Build: usb/build-start-here.sh  (see usb/start-here/README.md)
Audience: non-technical family members, no Internet. Keep it short and plain.
Guesses are marked in HTML comments like this one. They do not show in the PDF.
-->

# START HERE: Emergency Information Drive

This drive holds offline guides for when there is **no Internet**: medical help, maps, repair guides,
food and water, and Wikipedia. It is for our household only.

<div class="box warn">
**In a medical emergency, call 911 first if any phone works (112 in Portugal).** These guides help when help is far away.
They do not replace a doctor.
</div>

<div class="box">
**Two ways to use this drive:** plug it into any laptop and open the files (step 1), or start a laptop
*from* this drive (step 4) for a home page that phones and tablets can use too, over the laptop's own WiFi.
</div>

## 1. Open the drive

1. Plug the drive into a laptop. It shows up as **EMERGENCY**.
   - **Windows:** open **File Explorer** (the folder icon), then click **EMERGENCY** on the left.
   - **Mac:** it appears on the desktop or in **Finder**. Any Mac works, including new ones.
   - **Linux or Chromebook:** open the **Files** app.
2. **Do not delete, move or save anything on this drive.** Copy a file to the laptop if you want to keep it.
3. Before unplugging, **eject** the drive (Windows: right-click EMERGENCY > Eject. Mac: drag it to the Trash).

<!-- Folder names follow the layout decided in PLAN.md and content/manifest.yaml "dest" values. -->

| Folder | What is inside |
|-----|--------------------|
| `01-medical` | First aid, illness, medicines, childbirth, dentistry, mental health, clean water |
| `02-maps` | Topographic maps of Camden and Burlington counties, park maps, street maps (for the laptop) |
| `03-repair` | Fixing things, flooded homes, generators, power, vehicles, survival manual |
| `04-food` | Food safety, canning, food storage, recipes, gardening (New Jersey and Maine), baby feeding |
| `05-wikipedia` | Wikipedia (search almost any topic; Simple English on 64 GB drives), travel guide |
| `00-apps` | Kiwix reader programs, needed to open `.zim` files |

`PERMISSIONS.txt` (at the top of the drive) lists the few guides whose publishers have not clearly
allowed copies. They are here for our household only: do not copy, print or share those for anyone else.
`PROFILES.pdf` (also at the top) shows what each size of this drive holds, from 64 GB to 1 TB.

## 2. Two kinds of files

**PDF files** (name ends in `.pdf`): double-click to open. Any web browser can open them.
Most are in a `pdf` folder inside each topic folder.

**ZIM files** (name ends in `.zim`): these are whole libraries, like Wikipedia. They need the free
**Kiwix** reader. Once Kiwix is open, click **Open file**, pick a `.zim` file on the drive, and use
the search box.

<!-- 00-apps contents come from content/manifest.yaml (app-kiwix-*), DEV A1 2026-12-02.
GUESS: exact Windows/Mac security prompts vary by version; the downloaded dmg may need right-click > Open. -->

Getting Kiwix (the programs are in `00-apps`; **easiest done now, before a disaster**):

- **Windows:** copy the zip file from `00-apps/windows` to the Desktop, right-click it > **Extract All**,
  open the new folder and double-click `kiwix-desktop`. If Windows warns you: **More info > Run anyway**.
- **Mac:** best: install **Kiwix** from the App Store ahead of time. Without Internet: open the file in
  `00-apps/mac` and drag Kiwix to Applications. If the Mac refuses, right-click Kiwix > **Open**.
- **Linux:** copy the file from `00-apps/linux` to the laptop, right-click > Properties > allow it
  to run as a program, then double-click it.
- **Phones:** install **Kiwix** and **Organic Maps** from the app store ahead of time, and in Organic
  Maps download the states we need. (The Android Kiwix installer is also in `00-apps/android`.)

**Maps without Internet today:** the topographic and park maps in `02-maps` are PDFs and open
normally. The street map files in `02-maps/streets` need the later version of this drive. Use
Organic Maps on a phone for streets and directions.

## 3. Safety notes

- **Water:** if unsure, boil it at a rolling boil for **1 minute**. No way to boil? Use plain,
  unscented household bleach: **8 drops per gallon** for 6% bleach, **6 drops** for 8.25%. Stir and
  wait 30 minutes. Cloudy water: filter it first and double the bleach. (Details: `04-food/pdf/water`.)
- **Food after a power cut:** a closed fridge keeps food safe about **4 hours**; a full, closed
  freezer about **48 hours** (half full: 24). Keep the doors shut. **When in doubt, throw it out.**
- **Carbon monoxide:** grills, camp stoves and generators go **outdoors only**, far from windows and
  doors. Never in a house, garage or tent.
- **Wild food is a last resort.** Some deadly plants look like safe ones. **Never eat wild mushrooms.**
- **Canning:** only use the USDA guide's tested recipes and times (`04-food`). Meat, beans and most
  vegetables need a **pressure canner**, never a water bath. Old books often get this wrong.
- **Babies:** ready-to-feed formula is safest. **Never water down formula** to make it last longer.
  Powdered formula needs safe (boiled, cooled) water. (Details: `04-food/pdf/infants`.)

<!-- Water and food numbers: EPA 816-F-15-003 and USDA FSIS emergency sheets, both on the drive. -->

## 4. Starting a laptop from this drive

<div class="box">
**This drive can start most laptops straight into the "Emergency Info" home page.** Nothing on the
laptop's own disk is changed. Phones can use it too (end of this step).
</div>

**Which laptops:** most Windows and Linux laptops with Intel or AMD chips made since about 2013 (the
Windows 8 era). **Usually not** older laptops, which skip the drive. **Not** Macs with Apple
chips (2020 and newer: M1, M2, M3 and so on) and not Chromebooks. Those can still open the files as in
step 1.

<!-- GUESS: Chromebooks generally cannot boot external Linux without developer mode; treated as "no". -->

**Easiest way from Windows:** plug in the drive, hold **Shift** and click **Restart** (in the Start
menu power button). Choose **Use a device**, then the USB drive. If that is not offered, pick
**Troubleshoot > Advanced options > UEFI Firmware Settings** to reach the setup screen.

**Otherwise:** turn the laptop fully off, plug in the drive, turn it on and **tap the boot-menu key
over and over** right away. Pick the entry with "USB" or the drive's brand name.

<!-- GUESS: keys are the commonly published defaults; some models differ. -->

| Brand | Boot menu | Setup screen |
|------|----------|--------|
| Dell | F12 | F2 |
| HP | Esc, then F9 | Esc, then F10 |
| Lenovo | F12, Novo button, or (ThinkPad) Enter then F12 | F1 or F2 |
| Acer | F12 (may need turning on in setup first) | F2 |
| ASUS | Esc | F2 |
| Toshiba / Dynabook | F12 | F2 |
| MSI | F11 | Delete |
| Samsung | F2 or Esc | F2 |
| Microsoft Surface | Hold **Volume Down** + power | Hold **Volume Up** + power |
| Mac with Intel chip | Hold **Option** while it starts, pick **EFI Boot** | (see note) |

Windows starts instead? Tap the key sooner, or try Esc, F12, F10, F9, F2. Pick a **UEFI:** entry if there is one.

**Secure Boot:** this drive does **not** work with Secure Boot on. If you see a "Secure Boot" or
"security violation" message: go to the **setup screen** (key in the table), find **Secure Boot**
(usually under *Boot* or *Security*), set it to **Disabled**, then press **F10** to save and restart.
Some laptops (often Acer) only allow this after you set a setup password; write it down below.

**It skips the drive and starts Windows, with no message?** In the **setup screen**, set **Secure Boot**
and **Fast Boot** to *Disabled* and **USB boot** to *Enabled*. On an older laptop (Windows 7 or earlier) whose
*Boot* page is only a list of devices, move the USB drive (**USB HDD**) to the top of that list. Press **F10**
to save. If the boot menu lists the drive twice (**UEFI:** and **USB HDD**), try the other one; try a USB port
on the laptop itself, not a hub. Still no luck: use another laptop, or open the files as in step 1.
<!-- 2026-12-06: the drive also has legacy BIOS boot code (phase2/write-tail.sh); boot mode UEFI, "Legacy
only" and "CSM only" all start it. GUESS until DEV's Acer Aspire 5349 (2011) test. -->

<div class="box warn">
**Before turning off Secure Boot on a Windows laptop**, find its **BitLocker recovery key** (a
48-digit number) and write it below. Windows may ask for it the next time it starts, and you cannot
look it up without Internet.
</div>

**Intel Macs from 2018 to 2020:** start holding **Command + R**, open *Utilities > Startup Security
Utility*, allow booting from external media and set *Secure Boot* to *No Security* (Mac admin password).

<!-- GUESS: T2-chip Macs need "Allow booting from external media" plus "No Security" (or Medium) to boot
an unsigned Linux; may also lack WiFi drivers for the hotspot. -->

**Phones and tablets:** join the laptop's open WiFi **Emergency-Info**. In the "Sign in"
window tap **Use my web browser** (choose **stay connected** if it says "no Internet"), then open
**http://10.42.0.1** (or **info.lan**); or scan the two codes under **Phone** on the home page. **No
Phone button, or a yellow "Phones cannot connect" box?** Plug in a USB WiFi adapter that can make a hotspot
("AP mode") and restart, or use another laptop.
<!-- WiFi name, address and 10.42.0.1 are the defaults in phase2/rootfs/etc/emergency-info/settings. -->

<div class="page-break"></div>

## 5. Our household notes

<p class="hint">Fill in by hand after printing. Keep a printed copy with the drive.</p>

<div class="notes">

**Meeting place nearby:** <span class="line"></span>

**Meeting place out of the area (Maine):** <span class="line"></span>

**Out-of-area contact and phone:** <span class="line"></span>

**Medicines, allergies and conditions (who, what, dose):**

<span class="line"></span>
<span class="line"></span>
<span class="line"></span>

**Laptop that starts from this drive + boot key:** <span class="line"></span>

**Setup (BIOS) passwords:** <span class="line"></span>

**BitLocker recovery keys (laptop name and key):**

<span class="line"></span>
<span class="line"></span>

**Other notes:**

<span class="line"></span>
<span class="line"></span>
<span class="line"></span>
<span class="line"></span>
<span class="line"></span>
<span class="line"></span>
<span class="line"></span>
<span class="line"></span>

</div>
