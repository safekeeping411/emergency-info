#!/usr/bin/env python3
"""Tests for the "Ask a question" page (docs/ai-assistant.md stages A and B, DEV A1 2026-12-08).

- ask-data.json (filler words, plain words, emergency cards) has the shape ask.js expects.
- build_pages.py writes ask.html and ask.js, and the home page has the ask box above the search box.
- ask.js's word handling, emergency matching, passage cutting and "meaning" sort, run under Node
  (skipped where Node is not installed).
- embed-start.sh picks the right llama-server for the processor and exits quietly without a model.
- nginx passes only POST on the one embeddings address to the model.

Offline, no root. Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LIB = REPO / "phase2" / "rootfs" / "usr" / "local" / "lib" / "emergency-info"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
import build_pages  # noqa: E402  pylint: disable=wrong-import-position
from test_build_pages import FAKE_KIWIX_MANAGE  # noqa: E402  pylint: disable=wrong-import-position

NODE = shutil.which("node")
DATA = json.loads((LIB / "ask-data.json").read_text(encoding="utf-8"))


def norm(text):
    """The same normalising as ask.js normalize()."""
    text = re.sub(r"[‘’']", "", str(text).lower())
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


class AskDataTest(unittest.TestCase):
    def test_shape(self):
        self.assertIsInstance(DATA["stopWords"], list)
        self.assertIsInstance(DATA["plainWords"], dict)
        self.assertIsInstance(DATA["emergencies"], list)
        for word in DATA["stopWords"]:
            self.assertEqual(word, norm(word), f"stop word not in plain lower case: {word!r}")
        for phrase, books in DATA["plainWords"].items():
            self.assertTrue(norm(phrase), phrase)
            self.assertTrue(books and all(isinstance(b, str) and norm(b) for b in books), phrase)

    def test_emergency_cards(self):
        ids = [c["id"] for c in DATA["emergencies"]]
        self.assertEqual(len(ids), len(set(ids)), "emergency ids must be unique")
        for card in DATA["emergencies"]:
            for key in ("id", "title", "phrases", "steps", "search"):
                self.assertIn(key, card, f"{card.get('id')}: no {key}")
            self.assertTrue(card["phrases"] and card["steps"], card["id"])
            self.assertTrue(all(norm(p) for p in card["phrases"]), card["id"])
            # Every card says to call for help where phones work.
            self.assertTrue(any("911" in s for s in card["steps"]), f"{card['id']}: no 911 line")

    def test_key_words_are_not_filler(self):
        stop = set(DATA["stopWords"])
        for word in ("burn", "bleeding", "fever", "water", "child", "baby", "pain", "breathing"):
            self.assertNotIn(word, stop)


class AskPageBuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.content = self.tmp / "info"
        self.out = self.tmp / "www"
        self.manage = self.tmp / "kiwix-manage"
        self.manage.write_text(FAKE_KIWIX_MANAGE)
        self.manage.chmod(self.manage.stat().st_mode | stat.S_IXUSR)
        for rel in ("01-medical/wikimed_en_2026-12.zim", "01-medical/pdf-text-medical.zim",
                    "03-repair/ifixit_en_2026-12.zim", "01-medical/hesperian/wtnd.pdf"):
            (self.content / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.content / rel).write_bytes(b"x")
        (self.content / "01-medical" / "start-here.json").write_text(json.dumps(
            {"start_here": [{"path": "01-medical/hesperian/wtnd.pdf", "name": "Where There Is No Doctor"}]}))
        self.logs = []
        build_pages.build(self.content, self.out, kiwix_manage=self.manage, library=self.tmp / "library.xml",
                          log=self.logs.append)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def page_data(self):
        text = (self.out / "ask.html").read_text(encoding="utf-8")
        m = re.search(r'<script id="ask-data" type="application/json">\n(.*?)\n</script>', text, re.S)
        self.assertIsNotNone(m)
        return text, json.loads(m.group(1))

    def test_writes_ask_page_and_script(self):
        self.assertTrue((self.out / "ask.html").is_file())
        self.assertEqual((self.out / "ask.js").read_bytes(), (LIB / "ask.js").read_bytes())
        text, data = self.page_data()
        self.assertIn('<script src="/ask.js"></script>', text)
        self.assertIn("This is not a doctor.", text)
        self.assertIn('id="q"', text)

    def test_page_carries_books_and_data(self):
        _text, data = self.page_data()
        medical = next(t for t in data["topics"] if t["key"] == "medical")
        self.assertEqual([b["name"] for b in medical["books"]], ["pdf-text-medical", "wikimed_en_2026-12"])
        self.assertTrue(medical["books"][0]["pdfText"])
        self.assertEqual(data["emergencies"], DATA["emergencies"])
        self.assertEqual(data["plainWords"], DATA["plainWords"])
        self.assertEqual(data["stopWords"], DATA["stopWords"])
        self.assertEqual(data["medicalStart"],
                         [{"url": "/files/01-medical/hesperian/wtnd.pdf", "label": "Where There Is No Doctor"}])

    def test_home_page_box_asks_too(self):
        # DEV 2026-12-13 (home page redesign): one box, "Search everything" and "Ask a question" buttons.
        home = (self.out / "index.html").read_text(encoding="utf-8")
        search = home.find('action="/search.html"')
        ask = home.find('formaction="/ask.html">Ask a question</button>')
        self.assertGreater(search, 0)
        self.assertGreater(ask, search, "the Ask button is in the search box's form")
        self.assertNotIn('action="/ask.html"', home.replace('formaction="/ask.html"', ""))
        ids = re.findall(r'\bid="([^"]+)"', home)
        self.assertEqual(len(ids), len(set(ids)), f"duplicate ids on the home page: {ids}")

    def test_unreadable_data_still_builds(self):
        broken = self.tmp / "broken.json"
        broken.write_text("{not json")
        old = build_pages.ASK_DATA
        build_pages.ASK_DATA = broken
        try:
            build_pages.build(self.content, self.out, kiwix_manage=self.manage, library=self.tmp / "library.xml",
                              log=self.logs.append)
        finally:
            build_pages.ASK_DATA = old
        _text, data = self.page_data()
        self.assertEqual(data["emergencies"], [])
        self.assertTrue(any("ask data not readable" in m for m in self.logs))


NODE_CHECKS = r"""
const assert = require("node:assert");
const ask = require(process.argv[2]);
const data = JSON.parse(require("node:fs").readFileSync(process.argv[3], "utf8"));
const out = {};

