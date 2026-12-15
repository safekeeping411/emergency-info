#!/usr/bin/env python3
"""Build the offline medicine reference ZIM from the FDA's drug labels (openFDA bulk download).

Used by the `openfda` fetch kind (content/fetch.py) for the manifest item `med-fda-drug-labels`. Idea
borrowed from Project NOMAD's Drug Reference (research/nomad-comparison, DEV chose it 2026-12-08), but
built once on the workstation into one ZIM, so it works in a Kiwix reader (Phase 1) and in kiwix-serve
(Phase 2/3) with no database.

What goes in:
  - one page per medicine, grouped by active ingredient(s) (not one page per store brand): over the
    counter (OTC) and prescription, from the newest label of each group. The page lists the brand names
    it is sold as and shows the label's sections (uses, warnings, directions ...). Prescription labels keep
    only the sections a family needs (no clinical studies, pharmacology or chemistry).
  - "What is wrong?": one page per situation (burn, fever, diarrhea ...) listing the OTC medicines whose
    label says they are for it, plus home measures (CDC/NIH) and herbs (NIH NCCIH) for it.
  - Medicines A to Z, the home measures, the herbs, and an About page with the sources.
  - "Compare two medicines" (two labels side by side, part by part) and "Check medicines together" (finds
    sentences where one label names another chosen medicine, and ingredients two medicines share). Both are
    pages with a small script (content/drug-pages/medtools.js) that reads the chosen medicine pages; nothing
    beyond the labels' own text and the FDA's ingredient and drug class names is added. DEV asked 2026-12-08.

Left out: homeopathic products (labels that say HPUS or homeopathic), labels without the FDA's
product type (animal drugs, bulk ingredients), and label tables.

The situation list, home measures and herb summaries come from Project NOMAD (Apache License 2.0),
compiled from US government public-domain pages; the label text is public domain (openFDA, CC0).
Standard library only; packing needs `zimwriterfs` (apt package zim-tools), like content/pdf_index.py.
"""
import html
import io
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import pdf_index      # png_48(): the ZIM illustration

PAGES_DIR = Path(__file__).resolve().parent / "drug-pages"   # medtools.js
TITLE = "Medicine labels (FDA)"           # ZIM titles should stay at 30 characters or fewer
ZIM_NAME = "emergency-info_fda-drug-labels"
SITUATION_SHOW = 60                       # medicines listed per situation page; the rest are found by search
BRANDS_SHOW = 40
LIST_BRANDS = 6                           # brands per medicine in medlist.js (the pickers' list)
CLASSES_KEEP = 8
# Salt and water words dropped to get the name labels use in text ("NAPROXEN SODIUM" -> "naproxen").
SALT_WORDS = {
    "HYDROCHLORIDE", "HCL", "DIHYDROCHLORIDE", "HYDROBROMIDE", "HBR", "SULFATE", "BISULFATE", "MALEATE",
    "CITRATE", "TARTRATE", "BITARTRATE", "BESYLATE", "MESYLATE", "SUCCINATE", "FUMARATE", "ACETATE",
    "PHOSPHATE", "MONOHYDRATE", "DIHYDRATE", "TRIHYDRATE", "HEMIHYDRATE", "HYDRATE", "ANHYDROUS", "SODIUM",
    "DISODIUM", "POTASSIUM", "BROMIDE", "NITRATE", "MONONITRATE", "LACTATE", "GLUCONATE", "TROMETHAMINE",
    "XINAFOATE", "PROPIONATE", "DIPROPIONATE", "POLISTIREX", "USP",
}
KINDS = {"HUMAN OTC DRUG": "otc", "HUMAN PRESCRIPTION DRUG": "rx"}
KIND_WORDS = {"otc": "over the counter", "rx": "prescription"}
HOMEOPATHIC = re.compile(r"\bHPUS\b|homeopathic|homoeopathic", re.I)

