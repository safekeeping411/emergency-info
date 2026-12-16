// The "Browse Wikisource" page (wikisource.html, written at boot by build_pages.py; data from
// content/wikisource_browse.py). The Kiwix Wikisource book leaves out Wikisource's category pages, so its
// "Explore Wikisource" links (authors and works by era, genre, nationality, subject and type) do not open.
// This page shows those lists one category at a time (the address ends in #c=<category>, so Back works) and
// opens each author or work in the Kiwix book.
//
// Files (format 2, written by `stage.py index`): browse.json, the category index ({"roots", "shards",
// "cats": {name: [sub-categories, page count, shard]}}), and browse-NN.json beside it, {name: [[path, label]]}
// for the categories of shard NN. The full lists are about 72 MB, so only the shard of the category on
// screen is loaded. The filter box narrows the list on screen; on the first view it finds categories by name
// and offers a search of the Wikisource book itself.
(function () {
  "use strict";
  var MAX_FOUND = 200;   // categories shown when the filter looks through every name

  function kiwixLink(book, path) {
    return "/kiwix/content/" + encodeURIComponent(book) + "/" +
      path.split("/").map(encodeURIComponent).join("/");
  }

  function kiwixSearch(book, text) {
    return "/kiwix/search?books.name=" + encodeURIComponent(book) + "&pattern=" + encodeURIComponent(text);
  }

  function shardUrl(dataUrl, n) {
    return dataUrl.replace(/[^\/]*$/, "") + "browse-" + (n < 10 ? "0" : "") + n + ".json";
  }

  // "3 groups · 120 titles" under a category's name; entry is [sub-categories, page count, shard].
  function catSummary(entry) {
    var parts = [], subs = entry[0].length, pages = entry[1];
    if (subs) { parts.push(subs + (subs === 1 ? " group" : " groups")); }
    if (pages) { parts.push(pages + (pages === 1 ? " title" : " titles")); }
    return parts.join(" · ");
  }

  function words(text) { return text.toLowerCase().split(/\s+/).filter(Boolean); }

  function matches(text, ws) {
    var t = text.toLowerCase();
    for (var i = 0; i < ws.length; i++) { if (t.indexOf(ws[i]) < 0) { return false; } }
    return true;
  }

  // How well a category's name fits the first word typed: 0 = the name starts with it, 1 = one of its words
  // does, 2 = it is inside a word ("american": "American poets", then "Native American authors", then
  // "African-American authors").
  function fit(name, word) {
    var t = name.toLowerCase();
    if (t.indexOf(word) === 0) { return 0; }
    return (" " + t).indexOf(" " + word) >= 0 ? 1 : 2;
  }

  // Categories whose name has all the words: best fit first, then the biggest (most groups and titles), then
  // by name (DEV 2026-12-16, usb512 VM check k).
  function searchCats(index, text, limit) {
    var ws = words(text);
    if (!ws.length) { return []; }
    function size(n) { var e = index.cats[n]; return e[0].length + e[1]; }
    return Object.keys(index.cats).filter(function (n) { return matches(n, ws); })
      .map(function (n) { return [fit(n, ws[0]), -size(n), n]; })
      .sort(function (x, y) {
        return x[0] - y[0] || x[1] - y[1] || (x[2] < y[2] ? -1 : x[2] > y[2] ? 1 : 0);
      })
      .map(function (x) { return x[2]; })
      .slice(0, limit || MAX_FOUND);
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { kiwixLink: kiwixLink, kiwixSearch: kiwixSearch, shardUrl: shardUrl,
                       catSummary: catSummary, searchCats: searchCats };
    return;
  }

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text !== undefined) { e.textContent = text; }
    return e;
  }

  function catRow(index, name) {
    var li = el("li", { "class": "row", "data-kind": "cat" });
    var tt = el("span", { "class": "tt" });
    tt.appendChild(el("a", { href: "#c=" + encodeURIComponent(name) }, name));
    tt.appendChild(el("span", { "class": "desc" }, catSummary(index.cats[name])));
    li.appendChild(tt);
    return li;
  }

  function pageRow(book, p) {
    var li = el("li", { "class": "row", "data-kind": "page" });
    var tt = el("span", { "class": "tt" });
    tt.appendChild(el("a", { href: kiwixLink(book, p[0]) }, p[1]));
    li.appendChild(tt);
    return li;
  }

  function section(heading, rows) {
    var s = el("section", { "class": "fgroup" });
    s.appendChild(el("h2", { "class": "part" }, heading));
    var ul = el("ul", { "class": "list" });
    rows.forEach(function (r) { ul.appendChild(r); });
    s.appendChild(ul);
    return s;
  }

  function current() {
    var m = /^#c=(.*)$/.exec(window.location.hash);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function start(cfg, index) {
    var out = document.getElementById("ws");
    var box = document.getElementById("filter");
    var none = document.getElementById("nomatch");
    var crumb = document.getElementById("ws-here");
    var shards = {};      // shard number -> its data (or the request on its way)
    var shown = "";       // the category on screen, so a late shard does not draw over another one

    function shard(n) {
      if (!shards[n]) {
        shards[n] = fetch(shardUrl(cfg.data, n)).then(function (resp) {
          if (!resp.ok) { throw new Error(resp.status); }
          return resp.json();
        });
      }
      return shards[n];
    }

    function show() {
      var name = current();
      var entry = index.cats[name];
      shown = name;
      out.innerHTML = "";
      if (box) { box.value = ""; }
      if (none) { none.hidden = true; }
      if (!entry) {
        crumb.hidden = true;
        index.roots.forEach(function (root) {
          if (root.cats.length) {
            out.appendChild(section(root.title, root.cats.map(function (n) { return catRow(index, n); })));
          }
        });
        out.appendChild(el("div", { id: "ws-found" }));
        document.title = "Browse Wikisource";
        window.scrollTo(0, 0);
        return;
      }
      crumb.hidden = false;
      crumb.querySelector("span").textContent = name;
      out.appendChild(el("h2", { "class": "wshere" }, name));
      if (entry[0].length) {
        out.appendChild(section("Groups", entry[0].filter(function (n) { return index.cats[n]; })
          .map(function (n) { return catRow(index, n); })));
      }
      document.title = name + " - Browse Wikisource";
      window.scrollTo(0, 0);
      if (!entry[1]) { return; }
      var wait = el("p", { "class": "missing" }, "Loading the list...");
      out.appendChild(wait);
      shard(entry[2]).then(function (data) {
        if (shown !== name) { return; }
        wait.remove();
        out.appendChild(section(name.indexOf("uthors") >= 0 ? "Authors" : "Titles",
          (data[name] || []).map(function (p) { return pageRow(cfg.book, p); })));
        if (box && box.value) { filter(); }
      }).catch(function () {
        wait.textContent = "This list could not be read from the drive.";
      });
    }

    function filter() {
      var text = box.value, ws = words(text), count = 0;
      var found = document.getElementById("ws-found");
      if (found) {                   // first view: categories by name, and a search of the book itself
        found.innerHTML = "";
        out.querySelectorAll(".fgroup").forEach(function (g) { g.hidden = ws.length > 0; });
        if (!ws.length) { if (none) { none.hidden = true; } return; }
        var cats = searchCats(index, text);
        var p = el("p", { "class": "alt" });
        p.appendChild(el("a", { href: kiwixSearch(cfg.book, text) },
          "Search the Wikisource book for “" + text.trim() + "”"));
        found.appendChild(p);
        if (cats.length) {
          found.appendChild(section(cats.length >= MAX_FOUND ? "Groups (first " + MAX_FOUND + ")" : "Groups",
            cats.map(function (n) { return catRow(index, n); })));
        }
        if (none) { none.hidden = true; }    // the book search is always offered
        return;
      }
      out.querySelectorAll("[data-kind]").forEach(function (r) {
        var ok = matches(r.textContent, ws);
        r.hidden = !ok;
        if (ok) { count++; }
      });
      out.querySelectorAll(".fgroup").forEach(function (g) {
        g.hidden = !g.querySelector("[data-kind]:not([hidden])");
      });
      if (none) { none.hidden = count > 0; }
    }

    if (box) { box.addEventListener("input", filter); }
    window.addEventListener("hashchange", show);
    show();
  }

  function run() {
    var cfg = JSON.parse(document.getElementById("ws-config").textContent);
    var out = document.getElementById("ws");
    fetch(cfg.data).then(function (resp) {
      if (!resp.ok) { throw new Error(resp.status); }
      return resp.json();
    }).then(function (index) {
      start(cfg, index);
    }).catch(function () {
      out.innerHTML = "";
      out.appendChild(el("p", { "class": "missing" },
        "The Wikisource lists could not be read from this drive. Open Wikisource itself from the Wikipedia page."));
    });
  }

  run();
})();