// Filler words go, plain words add book words.
const a = ask.analyze("My child is throwing up and has a high temperature, what should I do?", data);
assert.deepStrictEqual(a.terms, ["child", "throwing", "high", "temperature"]);
assert.ok(a.extra.includes("vomiting") && a.extra.includes("fever"), JSON.stringify(a));
assert.strictEqual(ask.analyze("what is it?", data).terms.length, 0);

// Emergency cards: whole phrases only.
const ids = q => ask.emergencies(q, data).map(c => c.id);
assert.deepStrictEqual(ids("He is not breathing!"), ["not-breathing"]);
assert.deepStrictEqual(ids("my son won't stop bleeding"), ["bleeding"]);
assert.deepStrictEqual(ids("I think she is having a stroke"), ["stroke"]);
assert.deepStrictEqual(ids("signs of heat stroke"), []);
assert.deepStrictEqual(ids("how do I fit a pipe"), []);
assert.deepStrictEqual(ids("how do I store rice"), []);

// Stems: one word, many forms.
for (const [x, y] of [["burns", "burn"], ["burned", "burn"], ["burning", "burn"], ["bleeding", "bleed"],
                      ["bleed", "bleed"], ["stopped", "stop"], ["injuries", "injury"], ["glass", "glass"]]) {
  assert.strictEqual(ask.stem(x), y, x);
}

// Passages: whole sentences, never across blocks, about 80 words at most.
const long = Array.from({length: 30}, (_, i) => "Sentence number " + i + " has a few words in it.").join(" ");
const ps = ask.passages([long, "Short block about burns and water here."]);
assert.ok(ps.length >= 3, ps.length);
for (const p of ps) { assert.ok(p.split(" ").length <= 90, p); assert.ok(/[.!?]$/.test(p), p); }
assert.strictEqual(ps[ps.length - 1], "Short block about burns and water here.");

// The best passage holds most of the wanted words.
const want = ask.wanted(ask.analyze("how do I treat a burn blister", data));
const best = ask.bestPassage(["Wash your hands often.", "A burn that blisters needs clean water.",
                              "Cool any burn under running water."], want);
assert.strictEqual(best.text, "A burn that blisters needs clean water.");
assert.strictEqual(best.found, 2);
assert.strictEqual(ask.bestPassage(["Nothing to see here at all."], want), null);
const an = ask.analyze("how do I treat a burn blister", data);
assert.ok(ask.strongEnough(best, an));
assert.ok(!ask.strongEnough({found: 1}, ask.analyze("burn blister infection swelling", data)));
assert.ok(!ask.strongEnough(null, an));

