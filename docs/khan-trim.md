# Trimmed Khan Academy for the 512 GB drive (research, 2026-12-10)

## Outcome (2026-12-10)

- DEV A1: bundles A+B+C (19.6 GB), no art history, no college/AP. Built as manifest item
  `wiki-kids-khan-household` (usb512 only; usb1tb keeps the whole 180 GB ZIM).
- DEV A1 (c): TED-Ed (6.4 GB) and Book Dash (11.7 GB) moved to usb1tb only, so usb512 keeps 20% free
  (349.5 GB of ~438 GB).
- Built with option 1 below: `content/kolibri_zim.py` (prunes the channel database), fetch kind `kolibri` in
  `content/fetch.py`, and kolibri2zim 1.2.1 in its podman image pinned by digest. Real test builds of small
  picks in the cloud: videos play, exercises work offline, every topic link resolves.
- Found on the way: kolibri2zim 1.2.1 shares one database connection across threads and crashed 1 of 3 test
  runs; `content/kolibri2zim_pruned.py` puts a lock around it (0 crashes in 6 runs after). The PyPI wheel has
  no JavaScript players (the podman image has them). With `--low-quality` and only low-res files it re-encodes
  every video, so the build leaves it off.

## Short answer

Kiwix offers no small or per-subject Khan Academy ZIM. We can build our own trimmed one with the
same tool Kiwix used (kolibri2zim), from the official Kolibri channel, keeping only the subjects
the household picks. It then works exactly like every other ZIM on the drive (Kiwix on
Windows/Mac/Linux/Android, the booted laptop, phones on the hotspot). No Kolibri server needed.

## What exists

| Source | Size | Notes |
|---|---|---|
| Kiwix `khanacademy_en_all_2023-03.zim` | 180 GB | Only English build; also es (161 GB), fr (101 GB). No subject or "mini" variants. Tags say it was made from Kolibri (`kolibri`), no full-text index. On usb1tb today. |
| Kolibri channel "Khan Academy (English - US curriculum)" `c9d7f950ab6b5a1199e3d6c10d7f0103` | 67.8 GB | Version 5, published 2026-01-23. 8,321 videos (897 hours), 3,167 exercises. Videos are already low resolution mp4. |

The 180 GB vs 67.8 GB gap: the 2023 ZIM is an older, larger version of the channel **[GUESS: higher
resolution videos then; not checked inside the ZIM]**.

Health and medicine (NCLEX/MCAT) is **not** in the Kolibri channel today, so a trimmed build
cannot add medical lessons.

## Size per subject (from the channel's own database, files counted once)

| Area | GB | Videos | Exercises | Hours |
|---|---:|---:|---:|---:|
| Math (courses: Arithmetic ... Calculus, Linear algebra) | 11.7 | 2,794 | 1,417 | 291 |
| Math by grade (K-8, Eureka, Illustrative, High school) | 8.9 | 2,365 | 1,514 | 199 |
| Science & Engineering | 10.7 | 1,393 | 219 | 192 |
| Economics | 3.2 | 674 | 199 | 81 |
| Arts and humanities (mostly art history, plus US/world history, civics) | 30.0 | 2,256 | 826 | 231 |
| English Language Arts (2nd/3rd grade reading, grammar) | 0.4 | 149 | 130 | 10 |
| Life skills (finance, internet safety, careers) | 8.4 | 715 | 107 | 68 |
| Khan for Educators | 0.2 | 42 | 12 | 3 |
| **Whole channel** | **66.9** | 8,321 | 3,167 | 897 |

Math by grade overlaps with Math (same videos), so the areas add up to more than the total.
Per-course numbers (for example Algebra 1 1.02 GB, Biology 2.30 GB, US history 1.04 GB) are in
the thread; script: count distinct files under each topic in the channel database.

### Sample bundles (overlaps counted once)

| Bundle | GB |
|---|---:|
| A. K-8 math by grade + 2nd/3rd grade reading + grammar | 3.7 |
| B. High school core: Algebra 1, Geometry, Algebra 2, Trig, Precalculus, Statistics; middle school NGSS science, Physics, Chemistry, Biology, Astronomy; US history, US government, World history | 14.3 |
| C. Life skills: Financial literacy, Personal finance, Internet safety, Growth mindset, Economics & Personal Finance | 2.0 |
| D. College/AP extras: Calculus AB/BC, Multivariable, Differential equations, Linear algebra, Organic chemistry, AP Biology, AP Physics 2, Electrical engineering | 10.9 |
| A+B+C | 19.6 |
| A+B+C+D | 29.4 |

Art history is the biggest single area (about 25 GB) and the easiest to leave out.

## usb512 budget

`totals.py` on claude-project today: usb512 uses 350.1 GB of ~438 GB, 87.9 GB free (20%). The 20%
floor is 87.6 GB, so there is **0.3 GB** of room. Open PR #90 drops Wikiversity (+2.1 GB): **about
2.4 GB** of room after it merges. So any bundle above needs one of:

- relax the floor (15% free = about 22 GB more room; 18% = about 9 GB), or
- drop or trim another usb512 extra: WikiHow 51.3 GB, Gutenberg classes 50.4 GB, Kiwix kids pack
  23 GB, full Wiktionary, Stack Exchange extras 6.2 GB.

## Ways to trim

1. **Our own trimmed ZIM (recommended).** kolibri2zim 1.2.1 (openZIM, GPLv3) builds a ZIM from a
   Kolibri channel: videos, subtitles, exercises (Khan's Perseus exercise player, offline).
   Its `--node-ids` option keeps only the exact nodes listed, but topic pages still link every
   child, so a plain node list leaves dead links **[checked in the 1.2.1 source]**. Cleaner: a
   small wrapper that prunes the channel database to the chosen subjects before kolibri2zim reads
   it, so the menus only show what is on the drive. Output: one `khanacademy_en_household_<date>.zim`.
   Runs on DEV's workstation as a new fetch kind; downloads only the chosen videos from Kolibri
   Studio. `--use-webm` re-encodes the mp4 videos to WebM so they play in every Kiwix app
   **[GUESS: Kiwix desktop builds may not play H.264 mp4]**; costs CPU hours, about the same size.
2. **Kolibri itself.** `kolibri manage importcontent --node_ids ...` imports only chosen topics,
   and Kolibri tracks progress. But it needs the Kolibri server in the laptop system, a writable
   database (RAM is fine), its own page on the hotspot, and Windows/Mac users would have to
   install Kolibri to read the drive without booting. Too much for a turnkey family drive.
3. **Cut up the 2023 ZIM.** Possible with zim-tools in theory, but it means downloading 180 GB
   to keep a part of a 2023 build. No benefit over option 1.

## Licence

Videos CC BY-NC-SA (18,575 items), 52 CC BY-NC-ND, exercises "Special Permissions" (9,074,
Khan's own permission for Kolibri use). Household, non-commercial, not redistributed: fine.
Exercises go into PERMISSIONS.txt as not clearly free **[GUESS]**.

Sources: download.kiwix.org/zim/other/, library.kiwix.org catalog, Kolibri Studio public API and
channel database, kolibri2zim 1.2.1 (PyPI).
