/* Compare two medicine labels, and check two or more labels against each other, inside the medicine
 * labels ZIM (content/drug_reference.py copies this file in). Works offline in the Kiwix readers and on
 * the laptop/phones through kiwix-serve.
 *
 * How: each medicine page carries its label in <section data-field="..."> blocks and a hidden
 * <div id="med" data-name data-kind data-terms data-classes>. This script loads the chosen pages in hidden
 * same-origin iframes and reads them (no fetch(), so it also works on the Kiwix readers' own zim:// style
 * addresses [GUESS: untested on the real readers]). If a page cannot be read, the pages are shown side by side
 * instead.
 *
 * The interaction check only finds sentences where one label NAMES the other medicine (its ingredients, or
 * its FDA drug class). It invents nothing; it is not a complete check and not medical advice.
 * Plain script (no modules); the pure functions are exported for Node tests (tests/test_drug_reference.py).
 */
(function (root) {
  "use strict";

  // Label parts that warn about other medicines (OTC labels: the "Drug Facts" warnings; Rx: interactions).
  var INTERACTION_FIELDS = ["boxed_warning", "drug_interactions", "contraindications", "warnings_and_cautions",
    "warnings", "do_not_use", "ask_doctor", "ask_doctor_or_pharmacist", "when_using", "stop_use"];
  // Short names labels use for some FDA drug classes (data-classes holds the FDA's names). DEV confirmed the
  // list 2026-12-09 (A1): NSAID, MAOI, SSRI, ACE inhibitor, blood thinner/anticoagulant, sedative, opioid/narcotic.
  var CLASS_WORDS = {
    "nonsteroidal anti-inflammatory drug": ["NSAID"],
    "monoamine oxidase inhibitor": ["MAOI", "MAO inhibitor"],
    "serotonin reuptake inhibitor": ["SSRI"],
    "selective serotonin reuptake inhibitor": ["SSRI"],
    "angiotensin converting enzyme inhibitor": ["ACE inhibitor"],
    "anticoagulant": ["blood thinner", "blood thinning", "anticoagulation"],
    "vitamin k antagonist": ["anticoagulant", "blood thinner", "blood thinning", "anticoagulation"],
    "benzodiazepine": ["sedative", "tranquilizer"],
    "opioid agonist": ["opioid", "narcotic"]
  };
  // Rows of the side-by-side table. OTC and prescription labels name their parts differently, so parts that
  // say the same kind of thing share a row. DEV confirmed the grouping 2026-12-09 (A2).
  var TOPICS = [
    ["Most serious warning", ["boxed_warning"]],
    ["Active ingredient", ["active_ingredient"]],
    ["What it is for", ["purpose", "indications_and_usage"]],
    ["Do not use", ["do_not_use", "contraindications"]],
    ["Warnings", ["warnings", "warnings_and_cautions", "when_using"]],
    ["Ask a doctor first, other medicines", ["ask_doctor", "ask_doctor_or_pharmacist", "drug_interactions"]],
    ["Side effects, when to stop", ["stop_use", "adverse_reactions"]],
    ["Pregnancy, breast-feeding", ["pregnancy_or_breast_feeding", "pregnancy"]],
    ["Children, older adults", ["keep_out_of_reach_of_children", "pediatric_use", "geriatric_use"]],
    ["Dose", ["dosage_and_administration", "dosage_forms_and_strengths"]],
    ["Overdose", ["overdosage"]],
    ["Other information", ["information_for_patients", "storage_and_handling", "how_supplied", "inactive_ingredient"]]
  ];
  var MAX_MEDS = 6;   // DEV 2026-12-09 (A3): 6 is enough; the page says so when the list is full.
  var MAX_SUGGEST = 15;

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function splitList(s) {
    return String(s || "").split("|").map(function (x) { return x.trim(); }).filter(Boolean);
  }

  // "a=otc-x.html&b=rx-y.html" or "m=a.html,b.html" (after the #) -> {a: "...", ...}
  function parseHash(hash) {
    var out = {};
    String(hash || "").replace(/^#/, "").split("&").forEach(function (kv) {
      var i = kv.indexOf("=");
      if (i > 0) {
        try { out[kv.slice(0, i)] = decodeURIComponent(kv.slice(i + 1)); } catch (e) { /* bad escape: skip */ }
      }
    });
    return out;
  }

  // Medicines whose name or brands contain every typed word; names starting with it first.
  // list: [[file, title, brands], ...] from medlist.js
  function suggest(query, list, limit) {
    var words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    var q = words.join(" ");
    var hits = [];
    for (var i = 0; i < list.length; i++) {
      var title = list[i][1].toLowerCase(), brands = (list[i][2] || "").toLowerCase();
      var hay = title + " " + brands;
      var ok = true;
      for (var w = 0; w < words.length; w++) {
        if (hay.indexOf(words[w]) < 0) { ok = false; break; }
      }
      if (!ok) continue;
      var rank = title.indexOf(q) === 0 ? 0 : (brands.indexOf(q) === 0 || brands.indexOf(", " + q) >= 0 ? 1 : 2);
      hits.push([rank, title.length, list[i]]);
    }
    hits.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1] || (a[2][1] < b[2][1] ? -1 : 1); });
    return hits.slice(0, limit || MAX_SUGGEST).map(function (h) { return h[2]; });
  }

  // A pattern for a name in label text: whole words, any case, plural allowed, "-" or " " alike.
  function termPattern(term) {
    var parts = String(term).trim().split(/[\s\-]+/).filter(Boolean).map(function (p) {
      return p.replace(/[.*+?^${}()|[\]\\\/]/g, "\\$&");
    });
    if (!parts.length) return null;
    return new RegExp("(^|[^A-Za-z0-9])(" + parts.join("[\\s\\-]+") + "(?:s|es)?)(?![A-Za-z0-9])", "i");
  }

  // Every way a label may name this medicine: its ingredient names and its FDA classes (+ short names).
  function namesFor(med) {
    var names = med.terms.slice();
    med.classes.forEach(function (c) {
      names.push(c);
      (CLASS_WORDS[c.toLowerCase()] || []).forEach(function (w) { names.push(w); });
    });
    var seen = {}, out = [];
    names.forEach(function (n) {
      var k = n.toLowerCase();
      if (k.length >= 3 && !seen[k]) { seen[k] = 1; out.push(n); }
    });
    return out;
  }

  function sentences(text) {
    // OTC "Drug Facts" text often starts sentences in lower case ("...acetaminophen. if you are taking"), so
    // any ". " ends a sentence, except after a few short words. (No look-behind: older phones lack it.)
    return String(text).replace(/([.;!?])\s+/g, function (m, p, off, str) {
      return /(?:\be\.g|\bi\.e|\bvs|\bdr|\bapprox|\bno|\bst)\.$/i.test(str.slice(Math.max(0, off - 7), off + 1)) ? m : p + "\n";
    }).split(/\n+|\s*•\s*/)
      .map(function (s) { return s.replace(/\s+/g, " ").trim(); }).filter(function (s) { return s.length > 2; });
  }

  // Sentences in a's warning parts that name b. -> [{heading, sentence, name}]
  function mentions(a, b) {
    var pats = namesFor(b).map(function (n) { return [n, termPattern(n)]; }).filter(function (p) { return p[1]; });
    var out = [], seen = {};
    a.sections.forEach(function (sec) {
      if (INTERACTION_FIELDS.indexOf(sec.field) < 0) return;
      sentences(sec.text).forEach(function (s) {
        for (var i = 0; i < pats.length; i++) {
          var m = pats[i][1].exec(s);
          if (m) {
            if (!seen[s]) { seen[s] = 1; out.push({ heading: sec.heading, sentence: s, name: m[2] }); }
            break;
          }
        }
      });
    });
    return out;
  }

  // Ingredients found in both medicines (taking both can add up to too much of it).
  function shared(a, b) {
    var bi = {};
    b.ingredients.forEach(function (x) { bi[x.toLowerCase()] = 1; });
    return a.ingredients.filter(function (x) { return bi[x.toLowerCase()]; });
  }

  // Every pair of the chosen medicines. -> [{a, b, shared, aNamesB, bNamesA}]
  function checkAll(meds) {
    var out = [];
    for (var i = 0; i < meds.length; i++) {
      for (var j = i + 1; j < meds.length; j++) {
        out.push({ a: meds[i], b: meds[j], shared: shared(meds[i], meds[j]),
          aNamesB: mentions(meds[i], meds[j]), bNamesA: mentions(meds[j], meds[i]) });
      }
    }
    return out;
  }

  // Rows for the side-by-side table: [{heading, a: [sections], b: [sections]}], topics either label has.
  // A part not in TOPICS gets a row of its own at the end.
  function compareRows(a, b) {
    var rows = TOPICS.map(function (t) { return { heading: t[0], fields: t[1], a: [], b: [] }; });
    function place(med, side) {
      med.sections.forEach(function (s) {
        for (var i = 0; i < rows.length; i++) {
          if (rows[i].fields.indexOf(s.field) >= 0) { rows[i][side].push(s); return; }
        }
        rows.push({ heading: s.heading, fields: [s.field], a: [], b: [] });
        rows[rows.length - 1][side].push(s);
      });
    }
    place(a, "a");
    place(b, "b");
    return rows.filter(function (r) { return r.a.length || r.b.length; }).map(function (r) {
      r.a.sort(function (x, y) { return r.fields.indexOf(x.field) - r.fields.indexOf(y.field); });
      r.b.sort(function (x, y) { return r.fields.indexOf(x.field) - r.fields.indexOf(y.field); });
      return { heading: r.heading, a: r.a, b: r.b };
    });
  }

  // One table cell: each part with its own label heading (small), so nothing is renamed.
  function cellHtml(parts) {
    if (!parts.length) return '<span class="small">Not on this label.</span>';
    return parts.map(function (s) { return '<p class="small"><b>' + esc(s.heading) + "</b></p>" + s.html; }).join("");
  }

  function highlight(sentence, name) {
    var e = esc(sentence), n = esc(name);
    var i = e.toLowerCase().indexOf(n.toLowerCase());
    return i < 0 ? e : e.slice(0, i) + "<mark>" + e.slice(i, i + n.length) + "</mark>" + e.slice(i + n.length);
  }

  // ----------------------------------------------------------------------------------------------
  // Reading a medicine page (browser only)

  function readMed(doc, file) {
    var info = doc && doc.getElementById("med");
    if (!info) return null;
    var sections = [];
    var list = doc.querySelectorAll("section[data-field]");
    for (var i = 0; i < list.length; i++) {
      var h = list[i].querySelector("h2"), body = list[i].querySelector("div");
      sections.push({ field: list[i].getAttribute("data-field"), heading: h ? h.textContent : "",
        html: body ? body.innerHTML : "", text: body ? body.innerText || body.textContent : "" });
    }
    return { file: file, title: doc.title, name: info.getAttribute("data-name"), kind: info.getAttribute("data-kind"),
      ingredients: splitList(info.getAttribute("data-ingredients")), terms: splitList(info.getAttribute("data-terms")),
      classes: splitList(info.getAttribute("data-classes")), sections: sections };
  }

  var cache = {};
  function loadMed(file, frames, done) {
    if (cache[file]) { done(cache[file]); return; }
    var f = document.createElement("iframe");
    f.setAttribute("title", file);
    f.onload = function () {
      var med = null;
      try { med = readMed(f.contentDocument, file); } catch (e) { med = null; }
      if (med) cache[file] = med;
      done(med, f);
    };
    f.src = file;
    frames.appendChild(f);
  }

  function picker(input, box, onPick) {
    var list = root.MEDLIST || [];
    function show() {
      var hits = suggest(input.value, list);
      box.innerHTML = hits.map(function (m, i) {
        return '<li><button type="button" data-i="' + i + '">' + esc(m[1]) +
          (m[2] ? ' <span class="small">' + esc(m[2]) + "</span>" : "") + "</button></li>";
      }).join("") || (input.value.trim() ? '<li class="small">No medicine with that name.</li>' : "");
      Array.prototype.forEach.call(box.querySelectorAll("button"), function (b) {
        b.onclick = function () { var m = hits[+b.getAttribute("data-i")]; box.innerHTML = ""; onPick(m); };
      });
    }
    input.addEventListener("input", show);
    return function (file) {             // pick by file name (from the page address)
      for (var i = 0; i < list.length; i++) if (list[i][0] === file) { onPick(list[i]); return; }
    };
  }

  function titleOf(file) {
    var list = root.MEDLIST || [];
    for (var i = 0; i < list.length; i++) if (list[i][0] === file) return list[i][1];
    return file;
  }

  // ----------------------------------------------------------------------------------------------
  // Compare page

  function comparePage(app) {
    var chosen = { a: null, b: null };
    var out = document.getElementById("out"), frames = document.getElementById("frames");
    function render() {
      if (!chosen.a || !chosen.b) { out.innerHTML = ""; return; }
      out.innerHTML = "<p>Reading the two labels...</p>";
      frames.innerHTML = "";
      loadMed(chosen.a, frames, function (a, fa) {
        loadMed(chosen.b, frames, function (b, fb) {
          if (!a || !b) {               // could not read a page: show both pages side by side
            frames.hidden = false;
            frames.className = "side";
            out.innerHTML = "";
            [fa, fb].forEach(function (f) { if (f) f.className = "show"; });
            return;
          }
          var rows = compareRows(a, b);
          var h = '<table class="cmp"><thead><tr><th></th><th><a href="' + esc(a.file) + '">' + esc(a.title) +
            '</a></th><th><a href="' + esc(b.file) + '">' + esc(b.title) + "</a></th></tr></thead><tbody>";
          rows.forEach(function (r) {
            h += '<tr><th scope="row">' + esc(r.heading) + "</th>" +
              '<td data-med="' + esc(a.title) + '">' + cellHtml(r.a) + "</td>" +
              '<td data-med="' + esc(b.title) + '">' + cellHtml(r.b) + "</td></tr>";
          });
          h += "</tbody></table>";
          var both = shared(a, b);
          var pre = both.length ? '<p class="warn">Both contain <b>' + esc(both.join(", ").toLowerCase()) +
            "</b>. Do not take both unless a doctor says so: together they can add up to more than the label's dose.</p>" : "";
          out.innerHTML = pre + '<p><a href="check.html#m=' + encodeURIComponent(a.file + "," + b.file) +
            '">Check these two together</a></p>' + h;
        });
      });
    }
    var pickA = picker(document.getElementById("pa"), document.getElementById("sa"), function (m) {
      chosen.a = m[0]; document.getElementById("pa").value = m[1]; render();
    });
    var pickB = picker(document.getElementById("pb"), document.getElementById("sb"), function (m) {
      chosen.b = m[0]; document.getElementById("pb").value = m[1]; render();
    });
    var h = parseHash(location.hash);
    if (h.a) pickA(h.a);
    if (h.b) pickB(h.b);
  }

  // ----------------------------------------------------------------------------------------------
  // Check page

  // The notice under the picker once the list is full (DEV 2026-12-09, A3). `skipped`: medicines that did not fit
  // (from a link that named more than MAX_MEDS).
  function limitNote(count, skipped) {
    if (count < MAX_MEDS) return "";
    return MAX_MEDS + " medicines is the maximum for one check." +
      (skipped ? " " + skipped + " more did not fit." : "") + " Remove one to add another.";
  }

  function checkPage(app) {
    var chosen = [], skipped = 0;
    var note = document.getElementById("maxnote");
    var list = document.getElementById("chosen"), out = document.getElementById("out"),
      frames = document.getElementById("frames"), input = document.getElementById("pm");
    function drawList() {
      list.innerHTML = chosen.map(function (f, i) {
        return '<li>' + esc(titleOf(f)) + ' <button type="button" data-i="' + i + '">Remove</button></li>';
      }).join("");
      Array.prototype.forEach.call(list.querySelectorAll("button"), function (b) {
        b.onclick = function () { chosen.splice(+b.getAttribute("data-i"), 1); skipped = 0; drawList(); run(); };
      });
      input.disabled = chosen.length >= MAX_MEDS;
      input.placeholder = chosen.length >= MAX_MEDS ? "At most " + MAX_MEDS + " medicines" : "Type a medicine or brand name";
      note.textContent = limitNote(chosen.length, skipped);
      note.hidden = !note.textContent;
    }
    function run() {
      if (chosen.length < 2) {
        out.innerHTML = chosen.length ? "<p>Add at least one more medicine.</p>" : "";
        return;
      }
      out.innerHTML = "<p>Reading the labels...</p>";
      var meds = [], failed = [];
      var todo = chosen.slice();
      (function next() {
        if (!todo.length) { draw(meds, failed); return; }
        var f = todo.shift();
        loadMed(f, frames, function (m) { if (m) meds.push(m); else failed.push(f); next(); });
      })();
    }
    function draw(meds, failed) {
      var h = "";
      if (failed.length) {
        h += '<p class="warn">Could not read: ' + esc(failed.map(titleOf).join(", ")) +
          ". Open those pages and read their warnings yourself.</p>";
      }
      var found = 0;
      checkAll(meds).forEach(function (p) {
        h += '<div class="box"><h2>' + esc(p.a.title) + " + " + esc(p.b.title) + "</h2>";
        if (p.shared.length) {
          found++;
          h += '<p class="warn">Both contain <b>' + esc(p.shared.join(", ").toLowerCase()) +
            "</b>. Do not take both unless a doctor says so: together they can add up to more than the label's dose.</p>";
        }
        [[p.a, p.b, p.aNamesB], [p.b, p.a, p.bNamesA]].forEach(function (t) {
          if (!t[2].length) return;
          found++;
          h += "<p>The label of <b>" + esc(t[0].title) + "</b> mentions <b>" + esc(t[1].title) + "</b>:</p><ul>" +
            t[2].map(function (m) {
              return '<li><span class="small">' + esc(m.heading) + ":</span> " + highlight(m.sentence, m.name) + "</li>";
            }).join("") + "</ul>";
        });
        if (!p.shared.length && !p.aNamesB.length && !p.bNamesA.length) {
          h += "<p>Neither label names the other medicine. <b>That does not mean they are safe together</b>: " +
            "labels often warn in general words (\"a prescription drug for diabetes\") that this check cannot match. " +
            'Read the warnings on both: <a href="' + esc(p.a.file) + '">' + esc(p.a.title) + '</a>, <a href="' +
            esc(p.b.file) + '">' + esc(p.b.title) + "</a>.</p>";
        }
        h += "</div>";
      });
      out.innerHTML = '<p class="warn">' + (found ? "Found " + found + " warning" + (found > 1 ? "s" : "") +
        " below." : "No warnings found.") + " This only finds sentences where one label names the other medicine. " +
        "It is not a complete interaction check and not medical advice. Ask a doctor or pharmacist if you can.</p>" + h;
    }
    var pick = picker(input, document.getElementById("sm"), function (m) {
      if (chosen.indexOf(m[0]) < 0) {
        if (chosen.length < MAX_MEDS) chosen.push(m[0]); else skipped++;
      }
      input.value = "";
      drawList();
      run();
    });
    splitList(String(parseHash(location.hash).m || "").replace(/,/g, "|")).forEach(pick);
    drawList();
  }

  var api = { INTERACTION_FIELDS: INTERACTION_FIELDS, CLASS_WORDS: CLASS_WORDS, TOPICS: TOPICS, MAX_MEDS: MAX_MEDS, limitNote: limitNote, cellHtml: cellHtml, parseHash: parseHash, suggest: suggest,
    termPattern: termPattern, namesFor: namesFor, sentences: sentences, mentions: mentions, shared: shared,
    checkAll: checkAll, compareRows: compareRows, highlight: highlight, esc: esc };
  root.MedTools = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  if (typeof document !== "undefined") {
    var start = function () {
      var app = document.getElementById("app");
      if (!app) return;
      var which = app.getAttribute("data-page");
      if (which === "compare") comparePage(app);
      else if (which === "check") checkPage(app);
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
  }
})(typeof window !== "undefined" ? window : globalThis);
