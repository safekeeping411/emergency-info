# Updating a finished stick

How to bring a stick you already made up to date after content changes: a new Wikipedia, a new street map, an
item added to or removed from `content/manifest.yaml`. Run everything on the workstation, in the repo folder, with
the stick plugged in. Use the profile the stick was made with; the examples say `usb512`.

## Which way

| What changed | Command |
|---|---|
| Only content (books, PDFs, maps) | Quick update: `./make-stick.py --profile usb512 --update` |
| Anything in `phase2/` (home page, boot system), or you are not sure | Full run: `./make-stick.py --profile usb512` |

Add `--container` to either one if you build without sudo.

## Quick update

```
./make-stick.py --profile usb512 --update --dry-run    # optional: shows the steps, changes nothing
./make-stick.py --profile usb512 --update
```

1. It looks up what is new to download.
2. It lists the finished `EMERGENCY` sticks that are plugged in. It shows what this profile would take away from
   the stick, and asks you to type the stick's name. After that nobody needs to be there, unless more than 20 GB is to
   be downloaded: then "Continue? y/n" comes first.
3. It downloads, links and indexes as a full run does.
4. It copies only the files whose checksum differs from the stick's own `CHECKSUMS.sha256`, and deletes old
   ones. Files you put on the stick yourself stay.
5. It mounts the stick again, reads every copied file back and says PASS or FAIL. `--full-check` reads every file on the
   stick instead, which takes hours on a big one.

Nothing is formatted and the boot system is not touched.

- **Stopped half-way, or FAIL:** do not use the stick. Run the same command again; it copies those files again.
- **It asks for `DELETE` instead of the name:** more than 5% of the stick would go. Usually that is the wrong
  `--profile`.
- **Not enough room:** nothing was changed. Remove your own files from the stick, or do a full run.

A full run on that stick still works afterwards.

## Full run

The same command that made the stick. It copies only changed files into the kept drive image, checks it, and writes
only the parts of the stick that differ. It still reads all the used space on the stick, so it is long even for a small
change. If the kept image was made again since, or never written to this stick, the whole stick is written.

## Files that keep their name

Kiwix books carry a date in their name, so a new build is always found. Street maps, house numbers, many PDFs and
printed pages keep the same name, and a file already in the store is not fetched again. This is also true after you
change an item's link or map area in the manifest. Name those items with `--refresh`:

```
./make-stick.py --profile usb512 --update --refresh map-streets-us-z15,map-house-numbers
```

`--refresh` works with a full run too, and with `content/stage.py download`. The old file stays in use until the new
one is complete, and if the new download fails. Item ids are the `id:` lines in `content/manifest.yaml`. Items you
fetched by hand are refreshed with `content/stage.py guide --refresh`.

## Freeing space on the workstation

After a PASS, list the old builds that no profile uses any more; `--delete` asks before it deletes them:

```
python3 content/stage.py cleanup
python3 content/stage.py cleanup --delete
```
