"""Tests for content/totals.py: profile checks and the fit of every profile (offline)."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
TOTALS = REPO / "content" / "totals.py"
MANIFEST = REPO / "content" / "manifest.yaml"
sys.path.insert(0, str(REPO / "content"))
import totals  # noqa: E402  pylint: disable=wrong-import-position


def run_totals(path=MANIFEST, *extra):
    r = subprocess.run([sys.executable, str(TOTALS), str(path), *extra], capture_output=True, text=True, check=False)
    return r.returncode, r.stdout + r.stderr


def profile_block(out, pname):
    """The lines totals.py prints for one profile."""
    return out.split(f"== {pname}:")[1].split("\n\n")[0]


class TotalsTest(unittest.TestCase):
    def test_real_manifest_passes(self):
        rc, out = run_totals()
        self.assertEqual(rc, 0, out)
        self.assertIn("== usb64: 64 GB USB, 56 GB info_partition (8 GB reserved)", out)
        self.assertIn("== usb128: 128 GB USB, 96 GB info_partition (32 GB reserved)", out)
        self.assertIn("== usb512: 512 GB USB, 448 GB info_partition (64 GB reserved)", out)
        self.assertIn("== usb1tb: 1000 GB USB, 936 GB info_partition (64 GB reserved)", out)

    def test_usb1tb_keeps_everything_on_usb512(self):
        data = yaml.safe_load(MANIFEST.read_text())
        # The Khan Academy household pick (DEV A1 2026-12-10) is a part of the whole Khan ZIM that usb1tb has.
        instead = {"wiki-kids-khan-household": "wiki-kids-khanacademy"}
        on_1tb = {it["id"] for it in data["items"] if "usb1tb" in it["profiles"]}
        missing = [it["id"] for it in data["items"] if "usb512" in it["profiles"] and "usb1tb" not in it["profiles"]
                   and instead.get(it["id"]) not in on_1tb]
        self.assertEqual(missing, [], "usb1tb keeps everything on usb512")

    def test_wikisource_with_pictures_from_usb128_up(self):
        # DEV A1 2026-12-10: the no-pictures Wikisource had no pictures in books; usb128 and up get the
        # maxi build, usb64 keeps no pictures (maxi would take it under 10% free). One Wikisource per drive.
        data = yaml.safe_load(MANIFEST.read_text())
        for prof in data["profiles"]:
            ws = sorted(it["id"] for it in data["items"] if prof in it["profiles"]
                        and it["id"].startswith("wiki-wikisource-"))
            # plus the Browse Wikisource lists (2026-12-16), which go with either book
            want = sorted(["wiki-wikisource-nopic" if prof == "usb64" else "wiki-wikisource-maxi",
                           "wiki-wikisource-browse"])
            self.assertEqual(ws, want, prof)

    def test_wikimed_only_no_mdwiki(self):
        # DEV 2026-12-10: MDWiki dropped from every drive; 98% of its articles are in WikiMed, which is newer.
        data = yaml.safe_load(MANIFEST.read_text())
        self.assertFalse([it["id"] for it in data["items"] if "mdwiki" in (it["id"] + str(it.get("url", ""))).lower()])
        wikimed = next(it for it in data["items"] if it["id"] == "med-wikimed")
        self.assertEqual(sorted(wikimed["profiles"]), sorted(data["profiles"]))

    def test_libretexts_books_on_usb1tb_in_place_of_wikiversity(self):
        # DEV A1 (b) 2026-12-10: Wikiversity was thin; 8 LibreTexts college textbook ZIMs on usb1tb instead.
        data = yaml.safe_load(MANIFEST.read_text())
        self.assertFalse([it["id"] for it in data["items"] if "wikiversity" in it["id"]], "Wikiversity dropped")
        books = {it["id"]: it["profiles"] for it in data["items"] if it["id"].startswith("wiki-libretexts-")}
        self.assertEqual(sorted(books), sorted(f"wiki-libretexts-{c}" for c in
                                               ("bio", "chem", "phys", "math", "stats", "eng", "geo", "workforce")))
        self.assertTrue(all(p == ["usb1tb"] for p in books.values()), books)

    def test_usb1tb_has_eds_extras_and_twenty_percent_free(self):
        # DEV A1 2026-12-06: rest of Gutenberg, Khan Academy ZIM, Crash Course, Wikisource maxi, Wikibooks, Army pubs, LSR.
        data = yaml.safe_load(MANIFEST.read_text())
        sel = [it for it in data["items"] if "usb1tb" in it["profiles"]]
        ids = {it["id"] for it in sel}
        for want in ("wiki-kids-khanacademy", "wiki-kids-crashcourse", "wiki-wikisource-maxi", "wiki-wikibooks-maxi",
                     "rep-armypubs", "food-learning-self-reliance", "wiki-gutenberg-lcc-cdef"):
            self.assertIn(want, ids)
        prefixes = {it["latest_rule"].get("prefix") for it in sel}
        self.assertEqual(len([p for p in prefixes if p and p.startswith("gutenberg_en_lcc-")]), 36, "all 36 Gutenberg classes")
        used = totals.profile_total_mb(data, "usb1tb") / 1000
        usable = data["profiles"]["usb1tb"]["usable_gb"]
        self.assertGreaterEqual(1 - used / usable, 0.20, f"usb1tb uses {used:.1f} of {usable} GB")

    def test_usb512_is_usb256_plus_extras(self):
        data = yaml.safe_load(MANIFEST.read_text())
        missing = [it["id"] for it in data["items"] if "usb256" in it["profiles"] and "usb512" not in it["profiles"]]
        self.assertEqual(missing, [], "usb512 keeps everything on usb256")
        ids = {it["id"] for it in data["items"] if "usb512" in it["profiles"]}
        for want in ("wiki-wiktionary-nopic", "wiki-wikiquote-maxi", "wiki-wikispecies-maxi",
                     "rep-wikihow", "rep-electronics-se", "wiki-kids-khan-household", "food-gutenberg-agriculture"):
            self.assertIn(want, ids)

    def test_usb512_keeps_fifteen_percent_free(self):
        # DEV wants room for Wikipedia growth (about 4-8 GB a year) on usb512: 20% until 2026-12-23, then 15%
        # to fit 16 more Project Gutenberg subjects. 2.2 GB of it is held for the whole-US house numbers (TODO.md).
        data = yaml.safe_load(MANIFEST.read_text())
        held = 2.2
        used = totals.profile_total_mb(data, "usb512") / 1000 + held
        usable = data["profiles"]["usb512"]["usable_gb"]
        self.assertGreaterEqual(1 - used / usable, 0.15, f"usb512 uses {used:.1f} of {usable} GB, {held} GB held")

    def test_usb512_gutenberg_subjects(self):
        # The 25 subjects DEV picked, 2026-12-23. usb1tb has all 36.
        data = yaml.safe_load(MANIFEST.read_text())

        def subjects(profile):
            return {m.group(1) for it in data["items"] if profile in it["profiles"]
                    for m in [re.match(r"gutenberg_en_lcc-([a-z]+)_", str(it.get("file_name")))] if m}
        self.assertEqual(subjects("usb512"), set("s t r u v q g l pz m ps pt pg pa pn pj pk pl pb pm pe pc pf pd p".split()))
        self.assertEqual(len(subjects("usb1tb")), 36)

    def test_tail_rule_by_drive_size(self):
        sys.path.insert(0, str(REPO / "content"))
        import stage
        self.assertEqual([stage.phase2_reserve_gb(g) for g in (62, 114, 115, 256, 399, 400, 512, 1000)],
                         [8, 8, 32, 32, 32, 64, 64, 64])

    def test_every_profile_keeps_ten_percent_free(self):
        rc, out = run_totals()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("under 10% headroom", out)

    def test_usb64_has_simple_english_only(self):
        data = yaml.safe_load(MANIFEST.read_text())
        wiki = {it["id"] for it in data["items"] if "usb64" in it["profiles"] and it["category"] == "wikipedia"}
        self.assertIn("wiki-simple-maxi", wiki)
        self.assertNotIn("wiki-en-top1m-nopic", wiki)
        self.assertNotIn("wiki-en-all-maxi", wiki)
        medical = [it["id"] for it in data["items"] if it["category"] == "medical" and "usb128" in it["profiles"]
                   and "usb64" not in it["profiles"]]
        self.assertEqual(medical, [], "usb64 keeps all usb128 medical items")

    def test_simple_english_wikipedia_only_on_usb64(self):
        # DEV 2026-12-13: drives from 128 GB up carry the regular English Wikipedia, so Simple English is usb64 only.
        data = yaml.safe_load(MANIFEST.read_text())
        simple = [it for it in data["items"] if it["id"] == "wiki-simple-maxi"]
        self.assertEqual(len(simple), 1)
        self.assertEqual(simple[0]["profiles"], ["usb64"])
        for profile in ("usb128", "usb256", "usb512", "usb1tb"):
            english = [it["id"] for it in data["items"] if profile in it["profiles"]
                       and it["id"] in ("wiki-en-top1m-nopic", "wiki-en-all-maxi")]
            self.assertEqual(len(english), 1, f"{profile} needs one regular English Wikipedia")

    def bad_manifest(self, change):
        data = yaml.safe_load(MANIFEST.read_text())
        change(data)
        tmp = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
        self.addCleanup(Path(tmp.name).unlink)
        yaml.safe_dump(data, tmp)
        tmp.close()
        return run_totals(tmp.name)

    def test_no_hand_steps_and_no_refusing_sites(self):
        # Every item on a drive downloads by itself, and none points at a site known to refuse scripts and
        # Chrome (Penn State, dropped 2026-12-04: its planting guides are not free).
        data = yaml.safe_load(MANIFEST.read_text())
        refusing = ("extension.psu.edu",)
        for it in data["items"]:
            if not it["profiles"]:
                continue
            rule = it.get("latest_rule") or {}
            self.assertIn(rule.get("type"), ("kiwix", "fixed", "fetch"), f"{it['id']} needs a hand step")
            for entry in rule.get("files", []):
                for value in entry.values():
                    for host in refusing:
                        self.assertNotIn(host, str(value), f"{it['id']} uses {host}")

    def test_tail_must_match_make_usb(self):
        rc, out = self.bad_manifest(lambda d: d["profiles"]["usb64"].update(reserved_tail_gb=32, info_partition_gb=32))
        self.assertEqual(rc, 1, out)
        self.assertIn("usb/make-usb.sh keeps 8 GB on a 64 GB drive", out)
        rc, out = self.bad_manifest(lambda d: d["profiles"]["usb512"].update(reserved_tail_gb=32, info_partition_gb=480))
        self.assertEqual(rc, 1, out)
        self.assertIn("usb/make-usb.sh keeps 64 GB on a 512 GB drive", out)

    def test_partition_plus_tail_must_be_drive(self):
        rc, out = self.bad_manifest(lambda d: d["profiles"]["usb128"].update(info_partition_gb=120))
        self.assertEqual(rc, 1, out)
        self.assertIn("info_partition_gb + reserved_tail_gb is not usb_gb", out)

    def test_missing_tail_is_an_error(self):
        rc, out = self.bad_manifest(lambda d: d["profiles"]["usb256"].pop("reserved_tail_gb"))
        self.assertEqual(rc, 1, out)
        self.assertIn("profile usb256: missing ['reserved_tail_gb']", out)


    def test_license_status_is_required_and_checked(self):
        rc, out = self.bad_manifest(lambda d: d["items"][0].pop("license_status"))
        self.assertEqual(rc, 1, out)
        self.assertIn("missing ['license_status']", out)
        rc, out = self.bad_manifest(lambda d: d["items"][0].update(license_status="maybe"))
        self.assertEqual(rc, 1, out)
        self.assertIn("bad license_status maybe", out)

    def test_pdf_items_need_title_and_about(self):
        # DEV A1 2026-12-10 (home page idea 4): the laptop's pages show these instead of file names.
        pdf = lambda d: next(it for it in d["items"] if it["format"] == "PDF")
        rc, out = self.bad_manifest(lambda d: pdf(d).pop("title"))
        self.assertEqual(rc, 1, out)
        self.assertIn("PDF items need a short title and a one-line about", out)
        rc, out = self.bad_manifest(lambda d: pdf(d).update(about="x" * 121))
        self.assertEqual(rc, 1, out)
        self.assertIn("about must be text of 1 to 120 characters", out)

    def test_unclear_licences_are_marked(self):
        # DEV 2026-12-06: copyrighted and unclear-licence items are downloaded and listed in PERMISSIONS.txt.
        data = yaml.safe_load(MANIFEST.read_text())
        status = {it["id"]: it["license_status"] for it in data["items"]}
        self.assertEqual(status["rep-fm-3-05-70-survival"], "restricted")
        self.assertEqual(status["rep-home-security-checklists"], "ambiguous")
        self.assertEqual(status["food-trueprepper"], "copyrighted")
        self.assertEqual(status["med-cert-manual"], "free")
        for it in data["items"]:
            lic = it["license"].lower()
            if "redistribution terms not stated" in lic or lic.startswith("mixed") or "youtube" in lic:
                self.assertNotEqual(it["license_status"], "free", it["id"])

    def test_gap_items_on_every_drive(self):
        # DEV A1 (b) 2026-12-06: research/gap-sources.md must-haves and nice-to-haves in every profile.
        data = yaml.safe_load(MANIFEST.read_text())
        by_id = {it["id"]: it for it in data["items"]}
        gap = ["med-cert-manual", "med-i-speak-card", "med-phrasebooks", "med-who-bec", "med-ship-captains-guide",
               "rep-afh-10-644-sere", "rep-fm-3-05-70-survival", "rep-nifog", "rep-auxfog", "rep-ncvec-pools",
               "rep-fema-p320", "rep-home-security-checklists", "rep-fcc-rules", "food-foraging-umaine",
               "food-livestock-umaine", "food-fao-poultry", "food-fao-rabbit", "food-aphis-biosecurity"]
        for i in gap:
            self.assertEqual(by_id[i]["profiles"], list(data["profiles"]), i)
        # DEV A1 - Yes 2026-12-06: the two copyrighted video ZIMs on the big drives only.
        for i in ("rep-urban-prepper", "rep-s2underground"):
            self.assertEqual(by_id[i]["profiles"], ["usb512", "usb1tb"], i)
            self.assertEqual(by_id[i]["license_status"], "copyrighted", i)

    def test_red_cross_manual_on_every_drive_with_permission(self):
        # DEV 2026-12-06: fill the Reference.md gaps; the Red Cross manual is copyrighted, so it must be listed
        # in PERMISSIONS.txt with whom to ask.
        data = yaml.safe_load(MANIFEST.read_text())
        it = {i["id"]: i for i in data["items"]}["med-redcross-fa-manual"]
        self.assertEqual(it["profiles"], list(data["profiles"]))
        self.assertEqual(it["license_status"], "copyrighted")
        self.assertIn("Red Cross", it["permission"])
        self.assertEqual(it["latest_rule"]["files"][0]["get"], it["url"])


    def test_nomad_ideas_on_every_drive(self):
        # DEV chose "Option B" 2026-12-08: medicine labels, LibrePathology, Hundred Rabbits on every profile;
        # the medicine labels come from the openfda fetch kind with pinned extras.
        data = yaml.safe_load(MANIFEST.read_text())
        items = {i["id"]: i for i in data["items"]}
        for iid in ("med-fda-drug-labels", "med-librepathology", "rep-hundred-rabbits"):
            self.assertEqual(items[iid]["profiles"], list(data["profiles"]), iid)
        entry = items["med-fda-drug-labels"]["latest_rule"]["files"][0]
        self.assertEqual(entry["openfda"], "drug/label")
        self.assertEqual(sorted(entry["extras"]), ["conditions", "herbs", "home"])
        for spec in entry["extras"].values():
            self.assertRegex(spec["url"], r"/project-nomad/[0-9a-f]{40}/")     # pinned to a commit
            self.assertRegex(spec["sha256"], r"^[0-9a-f]{64}$")
        picks = [i for i in data["items"] if i.get("start_here")]
        self.assertTrue({"medical", "repair", "food", "wikipedia"} <= {i["category"] for i in picks})

    def test_start_here_and_previous_prefixes_are_checked(self):
        rc, out = self.bad_manifest(lambda d: d["items"][5].update(start_here=0))
        self.assertEqual(rc, 1, out)
        self.assertIn("start_here must be a whole number", out)
        rc, out = self.bad_manifest(lambda d: d["items"][5]["latest_rule"].update(previous_prefixes=[""]))
        self.assertEqual(rc, 1, out)
        self.assertIn("previous_prefixes is a list", out)

    # PDF text ZIMs (DEV 2026-12-08: totals.py counts them; before, the totals and fit check left them out).

    def write_manifest(self, data):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
        self.addCleanup(Path(tmp.name).unlink)
        yaml.safe_dump(data, tmp)
        tmp.close()
        return tmp.name

    def test_pdf_text_zims_are_in_the_real_totals(self):
        data = yaml.safe_load(MANIFEST.read_text())
        rc, out = run_totals()
        self.assertEqual(rc, 0, out)
        for pname in data["profiles"]:
            zims = totals.pdf_text_zims(data, pname)
            self.assertEqual(sorted(zims), ["food", "maps", "medical", "repair"], pname)
            items_mb = sum(it["size_mb"] for it in data["items"] if pname in it["profiles"])
            self.assertGreater(totals.profile_total_mb(data, pname), items_mb, pname)
            self.assertIn("4 PDF text ZIMs from stage.py index (estimate, PDFs inside)", profile_block(out, pname))
        self.assertEqual(totals.pdf_text_zims(data, "usb128")["maps"], (totals.PDF_TEXT_MIN_MB, False),
                         "maps are indexed by name only")

    def test_pdf_text_estimate_follows_the_pdfs(self):
        data = yaml.safe_load(MANIFEST.read_text())
        pdfs = [it for it in data["items"] if it["format"] == "PDF" and it["category"] == "medical"]
        data["items"] = [dict(it, profiles=["usb128"], size_mb=0) for it in data["items"] if it["profiles"]]
        data["items"][data["items"].index(next(i for i in data["items"] if i["id"] == pdfs[0]["id"]))]["size_mb"] = 4000
        data["profiles"]["usb128"]["embed_pdfs"] = False
        zims = totals.pdf_text_zims(data, "usb128")
        self.assertEqual(zims["medical"], (4000 * totals.PDF_TEXT_RATIO, False))
        self.assertNotIn("food", zims, "no PDFs on the profile in a category: no ZIM")
        rc, out = run_totals(self.write_manifest(data))
        self.assertEqual(rc, 0, out)
        block = profile_block(out, "usb128")
        self.assertRegex(block, r"pdf text\s+1\.0\s+1 PDF text ZIMs")
        self.assertRegex(block, r"TOTAL\s+\S+\s+\S+\s+5\.0\n", "4.0 GB of PDFs + 1.0 GB PDF text ZIM")

    def test_embedded_pdfs_are_counted_twice(self):
        # embed_pdfs puts the medical, repair and food PDFs inside the PDF text ZIMs (a second copy): the
        # estimate must add their full size, but never for maps (name only). Before embed_pdfs existed,
        # totals.py counted only a quarter of the PDFs.
        data = yaml.safe_load(MANIFEST.read_text())
        for pname, prof in data["profiles"].items():
            self.assertIs(prof.get("embed_pdfs"), True, f"{pname}: DEV asked to embed the PDFs (2026-12-08)")
        pdf_mb = {c: sum(it["size_mb"] for it in data["items"]
                         if "usb128" in it["profiles"] and it["category"] == c and it["format"] == "PDF")
                  for c in ("medical", "repair", "food", "maps")}
        zims = totals.pdf_text_zims(data, "usb128")
        for c in ("medical", "repair", "food"):
            self.assertAlmostEqual(zims[c][0], pdf_mb[c] * (1 + totals.PDF_TEXT_RATIO), msg=c)
        self.assertEqual(zims["maps"], (totals.PDF_TEXT_MIN_MB, False))
        with_embed = totals.profile_total_mb(data, "usb128")
        data["profiles"]["usb128"]["embed_pdfs"] = False
        self.assertAlmostEqual(with_embed - totals.profile_total_mb(data, "usb128"),
                               pdf_mb["medical"] + pdf_mb["repair"] + pdf_mb["food"])
        data["profiles"]["usb128"]["embed_pdfs"] = "yes"
        rc, out = run_totals(self.write_manifest(data))
        self.assertEqual(rc, 1, out)
        self.assertIn("profile usb128: embed_pdfs must be true or false", out)

    def test_root_uses_built_zim_sizes_and_fit_check_counts_them(self):
        # A built PDF text ZIM big enough to fill usb64 must make totals.py fail: the old totals.py ignored
        # it and said FITS.
        root = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(root)], check=False)
        zim = root / "staging" / "usb64" / "info_partition" / "01-medical" / "pdf-text-medical.zim"
        zim.parent.mkdir(parents=True)
        with open(zim, "wb") as f:
            f.truncate(12_000_000_000)            # sparse: 12 GB on paper, nothing on disk
        rc, out = run_totals(MANIFEST, "--root", str(root))
        self.assertEqual(rc, 1, out)
        block = profile_block(out, "usb64")
        self.assertIn("DOES NOT FIT", block)
        self.assertIn("(1 measured, 3 estimated, PDFs inside)", block)
        self.assertIn("ERROR: does not fit: usb64.", out)
        self.assertIn("(estimate, PDFs inside)", profile_block(out, "usb128"), "other profiles keep the estimate")
        data = yaml.safe_load(MANIFEST.read_text())
        self.assertEqual(totals.pdf_text_zims(data, "usb64", root)["medical"], (12000.0, True))
        rc, out = run_totals()
        self.assertEqual(rc, 0, out)
        self.assertIn("FITS", profile_block(out, "usb64"), "without --root the estimate is used")



class NoYearlyLinks(unittest.TestCase):
    def test_fcc_rules_follow_the_newest_cfr_edition(self):
        """DEV A9 2026-12-15: the FCC rules come through govinfo's link service, which always gives the newest
        CFR edition, not a link with the year in it that needs bumping every year."""
        items = {it["id"]: it for it in yaml.safe_load(MANIFEST.read_text())["items"]}
        fcc = [it for it in items.values() if "47 CFR" in it.get("name", "")]
        self.assertEqual(len(fcc), 1)
        gets = [f["get"] for f in fcc[0]["latest_rule"]["files"]]
        self.assertEqual(gets, ["https://www.govinfo.gov/link/cfr/47/97?link-type=pdf",
                                "https://www.govinfo.gov/link/cfr/47/95?link-type=pdf"])
        self.assertNotRegex(MANIFEST.read_text(), r"govinfo\.gov/content/pkg/CFR-20\d\d")


if __name__ == "__main__":
    unittest.main()
