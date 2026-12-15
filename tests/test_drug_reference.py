#!/usr/bin/env python3
"""Offline tests for the medicine reference ZIM (content/drug_reference.py) and the `openfda` fetch kind.

Run from the repo root:  python3 -m unittest discover -s tests -v
The ZIM tests need zim-tools (zimwriterfs, zimsearch) and are skipped without them. The label records
are made up here in the openFDA format; nothing is downloaded from the Internet.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "content"))
sys.path.insert(0, str(REPO / "tests"))
import drug_reference as dr  # noqa: E402  pylint: disable=wrong-import-position
import stage  # noqa: E402  pylint: disable=wrong-import-position
from test_fetch import FetchTest  # noqa: E402  pylint: disable=wrong-import-position

HAVE_ZIM = all(shutil.which(t) for t in ("zimwriterfs", "zimsearch"))


def label(kind, generic, brand, when="20240101", maker="Maker A", **sections):
    rec = {"set_id": f"set-{brand}-{when}", "effective_time": when,
           "openfda": {"product_type": [kind] if kind else [], "generic_name": [generic],
                       "substance_name": [generic], "brand_name": [brand], "manufacturer_name": [maker]}}
    rec.update({k: [v] for k, v in sections.items()})
    return rec


OTC, RX = "HUMAN OTC DRUG", "HUMAN PRESCRIPTION DRUG"
RECORDS = [
    label(OTC, "LIDOCAINE", "BurnAway", "20230101", indications_and_usage="Uses: temporary relief of pain from minor burns",
          warnings="For external use only"),
    label(OTC, "LIDOCAINE", "Store Brand Burn Gel", "20250301", maker="Maker B",
          indications_and_usage="Uses: for the temporary relief of pain and itching due to minor burns, sunburn",
          purpose="Topical anesthetic", dosage_and_administration="Apply to affected area 3 to 4 times daily"),
    label(OTC, "LOPERAMIDE HYDROCHLORIDE", "Stopz", indications_and_usage="Uses: controls symptoms of diarrhea",
          purpose="Anti-diarrheal"),
    label(OTC, "SILICEA", "Silicea 6X", active_ingredient="SILICEA HPUS 6X", indications_and_usage="minor burns"),
    label(RX, "LISINOPRIL", "Zestril", indications_and_usage="Lisinopril is indicated for the treatment of hypertension",
          drug_interactions="Diuretics: may cause low blood pressure", clinical_studies="Long study text"),
    label(None, "IVERMECTIN", "Horse Paste", indications_and_usage="for horses with burns"),
]
CONDITIONS = {"conditions": [
    {"slug": "burns", "label": "Burns", "category": "Skin & wounds", "searchTerms": ["burn", "burns", "sunburn"]},
    {"slug": "diarrhea", "label": "Diarrhea", "category": "Stomach & digestion", "searchTerms": ["diarrhea"]},
]}
HOME = {"remedies": [{"slug": "cool-water", "name": "Cool running water", "conditions": ["burns"],
                      "uses": "Cool a minor burn under cool running water.", "cautions": "No ice."}]}
HERBS = {"remedies": [{"slug": "aloe-vera", "name": "Aloe Vera", "commonNames": ["Aloe"], "conditions": ["burns"],
                       "uses": "Gel on minor burns.", "cautions": "Do not swallow the latex."}]}


def openfda_file(records):
    return json.dumps({"meta": {"disclaimer": "x [not, an array]", "results": {"skip": 1}},
                       "results": records}, indent=1)


def zip_of(records, name="drug-label-0001-of-0001.json"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, openfda_file(records))
    return buf.getvalue()


def zimsearch(zim, words):
    return subprocess.run(["zimsearch", str(zim), words], capture_output=True, text=True, check=False).stdout


class Reading(unittest.TestCase):
    def test_streams_every_record_with_tiny_chunks(self):
        text = '{"meta": {"note": "\\"results\\": [ ] tricky"},\n "results" : [\n' + ",\n".join(
            json.dumps({"n": i, "s": "a ] , [ { } \" b"}) for i in range(25)) + "\n]}"
        for chunk in (3, 7, 64, 1 << 20):
            got = list(dr.iter_results(io.StringIO(text), chunk=chunk))
            self.assertEqual([r["n"] for r in got], list(range(25)), chunk)

    def test_cut_short_file_fails(self):
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            list(dr.iter_results(io.StringIO('{"results": [{"a": 1}, {"b": '), chunk=4))
        with self.assertRaises(ValueError):
            list(dr.iter_results(io.StringIO('{"meta": {}}'), chunk=4))

    def test_reads_the_json_inside_a_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "part.zip"
            p.write_bytes(zip_of(RECORDS))
            self.assertEqual(len(list(dr.iter_zip(p))), len(RECORDS))


class Grouping(unittest.TestCase):
    def setUp(self):
        self.groups = dr.group_labels(RECORDS)

    def test_groups_by_ingredient_and_drops_homeopathic_and_untyped(self):
        names = sorted(g["name"] for g in self.groups.values())
        self.assertEqual(names, ["LIDOCAINE", "LISINOPRIL", "LOPERAMIDE HYDROCHLORIDE"])
        lido = self.groups["otc|LIDOCAINE"]
        self.assertEqual(lido["count"], 2)
        self.assertEqual(lido["brands"], {"BurnAway", "Store Brand Burn Gel"})
        self.assertEqual(lido["date"], "20250301")                 # the newest label is shown
        self.assertIn("sunburn", lido["rep"]["indications_and_usage"])

    def test_prescription_pages_keep_only_family_sections(self):
        rx = self.groups["rx|LISINOPRIL"]
        self.assertIn("drug_interactions", rx["rep"])
        self.assertNotIn("clinical_studies", rx["rep"])

    def test_mixes_of_ingredients_group_the_same_in_any_order(self):
        a = label(OTC, "ACETAMINOPHEN, DIPHENHYDRAMINE", "PM One")
        b = label(OTC, "DIPHENHYDRAMINE and ACETAMINOPHEN", "PM Two")
        self.assertEqual(dr.classify(a)[1], dr.classify(b)[1])

    def test_situations_match_otc_uses_only(self):
        m = dr.match_situations(self.groups, CONDITIONS["conditions"])
        self.assertEqual(m["burns"], ["otc|LIDOCAINE"])
        self.assertEqual(m["diarrhea"], ["otc|LOPERAMIDE HYDROCHLORIDE"])


class Pages(unittest.TestCase):
    def test_site_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            n = dr.write_site(site, dr.group_labels(RECORDS),
                              {"conditions": CONDITIONS, "home": HOME, "herbs": HERBS}, "2026-12-08")
            self.assertEqual(n, len(list(site.glob("*.html"))))
            index = (site / "index.html").read_text()
            self.assertIn("not advice from a doctor", index)
            self.assertIn('href="situation-burns.html"', index)
            burns = (site / "situation-burns.html").read_text()
            self.assertIn('href="otc-lidocaine.html"', burns)
            self.assertIn("Cool running water", burns)               # home measure for the situation
            self.assertIn("Aloe Vera", burns)                        # herb for the situation
            self.assertNotIn("Lisinopril", burns)
            lido = (site / "otc-lidocaine.html").read_text()
            self.assertIn("<title>Lidocaine (over the counter)</title>", lido)
            self.assertIn("BurnAway, Store Brand Burn Gel", lido)
            self.assertIn("Apply to affected area", lido)
            self.assertIn("Lisinopril (prescription)", (site / "rx-lisinopril.html").read_text())
            self.assertIn("Apache License 2.0", (site / "about.html").read_text())
            self.assertTrue((site / "az-l.html").is_file())


def label_cls(kind, generic, brand, classes=(), **sections):
    rec = label(kind, generic, brand, **sections)
    rec["openfda"]["pharm_class_epc"] = list(classes)
    return rec


# Made-up labels in the openFDA format for the compare and check pages (wording like real labels).
MIX = [
    label_cls(OTC, "IBUPROFEN", "Painaway IB", ["Nonsteroidal Anti-inflammatory Drug [EPC]"],
              purpose="Pain reliever/fever reducer", indications_and_usage="temporarily relieves minor aches",
              warnings="Stomach bleeding warning: This product contains an NSAID, which may cause severe stomach "
                       "bleeding. The chance is higher if you take a blood thinning (anticoagulant) or steroid drug.",
              dosage_and_administration="take 1 tablet every 4 to 6 hours"),
    label_cls(RX, "WARFARIN SODIUM", "Coumadin", ["Vitamin K Antagonist [EPC]"],
              indications_and_usage="Warfarin is indicated for prophylaxis of venous thrombosis.",
              drug_interactions="Consult the labeling of all drugs used at the same time. Use of NSAIDs with "
                                "warfarin increases the risk of bleeding. Garlic and ginkgo may increase the effect.",
              boxed_warning="Warfarin can cause major or fatal bleeding."),
    label_cls(OTC, "ACETAMINOPHEN", "Feverless", purpose="Pain reliever/fever reducer",
              warnings="Liver warning: This product contains acetaminophen. Severe liver damage may occur with "
                       "other drugs containing acetaminophen."),
    label_cls(OTC, "ACETAMINOPHEN, DEXTROMETHORPHAN HYDROBROMIDE, DOXYLAMINE SUCCINATE", "NightCold",
              do_not_use="with any other drug containing acetaminophen. if you are now taking a prescription "
                         "monoamine oxidase inhibitor (MAOI)"),
    label_cls(RX, "PHENELZINE SULFATE", "Nardil", ["Monoamine Oxidase Inhibitor [EPC]"],
              indications_and_usage="depression", contraindications="Do not use with dextromethorphan."),
    label_cls(OTC, "LORATADINE", "Allerclear", indications_and_usage="relieves hay fever",
              warnings="Do not use if you have ever had an allergic reaction to this product."),
]


def read_med(path):
    """What medtools.js reads from a medicine page (readMed), read here with Python's HTML parser."""
    import html.parser

    class P(html.parser.HTMLParser):
        def __init__(self):
            super().__init__()
            self.med, self.sections, self.where, self.title, self.in_title = None, [], None, "", False

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag == "title":
                self.in_title = True
            if a.get("id") == "med":
                self.med = a
            if tag == "section":
                self.sections.append({"field": a["data-field"], "heading": "", "text": "", "html": ""})
            if self.sections and tag in ("h2", "div") and self.where != "div":
                self.where = tag

        def handle_endtag(self, tag):
            if tag == "title":
                self.in_title = False
            if tag == "section":
                self.where = None

        def handle_data(self, data):
            if self.in_title:
                self.title += data
            elif self.where == "h2":
                self.sections[-1]["heading"] += data
            elif self.where == "div":
                self.sections[-1]["text"] += data + "\n"

    p = P()
    p.feed(Path(path).read_text())
    split = lambda v: [x for x in (v or "").split("|") if x]  # noqa: E731
    return {"file": Path(path).name, "title": p.title, "name": p.med["data-name"], "kind": p.med["data-kind"],
            "ingredients": split(p.med["data-ingredients"]), "terms": split(p.med["data-terms"]),
            "classes": split(p.med["data-classes"]), "sections": p.sections}


