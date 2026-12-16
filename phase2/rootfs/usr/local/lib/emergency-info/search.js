// search.js: the whole-drive search results page (search.html, written at boot by build_pages.py).
//
// Asks kiwix-serve (behind nginx at /kiwix/) once per topic and shows the results grouped in priority
// order: Medical, Maps, Repair, Food, then Wikipedia (docs/search-recommendation.md, approved by DEV
// 2026-12-04). The books of each topic, including the "PDF text" ZIMs from `stage.py index`, come from
// the JSON block with id "books" that build_pages.py writes into the page. Plain JavaScript, no
// libraries, nothing from the Internet.
//
// kiwix-serve refuses one search over books of different languages, so each topic sends one request per
// language (all English today; the TED ZIMs are multilingual). If a request fails, each book of it is
// asked on its own, so one book without a search index does not hide the others.
(function () {
  "use strict";

  var PER_TOPIC = 5;          // results shown per topic; "More results" opens Kiwix's own result pages
  var ASK_FOR = PER_TOPIC * 3; // asked per request, so enough are left after tidy() drops some
  var KIWIX = "/kiwix/";

  // Tidier results (DEV 2026-12-16, VM check "tourniquet"): no disambiguation or category pages (Wikipedia's
  // 2026 books have "Category:..." and "_categories_partials..." pages), and pages about a band, film, song and
  // the like after the rest. Book names: ours (from build_pages.py) instead of Kiwix's ("wikiHow" without its
  // slogan).
  var SKIP = /\(disambiguation\)$|^Category:|^_categories_partials/i;
  var OFFTOPIC = new RegExp("\\((?:[^()]*\\s)?(band|album|song|single|EP|film|movie|TV series|television series|" +
    "miniseries|novel|video game|musician|rapper|singer|soundtrack|opera|comics|manga|character|magazine|" +
    "newspaper|surname|given name)\\)$", "i");
  function tidy(items, names) {
    var keep = [], late = [];
    items.forEach(function (item) {
      if (SKIP.test(item.title || "")) { return; }
      if (names && item.book && names[item.book]) { item.book = names[item.book]; }
      (OFFTOPIC.test(item.title || "") ? late : keep).push(item);
    });
    return keep.concat(late);
  }

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    }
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

  // One request; resolves to {total, items: [{title, link, snippet, book}]}.
  function ask(books, pattern) {
    return fetch(searchUrl(books, pattern, "xml", ASK_FOR)).then(function (resp) {
      if (!resp.ok) { throw new Error("HTTP " + resp.status); }
      return resp.text();
    }).then(function (text) {
      var doc = new DOMParser().parseFromString(text, "application/xml");
      if (doc.getElementsByTagName("parsererror").length) { throw new Error("not XML"); }
      var totalNode = doc.getElementsByTagNameNS("*", "totalResults")[0];
      var items = Array.prototype.map.call(doc.getElementsByTagName("item"), function (item) {
        function child(name) {
          var n = item.getElementsByTagName(name)[0];
          return n ? n.textContent.trim() : "";
        }
        var bookNode = item.getElementsByTagName("book")[0];
        var bookTitle = bookNode && bookNode.getElementsByTagName("title")[0];
        return { title: child("title"), link: child("link"),
                 snippet: item.getElementsByTagName("description")[0] || null,
                 book: bookTitle ? bookTitle.textContent.trim() : "" };
      });
      return { total: totalNode ? parseInt(totalNode.textContent, 10) || items.length : items.length,
               items: items };
    });
  }

  // Ask a group of same-language books; on failure, ask each book alone and keep what answers.
  function askGroup(books, pattern) {
    return ask(books, pattern).catch(function () {
      if (books.length < 2) { return { total: 0, items: [], failed: true }; }
      return Promise.all(books.map(function (b) {
        return ask([b], pattern).catch(function () { return { total: 0, items: [], failed: true }; });
      })).then(merge);
    });
  }

  function merge(results) {
    var out = { total: 0, items: [], failed: results.length > 0 };
    results.forEach(function (r) {
      out.total += r.total;
      out.items = out.items.concat(r.items);
      if (!r.failed) { out.failed = false; }
    });
    return out;
  }

  function byLanguage(books) {
    var groups = {};
    var order = [];
    books.forEach(function (b) {
      var lang = b.lang || "";
      if (!groups[lang]) { groups[lang] = []; order.push(lang); }
      groups[lang].push(b);
    });
    // English first (the family's language), then the rest in the order found.
    order.sort(function (a, b) { return (b === "eng") - (a === "eng"); });
    return order.map(function (lang) { return groups[lang]; });
  }

  // The snippet as safe page text: kiwix-serve marks the words found with <b>; keep only that.
  // On a PDF text page, drop the "File on the drive ... open the file from its folder)" part at the start.
  var PDF_NOTE = /^[\s\S]*?otherwise open the file from its folder\)\s*/;
  function snippet(node, pdfText) {
    var span = el("span", { "class": "desc" });
    var skipping = pdfText && PDF_NOTE.test(node.textContent);
    var dropped = "";
    Array.prototype.forEach.call(node.childNodes, function (part) {
      var text = part.textContent;
      if (skipping) {
        var whole = dropped + text;
        var m = PDF_NOTE.exec(whole);
        if (!m) { dropped = whole; return; }
        text = whole.slice(m[0].length);
        skipping = false;
        if (!text) { return; }
      }
      var isMark = part.nodeType === 1 && part.nodeName.toLowerCase() === "b";
      span.appendChild(isMark ? el("b", null, text) : document.createTextNode(text));
    });
    return span;
  }

  // A result from a PDF text ZIM is one page of a PDF: also offer the PDF itself, opened at that page.
  // The link is on the text page (content/pdf_index.py writes it), so read it from there.
  function addPdfLink(li, link) {
    fetch(link).then(function (resp) { return resp.ok ? resp.text() : ""; }).then(function (text) {
      var doc = new DOMParser().parseFromString(text, "text/html");
      var a = doc.querySelector('a[href^="/files/"]');
      if (!a) { return; }
      var open = el("a", { href: a.getAttribute("href"), "class": "pdf" }, a.textContent.trim() || "Open the PDF");
      li.appendChild(open);
    }).catch(function () { /* the text page link still works */ });
  }

  function showTopic(section, topic, result, pattern) {
    section.innerHTML = "";
    section.appendChild(el("h2", { "class": "part" }, topic.title));
    if (!result.items.length) {
      section.appendChild(el("p", { "class": "missing" },
        result.failed ? "Could not search this topic." : "Nothing found here."));
      return;
    }
    var names = {};
    topic.books.forEach(function (b) { if (b.kiwixTitle) { names[b.kiwixTitle] = b.title; } });
    var items = tidy(result.items, names);
    if (!items.length) {
      section.appendChild(el("p", { "class": "missing" }, "Nothing found here."));
      return;
    }
    var ul = el("ul", { "class": "list" });
    items.slice(0, PER_TOPIC).forEach(function (item) {
      var li = el("li");
      li.appendChild(el("a", { href: item.link }, item.title || item.link));
      if (item.book) { li.appendChild(el("span", { "class": "book" }, item.book)); }
      var pdfBook = topic.books.some(function (b) {
        return b.pdfText && item.link.indexOf("/" + b.name + "/") !== -1;
      });
      if (item.snippet) { li.appendChild(snippet(item.snippet, pdfBook)); }
      if (pdfBook) { addPdfLink(li, item.link); }
      ul.appendChild(li);
    });
    section.appendChild(ul);
    if (result.total > PER_TOPIC) {
      section.appendChild(el("a", { "class": "more", href: searchUrl(topic.books, pattern) },
        "More results in " + topic.title + " (" + result.total + " found)"));
    }
  }

  function run() {
    var data = JSON.parse(document.getElementById("books").textContent);
    var params = new URLSearchParams(window.location.search);
    var pattern = (params.get("q") || "").trim();
    var box = document.getElementById("q");
    var out = document.getElementById("results");
    if (box) { box.value = pattern; }
    if (!pattern) { return; }
    document.title = pattern + " - Search";
    if (data.mapPage) {
      var mp = el("p", { "class": "maplink", id: "maplink" });
      mp.appendChild(el("a", { href: data.mapPage + "?q=" + encodeURIComponent(pattern) },
        "Look for \u201c" + pattern + "\u201d on the street map (towns, streets, places)"));
      out.appendChild(mp);
    }
    var topics = data.topics.filter(function (t) { return t.books.length; });
    if (!topics.length) {
      out.appendChild(el("p", { "class": "missing" }, "There is nothing to search on this drive."));
      return;
    }
    topics.forEach(function (topic) {
      var section = el("section", { id: "r-" + topic.key });
      section.appendChild(el("h2", { "class": "part" }, topic.title));
      section.appendChild(el("p", { "class": "missing" }, "Searching..."));
      out.appendChild(section);
      Promise.all(byLanguage(topic.books).map(function (books) { return askGroup(books, pattern); }))
        .then(merge)
        .then(function (result) { showTopic(section, topic, result, pattern); });
    });
  }

  if (typeof module !== "undefined" && module.exports) {   // Node, for tests/test_build_pages.py
    module.exports = { tidy: tidy };
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", run);
  } else {
    run();
  }
}());
