# START-HERE guide

`START-HERE.pdf` goes at the top of the USB's `info_partition` (drive label `EMERGENCY`). It is the
first thing a family member sees, so it is short, plain and printable: two pages of guide plus one
blank page for the household's own notes (US Letter).

| File | Purpose |
|---|---|
| [START-HERE.md](START-HERE.md) | The text. Edit this. |
| [style.css](style.css) | Print layout (fonts, boxes, note lines). |
| `START-HERE.pdf` | The built guide, committed so it can be copied without installing anything. |
| [../build-start-here.sh](../build-start-here.sh) | Rebuilds the PDF from the Markdown. |

## Rebuild after editing

On Debian 12+ or Ubuntu 22.04+:

```
sudo apt install pandoc weasyprint fonts-dejavu-core
usb/build-start-here.sh
```

The script prints the page count. Keep it at 3; if an edit pushes it to 4, shorten the text.
Commit the rebuilt PDF with the edit: CI runs `bash usb/build-start-here.sh --check`, which fails when the
PDF was not built from the current `START-HERE.md` and `style.css` (their hash is in the PDF's Keywords).
`content/stage.py download` and `link` copy it to the top of each profile's staging folder (a real file,
not a link) and list it in `CHECKSUMS.sha256`. After rebuilding the PDF, refresh a staging folder with:

```
python3 content/stage.py --root "$INFO_PREPPER_ROOT" link --profile "$PROFILE"
```

## Notes for editors

- Guesses (folder names, boot keys, Mac and Windows security prompts) are marked in HTML comments in the
  Markdown. They do not show in the PDF; the family-facing text says "usually" instead.
- The guide describes Phase 1 (open the files) and, in section 4, starting a laptop from the drive
  (Phase 2, first booted on a real laptop 2026-12-06), with what to check when a laptop silently skips the
  drive. The WiFi hotspot is marked as "comes later"; update section 4 when Phase 3 ships.
- Water and food-safety numbers come from the EPA and USDA FSIS sheets listed in
  `content/manifest.yaml`. Re-check them if those sheets change.