NODE = shutil.which("node")
MEDTOOLS = REPO / "content" / "drug-pages" / "medtools.js"


def run_medtools(code, meds):
    """Run JavaScript with MedTools loaded and `meds` (by file name) set; returns its printed JSON."""
    script = (f"const M = require({json.dumps(str(MEDTOOLS))});\nconst meds = {json.dumps(meds)};\n{code}\n")
    proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=False)
    if proc.returncode:
        raise AssertionError(proc.stderr)
    return json.loads(proc.stdout)


class ToolPages(unittest.TestCase):
    """The compare and check pages (DEV 2026-12-08): what the Python side writes for medtools.js."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        cls.site = Path(cls.tmp.name) / "site"
        cls.pages = dr.write_site(cls.site, dr.group_labels(MIX), {}, "2026-12-08")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_pages_and_script_are_written_and_linked(self):
        self.assertEqual(self.pages, len(list(self.site.glob("*.html"))))
        for name in ("compare.html", "check.html", "medtools.js", "medlist.js"):
            self.assertTrue((self.site / name).is_file(), name)
        self.assertEqual((self.site / "medtools.js").read_bytes(), MEDTOOLS.read_bytes())
        index = (self.site / "index.html").read_text()
        self.assertIn('href="compare.html"', index)
        self.assertIn('href="check.html"', index)
        check = (self.site / "check.html").read_text()
        self.assertIn("not a complete", check.replace("<b>", "").replace("</b>", "").replace("\n", " "))
        self.assertIn("not medical advice", check)
        self.assertIn("6 is the maximum.", check)                      # DEV 2026-12-09 (A3): always visible
        self.assertIn('<p id="maxnote" class="warn" hidden></p>', check)  # filled by medtools.js when full
        self.assertIn("var MAX_MEDS = 6;", MEDTOOLS.read_text())        # the page's text and the script agree
        for name in ("compare.html", "check.html"):
            text = (self.site / name).read_text()
            self.assertIn('<script src="medlist.js"></script><script src="medtools.js"></script>', text)
            self.assertIn("<noscript>", text)
            self.assertNotRegex(text, r"(?:src|href)=[\"'](?:https?:)?//", "no Internet addresses")

    def test_medicine_list_has_every_medicine_with_brands(self):
        text = (self.site / "medlist.js").read_text()
        self.assertTrue(text.startswith("window.MEDLIST = "))
        entries = json.loads(text[len("window.MEDLIST = "):].rstrip().rstrip(";"))
        self.assertEqual(len(entries), len(MIX))
        by_file = {e[0]: e for e in entries}
        self.assertEqual(by_file["rx-warfarin-sodium.html"][1:], ["Warfarin Sodium (prescription)", "Coumadin"])
        for f in by_file:
            self.assertTrue((self.site / f).is_file(), f)

    def test_medicine_page_carries_names_classes_and_parts(self):
        page = (self.site / "rx-warfarin-sodium.html").read_text()
        self.assertIn('href="compare.html#a=rx-warfarin-sodium.html"', page)
        self.assertIn('href="check.html#m=rx-warfarin-sodium.html"', page)
        self.assertIn('<section data-field="drug_interactions"><h2>Interactions with other medicines</h2>', page)
        med = read_med(self.site / "rx-warfarin-sodium.html")
        self.assertEqual(med["ingredients"], ["warfarin"])
        self.assertEqual(med["terms"], ["warfarin sodium", "warfarin"])
        self.assertEqual(med["classes"], ["Vitamin K Antagonist"])              # " [EPC]" dropped
        mix = read_med(self.site / "otc-acetaminophen-dextromethorphan-hydrobromide-doxylamine-succinate.html")
        self.assertEqual(mix["ingredients"], ["acetaminophen", "dextromethorphan", "doxylamine"])

    def test_salt_words_are_dropped_but_not_to_nothing(self):
        self.assertEqual(dr.base_name("NAPROXEN SODIUM"), "NAPROXEN")
        self.assertEqual(dr.base_name("DIPHENHYDRAMINE HYDROCHLORIDE"), "DIPHENHYDRAMINE")
        self.assertEqual(dr.base_name("SODIUM CHLORIDE"), "CHLORIDE")
        self.assertEqual(dr.base_name("POTASSIUM BROMIDE"), "POTASSIUM BROMIDE")   # nothing left: keep it whole
        self.assertEqual(dr.base_name("CALCIUM CARBONATE"), "CALCIUM CARBONATE")


@unittest.skipUnless(NODE, "needs Node to run content/drug-pages/medtools.js")
class MedToolsScript(unittest.TestCase):
    """medtools.js run on medicine pages that drug_reference.py wrote."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        site = Path(cls.tmp.name) / "site"
        dr.write_site(site, dr.group_labels(MIX), {}, "2026-12-08")
        cls.meds = {p.name: read_med(p) for p in site.glob("*-*.html") if p.name.startswith(("otc-", "rx-"))}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check(self, *files):
        code = ("const r = M.checkAll([" + ",".join(f"meds[{json.dumps(f)}]" for f in files) + "]);\n"
                "console.log(JSON.stringify(r.map(p => ({a: p.a.file, b: p.b.file, shared: p.shared, "
                "aNamesB: p.aNamesB.map(m => m.sentence), bNamesA: p.bNamesA.map(m => m.sentence)}))));")
        return run_medtools(code, self.meds)

    def test_each_label_naming_the_other_is_found(self):
        (pair,) = self.check("otc-ibuprofen.html", "rx-warfarin-sodium.html")
        # Ibuprofen's label: "blood thinning (anticoagulant)", the class word for warfarin's FDA class.
        self.assertEqual(pair["aNamesB"], ["The chance is higher if you take a blood thinning (anticoagulant) or steroid drug."])
        # Warfarin's label: "NSAIDs", the short name of ibuprofen's FDA class, plural.
        self.assertEqual(pair["bNamesA"], ["Use of NSAIDs with warfarin increases the risk of bleeding."])
        self.assertEqual(pair["shared"], [])

    def test_shared_ingredient_and_class_name_in_the_label(self):
        pairs = {(p["a"], p["b"]): p for p in self.check(
            "otc-acetaminophen.html", "otc-acetaminophen-dextromethorphan-hydrobromide-doxylamine-succinate.html",
            "rx-phenelzine-sulfate.html")}
        self.assertEqual(len(pairs), 3)                                         # every pair of three
        two = pairs[("otc-acetaminophen.html",
                     "otc-acetaminophen-dextromethorphan-hydrobromide-doxylamine-succinate.html")]
        self.assertEqual(two["shared"], ["acetaminophen"])
        mao = pairs[("otc-acetaminophen-dextromethorphan-hydrobromide-doxylamine-succinate.html",
                     "rx-phenelzine-sulfate.html")]
        self.assertEqual(mao["aNamesB"], ["if you are now taking a prescription monoamine oxidase inhibitor (MAOI)"])
        self.assertEqual(mao["bNamesA"], ["Do not use with dextromethorphan."])   # salt word dropped from the name

    def test_nothing_is_made_up_when_labels_do_not_name_each_other(self):
        (pair,) = self.check("otc-loratadine.html", "rx-warfarin-sodium.html")
        self.assertEqual((pair["shared"], pair["aNamesB"], pair["bNamesA"]), ([], [], []))

    def test_uses_and_dose_parts_are_not_searched(self):
        # Warfarin's "uses" part says "warfarin" and ibuprofen's dose part is not a warning: neither counts.
        out = run_medtools("console.log(JSON.stringify(M.INTERACTION_FIELDS))", {})
        for field in ("indications_and_usage", "purpose", "dosage_and_administration", "inactive_ingredient"):
            self.assertNotIn(field, out)

    def test_names_match_whole_words_only(self):
        out = run_medtools(
            "const p = M.termPattern('aspirin'), q = M.termPattern('ACE inhibitor');"
            "console.log(JSON.stringify([p.test('Aspirin.'), p.test('aspirins'), p.test('acetylaspirinate'),"
            "q.test('an ACE-inhibitor'), q.test('ACE inhibitors'), q.test('a fACE inhibitor')]))", {})
        self.assertEqual(out, [True, True, False, True, True, False])

    def test_compare_rows_line_up_otc_and_prescription_parts(self):
        out = run_medtools(
            "const r = M.compareRows(meds['otc-ibuprofen.html'], meds['rx-warfarin-sodium.html']);"
            "console.log(JSON.stringify(r.map(x => [x.heading, x.a.map(s => s.field), x.b.map(s => s.field)])))",
            self.meds)
        self.assertEqual(out[0], ["Most serious warning", [], ["boxed_warning"]])
        self.assertIn(["What it is for", ["purpose", "indications_and_usage"], ["indications_and_usage"]], out)
        self.assertIn(["Ask a doctor first, other medicines", [], ["drug_interactions"]], out)
        self.assertIn(["Dose", ["dosage_and_administration"], []], out)
        # Every label part has a row: none is dropped from the comparison.
        fields = {f for row in out for f in row[1] + row[2]}
        expected = {s["field"] for f in ("otc-ibuprofen.html", "rx-warfarin-sodium.html") for s in self.meds[f]["sections"]}
        self.assertEqual(fields, expected)

    def test_every_label_part_has_a_topic_row(self):
        out = run_medtools("console.log(JSON.stringify(M.TOPICS.flatMap(t => t[1])))", {})
        self.assertEqual(sorted(out), sorted({f for f, _ in dr.OTC_SECTIONS + dr.RX_SECTIONS}))

    def test_picker_finds_by_brand_and_name(self):
        lst = [["otc-ibuprofen.html", "Ibuprofen (over the counter)", "Painaway IB"],
               ["rx-warfarin-sodium.html", "Warfarin Sodium (prescription)", "Coumadin, Jantoven"],
               ["otc-x.html", "Bismuth Subsalicylate (over the counter)", "Pink Coat"]]
        out = run_medtools(f"const l = {json.dumps(lst)};"
                           "console.log(JSON.stringify(['jantoven', 'warf sod', 'SUB', 'zzz', ''].map("
                           "q => M.suggest(q, l).map(m => m[0]))))", {})
        self.assertEqual(out, [["rx-warfarin-sodium.html"], ["rx-warfarin-sodium.html"], ["otc-x.html"], [], []])

    def test_sentences_split_in_lower_case_but_not_after_eg(self):
        out = run_medtools("console.log(JSON.stringify(M.sentences('do not use with e.g. aspirin. if you take X; '"
                           "+ 'ask a doctor.\\n\\nStop use')))", {})
        self.assertEqual(out, ["do not use with e.g. aspirin.", "if you take X;", "ask a doctor.", "Stop use"])

    def test_class_words_are_eds_list(self):
        # DEV 2026-12-09 (A1): the check also matches these short class names that labels use.
        out = run_medtools("console.log(JSON.stringify(M.CLASS_WORDS))", {})
        self.assertEqual(out["nonsteroidal anti-inflammatory drug"], ["NSAID"])
        self.assertIn("MAOI", out["monoamine oxidase inhibitor"])
        self.assertEqual(out["selective serotonin reuptake inhibitor"], ["SSRI"])
        self.assertEqual(out["angiotensin converting enzyme inhibitor"], ["ACE inhibitor"])
        self.assertIn("blood thinner", out["vitamin k antagonist"])
        self.assertIn("anticoagulant", out["vitamin k antagonist"])
        self.assertIn("sedative", out["benzodiazepine"])
        self.assertEqual(out["opioid agonist"], ["opioid", "narcotic"])

    def test_each_class_word_is_found_in_a_label_sentence(self):
        # A label sentence that names only the short class word is matched to a medicine of that FDA class.
        cases = [("Nonsteroidal Anti-inflammatory Drug", "Do not use with other NSAIDs."),
                 ("Monoamine Oxidase Inhibitor", "Do not take if you use an MAOI."),
                 ("Selective Serotonin Reuptake Inhibitor", "Ask a doctor if you take an SSRI."),
                 ("Angiotensin Converting Enzyme Inhibitor", "Taking it with ACE inhibitors may harm the kidneys."),
                 ("Vitamin K Antagonist", "Ask a doctor if you take a blood thinner."),
                 ("Vitamin K Antagonist", "Bleeding risk is higher with an anticoagulant."),
                 ("Benzodiazepine", "Do not take with a sedative."),
                 ("Opioid Agonist", "Do not use with opioids."),
                 ("Opioid Agonist", "Ask a doctor if you take a narcotic pain reliever.")]
        meds = {}
        for i, (cls, sentence) in enumerate(cases):
            meds[f"a{i}"] = {"file": f"a{i}.html", "title": "A", "terms": ["alpha"], "ingredients": ["alpha"],
                             "classes": [], "sections": [{"field": "warnings", "heading": "Warnings", "text": sentence}]}
            meds[f"b{i}"] = {"file": f"b{i}.html", "title": "B", "terms": ["beta"], "ingredients": ["beta"],
                             "classes": [cls], "sections": []}
        out = run_medtools(f"console.log(JSON.stringify([...Array({len(cases)}).keys()].map(i => "
                           "M.checkAll([meds['a' + i], meds['b' + i]])[0].aNamesB.map(m => m.sentence))))", meds)
        self.assertEqual(out, [[sentence] for _, sentence in cases])

    def test_limit_notice_says_six_is_the_maximum(self):
        # DEV 2026-12-09 (A3): 6 is enough, and the page says that 6 is the maximum.
        out = run_medtools("console.log(JSON.stringify([M.MAX_MEDS, M.limitNote(5, 0), M.limitNote(6, 0),"
                           " M.limitNote(6, 2)]))", {})
        self.assertEqual(out[0], 6)
        self.assertEqual(out[1], "")
        self.assertEqual(out[2], "6 medicines is the maximum for one check. Remove one to add another.")
        self.assertEqual(out[3], "6 medicines is the maximum for one check. 2 more did not fit. Remove one to add another.")

    def test_hash_and_highlight_are_safe(self):
        out = run_medtools("console.log(JSON.stringify([M.parseHash('#a=otc-x.html&b=rx%2Dy.html&bad=%E0'),"
                           "M.highlight('Use <b> with NSAIDs', 'NSAIDs')]))", {})
        self.assertEqual(out[0], {"a": "otc-x.html", "b": "rx-y.html"})
        self.assertEqual(out[1], "Use &lt;b&gt; with <mark>NSAIDs</mark>")