# Label sections shown, in order: (field, heading). OTC labels are short, so all their sections stay.
OTC_SECTIONS = [
    ("active_ingredient", "Active ingredient"), ("purpose", "Purpose"),
    ("indications_and_usage", "Uses"), ("warnings", "Warnings"), ("do_not_use", "Do not use"),
    ("ask_doctor", "Ask a doctor before use if you have"),
    ("ask_doctor_or_pharmacist", "Ask a doctor or pharmacist before use if you are"),
    ("when_using", "When using this product"), ("stop_use", "Stop use and ask a doctor if"),
    ("pregnancy_or_breast_feeding", "If pregnant or breast-feeding"),
    ("keep_out_of_reach_of_children", "Keep out of reach of children"),
    ("dosage_and_administration", "Directions"), ("storage_and_handling", "Other information"),
    ("inactive_ingredient", "Inactive ingredients"),
]
RX_SECTIONS = [
    ("boxed_warning", "Boxed warning (the most serious risks)"),
    ("indications_and_usage", "What it is used for"),
    ("dosage_and_administration", "Dose"), ("dosage_forms_and_strengths", "Forms and strengths"),
    ("contraindications", "Do not use if"), ("warnings_and_cautions", "Warnings and precautions"),
    ("warnings", "Warnings"), ("adverse_reactions", "Side effects"),
    ("drug_interactions", "Interactions with other medicines"),
    ("pregnancy", "Pregnancy"), ("pediatric_use", "Children"), ("geriatric_use", "Older adults"),
    ("overdosage", "Overdose"), ("information_for_patients", "Information for patients"),
    ("how_supplied", "How supplied and storage"),
]
DISCLAIMER = ("This is the medicine maker's official FDA label text, not advice from a doctor. Follow the "
              "label on the package you actually have. Get medical help if you can, above all for children, "
              "pregnancy, or anything serious.")

CSS = """body{font-family:sans-serif;max-width:52em;margin:1em auto;padding:0 1em;line-height:1.45;font-size:18px}
.warn{background:#fff4d6;border:3px solid #e0b000;border-radius:8px;padding:.6em .8em}
.kind{color:#555}.brands{color:#333}h2{border-bottom:2px solid #1b5e9e;margin-top:1.2em}
ul.big li{margin:.35em 0}.small{color:#555;font-size:.85em}.box{background:#f3f3f3;border-radius:8px;padding:.5em .8em;margin:.6em 0}
.boxed{border:3px solid #000;padding:.5em .8em}"""


# ------------------------------------------------------------------------------------------------
# Reading the openFDA files


def iter_results(stream, chunk=1 << 20):
    """Yield each object of the top-level "results" array of an openFDA JSON file, without loading the
    whole file (each part is about 1 GB unpacked)."""
    dec = json.JSONDecoder()
    buf = ""
    pos = 0
    eof = False

    def fill():
        nonlocal buf, pos, eof
        more = stream.read(chunk)
        if not more:
            eof = True
        buf = buf[pos:] + more
        pos = 0

    while True:                                    # find  "results" : [
        m = re.search(r'"results"\s*:\s*\[', buf)
        if m:
            pos = m.end()
            break
        if eof:
            raise ValueError("no \"results\" array in the file")
        keep = buf[-64:]
        buf, pos = keep, 0
        fill()
    while True:
        while True:                                # skip whitespace and commas
            while pos < len(buf) and buf[pos] in " \t\r\n,":
                pos += 1
            if pos < len(buf) or eof:
                break
            fill()
        if pos >= len(buf):
            raise ValueError("the results array is not closed (file cut short?)")
        if buf[pos] == "]":
            return
        while True:
            try:
                obj, end = dec.raw_decode(buf, pos)
                break
            except json.JSONDecodeError:
                if eof:
                    raise
                fill()
        yield obj
        pos = end
        if pos > chunk:
            buf, pos = buf[pos:], 0


def iter_zip(path):
    """Every label record in one openFDA part (a zip holding one .json file)."""
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.endswith(".json"):
                with z.open(name) as raw:
                    yield from iter_results(io.TextIOWrapper(raw, encoding="utf-8"))


# ------------------------------------------------------------------------------------------------
# Grouping


def text_of(value):
    if isinstance(value, list):
        return "\n\n".join(str(v) for v in value if v)
    return str(value or "")


