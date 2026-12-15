#!/usr/bin/env python3
"""Check content/manifest.yaml and print size totals per profile.

Usage: python3 content/totals.py [path/to/manifest.yaml] [--root DIR]
Needs PyYAML from requirements.txt (python3 -m venv venv; venv/bin/pip install -r requirements.txt). Downloads nothing.

The totals include the PDF text ZIMs that `stage.py index` adds to each category folder (DEV 2026-12-08). They
are not manifest items, so their size is an estimate from the profile's PDFs (PDF_TEXT_RATIO), unless --root
points at a build folder where `index` already ran: then the real file sizes in
<root>/staging/<profile>/info_partition/ are used. A profile with `embed_pdfs: true` carries its medical, repair
and food PDFs inside those ZIMs as well (a second copy, so a Phase 1 Kiwix reader can open them), and the
estimate adds their full size.
"""
import argparse
import sys
from collections import defaultdict
from pathlib import Path

import yaml

import pdf_index  # noqa: E402  (content/ is on sys.path when run as a script)
from stage import SMALL_DRIVE_GB, phase2_reserve_gb as reserve_for  # same rule as usb/make-usb.sh

REQUIRED = ["id", "category", "name", "tier", "profiles", "format", "url", "file_name",
            "latest_rule", "license", "license_status", "size_mb", "size_guess", "dest", "viewer", "sha256"]
CATEGORIES = ["apps", "medical", "maps", "repair", "food", "wikipedia"]
TIERS = ["must", "nice", "optional"]
# free: public domain or an open licence. ambiguous: no clear licence. copyrighted: all rights reserved.
# restricted: a government distribution limit. Every item that is not free is listed, with how to ask
# for permission, in PERMISSIONS.txt on the drive (stage.py link; DEV 2026-12-06).
LICENSE_STATUSES = ["free", "ambiguous", "copyrighted", "restricted"]
TITLE_MAX = 60       # manifest `title`: the short name on the laptop's topic pages (DEV A1 2026-12-10, idea 4)
ABOUT_MAX = 120      # manifest `about`: its one plain line
PROFILE_KEYS = ["usb_gb", "reserved_tail_gb", "info_partition_gb", "usable_gb"]
# PDF text ZIM estimate [GUESS until the first real `stage.py index` run, TODO.md]: extracted text plus its
# search index is about a quarter of the PDFs' size (PDFs are mostly pictures and layout;
# docs/search-recommendation.md guessed 50-150 MB for ~0.6 GB of PDFs, so this errs high). Name-only
# categories (maps) hold one short entry per PDF: PDF_TEXT_MIN_MB.
PDF_TEXT_RATIO = 0.25
PDF_TEXT_MIN_MB = 1.0
# Real files `stage.py link` writes at the top of every drive: START-HERE.pdf, PROFILES.pdf (2026-12-09),
# PERMISSIONS.txt and CHECKSUMS.sha256. A fixed allowance [GUESS: about 0.2 MB today; tests/test_profiles.py
# checks the two PDFs stay well under it], so PROFILES.pdf, which shows these totals, does not depend on its own size.
TOP_FILES_MB = 1.0
# Optional profile keys: street_search (map search regions), embed_pdfs (true: PDFs inside the PDF text ZIMs).
PROFILE_BOOL_KEYS = ["embed_pdfs"]


def pdf_text_zims(data, pname, root=None):
    """The PDF text ZIMs `stage.py index` adds to profile pname: {category: (size_mb, measured)}.

    A category gets one when the profile has PDF items in it. With root, a ZIM already built in
    <root>/staging/<pname>/info_partition/ counts at its real size. With the profile's `embed_pdfs`, the
    estimate of a text category adds its PDFs' full size (PDFs are already compressed, so the ZIM holds
    about as many bytes again [GUESS until the first real run]).
    """
    folders = data.get("folders") or {}
    embed = bool((data["profiles"].get(pname) or {}).get("embed_pdfs"))
    out = {}
    for category in pdf_index.CATEGORIES:
        pdf_mb = sum(it["size_mb"] for it in data["items"]
                     if pname in it["profiles"] and it["category"] == category and it["format"] == "PDF")
        built = None
        if root and folders.get(category):
            built = (Path(root) / "staging" / pname / "info_partition" / str(folders[category]).strip("/")
                     / pdf_index.zim_name(category))
        if built is not None and built.is_file():
            out[category] = (built.stat().st_size / 1e6, True)
        elif pdf_mb:
            est = PDF_TEXT_MIN_MB if category in pdf_index.NAME_ONLY else max(PDF_TEXT_MIN_MB, pdf_mb * PDF_TEXT_RATIO)
            if embed and category not in pdf_index.NAME_ONLY:
                est += pdf_mb
            out[category] = (est, False)
    return out


