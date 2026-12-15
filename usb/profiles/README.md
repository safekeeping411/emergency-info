# PROFILES.pdf

`PROFILES.pdf` goes at the top of every drive, next to `START-HERE.pdf`. It compares every drive size
(profiles `usb64`, `usb128`, `usb256`, `usb512`, `usb1tb`) side by side on US Letter landscape pages: what
each holds, by topic folder and item, with sizes; what each bigger drive adds over the one before; used and
free space; and the part kept at the end of the drive for starting a laptop (the Phase 2 tail). DEV asked
for it on 2026-12-06 (A1 - B); START-HERE.pdf section 1 points to it.

| File | Purpose |
|---|---|
| [../build_profiles.py](../build_profiles.py) | Generates the Markdown from `content/manifest.yaml` and builds the PDF. Edit this for wording. |
| [style.css](style.css) | Print layout (landscape, fonts, table look). |
| [PROFILES.md](PROFILES.md) | **Generated; do not edit.** Readable on GitHub too. |
| `PROFILES.pdf` | The built PDF, committed so `stage.py link` can copy it without pandoc. |

## Rebuild after changing the manifest

```
python3 usb/build_profiles.py            # needs pandoc, weasyprint, fonts-dejavu-core (apt)
python3 usb/build_profiles.py --check    # what CI runs: needs only PyYAML and pdfinfo
```

The numbers are the same as `python3 content/totals.py` prints without `--root`: manifest sizes, the PDF
text ZIM estimates (with the PDFs inside where `embed_pdfs` is on) and a 1 MB allowance for the guide files
at the top of the drive (`totals.TOP_FILES_MB`). Sizes the manifest marks `size_guess` show with a `~`.

`--check` fails when `PROFILES.md` differs from what the manifest gives, or when `PROFILES.pdf` was built
from another `PROFILES.md` or `style.css` (the PDF's Keywords field carries their sha256, because two
WeasyPrint runs never give the same bytes). `stage.py link` copies the PDF into every staging folder and
lists it in `CHECKSUMS.sha256`; `usb/self_test.py` fails a drive without it.