def norm_names(names):
    parts = set()
    for n in names:
        for p in re.split(r",|\band\b|/", str(n), flags=re.I):
            p = " ".join(p.split()).upper()
            if p:
                parts.add(p)
    return tuple(sorted(parts))


def classify(rec):
    """(kind, key, display name) for a label worth keeping, or None."""
    fda = rec.get("openfda") or {}
    kind = None
    for t in fda.get("product_type") or []:
        kind = KINDS.get(t, kind)
    if kind is None:
        return None
    if any(HOMEOPATHIC.search(text_of(rec.get(f))) for f in ("active_ingredient", "purpose", "indications_and_usage")):
        return None
    names = norm_names(fda.get("substance_name") or fda.get("generic_name") or [])
    if not names:
        return None
    display = " ".join(str((fda.get("generic_name") or [", ".join(names)])[0]).split())
    return kind, f"{kind}|{'+'.join(names)}", display


def trimmed(rec, kind):
    out = {}
    for field, _ in (OTC_SECTIONS if kind == "otc" else RX_SECTIONS):
        t = text_of(rec.get(field)).strip()
        if t:
            out[field] = t
    return out


def group_labels(records, log=lambda m: None):
    """Group label records by kind and active ingredient(s). Returns {key: group dict}."""
    groups = {}
    seen = kept = 0
    for rec in records:
        seen += 1
        got = classify(rec)
        if got is None:
            continue
        kept += 1
        kind, key, display = got
        fda = rec.get("openfda") or {}
        g = groups.setdefault(key, {"kind": kind, "name": display, "brands": set(), "makers": set(),
                                    "classes": set(), "count": 0, "rep": None, "rank": None,
                                    "ingredients": key.split("|", 1)[1].split("+")})
        g["count"] += 1
        g["brands"].update(" ".join(str(b).split()) for b in fda.get("brand_name") or [])
        g["makers"].update(" ".join(str(m).split()) for m in fda.get("manufacturer_name") or [])
        for field in ("pharm_class_epc", "pharm_class_cs"):      # the FDA's drug classes, e.g. "Opioid Agonist [EPC]"
            g["classes"].update(c for c in (re.sub(r"\s*\[\w+\]\s*$", "", " ".join(str(v).split()))
                                            for v in fda.get(field) or []) if c)
        sections = trimmed(rec, kind)
        rank = (str(rec.get("effective_time") or ""), len(sections))
        if g["rank"] is None or rank > g["rank"]:
            g.update(rep=sections, rank=rank, name=display, date=rank[0], set_id=rec.get("set_id") or "")
        if seen % 50000 == 0:
            log(f"    {seen} labels read, {kept} kept, {len(groups)} medicines")
    log(f"    {seen} labels read, {kept} kept (over the counter and prescription, not homeopathic), "
        f"{len(groups)} medicines")
    return groups


def base_name(name):
    """The name a label uses in its text: salt and water words dropped ("NAPROXEN SODIUM" -> "NAPROXEN").
    Names made only of such words ("SODIUM CHLORIDE" keeps CHLORIDE) stay whole."""
    words = [w for w in name.split() if w not in SALT_WORDS]
    base = " ".join(words)
    return base if len(base) >= 4 else name


def med_terms(g):
    """Every ingredient name, whole and without its salt, lower case: what another label would call it."""
    out = []
    for n in g["ingredients"]:
        for t in (n, base_name(n)):
            t = t.lower()
            if t not in out:
                out.append(t)
    return out


def match_situations(groups, conditions):
    """{condition slug: [group keys]} for OTC groups whose uses or purpose mention the condition."""
    pats = {c["slug"]: re.compile(r"\b(?:" + "|".join(re.escape(t.lower()) for t in c.get("searchTerms") or [c["label"]])
                                  + r")\b") for c in conditions}
    out = {slug: [] for slug in pats}
    for key, g in groups.items():
        if g["kind"] != "otc":
            continue
        text = (g["rep"].get("indications_and_usage", "") + "\n" + g["rep"].get("purpose", "")).lower()
        for slug, pat in pats.items():
            if pat.search(text):
                out[slug].append(key)
    for slug in out:
        out[slug].sort(key=lambda k: (-groups[k]["count"], groups[k]["name"].lower()))
    return out