def profile_total_mb(data, pname, root=None):
    """Everything on profile pname's info_partition, in MB: manifest items, the PDF text ZIMs and the guide
    files at the top of the drive (TOP_FILES_MB)."""
    items = sum(it["size_mb"] for it in data["items"] if pname in it["profiles"])
    return items + TOP_FILES_MB + sum(mb for mb, _ in pdf_text_zims(data, pname, root).values())


def main():
    ap = argparse.ArgumentParser(description="Check content/manifest.yaml and print size totals per profile.")
    ap.add_argument("manifest", nargs="?", default=str(Path(__file__).with_name("manifest.yaml")))
    ap.add_argument("--root", help="build folder (stage.py --root): use the real size of PDF text ZIMs "
                    "already built by `stage.py index`")
    args = ap.parse_args()
    path = Path(args.manifest)
    data = yaml.safe_load(path.read_text())
    profiles = data["profiles"]
    items = data["items"]

    errors = []
    for pname, p in profiles.items():
        missing = [k for k in PROFILE_KEYS if k not in p]
        if missing:
            errors.append(f"profile {pname}: missing {missing}")
        elif p["info_partition_gb"] + p["reserved_tail_gb"] != p["usb_gb"]:
            errors.append(f"profile {pname}: info_partition_gb + reserved_tail_gb is not usb_gb")
        elif p["reserved_tail_gb"] != reserve_for(p["usb_gb"]):
            errors.append(f"profile {pname}: reserved_tail_gb {p['reserved_tail_gb']} but usb/make-usb.sh "
                          f"keeps {reserve_for(p['usb_gb'])} GB on a {p['usb_gb']} GB drive")
        elif p["usable_gb"] > p["info_partition_gb"]:
            errors.append(f"profile {pname}: usable_gb is bigger than info_partition_gb")
        for k in PROFILE_BOOL_KEYS:
            if k in p and not isinstance(p[k], bool):
                errors.append(f"profile {pname}: {k} must be true or false")
    seen = set()
    for it in items:
        missing = [k for k in REQUIRED if k not in it]
        if missing:
            errors.append(f"{it.get('id', '?')}: missing {missing}")
        if it.get("id") in seen:
            errors.append(f"duplicate id {it['id']}")
        seen.add(it.get("id"))
        if it.get("category") not in CATEGORIES:
            errors.append(f"{it.get('id')}: bad category {it.get('category')}")
        if it.get("tier") not in TIERS:
            errors.append(f"{it.get('id')}: bad tier {it.get('tier')}")
        if it.get("license_status") not in LICENSE_STATUSES:
            errors.append(f"{it.get('id')}: bad license_status {it.get('license_status')} "
                          f"(one of {', '.join(LICENSE_STATUSES)})")
        if "start_here" in it and not (isinstance(it["start_here"], int) and it["start_here"] >= 1):
            errors.append(f"{it.get('id')}: start_here must be a whole number from 1 (its place in the topic's "
                          "Start here row)")
        for key, longest in (("title", TITLE_MAX), ("about", ABOUT_MAX)):
            if key in it and not (isinstance(it[key], str) and 0 < len(it[key]) <= longest):
                errors.append(f"{it.get('id')}: {key} must be text of 1 to {longest} characters (shown on the "
                              "laptop's topic pages)")
        if str(it.get("format", "")).upper() == "PDF" and not (it.get("title") and it.get("about")):
            errors.append(f"{it.get('id')}: PDF items need a short title and a one-line about "
                          "(shown on the laptop's topic pages instead of file names)")
        if "previous_prefixes" in (it.get("latest_rule") or {}) and (it["latest_rule"].get("type") != "kiwix" or not all(
                isinstance(x, str) and x for x in it["latest_rule"]["previous_prefixes"] or [])):
            errors.append(f"{it.get('id')}: previous_prefixes is a list of old Kiwix file prefixes (kiwix rules only)")
        if "permission" in it and not str(it["permission"]).strip():
            errors.append(f"{it.get('id')}: empty permission")
        for p in it.get("profiles", []):
            if p not in profiles:
                errors.append(f"{it.get('id')}: unknown profile {p}")
        folder = (data.get("folders") or {}).get(it.get("category"))
        if not folder or not str(it.get("dest", "")).startswith(folder):
            errors.append(f"{it.get('id')}: dest {it.get('dest')} is not under {folder} "
                          "(folder layout in PLAN.md)")
        if it.get("viewer") == "pdf-shelf" and it.get("format") != "PDF":
            errors.append(f"{it.get('id')}: pdf-shelf viewer but format {it.get('format')}")
    if errors:
        print("Manifest errors:\n  " + "\n  ".join(errors))
        sys.exit(1)

    print(f"{len(items)} items, all fields present.\n")
    too_big = []
    for pname, p in profiles.items():
        sel = [it for it in items if pname in it["profiles"]]
        by = defaultdict(float)
        guessed = 0.0
        for it in sel:
            by[(it["category"], it["tier"])] += it["size_mb"]
            if it["size_guess"]:
                guessed += it["size_mb"]
        must = sum(v for (c, t), v in by.items() if t == "must")
        zims = pdf_text_zims(data, pname, args.root)
        zims_mb = sum(mb for mb, _ in zims.values())
        measured = sum(1 for _, m in zims.values() if m)
        total = sum(by.values()) + zims_mb + TOP_FILES_MB
        usable = p["usable_gb"] * 1000
        print(f"== {pname}: {p['usb_gb']} GB USB, {p['info_partition_gb']} GB info_partition "
              f"({p['reserved_tail_gb']} GB reserved), ~{p['usable_gb']} GB usable")
        print(f"   {'category':<10} {'must GB':>8} {'nice GB':>8} {'total GB':>9}")
        for c in CATEGORIES:
            m, n = by[(c, "must")], by[(c, "nice")]
            print(f"   {c:<10} {m/1000:8.1f} {n/1000:8.1f} {(m+n)/1000:9.1f}")
        if zims:
            how = ("measured" if measured == len(zims) else "estimate" if not measured
                   else f"{measured} measured, {len(zims) - measured} estimated")
            inside = ", PDFs inside" if p.get("embed_pdfs") else ""
            print(f"   {'pdf text':<10} {'':>8} {'':>8} {zims_mb/1000:9.1f}   "
                  f"{len(zims)} PDF text ZIMs from stage.py index ({how}{inside})")
            if measured < len(zims):
                guessed += sum(mb for mb, m in zims.values() if not m)
        print(f"   {'guides':<10} {'':>8} {'':>8} {TOP_FILES_MB/1000:9.3f}   "
              "START-HERE.pdf, PROFILES.pdf, PERMISSIONS.txt, CHECKSUMS.sha256 (allowance)")
        print(f"   {'TOTAL':<10} {must/1000:8.1f} {(total-must-zims_mb-TOP_FILES_MB)/1000:8.1f} {total/1000:9.1f}")
        unclear = sum(1 for it in sel if it["license_status"] != "free")
        print(f"   Items: {len(sel)} ({unclear} not clearly free, listed in PERMISSIONS.txt). "
              f"Sizes that are estimates: {guessed/1000:.1f} GB.")
        free = usable - total
        print(f"   Free: {free/1000:.1f} GB of {p['usable_gb']} GB ({free/usable:.0%}). "
              f"{'FITS' if free >= 0 else 'DOES NOT FIT'}"
              f"{'' if free >= 0.1 * usable else ' (under 10% headroom)'}\n")
        if free < 0:
            too_big.append(pname)

    opt = [it for it in items if not it["profiles"]]
    if opt:
        print("Optional, in no profile: " + ", ".join(
            f"{it['id']} ({it['size_mb']/1000:.1f} GB)" for it in opt)
            + f" = {sum(i['size_mb'] for i in opt)/1000:.1f} GB")
    if too_big:
        print(f"\nERROR: does not fit: {', '.join(too_big)}. Drop nice-to-haves or fix sizes.")
        sys.exit(1)


if __name__ == "__main__":
    main()
