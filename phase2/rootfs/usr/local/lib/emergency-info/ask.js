// ask.js: the "Ask a question" page (ask.html, written at boot by build_pages.py).
//
// Stage A and B of docs/ai-assistant.md (DEV A1 2026-12-08: "Build A and B now ... Stop there").
// Nothing here writes an answer: every passage shown is copied word for word from a book on the drive,
// with a link to the page it came from.
//
// A. The question, typed in plain words, is turned into Kiwix searches: everyday words also search for
//    the book words (plainWords in ask-data.json), filler words are dropped (stopWords). kiwix-serve only
//    finds pages holding EVERY word searched for, so a long question would find nothing: the page asks
//    once with all the key words and once per key word, and ranks the pages by how many of the
//    question's words they hold. It then reads the best pages, cuts them into passages of a few
//    sentences and shows the passage that holds most of the question's words, per topic in priority
//    order (Medical, Repair, Food, Wikipedia). A question naming an emergency (ask-data.json
//    emergencies) gets a fixed first-aid card at the top first. A weak match says so.
// B. If the laptop runs the small "meaning" model (emergency-info-embed.service, llama.cpp with
//    bge-small-en-v1.5, nginx /embed/), the passages found in A are sorted again by how close their
//    meaning is to the question. If the model is missing, slow or fails, the A order stays.
//
// Plain JavaScript, no libraries, nothing from the Internet. The pure functions at the top are also
// run by tests/test_ask_page.py under Node (module.exports at the bottom).
(function () {
  "use strict";

  var KIWIX = "/kiwix/";
  var EMBED_URL = "/embed/v1/embeddings";
  var EMBED_TIMEOUT_MS = 20000;   // [GUESS] old laptops: ~10 s for 20 passages; after this the A order stays
  var BGE_QUERY = "Represent this sentence for searching relevant passages: ";   // bge-small-en-v1.5 card
  var MAX_TERMS = 8;              // key words searched one by one
  var HITS_PER_QUERY = 10;        // Kiwix results asked for per search
  var PAGES_PER_TOPIC = 4;        // pages read per topic
  var SHOWN_PER_TOPIC = 3;        // passages shown per topic
  var PASSAGE_WORDS = 80;         // a passage is whole sentences, up to about this many words
  var TOPICS = ["medical", "repair", "food", "wikipedia"];   // maps hold no text (street map has its own search)

  // ---- words -------------------------------------------------------------------------------------

  function normalize(text) {
    return String(text || "").toLowerCase().replace(/[‘’']/g, "").replace(/[^a-z0-9]+/g, " ").trim();
  }

  // A rough English stem, so "burns", "burned" and "burning" count as "burn". Same rule for the question
  // and the passages, so it only has to be consistent, not correct.
  function stem(word) {
    var w = word;
    if (w.length > 4 && /ies$/.test(w)) { return w.slice(0, -3) + "y"; }
    var endings = ["ing", "ed", "es", "s", "ly"];
    for (var i = 0; i < endings.length; i++) {
      var e = endings[i];
      if (w.length - e.length >= 3 && w.slice(-e.length) === e && !/ss$/.test(w) &&
          !(e === "ed" && /eed$/.test(w))) {
        w = w.slice(0, -e.length);
        if (/([b-df-hj-np-tv-z])\1$/.test(w) && !/(ll|ss|zz)$/.test(w)) { w = w.slice(0, -1); }
        return w;
      }
    }
    return w;
  }

  function words(text) {
    var n = normalize(text);
    return n ? n.split(" ") : [];
  }

  function hasPhrase(normText, phrase) {
    var p = normalize(phrase);
    return p !== "" && (" " + normText + " ").indexOf(" " + p + " ") !== -1;
  }

  // The question as searches: {terms: key words, extra: book words from plainWords, query: all terms}.
  function analyze(question, data) {
    var n = normalize(question);
    var stop = {};
    (data.stopWords || []).forEach(function (w) { stop[normalize(w)] = true; });
    var terms = [];
    var seen = {};
    words(n).forEach(function (w) {
      if (stop[w] || w.length < 2 || seen[w]) { return; }
      seen[w] = true;
      terms.push(w);
    });
    var extra = [];
    var plain = data.plainWords || {};
    Object.keys(plain).forEach(function (phrase) {
      if (!hasPhrase(n, phrase)) { return; }
      plain[phrase].forEach(function (book) {
        var b = normalize(book);
        if (b && !seen[b]) { seen[b] = true; extra.push(b); }
      });
    });
    terms = terms.slice(0, MAX_TERMS);
    return { terms: terms, extra: extra.slice(0, MAX_TERMS), query: terms.join(" ") };
  }

  // Emergency cards whose phrase is in the question, in ask-data.json order.
  function emergencies(question, data) {
    var n = normalize(question);
    return (data.emergencies || []).filter(function (card) {
      return (card.phrases || []).some(function (p) { return hasPhrase(n, p); });
    });
  }

  // The words to look for in a passage: each key word and each book word, as stems. A book word of
  // several words ("abdominal pain") counts when all its words are there.
  function wanted(analysis) {
    function group(list, weight) {
      return list.map(function (t) { return { stems: words(t).map(stem), weight: weight, text: t }; });
    }
    return group(analysis.terms, 1).concat(group(analysis.extra, 0.75));
  }

  // How well one passage matches: {score, found: number of key words or their book words present}.
  function scorePassage(text, want) {
    var have = {};
    words(text).forEach(function (w) { have[stem(w)] = true; });
    var score = 0;
    var found = 0;
    want.forEach(function (g) {
      if (g.stems.length && g.stems.every(function (s) { return have[s]; })) {
        score += g.weight;
        found += 1;
      }
    });
    return { score: score, found: found };
  }

  function sentences(text) {
    var clean = String(text || "").replace(/\s+/g, " ").trim();
    if (!clean) { return []; }
    var parts = clean.match(/[^.!?]+(?:[.!?]+["')\]]*\s*|$)/g) || [clean];
    return parts.map(function (s) { return s.trim(); }).filter(Boolean);
  }

  // Cut blocks of text (paragraphs, list items, a PDF page) into passages of whole sentences, up to
  // about PASSAGE_WORDS words. A passage never joins two blocks, so it is always one piece of the page.
  function passages(blocks) {
    var out = [];
    blocks.forEach(function (block) {
      var current = [];
      var count = 0;
      sentences(block).forEach(function (s) {
        var n = s.split(" ").length;
        if (current.length && count + n > PASSAGE_WORDS) {
          out.push(current.join(" "));
          current = [];
          count = 0;
        }
        current.push(s);
        count += n;
      });
      if (current.length) { out.push(current.join(" ")); }
    });
    return out.filter(function (p) { return words(p).length >= 4; });
  }

  // ---- what counts as the page's own text ------------------------------------------------------
  //
  // Wikipedia-style pages (WikiMed, MDWiki, Wikipedia, WikiHow, LibreTexts ...) end with references,
  // notes and links. A reference title is short and full of the article's words ("Treating and caring
  // for burn victims"), so it used to win as the "best passage" and the "Read this page" link jumped to
  // the reference list (DEV, 2026-12-10, MDWiki). These parts are never an answer.

  // Section headings whose whole section is back matter (compared after normalize()).
  var BACK_MATTER = /^(references?|notes?|footnotes?|citations?|sources?|bibliography|external links?|further reading|see also|works cited|cited works|general (and|&) cited references|notes (and|&) references|references (and|&) notes|explanatory notes|literature|other websites)$/;

  // Page parts that are never the article's own text: reference lists, navigation boxes, info boxes
  // (short label rows), the table of contents, "[edit]" links and maintenance notices.
  var NOT_CONTENT = ".references, .reflist, .refbegin, .mw-references-wrap, .navbox, .vertical-navbox, " +
    ".sidebar, .infobox, .catlinks, .toc, #toc, .hatnote, .metadata, .ambox, .mw-editsection, " +
    ".printfooter, nav, footer";

  function isBackMatterHeading(text) {
    return BACK_MATTER.test(normalize(String(text || "").replace(/\[\s*edit\s*\]/gi, "")));
  }

  // A passage that is a reference, not text: journal ids, "Retrieved ...", "Archived from the original",
  // or the "↑" / "^" a reference list starts its lines with.
  function looksLikeCitation(text) {
    var t = String(text || "").trim();
    return /^[↑^]/.test(t) || /\b(doi|pmid|pmc ?\d+|isbn|issn|oclc|s2cid|bibcode)\b/i.test(t) ||
      /\bretrieved (on )?\d|\barchived from the original\b/i.test(t);
  }

  // The text blocks of a page from its parts in page order: [{heading: level (1-6) or 0, text}].
  // A back-matter heading drops everything up to the next heading of the same or a higher level.
  function contentBlocks(parts) {
    var out = [];
    var skipBelow = 0;     // while > 0: inside a back-matter section opened by a heading of this level
    parts.forEach(function (part) {
      var t = String(part.text || "").replace(/\s+/g, " ").trim();
      if (part.heading) {
        if (skipBelow && part.heading > skipBelow) { return; }
        skipBelow = isBackMatterHeading(t) ? part.heading : 0;
        return;
      }
      if (!skipBelow && t) { out.push(t); }
    });
    return out;
  }

  // The text blocks of a parsed HTML page: innermost paragraphs, list items, table cells and quotes,
  // without the parts above. Reference marks like "[12]" stay: the quote must match the page word for
  // word, or the link could not find it.
  function pageBlocks(doc) {
    var parts = [];
    var nodes = doc.querySelectorAll("h1, h2, h3, h4, h5, h6, p, li, dd, td, blockquote, pre");
    Array.prototype.forEach.call(nodes, function (n) {
      if (n.closest(NOT_CONTENT)) { return; }
      var level = /^H[1-6]$/.test(n.tagName.toUpperCase()) ? Number(n.tagName.slice(1)) : 0;
      if (!level && n.querySelector("p, li, pre")) { return; }      // keep the innermost blocks only
      parts.push({ heading: level, text: n.textContent });
    });
    return contentBlocks(parts);
  }

  // The best passage of a page for this question, or null when none holds any wanted word.
  // Passages that look like references are never picked.
  function bestPassage(blocks, want) {
    var best = null;
    passages(blocks).forEach(function (p, index) {
      if (looksLikeCitation(p)) { return; }
      var s = scorePassage(p, want);
      if (!s.found) { return; }
      if (!best || s.score > best.score || (s.score === best.score && p.length < best.text.length)) {
        best = { text: p, score: s.score, found: s.found, index: index };
      }
    });
    return best;
  }

  // Is the best match good enough to show as an answer? At least half of the key words (or a book word
  // standing for them) must be in one passage.
  function strongEnough(best, analysis) {
    if (!best) { return false; }
    var need = Math.max(1, Math.ceil(analysis.terms.length / 2));
    return best.found >= Math.min(need, analysis.terms.length + analysis.extra.length);
  }

  // A link that also asks the browser to scroll to and mark the passage (a "text fragment", which
  // Firefox and Chrome understand; other browsers just open the page). The browser must find the start
  // and end words exactly as they stand on the page, so they are taken from inside one sentence each:
  // passages() puts a space between sentences ("two days. [41]") where the page may have none
  // ("two days.[41]"), and then the browser found nothing and opened the page at the top.
  function fragmentLink(url, passage) {
    function isMark(t) { return /^\[[^\]]{0,8}\][.,;:]?$/.test(t); }   // a reference mark: [41] [a] [note 2]
    function tokens(sentence) {
      var t = sentence.split(" ").filter(Boolean);
      while (t.length && isMark(t[0])) { t.shift(); }
      while (t.length && isMark(t[t.length - 1])) { t.pop(); }
      return t;
    }
    var sents = sentences(passage).filter(function (x) { return tokens(x).length; });   // "[41]" alone goes
    if (!sents.length) { return url; }
    var first = tokens(sents[0]);
    var cut = first.findIndex(isMark);
    var start = first.slice(0, Math.min(5, cut === -1 ? first.length : cut));
    if (!start.length || words(passage).length < 2) { return url; }
    function enc(s) { return encodeURIComponent(s).replace(/-/g, "%2D").replace(/,/g, "%2C").replace(/&/g, "%26"); }
    var directive = enc(start.join(" "));
    var total = sents.join(" ").split(" ").length;
    if (total > 8) {
      var last = tokens(sents[sents.length - 1]);
      var lastMark = -1;
      last.forEach(function (t, i) { if (isMark(t)) { lastMark = i; } });
      var end = last.slice(Math.max(lastMark + 1, last.length - 3));
      if (sents.length === 1 && last.length - end.length < start.length) { end = []; }   // would overlap the start
      if (end.length) { directive += "," + enc(end.join(" ")); }
    }
    return url.split("#")[0] + "#:~:text=" + directive;
  }

  function cosine(a, b) {
    var dot = 0;
    var na = 0;
    var nb = 0;
    for (var i = 0; i < a.length && i < b.length; i++) {
      dot += a[i] * b[i];
      na += a[i] * a[i];
      nb += b[i] * b[i];
    }
    return na && nb ? dot / Math.sqrt(na * nb) : 0;
  }

  // Order passages by meaning: vectors[0] is the question, vectors[i + 1] passage i. Returns new order
  // (indexes). Ties keep the keyword order.
  function meaningOrder(vectors, count) {
    var q = vectors[0];
    var idx = [];
    for (var i = 0; i < count; i++) { idx.push(i); }
    var sim = idx.map(function (i) { return cosine(q, vectors[i + 1] || []); });
    return idx.sort(function (a, b) { return (sim[b] - sim[a]) || (a - b); });
  }

  var api = {
    normalize: normalize, stem: stem, analyze: analyze, emergencies: emergencies, wanted: wanted,
    scorePassage: scorePassage, sentences: sentences, passages: passages, bestPassage: bestPassage,
    strongEnough: strongEnough, fragmentLink: fragmentLink, cosine: cosine, meaningOrder: meaningOrder,
    isBackMatterHeading: isBackMatterHeading, looksLikeCitation: looksLikeCitation,
    contentBlocks: contentBlocks, pageBlocks: pageBlocks
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (typeof document === "undefined") { return; }

  // ---- page --------------------------------------------------------------------------------------

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) { Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); }); }
    if (text !== undefined && text !== null) { node.textContent = text; }
    return node;
  }

  function searchUrl(books, pattern, format, count) {
    var parts = ["pattern=" + encodeURIComponent(pattern)];
    books.forEach(function (b) { parts.push("books.name=" + encodeURIComponent(b.name)); });
    if (format) { parts.push("format=" + format); }
    if (count) { parts.push("pageLength=" + count); }
    return KIWIX + "search?" + parts.join("&");
  }

  // One Kiwix search; resolves to [{title, link, book}] ([] on any failure).
  function kiwixSearch(books, pattern) {
    if (!pattern || !books.length) { return Promise.resolve([]); }
    return fetch(searchUrl(books, pattern, "xml", HITS_PER_QUERY)).then(function (resp) {
      return resp.ok ? resp.text() : "";
    }).then(function (text) {
      if (!text) { return []; }
      var doc = new DOMParser().parseFromString(text, "application/xml");
      if (doc.getElementsByTagName("parsererror").length) { return []; }
      return Array.prototype.map.call(doc.getElementsByTagName("item"), function (item) {
        function child(name) {
          var n = item.getElementsByTagName(name)[0];
          return n ? n.textContent.trim() : "";
        }
        var bookNode = item.getElementsByTagName("book")[0];
        var bookTitle = bookNode && bookNode.getElementsByTagName("title")[0];
        return { title: child("title"), link: child("link"), book: bookTitle ? bookTitle.textContent.trim() : "" };
      });
    }).catch(function () { return []; });
  }

  // Search one group of same-language books with the whole question and each key word; pages found by
  // more searches come first (a stand-in for "OR" search, which kiwix-serve does not have).
  function findPages(books, analysis) {
    var queries = [];
    if (analysis.terms.length > 1) { queries.push({ q: analysis.query, bonus: 2 }); }
    analysis.terms.concat(analysis.extra).forEach(function (t) { queries.push({ q: t, bonus: 0 }); });
    return Promise.all(queries.map(function (q) {
      return kiwixSearch(books, q.q).then(function (hits) { return { q: q, hits: hits }; });
    })).then(function (answers) {
      var pages = {};
      var order = [];
      answers.forEach(function (a) {
        a.hits.forEach(function (hit, rank) {
          // Skip a book's front page (its title is the book's title): it lists articles, it is no answer.
          if (!hit.link || (hit.book && hit.title === hit.book)) { return; }
          var p = pages[hit.link];
          if (!p) { p = pages[hit.link] = { hit: hit, votes: 0, rank: rank }; order.push(hit.link); }
          p.votes += 1 + a.q.bonus;
          p.rank = Math.min(p.rank, rank);
        });
      });
      return order.map(function (k) { return pages[k]; })
        .sort(function (a, b) { return (b.votes - a.votes) || (a.rank - b.rank); });
    });
  }

  // The text blocks of a page, and for a PDF text page the link to the PDF at that page.
  function readPage(link, pdfText) {
    return fetch(link).then(function (resp) { return resp.ok ? resp.text() : ""; }).then(function (text) {
      var doc = new DOMParser().parseFromString(text, "text/html");
      var pdf = null;
      if (pdfText) {
        var a = doc.querySelector('a[href^="/files/"]');
        if (a) { pdf = { href: a.getAttribute("href"), label: a.textContent.trim() || "Open the PDF" }; }
        var where = doc.querySelector("p.where");
        if (where) { where.remove(); }
      }
      var blocks = pageBlocks(doc);
      if (!blocks.length && doc.body && !doc.querySelector("h1, h2, h3, p, li")) {
        blocks.push(doc.body.textContent);       // a page with no structure at all: its whole text
      }
      return { blocks: blocks, pdf: pdf };
    }).catch(function () { return { blocks: [], pdf: null }; });
  }

  function byLanguage(books) {
    var groups = {};
    var order = [];
    books.forEach(function (b) {
      var lang = b.lang || "";
      if (!groups[lang]) { groups[lang] = []; order.push(lang); }
      groups[lang].push(b);
    });
    order.sort(function (a, b) { return (b === "eng") - (a === "eng"); });
    return order.map(function (l) { return groups[l]; });
  }

  // Everything one topic gives: [{title, link, book, pdf, passage}] best first.
  function answerTopic(topic, analysis, want) {
    var groups = byLanguage(topic.books);
    return Promise.all(groups.map(function (g) { return findPages(g, analysis); })).then(function (lists) {
      var pages = [].concat.apply([], lists)
        .sort(function (a, b) { return (b.votes - a.votes) || (a.rank - b.rank); })
        .slice(0, PAGES_PER_TOPIC);
      return Promise.all(pages.map(function (p) {
        var pdfText = topic.books.some(function (b) {
          return b.pdfText && p.hit.link.indexOf("/" + b.name + "/") !== -1;
        });
        return readPage(p.hit.link, pdfText).then(function (page) {
          var best = bestPassage(page.blocks, want);
          return best ? { title: p.hit.title, link: p.hit.link, book: p.hit.book, pdf: page.pdf,
                          passage: best, votes: p.votes } : null;
        });
      }));
    }).then(function (found) {
      return found.filter(Boolean).sort(function (a, b) {
        return (b.passage.score - a.passage.score) || (b.votes - a.votes);
      });
    });
  }

  function emergencyCard(card, data) {
    var box = el("section", { "class": "emergency", id: "e-" + card.id });
    box.appendChild(el("h2", null, card.title));
    var ol = el("ol");
    (card.steps || []).forEach(function (s) { ol.appendChild(el("li", null, s)); });
    box.appendChild(ol);
    var more = el("p", { "class": "read" });
    if (card.search) {
      more.appendChild(el("a", { href: "/ask.html?q=" + encodeURIComponent(card.search) },
        "Read about " + card.search + " in the books"));
    }
    (data.medicalStart || []).slice(0, 2).forEach(function (s) {
      more.appendChild(document.createTextNode(" · "));
      more.appendChild(el("a", { href: s.url }, s.label));
    });
    box.appendChild(more);
    return box;
  }

  function passageItem(r) {
    var li = el("li", { "class": "answer" });
    li.appendChild(el("blockquote", null, r.passage.text));
    var src = el("p", { "class": "source" });
    src.appendChild(el("a", { href: fragmentLink(r.link, r.passage.text) }, "Read this page: " + (r.title || r.link)));
    if (r.book) { src.appendChild(el("span", { "class": "book" }, r.book)); }
    if (r.pdf) { src.appendChild(el("a", { href: r.pdf.href, "class": "pdf" }, r.pdf.label)); }
    li.appendChild(src);
    return li;
  }

  function showTopic(section, topic, results) {
    section.innerHTML = "";
    if (!results.length) { section.hidden = true; return; }
    section.hidden = false;
    section.appendChild(el("h2", { "class": "part" }, topic.title));
    var ul = el("ul", { "class": "answers" });
    results.slice(0, SHOWN_PER_TOPIC).forEach(function (r) { ul.appendChild(passageItem(r)); });
    section.appendChild(ul);
  }

  // Stage B: sort the shown passages again by meaning, when the laptop runs the model.
  function embed(texts) {
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) { ctrl.abort(); } }, EMBED_TIMEOUT_MS);
    return fetch(EMBED_URL, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ input: texts, model: "bge-small-en-v1.5" }),
      signal: ctrl ? ctrl.signal : undefined
    }).then(function (resp) {
      if (!resp.ok) { throw new Error("HTTP " + resp.status); }
      return resp.json();
    }).then(function (json) {
      clearTimeout(timer);
      var rows = (json && json.data) || [];
      if (rows.length !== texts.length) { throw new Error("wrong number of vectors"); }
      return rows.slice().sort(function (a, b) { return a.index - b.index; }).map(function (r) { return r.embedding; });
    }, function (err) { clearTimeout(timer); throw err; });
  }

  function sortByMeaning(question, perTopic, note) {
    var all = [];
    perTopic.forEach(function (t) { t.results.forEach(function (r) { all.push(r); }); });
    if (all.length < 2) { return Promise.resolve(false); }
    note.textContent = "Sorting the answers by meaning…";
    note.hidden = false;
    return embed([BGE_QUERY + question].concat(all.map(function (r) { return r.passage.text; })))
      .then(function (vectors) {
        perTopic.forEach(function (t) {
          var sub = [vectors[0]].concat(t.results.map(function (r) { return vectors[1 + all.indexOf(r)]; }));
          var order = meaningOrder(sub, t.results.length);
          t.results = order.map(function (i) { return t.results[i]; });
          showTopic(t.section, t.topic, t.results);
        });
        note.textContent = "Answers sorted by meaning.";
        return true;
      }).catch(function () {
        note.hidden = true;     // no model on this laptop, or too slow: the keyword order stays
        return false;
      });
  }

  function run() {
    var data = JSON.parse(document.getElementById("ask-data").textContent);
    var params = new URLSearchParams(window.location.search);
    var question = (params.get("q") || "").trim();
    var box = document.getElementById("q");
    if (box) { box.value = question; }
    if (!question) { return; }
    document.title = question + " - Ask";
    var top = document.getElementById("emergency");
    emergencies(question, data).forEach(function (card) { top.appendChild(emergencyCard(card, data)); });

    var out = document.getElementById("answers");
    var status = document.getElementById("status");
    var note = document.getElementById("meaning");
    var analysis = analyze(question, data);
    if (!analysis.terms.length && !analysis.extra.length) {
      status.textContent = "Please type a few more words, for example: how do I treat a burn?";
      return;
    }
    var want = wanted(analysis);
    var topics = data.topics.filter(function (t) { return TOPICS.indexOf(t.key) !== -1 && t.books.length; });
    if (!topics.length) {
      status.textContent = "There are no books to look in on this drive.";
      return;
    }
    status.textContent = "Looking in the books…";
    var perTopic = topics.map(function (topic) {
      var section = el("section", { id: "a-" + topic.key, hidden: "" });
      out.appendChild(section);
      return { topic: topic, section: section, results: [] };
    });
    Promise.all(perTopic.map(function (t) {
      return answerTopic(t.topic, analysis, want).then(function (results) {
        t.results = results;
        showTopic(t.section, t.topic, results);
      });
    })).then(function () {
      var best = null;
      perTopic.forEach(function (t) {
        t.results.forEach(function (r) { if (!best || r.passage.found > best.found) { best = r.passage; } });
      });
      var searchLink = el("a", { href: "/search.html?q=" + encodeURIComponent(analysis.query || question) },
        "See every page that matches (search)");
      status.innerHTML = "";
      if (!best) {
        status.appendChild(el("strong", null, "I could not find this in the books on this drive. "));
        status.appendChild(document.createTextNode("Try other words, or open the Medical help page. "));
      } else if (!strongEnough(best, analysis)) {
        status.appendChild(el("strong", null, "I could not find a clear answer. "));
        status.appendChild(document.createTextNode("These pages hold some of your words; read them carefully. "));
      }
      status.appendChild(searchLink);
      return sortByMeaning(question, perTopic.filter(function (t) { return t.results.length; }), note);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", run);
  } else {
    run();
  }
}());