# ------------------------------------------------------------------------------------------------
# Pages


def esc(text):
    return html.escape(str(text))


def nice(name):
    """'ACETAMINOPHEN AND DIPHENHYDRAMINE HCL' -> 'Acetaminophen and Diphenhydramine HCl'-ish title case."""
    small = {"and", "or", "of", "in", "with"}
    words = []
    for w in str(name).split():
        lw = w.lower()
        words.append(lw if lw in small and words else (w if len(w) <= 3 and w.isupper() and lw in ("hcl", "usp")
                                                       else w[:1].upper() + w[1:].lower()))
    return " ".join(words)


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "x"


def page(title, body, home=True):
    nav = '<p class="small"><a href="index.html">Medicine labels home</a> &middot; search box at the top</p>' if home else ""
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><style>{CSS}</style></head>'
            f"<body>{nav}<h1>{esc(title)}</h1>\n{body}\n<p class=\"small\">{esc(DISCLAIMER)}</p></body></html>\n")


def paras(text):
    return "".join(f"<p>{esc(p.strip())}</p>" for p in re.split(r"\n\s*\n", text) if p.strip())


def drug_title(g):
    return f"{nice(g['name'])} ({KIND_WORDS[g['kind']]})"


def attr_list(values):
    return esc("|".join(v.replace("|", " ") for v in values))


def drug_page(g, file=""):
    sections = OTC_SECTIONS if g["kind"] == "otc" else RX_SECTIONS
    brands = sorted(g["brands"], key=str.lower)
    shown = ", ".join(brands[:BRANDS_SHOW]) + (f", and {len(brands) - BRANDS_SHOW} more" if len(brands) > BRANDS_SHOW else "")
    parts = [f'<p class="kind">{esc(KIND_WORDS[g["kind"]].capitalize())} medicine. '
             f'{g["count"]} product label{"s" if g["count"] != 1 else ""} with these ingredients.</p>']
    if shown:
        parts.append(f'<p class="brands"><b>Sold as:</b> {esc(shown)}</p>')
    # Read by medtools.js on the compare and check pages.
    classes = sorted(g.get("classes") or (), key=str.lower)[:CLASSES_KEEP]
    parts.append(f'<div id="med" hidden data-name="{esc(nice(g["name"]))}" data-kind="{g["kind"]}" '
                 f'data-ingredients="{attr_list(base_name(n).lower() for n in g["ingredients"])}" '
                 f'data-terms="{attr_list(med_terms(g))}" data-classes="{attr_list(classes)}"></div>')
    if file:
        parts.append(f'<p class="tools"><a href="compare.html#a={esc(file)}">Compare with another medicine</a> &middot; '
                     f'<a href="check.html#m={esc(file)}">Check with other medicines you take</a></p>')
    for field, heading in sections:
        text = g["rep"].get(field)
        if text:
            cls = ' class="boxed"' if field == "boxed_warning" else ""
            parts.append(f'<section data-field="{field}"><h2>{esc(heading)}</h2><div{cls}>{paras(text)}</div></section>')
    parts.append(f'<p class="small">Shown: the newest label in this group (effective {esc(fmt_date(g.get("date", "")))}, '
                 f'FDA set id {esc(g.get("set_id", ""))}). Other brands can differ in strength and directions.</p>')
    return page(drug_title(g), "\n".join(parts))


