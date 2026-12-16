// The "Browse Wikisource" page (wikisource.html, written at boot by build_pages.py; data from
// content/wikisource_browse.py). The Kiwix Wikisource book leaves out Wikisource's category pages, so its
// "Explore Wikisource" links (authors and works by era, genre, nationality, subject and type) do not open.
// This page shows those lists from one JSON file on the drive, one category at a time (the address ends in
// #c=<category>, so Back works), and opens each author or work in the Kiwix book. The filter box narrows the
// list on screen; on the first view it looks through every author and work in the file.
(function () {
  "use strict";
  var MAX_FOUND = 200;   // results shown when the filter looks through everything

  function kiwixLink(book, path) {
    return "/kiwix/content/" + encodeURIComponent(book) + "/" +
      path.split("/").map(encodeURIComponent).join("/");
  }

  // "3 groups · 120 titles" under a category's name.
  function catSummary(cat) {
    var parts = [];
    if (cat.sub.length) { parts.push(cat.sub.length + (cat.sub.length === 1 ? " group" : " groups")); }
    if (cat.pages.length) { parts.push(cat.pages.length + (cat.pages.length === 1 ? " title" : " titles")); }
    return parts.join(" · ");
  }

  function words(text) { return text.toLowerCase().split(/\s+/).filter(Boolean); }

  function matches(text, ws) {
    var t = text.toLowerCase();
    for (var i = 0; i < ws.length; i++) { if (t.indexOf(ws[i]) < 0) { return false; } }
    return true;
  }

  // Every author or work whose name has all the words, once each, by name: [[path, label]].
  function searchAll(data, text, limit) {
    var ws = words(text), seen = {}, out = [];
    if (!ws.length) { return out; }
    Object.keys(data.cats).forEach(function (name) {
      data.cats[name].pages.forEach(function (p) {
        if (!seen[p[0]] && matches(p[1], ws)) { seen[p[0]] = true; out.push(p); }
      });
    });
    out.sort(function (a, b) { return a[1].toLowerCase() < b[1].toLowerCase() ? -1 : 1; });
    return out.slice(0, limit || MAX_FOUND);
  }

  // Categories whose name has all the words (on the first view).
  function searchCats(data, text) {
    var ws = words(text);
    if (!ws.length) { return []; }
    return Object.keys(data.cats).filter(function (n) { return matches(n, ws); }).sort();
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { kiwixLink: kiwixLink, catSummary: catSummary, searchAll: searchAll, searchCats: searchCats };
    return;
  }

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text !== undefined) { e.textContent = text; }
    return e;
  }

  function catHref(name) { return "#c=" + encodeURIComponent(name); }

  function catRow(data, name) {
    var li = el("li", { "class": "row", "data-kind": "cat" });
    var tt = el("span", { "class": "tt" });
    tt.appendChild(el("a", { href: catHref(name) }, name));
    tt.appendChild(el("span", { "class": "desc" }, catSummary(data.cats[name])));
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

  function start(cfg, data) {
    var out = document.getElementById("ws");
    var box = document.getElementById("filter");
    var none = document.getElementById("nomatch");
    var crumb = document.getElementById("ws-here");

    function show() {
      var name = current();
      var cat = data.cats[name];
      out.innerHTML = "";
      if (box) { box.value = ""; }
      if (none) { none.hidden = true; }
      if (!cat) {
        crumb.hidden = true;
        data.roots.forEach(function (root) {
          if (root.cats.length) {
            out.appendChild(section(root.title, root.cats.map(function (n) { return catRow(data, n); })));
          }
        });
        out.appendChild(el("div", { id: "ws-found" }));
        document.title = "Browse Wikisource";
      } else {
        crumb.hidden = false;
        crumb.querySelector("span").textContent = name;
        out.appendChild(el("h2", { "class": "wshere" }, name));
        if (cat.sub.length) {
          out.appendChild(section("Groups", cat.sub.map(function (n) { return catRow(data, n); })));
        }
        if (cat.pages.length) {
          out.appendChild(section(name.indexOf("uthors") >= 0 ? "Authors" : "Titles",
            cat.pages.map(function (p) { return pageRow(cfg.book, p); })));
        }
        document.title = name + " - Browse Wikisource";
      }
      window.scrollTo(0, 0);
    }

    function filter() {
      var text = box.value, ws = words(text), shown = 0;
      var found = document.getElementById("ws-found");
      if (found) {                   // first view: look through every author, work and category
        found.innerHTML = "";
        out.querySelectorAll(".fgroup").forEach(function (g) { g.hidden = ws.length > 0; });
        if (!ws.length) { if (none) { none.hidden = true; } return; }
        var cats = searchCats(data, text).slice(0, MAX_FOUND);
        var pages = searchAll(data, text);
        if (cats.length) { found.appendChild(section("Groups", cats.map(function (n) { return catRow(data, n); }))); }
        if (pages.length) {
          found.appendChild(section(pages.length >= MAX_FOUND ? "Authors and works (first " + MAX_FOUND + ")" :
            "Authors and works", pages.map(function (p) { return pageRow(cfg.book, p); })));
        }
        shown = cats.length + pages.length;
      } else {
        out.querySelectorAll("[data-kind]").forEach(function (r) {
          var ok = matches(r.textContent, ws);
          r.hidden = !ok;
          if (ok) { shown++; }
        });
        out.querySelectorAll(".fgroup").forEach(function (g) {
          g.hidden = !g.querySelector("[data-kind]:not([hidden])");
        });
      }
      if (none) { none.hidden = shown > 0; }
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
    }).then(function (data) {
      start(cfg, data);
    }).catch(function () {
      out.innerHTML = "";
      out.appendChild(el("p", { "class": "missing" },
        "The Wikisource lists could not be read from this drive. Open Wikisource itself from the Wikipedia page."));
    });
  }

  run();
})();