// Links mark the passage (text fragment); "-" and "," are escaped.
const link = ask.fragmentLink("/kiwix/content/b/A.html#top", "Cool the burn - quickly, with water for ten long minutes now.");
assert.ok(link.startsWith("/kiwix/content/b/A.html#:~:text=Cool%20the%20burn%20%2D%20quickly%2C,"), link);
assert.ok(!/#top/.test(link));

// References never win (DEV 2026-12-10: an MDWiki answer linked to the page's reference list).
assert.ok(ask.isBackMatterHeading("References"));
assert.ok(ask.isBackMatterHeading("External links [edit]"));
assert.ok(ask.isBackMatterHeading("See also") && ask.isBackMatterHeading("Notes") && ask.isBackMatterHeading("Further reading"));
assert.ok(!ask.isBackMatterHeading("Management") && !ask.isBackMatterHeading("Wound care"));
assert.ok(ask.looksLikeCitation('↑ Breederveld RS (2014). "Recombinant growth hormone for treating burns". PMID 25222766.'));
assert.ok(ask.looksLikeCitation('"Treating burn victims". Medically Sound. Retrieved 1 November 2020.'));
assert.ok(!ask.looksLikeCitation("Cool the burn under cool running water for twenty minutes."));
// A page shaped like MDWiki's "Burn": a body, then References (with a Notes list under it), External
// links, and a later normal section at the same level, which counts again.
const burnParts = [
  {heading: 1, text: "Burn"},
  {heading: 2, text: "Management"},
  {heading: 0, text: "Cool the burn under running water for twenty minutes, then cover it with clean cling film."},
  {heading: 3, text: "Notes"},     // a Notes list under a body section is back matter too
  {heading: 0, text: "Treating burns at home: a guide to treating a burn and burns care."},
  {heading: 3, text: "Wound care"},
  {heading: 0, text: "Keep a burn blister clean and leave it intact if it is small."},
  {heading: 2, text: "References [edit]"},
  {heading: 0, text: "Smith J. Treating burns and burn care, how to treat a burn. Burns Journal."},
  {heading: 3, text: "Notes"},
  {heading: 0, text: "Jones K. How to treat a burn: treating burns. Burn Care Review."},
  {heading: 2, text: "External links"},
  {heading: 0, text: "Burn treatment guide for treating burns, burn first aid site."},
  {heading: 2, text: "Prognosis"},
  {heading: 0, text: "Most small burns heal in two weeks without a scar."},
];
assert.deepStrictEqual(ask.contentBlocks(burnParts), [
  "Cool the burn under running water for twenty minutes, then cover it with clean cling film.",
  "Keep a burn blister clean and leave it intact if it is small.",
  "Most small burns heal in two weeks without a scar."]);
const treatWant = ask.wanted(ask.analyze("how to treat a burn", data));
const fromPage = ask.bestPassage(ask.contentBlocks(burnParts), treatWant);
assert.ok(!/Smith|Jones|guide/.test(fromPage.text), fromPage.text);
// Before the fix every block counted, and the short, word-dense reference won:
const everyBlock = burnParts.filter(p => !p.heading).map(p => p.text);
assert.ok(/Smith|Jones|Treating burns at home|guide/.test(ask.bestPassage(everyBlock, treatWant).text));
// A reference-looking passage is skipped even without a heading (PDF text, other wikis).
assert.strictEqual(ask.bestPassage(['↑ Smith J (2013). "How to treat a burn". PMID 1234.',
  "A burn should be treated with cool water."], treatWant).text, "A burn should be treated with cool water.");
// pageBlocks reads a parsed page: parts inside reference lists, navigation and info boxes are left out.
function node(tag, text, opts) {
  opts = opts || {};
  return { tagName: tag.toUpperCase(), textContent: text,
           closest: () => (opts.box ? {} : null), querySelector: () => (opts.outer ? {} : null) };
}
const fakeDoc = { querySelectorAll: sel => /^h1/.test(sel) ? [
  node("h1", "Burn"), node("td", "Burn/Corrosion/Chemical burn treatment", {box: true}),
  node("h2", "Management"), node("ul", "outer list", {outer: true}),
  node("li", "Cool the burn with water for twenty minutes."),
  node("li", "↑ Smith J. Treating burns. PMID 1.", {box: true}),
  node("h2", "References"), node("li", "Jones K. Burn treatment. Burns 2010."),
] : [] };
assert.deepStrictEqual(ask.pageBlocks(fakeDoc), ["Cool the burn with water for twenty minutes."]);

// Text fragment words come from inside one sentence, without reference marks: the page has
// "two days.[41]" where the passage reads "two days. [41]", and a link ending "%5B41%5D" found nothing.
const markLink = ask.fragmentLink("/b/A/Burn", "If intact blisters are present, leave them. Second-degree burns should be re-evaluated after two days. [41]");
assert.ok(markLink.endsWith("#:~:text=If%20intact%20blisters%20are%20present%2C,after%20two%20days."), markLink);
const midLink = ask.fragmentLink("/b/A/Burn", "Cool it. [3] Then cover the burn with a clean cloth and see a doctor soon.");
assert.ok(!/%5B/.test(midLink), midLink);
assert.ok(midLink.includes("#:~:text=Cool%20it.,"), midLink);
assert.strictEqual(ask.fragmentLink("/b/A/X#top", "Hi"), "/b/A/X#top");

// Meaning sort: closest first, ties keep the old order.
assert.deepStrictEqual(ask.meaningOrder([[1, 0], [0, 1], [1, 0], [0.7, 0.7]], 3), [1, 2, 0]);
assert.deepStrictEqual(ask.meaningOrder([[1, 0], [1, 0], [1, 0]], 2), [0, 1]);
console.log("ok");
"""


@unittest.skipUnless(NODE, "node is not installed")
class AskScriptTest(unittest.TestCase):
    def test_pure_functions(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "checks.js"
            script.write_text(NODE_CHECKS)
            proc = subprocess.run([NODE, str(script), str(LIB / "ask.js"), str(LIB / "ask-data.json")],
                                  capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("ok", proc.stdout)


class EmbedStartTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.llama = self.tmp / "llama"
        (self.llama / "models").mkdir(parents=True)
        for v in ("base", "avx2"):
            p = self.llama / f"llama-server-{v}"
            p.write_text("#!/bin/sh\n")
            p.chmod(0o755)
        (self.llama / "models" / "embed.gguf").write_text("gguf")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_start(self, flags, cores=None):
        cpu = self.tmp / "cpuinfo"
        cpu.write_text(f"processor\t: 0\nflags\t\t: {flags}\n")
        env = dict(os.environ, INFO_PREPPER_LLAMA=str(self.llama), INFO_PREPPER_CPUINFO=str(cpu))
        if cores:
            env["OMP_NUM_THREADS"] = str(cores)          # GNU nproc reports this number
        return subprocess.run(["bash", str(LIB / "embed-start.sh"), "--print"], capture_output=True,
                              text=True, env=env, timeout=30, check=False)

    def test_picks_avx2_on_new_processors(self):
        out = self.run_start("fpu sse sse2 avx avx2 fma f16c")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("llama-server-avx2 ", out.stdout)
        for want in ("--embeddings", "--host 127.0.0.1", "--port 8081", "--no-webui", "models/embed.gguf"):
            self.assertIn(want, out.stdout)

    def test_threads_every_core_up_to_4(self):
        # DEV 2026-12-13: all cores (half before, so 2 cores gave 1 thread and 6 gave 3), at most 4
        for cores, want in ((1, 1), (2, 2), (3, 3), (6, 4), (16, 4)):
            out = self.run_start("avx2 fma", cores=cores)
            self.assertIn(f"--threads {want} ", out.stdout, (cores, out.stdout))

    def test_picks_base_on_old_processors(self):
        out = self.run_start("fpu sse sse2 ssse3 sse4_1 sse4_2")
        self.assertIn("llama-server-base ", out.stdout)

    def test_no_model_exits_quietly(self):
        (self.llama / "models" / "embed.gguf").unlink()
        out = self.run_start("avx2 fma")
        self.assertEqual(out.returncode, 0)
        self.assertIn("no meaning model", out.stdout)
        self.assertNotIn("--embeddings", out.stdout)


class EmbedNginxTest(unittest.TestCase):
    def test_only_post_on_one_address(self):
        text = (REPO / "phase2" / "rootfs" / "etc" / "nginx" / "snippets" / "emergency-info-site.conf").read_text()
        m = re.search(r"location = /embed/v1/embeddings \{(.*?)\n\}", text, re.S)
        self.assertIsNotNone(m, "no exact-match location for the embeddings address")
        block = m.group(1)
        self.assertIn("limit_except POST { deny all; }", block)
        self.assertIn("proxy_pass http://127.0.0.1:8081/v1/embeddings;", block)
        self.assertRegex(block, r"client_max_body_size \d+k;")
        self.assertEqual(len(re.findall(r"proxy_pass\s+http://127\.0\.0\.1:8081", text)), 1, "nothing else of llama-server may be reachable")
        self.assertIn("/embed/v1/embeddings", (LIB / "ask.js").read_text())

    def test_service_runs_the_start_script(self):
        unit = (REPO / "phase2" / "rootfs" / "etc" / "systemd" / "system" / "emergency-info-embed.service").read_text()
        self.assertIn("ExecStart=/usr/local/lib/emergency-info/embed-start.sh", unit)
        self.assertIn("DynamicUser=yes", unit)
        setup = (REPO / "phase2" / "chroot-setup.sh").read_text()
        self.assertIn("systemctl enable emergency-info-embed.service", setup)


if __name__ == "__main__":
    unittest.main()
