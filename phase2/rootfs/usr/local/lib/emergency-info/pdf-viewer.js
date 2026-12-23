// pdf-viewer.js: the phone PDF reader (pdf.html, written at boot by build_pages.py).
//
// Many phone browsers offer to download a PDF instead of showing it. On the phones' WiFi, nginx sends a
// phone that opens /files/....pdf, or a PDF inside a Kiwix library (/kiwix/content/<library>/....pdf),
// here instead (etc/nginx/conf.d/emergency-info-pdf.conf), as
// /pdf.html?file=/files/....pdf, keeping "#page=N". This page draws the PDF's pages with PDF.js
// (Ubuntu package libjs-pdf, served at /pdfjs/), only the pages near the screen, so a 500-page book
// opens quickly and does not use up a phone's memory. PDF.js reads the file with HTTP Range requests.
//
// Plain JavaScript, nothing from the Internet. Big buttons: Back, Smaller, Bigger, Save.
(function () {
  "use strict";

  var PDFJS = "/pdfjs/";
  var ZOOMS = [1, 1.5, 2, 3];      // page width as a multiple of the screen width
  var KEEP = 3;                    // pages kept drawn on each side of the one on screen

  var main = document.getElementById("pages");
  var status = document.getElementById("status");
  var pageNow = document.getElementById("page-now");
  var save = document.getElementById("save");
  var title = document.getElementById("title");

  function show(message) {
    status.textContent = message;
    status.hidden = false;
  }

  // Only PDFs on this laptop's drive: /files/....pdf or /kiwix/content/....pdf, nothing from another site.
  var file = new URLSearchParams(window.location.search).get("file") || "";
  if (!/^\/(files|kiwix\/content)\/.+\.pdf$/i.test(file) || file.split("/").indexOf("..") !== -1) {
    show("No PDF was chosen. Go back and pick a guide.");
    save.hidden = true;
    return;
  }
  var href = file.split("/").map(encodeURIComponent).join("/");
  save.href = href + "?download=1";
  var name = file.split("/").pop().replace(/\.pdf$/i, "").replace(/[_-]+/g, " ");
  title.textContent = name;
  document.title = name;

  document.getElementById("back").addEventListener("click", function (event) {
    if (window.history.length > 1) {
      event.preventDefault();
      window.history.back();
    }
  });

  if (!window.pdfjsLib) {
    show("This browser cannot show PDFs here. Use Save to keep the file and open it from Downloads.");
    return;
  }
  window.pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS + "build/pdf.worker.js";

  var doc = null;
  var zoom = 0;
  var slots = [];                  // one {box, canvas, page, drawn, task} per page
  var ratio = 1.4142;              // height / width, from page 1 until each page is known
  var current = 1;

  function width() {
    return Math.floor(document.documentElement.clientWidth * ZOOMS[zoom]) - 16;
  }

  function sizeSlot(slot) {
    var w = width();
    var r = slot.page ? slot.ratio : ratio;
    slot.box.style.width = w + "px";
    slot.box.style.height = Math.round(w * r) + "px";
  }

  function forget(slot) {
    if (slot.task) { slot.task.cancel(); slot.task = null; }
    if (slot.drawn) {
      slot.canvas.width = 0;       // frees the picture's memory at once
      slot.canvas.height = 0;
      slot.drawn = false;
    }
  }

  function draw(slot, number) {
    if (slot.drawn || slot.task) { return; }
    var getting = slot.page ? Promise.resolve(slot.page) : doc.getPage(number);
    slot.task = { cancel: function () { slot.cancelled = true; } };
    slot.cancelled = false;
    getting.then(function (page) {
      if (!slot.page) {
        slot.page = page;
        var v = page.getViewport({ scale: 1 });
        slot.ratio = v.height / v.width;
        sizeSlot(slot);
      }
      if (slot.cancelled) { slot.task = null; return; }
      var base = page.getViewport({ scale: 1 });
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      var viewport = page.getViewport({ scale: (width() / base.width) * dpr });
      slot.canvas.width = Math.floor(viewport.width);
      slot.canvas.height = Math.floor(viewport.height);
      var render = page.render({ canvasContext: slot.canvas.getContext("2d"), viewport: viewport });
      slot.task = render;
      return render.promise.then(function () {
        slot.task = null;
        slot.drawn = true;
      });
    }).catch(function (err) {
      slot.task = null;
      if (!err || err.name !== "RenderingCancelledException") {
        slot.box.setAttribute("data-error", "This page could not be shown.");
      }
    });
  }

  // Draw the pages near the one on screen; let go of the others.
  function update() {
    if (!doc) { return; }
    var mid = window.innerHeight / 2;
    for (var i = 0; i < slots.length; i++) {
      var r = slots[i].box.getBoundingClientRect();
      if (r.bottom >= mid) { current = i + 1; break; }
    }
    pageNow.textContent = "Page " + current + " of " + slots.length;
    for (var j = 0; j < slots.length; j++) {
      if (Math.abs(j + 1 - current) <= KEEP) { draw(slots[j], j + 1); } else { forget(slots[j]); }
    }
  }

  var waiting = false;
  function soon() {
    if (waiting) { return; }
    waiting = true;
    window.requestAnimationFrame(function () { waiting = false; update(); });
  }

  function goTo(number) {
    var slot = slots[Math.min(Math.max(number, 1), slots.length) - 1];
    if (slot) {   // the page's top just below the bar, which stays on screen
      var bar = document.querySelector(".bar");
      window.scrollTo(0, slot.box.getBoundingClientRect().top + window.pageYOffset - (bar ? bar.offsetHeight : 0) - 8);
    }
    update();
  }

  function setZoom(step) {
    var next = Math.min(Math.max(zoom + step, 0), ZOOMS.length - 1);
    if (next === zoom) { return; }
    var keep = current;
    zoom = next;
    slots.forEach(function (slot) { forget(slot); sizeSlot(slot); });
    document.getElementById("smaller").disabled = zoom === 0;
    document.getElementById("bigger").disabled = zoom === ZOOMS.length - 1;
    goTo(keep);
  }

  document.getElementById("smaller").addEventListener("click", function () { setZoom(-1); });
  document.getElementById("bigger").addEventListener("click", function () { setZoom(1); });
  window.addEventListener("scroll", soon, { passive: true });
  window.addEventListener("resize", function () {
    slots.forEach(function (slot) { forget(slot); sizeSlot(slot); });
    goTo(current);
  });
  window.addEventListener("hashchange", function () { goTo(pageFromHash()); });

  function pageFromHash() {
    var m = /(?:^#|&)page=(\d+)/.exec(window.location.hash);
    return m ? parseInt(m[1], 10) : 1;
  }

  show("Opening the guide...");
  window.pdfjsLib.getDocument({
    url: href,
    cMapUrl: PDFJS + "web/cmaps/",
    cMapPacked: true,
    standardFontDataUrl: PDFJS + "web/standard_fonts/",
    disableAutoFetch: true,       // read only the pages being looked at
    disableStream: true
  }).promise.then(function (pdf) {
    doc = pdf;
    return pdf.getPage(1);
  }).then(function (first) {
    var v = first.getViewport({ scale: 1 });
    ratio = v.height / v.width;
    for (var n = 1; n <= doc.numPages; n++) {
      var box = document.createElement("div");
      box.className = "pdf-page";
      box.id = "page" + n;
      var canvas = document.createElement("canvas");
      canvas.setAttribute("aria-label", "Page " + n);
      box.appendChild(canvas);
      main.appendChild(box);
      var slot = { box: box, canvas: canvas, page: n === 1 ? first : null, drawn: false, task: null };
      slot.ratio = ratio;
      slots.push(slot);
      sizeSlot(slot);
    }
    status.hidden = true;
    goTo(pageFromHash());
  }).catch(function () {
    show("This PDF could not be opened here. Use Save to keep the file and open it from Downloads.");
  });
}());