def fmt_date(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if re.fullmatch(r"\d{8}", d or "") else (d or "unknown")


def remedy_html(r, kind):
    names = f' <span class="small">({esc(", ".join(r["commonNames"]))})</span>' if r.get("commonNames") else ""
    out = [f'<div class="box" id="{esc(r["slug"])}"><h3>{esc(r["name"])}{names}</h3>']
    for field, label in (("uses", "Used for"), ("how", "How"), ("evidence", "What the research says"),
                         ("cautions", "Cautions")):
        if r.get(field):
            out.append(f"<p><b>{label}:</b> {esc(r[field])}</p>")
    if r.get("sourceUrl"):
        out.append(f'<p class="small">Source: {esc(r["sourceUrl"])} ({kind})</p>')
    out.append("</div>")
    return "".join(out)


def write_site(site, groups, extras, export_date):
    """Write every page into site/. extras: {"conditions", "home", "herbs"} parsed JSON (or None).
    Returns the number of pages."""
    site.mkdir(parents=True)
    (site / "illustration.png").write_bytes(pdf_index.png_48())
    conditions = (extras.get("conditions") or {}).get("conditions") or []
    home = (extras.get("home") or {}).get("remedies") or []
    herbs = (extras.get("herbs") or {}).get("remedies") or []
    files, used = {}, set()
    for key in sorted(groups, key=lambda k: (groups[k]["name"].lower(), k)):
        g = groups[key]
        base = f"{g['kind']}-{slugify(g['name'])}"
        name, n = base, 2
        while name in used:
            name, n = f"{base}-{n}", n + 1
        used.add(name)
        files[key] = f"{name}.html"
    count = 0
    for key, g in groups.items():
        (site / files[key]).write_text(drug_page(g, files[key]))
        count += 1
    count += write_tools(site, groups, files)

    matches = match_situations(groups, conditions)
    for c in conditions:
        keys = matches.get(c["slug"], [])
        parts = []
        if keys:
            lis = "".join(f'<li><a href="{files[k]}">{esc(nice(groups[k]["name"]))}</a> '
                          f'<span class="small">{esc(", ".join(sorted(groups[k]["brands"], key=str.lower)[:4]))}</span></li>'
                          for k in keys[:SITUATION_SHOW])
            more = (f'<p class="small">{len(keys) - SITUATION_SHOW} more: type the medicine or "{esc(c["label"].lower())}" '
                    "in the search box.</p>") if len(keys) > SITUATION_SHOW else ""
            parts.append(f"<h2>Medicines you can buy without a prescription</h2>"
                         f'<p class="small">Their FDA label lists this use. Most-sold ingredients first.</p>'
                         f'<ul class="big">{lis}</ul>{more}')
        else:
            parts.append("<p>No over-the-counter label in this collection lists this use.</p>")
        h = [r for r in home if c["slug"] in (r.get("conditions") or [])]
        if h:
            parts.append("<h2>Home measures</h2>" + "".join(remedy_html(r, "home measure") for r in h))
        b = [r for r in herbs if c["slug"] in (r.get("conditions") or [])]
        if b:
            parts.append("<h2>Herbs (weaker evidence; read the cautions)</h2>" + "".join(remedy_html(r, "herb") for r in b))
        (site / f"situation-{slugify(c['slug'])}.html").write_text(page(f"What to take for: {c['label']}", "\n".join(parts)))
        count += 1

    letters = {}
    for key, g in groups.items():
        first = g["name"][:1].upper()
        letters.setdefault(first if first.isalpha() else "#", []).append(key)
    letter_links = " ".join(f'<a href="az-{slugify(L) if L != "#" else "other"}.html">{esc(L)}</a>' for L in sorted(letters))
    for L, keys in letters.items():
        keys.sort(key=lambda k: (groups[k]["name"].lower(), groups[k]["kind"]))
        lis = "".join(f'<li><a href="{files[k]}">{esc(drug_title(groups[k]))}</a></li>' for k in keys)
        name = f"az-{slugify(L) if L != '#' else 'other'}.html"
        (site / name).write_text(page(f"Medicines starting with {L}", f"<p>{letter_links}</p><ul>{lis}</ul>"))
        count += 1

    if home:
        (site / "home-measures.html").write_text(page("Home measures", "".join(remedy_html(r, "home measure") for r in home)))
        count += 1
    if herbs:
        (site / "herbs.html").write_text(page("Herbs", "<p>From the US National Institutes of Health (NCCIH). "
                                              "The evidence for most herbs is weak; read the cautions.</p>"
                                              + "".join(remedy_html(r, "herb") for r in herbs)))
        count += 1

    otc = sum(1 for g in groups.values() if g["kind"] == "otc")
    about = (f"<p>Medicine labels: the FDA's drug label data (openFDA), exported {esc(export_date)}. Public domain "
             "(openFDA data is released under CC0). One page per active ingredient or mix of ingredients, from the "
             f"newest label: {otc} over-the-counter and {len(groups) - otc} prescription medicines. Homeopathic "
             "products are left out.</p>"
             "<p>The list of situations, the home measures and the herb summaries: Project NOMAD "
             "(github.com/Crosstalk-Solutions/project-nomad, Apache License 2.0), compiled from CDC, NIH, "
             "MedlinePlus, FDA and NCCIH pages, which are US government works in the public domain.</p>"
             "<p>Built by emergency-info for one household's emergency drive.</p>")
    (site / "about.html").write_text(page("About these medicine labels", about))
    count += 1

    cats = {}
    for c in conditions:
        cats.setdefault(c.get("category") or "Other", []).append(c)
    sit = "".join(f"<h3>{esc(cat)}</h3><ul class=\"big\">"
                  + "".join(f'<li><a href="situation-{slugify(c["slug"])}.html">{esc(c["label"])}</a></li>' for c in cs)
                  + "</ul>" for cat, cs in cats.items())
    body = [f'<p class="warn">{esc(DISCLAIMER)}</p>',
            "<h2>Look up a medicine</h2><p>Type its name (the brand on the box, or the ingredient) in the "
            f"<b>search box</b> at the top. Or browse A to Z: {letter_links}</p>",
            '<h2>Two or more medicines</h2><ul class="big">'
            '<li><a href="compare.html">Compare two medicines</a>: their labels side by side.</li>'
            '<li><a href="check.html">Check medicines together</a>: what their labels say about each other.</li></ul>']
    if conditions:
        body.append("<h2>What is wrong?</h2><p>Pick the problem to see which medicines, home measures and herbs "
                    "are for it.</p>" + sit)
    extra = []
    if home:
        extra.append('<a href="home-measures.html">Home measures</a>')
    if herbs:
        extra.append('<a href="herbs.html">Herbs</a>')
    extra.append('<a href="about.html">About this data</a>')
    body.append("<p>" + " &middot; ".join(extra) + "</p>")
    (site / "index.html").write_text(page("Medicines: labels and what to take for what", "\n".join(body), home=False))
    return count + 1


COMPARE_BODY = """<div id="app" data-page="compare">
<p>Pick two medicines. Their labels are shown side by side, part by part.</p>
<div class="pick"><label for="pa"><b>First medicine</b></label>
<input id="pa" type="search" autocomplete="off" placeholder="Type a medicine or brand name"><ul id="sa" class="sugg"></ul></div>
<div class="pick"><label for="pb"><b>Second medicine</b></label>
<input id="pb" type="search" autocomplete="off" placeholder="Type a medicine or brand name"><ul id="sb" class="sugg"></ul></div>
<div id="out"></div><div id="frames" hidden></div></div>"""

CHECK_BODY = """<div id="app" data-page="check">
<p class="warn">This shows what the labels of the medicines you pick say about each other, and ingredients
they share. It only finds a warning when one label <b>names</b> the other medicine. It is <b>not a complete
interaction check</b> and not medical advice: labels often warn in general words this page cannot match.
Ask a doctor or pharmacist if you can.</p>
<div class="pick"><label for="pm"><b>Add a medicine</b> (at least 2, at most 6)</label>
<p class="small">You can check up to 6 medicines at once. 6 is the maximum.</p>
<input id="pm" type="search" autocomplete="off" placeholder="Type a medicine or brand name"><ul id="sm" class="sugg"></ul>
<p id="maxnote" class="warn" hidden></p></div>
<ul id="chosen" class="big"></ul>
<div id="out"></div><div id="frames" hidden></div></div>"""

NOSCRIPT = ('<noscript><p class="warn">This page needs JavaScript, which this reader has turned off. Open each '
            "medicine's page instead (search box at the top) and read its warnings.</p></noscript>")
SCRIPTS = '<script src="medlist.js"></script><script src="medtools.js"></script>'
TOOLS_CSS = """<style>.pick{margin:.8em 0}.pick input{font-size:1.1em;width:100%;max-width:30em;padding:.4em;box-sizing:border-box}
.sugg{list-style:none;padding:0;margin:.2em 0;max-width:30em}.sugg button{display:block;width:100%;text-align:left;
font-size:1em;padding:.45em;margin:2px 0;background:#eef4fb;border:1px solid #9bb8d8;border-radius:6px;cursor:pointer}
#chosen button{font-size:.9em;margin-left:.5em}mark{background:#ffe066}
table.cmp{border-collapse:collapse;width:100%;table-layout:fixed}table.cmp th,table.cmp td{border:1px solid #ccc;
vertical-align:top;padding:.4em;text-align:left;overflow-wrap:anywhere}table.cmp tbody th{width:9em;background:#f3f3f3}
table.cmp td p{margin:.3em 0}#frames.side{display:flex;gap:.5em}#frames iframe{display:none}
#frames iframe.show{display:block;flex:1;height:80vh;border:1px solid #ccc}
@media (max-width:700px){table.cmp thead{display:none}table.cmp,table.cmp tbody,table.cmp tr,table.cmp th,table.cmp td{display:block;width:auto}
table.cmp tbody th{width:auto}table.cmp td::before{content:attr(data-med);display:block;font-weight:bold;color:#1b5e9e}
#frames.side{display:block}}</style>"""


def write_tools(site, groups, files):
    """The compare and check pages, their script and the medicine list the pickers use. Returns the
    number of HTML pages written."""
    entries = []
    for key in sorted(groups, key=lambda k: (groups[k]["name"].lower(), k)):
        g = groups[key]
        brands = sorted(g["brands"], key=str.lower)[:LIST_BRANDS]
        entries.append([files[key], drug_title(g), ", ".join(brands)])
    (site / "medlist.js").write_text("window.MEDLIST = " + json.dumps(entries, separators=(",", ":")) + ";\n")
    shutil.copyfile(PAGES_DIR / "medtools.js", site / "medtools.js")
    (site / "compare.html").write_text(page("Compare two medicines", TOOLS_CSS + COMPARE_BODY + NOSCRIPT + SCRIPTS))
    (site / "check.html").write_text(page("Check medicines together", TOOLS_CSS + CHECK_BODY + NOSCRIPT + SCRIPTS))
    return 2


def build_zim(zimwriterfs, site, out, export_date):
    cmd = [zimwriterfs, "--welcome=index.html", "--illustration=illustration.png", "--language=eng",
           f"--title={TITLE}",
           "--description=FDA medicine labels and what to take for common problems",
           "--longDescription=Official FDA label text of over-the-counter and prescription medicines, one page "
           "per ingredient, plus pages by situation with home measures and herbs. Data exported "
           f"{export_date}.",
           "--creator=US FDA (openFDA)", "--publisher=emergency-info", f"--name={ZIM_NAME}",
           "--tags=_category:medicine;emergency-info;fda", str(site), str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0 or not Path(out).is_file():
        raise RuntimeError(f"zimwriterfs failed: {(proc.stderr or proc.stdout).strip()[-800:]}")


def build(zips, extras, out, export_date, zimwriterfs=None, work=None, log=print):
    """Read the openFDA part zips, group the labels and write the ZIM to out. extras: {"conditions",
    "home", "herbs"} paths to the JSON files (or missing). Returns {"medicines", "otc", "pages"}."""
    zimwriterfs = zimwriterfs or shutil.which("zimwriterfs")
    if not zimwriterfs:
        raise RuntimeError("zimwriterfs is not installed (sudo apt install zim-tools)")

    def records():
        for n, z in enumerate(zips, 1):
            log(f"    reading part {n} of {len(zips)}: {Path(z).name}")
            yield from iter_zip(z)

    groups = group_labels(records(), log)
    if not groups:
        raise RuntimeError("no usable labels in the openFDA files")
    data = {k: json.loads(Path(p).read_text()) for k, p in (extras or {}).items() if p}
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        site = Path(tmp) / "site"
        pages = write_site(site, groups, data, export_date)
        log(f"    {pages} pages; packing the ZIM")
        build_zim(zimwriterfs, site, out, export_date)
    return {"medicines": len(groups), "otc": sum(1 for g in groups.values() if g["kind"] == "otc"), "pages": pages}