@unittest.skipUnless(HAVE_ZIM, "needs zim-tools (zimwriterfs, zimsearch)")
class Zim(unittest.TestCase):
    def test_build_makes_a_searchable_zim(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            part = tmp / "p1.zip"
            part.write_bytes(zip_of(RECORDS))
            extras = {}
            for key, data in (("conditions", CONDITIONS), ("home", HOME), ("herbs", HERBS)):
                extras[key] = tmp / f"{key}.json"
                extras[key].write_text(json.dumps(data))
            out = tmp / "drugs.zim"
            info = dr.build([part], extras, out, "2026-12-08", log=lambda m: None)
            self.assertEqual((info["medicines"], info["otc"]), (3, 2))
            self.assertIn("Lidocaine (over the counter)", zimsearch(out, "BurnAway"))   # search by brand
            self.assertIn("Lisinopril (prescription)", zimsearch(out, "lisinopril"))
            self.assertIn("What to take for: Burns", zimsearch(out, "aloe"))


@unittest.skipUnless(HAVE_ZIM, "needs zim-tools (zimwriterfs, zimsearch)")
class OpenfdaFetch(FetchTest):
    """The `openfda` fetch kind through `stage.py download`, against the local test web server."""

    def openfda_item(self, date="2026-12-08", herbs_sha=None):
        self.put(f"fda/{date}/drug-label-0001-of-0002.json.zip", zip_of(RECORDS[:3]))
        self.put(f"fda/{date}/drug-label-0002-of-0002.json.zip", zip_of(RECORDS[3:]))
        self.put("download.json", json.dumps({"results": {"drug": {"label": {
            "export_date": date, "total_records": len(RECORDS),
            "partitions": [{"file": f"{self.base}/fda/{date}/drug-label-000{n}-of-0002.json.zip", "size_mb": "0.01"}
                           for n in (1, 2)]}}}}))
        extras = {}
        for key, data in (("conditions", CONDITIONS), ("home", HOME), ("herbs", HERBS)):
            body = json.dumps(data).encode()
            extras[key] = {"url": self.put(f"nomad/{key}.json", body), "sha256": hashlib.sha256(body).hexdigest()}
        if herbs_sha:
            extras["herbs"]["sha256"] = herbs_sha
        self.items = []
        self.item("med-fda", [{"openfda": "drug/label", "index": f"{self.base}/download.json",
                               "save_as": "fda-drug-labels_{date}.zim", "extras": extras}],
                  dest="01-medical/", format="ZIM", category="medical")

    def test_download_builds_and_links_the_zim(self):
        self.openfda_item()
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        zim = self.store("med-fda", "fda-drug-labels_2026-12-08.zim")
        self.assertTrue(zim.is_file())
        self.assertTrue((self.content("01-medical") / zim.name).is_symlink())
        self.assertIn("Lidocaine (over the counter)", zimsearch(zim, "BurnAway"))
        self.assertIn("3 medicines (2 over the counter)", out)
        self.assertTrue((self.root / "work" / "openfda" / "2026-12-08" / "drug-label-0001-of-0002.json.zip").is_file())
        # The part files never go on the drive.
        self.assertNotIn(".json.zip", (self.content() / stage.CHECKSUMS).read_text())
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        self.assertIn("already in the store", out)
        # A newer export makes a new ZIM, links it instead, and drops the old parts from work/.
        self.openfda_item(date="2027-01-05")
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 0, out)
        links = sorted(p.name for p in self.content("01-medical").iterdir())
        self.assertEqual(links, ["fda-drug-labels_2027-01-05.zim"])
        self.assertFalse((self.root / "work" / "openfda" / "2026-12-08").exists())

    def test_changed_extra_file_fails_and_becomes_a_guide_step(self):
        self.openfda_item(herbs_sha="0" * 64)
        rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1)
        self.assertIn("does not match its pinned sha256", out)
        self.assertFalse(self.store("med-fda", "fda-drug-labels_2026-12-08.zim").exists())

    def test_missing_zimwriterfs_says_how_to_install(self):
        self.openfda_item()
        real = shutil.which
        with mock.patch.object(shutil, "which", lambda name, *a, **k: None if name == "zimwriterfs" else real(name, *a, **k)):
            rc, out = self.run_stage("download", "--quiet")
        self.assertEqual(rc, 1)
        self.assertIn("sudo apt install zim-tools", out)


# FetchTest's own tests run in tests/test_fetch.py; do not run them twice here.
for _name in [n for n in dir(FetchTest) if n.startswith("test_")]:
    setattr(OpenfdaFetch, _name, None)
del FetchTest

if __name__ == "__main__":
    unittest.main()
