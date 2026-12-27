// Abhaken ohne Neuladen, dazu alles, was sich bewegt.
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  var schale = null; // 3D-Schale, sobald sie geladen ist

  // Eigener Kalender statt der Browser-Datumsfelder (datepick.js)
  if (window.DatePick) window.DatePick.enhanceAll(document, { clearable: true });

  // Zurueck: am Handy zur Zentrale, am PC zu domainz
  (function () {
    var link = $("hub-back");
    if (!link || window.matchMedia("(pointer: coarse)").matches) return;
    link.href = "https://domainz.fabian-social.dev/";
    link.title = "Zurück zu domainz";
    link.setAttribute("aria-label", link.title);
    $("hub-back-label").textContent = "domainz";
  })();

  // ------------------------------------------------------------ Kleine Helfer

  // Animation neu starten, auch wenn die Klasse schon gesetzt war
  function replay(el, cls) {
    if (!el) return;
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
  }

  function buzz(pattern) {
    if (!calm.matches && navigator.vibrate) try { navigator.vibrate(pattern); } catch (e) { /* nicht erlaubt */ }
  }

  var toastTimer = null;
  function toast(text, action) {
    var el = $("toast");
    el.textContent = "";
    var span = document.createElement("span");
    span.textContent = text;
    el.appendChild(span);
    if (action) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = action.label;
      button.addEventListener("click", function () { el.hidden = true; action.run(); });
      el.appendChild(button);
    }
    el.hidden = true;
    void el.offsetWidth;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, action ? 6000 : 3000);
  }

  function post(url) {
    return fetch(url, { method: "POST" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    });
  }

  // Kapsel-Konfetti: springt aus der Schale und regnet herunter
  function confetti() {
    if (document.body.hasAttribute("data-no-confetti") || calm.matches || document.hidden) return;
    var box = ($("schale") || document.body).getBoundingClientRect();
    var x = box.left + box.width / 2, y = Math.max(80, box.top + box.height * 0.45);
    var pairs = [["#e76631", "#ffe2c2"], ["#efa12f", "#fff3da"], ["#659468", "#e3eedd"], ["#c95771", "#fadfe2"], ["#4785ad", "#dcebf3"]];
    var layer = document.createElement("div");
    layer.className = "confetti";
    document.body.appendChild(layer);
    for (var i = 0; i < 44; i++) {
      var bit = document.createElement("i");
      var pair = pairs[i % pairs.length];
      bit.style.background = "linear-gradient(" + pair[0] + " 50%, " + pair[1] + " 50%)";
      layer.appendChild(bit);
      var angle = -Math.PI / 2 + (Math.random() - 0.5) * 2.5;
      var far = 130 + Math.random() * 260;
      var dx = Math.cos(angle) * far, dy = Math.sin(angle) * far;
      var spin = (Math.random() - 0.5) * 900;
      bit.animate([
        { transform: "translate(" + x + "px," + y + "px) scale(.3)", opacity: 1, easing: "cubic-bezier(.1,.7,.3,1)" },
        { transform: "translate(" + (x + dx) + "px," + (y + dy) + "px) rotate(" + spin + "deg)", opacity: 1, offset: 0.35, easing: "cubic-bezier(.5,0,.9,.6)" },
        { transform: "translate(" + (x + dx * 1.35) + "px," + (window.innerHeight + 40) + "px) rotate(" + spin * 2.2 + "deg)", opacity: 1 }
      ], { duration: 1700 + Math.random() * 1100, delay: Math.random() * 120, fill: "both" });
    }
    setTimeout(function () { layer.remove(); }, 3200);
  }

  // ------------------------------------------------------------ Stand anzeigen

  function updateProgress(data) {
    var stats = data.stats;
    var full = stats.total > 0 && stats.done === stats.total;
    var box = $("schale");
    var wasFull = box && box.classList.contains("full");
    var text = $("progress-text");
    if (text && text.textContent !== stats.done + "/" + stats.total) {
      text.textContent = stats.done + "/" + stats.total;
      replay(text, "bump");
    }
    if ($("progress-bar")) $("progress-bar").style.width = stats.percent + "%";
    if ($("week-bar")) {
      $("week-bar").style.width = stats.percent + "%";
      $("week-bar").closest(".wday").classList.toggle("logged", stats.done > 0);
    }
    if ($("progress-percent")) $("progress-percent").textContent = stats.percent + " %";
    if ($("progress-rest")) $("progress-rest").textContent = full ? "alles genommen" : "noch " + stats.open + " offen";
    if (box) box.classList.toggle("full", full);

    if ($("serie")) $("serie").textContent = data.streak + (data.streak === 1 ? " Tag" : " Tage");
    var restart = $("neustart");
    if (restart && stats.done > 0) restart.classList.add("weg");
    if (full && !wasFull) {
      buzz([12, 60, 18]);
      setTimeout(confetti, schale ? 900 : 0);
    }
  }

  function refreshSlot(slotEl) {
    if (!slotEl) return;
    var boxes = slotEl.querySelectorAll("input[data-intake]");
    var done = 0;
    boxes.forEach(function (box) { if (box.checked) done += 1; });
    var complete = done === boxes.length;
    var count = slotEl.querySelector("[data-slot-count]");
    if (count) count.textContent = done + "/" + boxes.length;
    slotEl.classList.toggle("complete", complete);
    slotEl.querySelector("[data-slot-done]").hidden = complete;
    slotEl.querySelector("[data-slot-pill]").hidden = !complete;
  }

  // Eine Zeile umschalten: Haken, Bild und 3D-Pillen. delay staffelt mehrere.
  function show(input, taken, delay) {
    input.checked = taken;
    if (schale) schale.setzen(Number(input.dataset.intake), taken, (delay || 0) / 1000);
    setTimeout(function () {
      var label = input.closest(".check");
      label.classList.toggle("checked", taken);
      if (taken) replay(label, "pop");
      else label.querySelector(".when").textContent = "";
    }, delay || 0);
  }

  function failed() { toast("Konnte nicht gespeichert werden."); }

  // ------------------------------------------------------------ Abhaken

  document.addEventListener("change", function (event) {
    var input = event.target.closest("input[data-intake]");
    if (!input) return;
    var wanted = input.checked;
    input.disabled = true;
    show(input, wanted);
    buzz(8);
    post("/api/intake/" + input.dataset.intake + "/toggle")
      .then(function (data) {
        if (data.taken !== wanted) show(input, data.taken); // war schon woanders abgehakt
        updateProgress(data);
        refreshSlot(input.closest(".slot"));
      })
      .catch(function () { show(input, !wanted); failed(); })
      .finally(function () { input.disabled = false; });
  });

  // Mehrere auf einmal genommen; "Rueckgaengig" nimmt genau diese zurueck
  function takeAll(inputs, data) {
    inputs.forEach(function (input, i) { show(input, true, i * 140); });
    document.querySelectorAll(".slot").forEach(refreshSlot);
    updateProgress(data);
    if (!inputs.length) return;
    toast(inputs.length === 1 ? "1 Einnahme abgehakt" : inputs.length + " Einnahmen abgehakt", {
      label: "Rückgängig",
      run: function () {
        inputs.reduce(function (chain, input) {
          return chain.then(function () {
            if (!input.checked) return null;
            return post("/api/intake/" + input.dataset.intake + "/toggle").then(function (data) {
              show(input, data.taken);
              refreshSlot(input.closest(".slot"));
              updateProgress(data);
            });
          });
        }, Promise.resolve()).catch(failed);
      }
    });
  }
  function openInputs(root) {
    return Array.prototype.filter.call(root.querySelectorAll("input[data-intake]"), function (i) { return !i.checked; });
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-slot-done]");
    if (!button) return;
    var inputs = openInputs(button.closest(".slot"));
    button.disabled = true;
    post("/api/slot/" + button.dataset.slotDone + "/done?day=" + encodeURIComponent(button.dataset.day))
      .then(function (data) { takeAll(inputs, data); })
      .catch(failed)
      .finally(function () { button.disabled = false; });
  });

  // Pillenbox-Fach: alle Einnahmen des Tages auf einmal
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-day-done]");
    if (!button) return;
    var inputs = openInputs(document);
    button.disabled = true;
    post("/api/day/done?source=nfc&day=" + encodeURIComponent(button.dataset.dayDone))
      .then(function (data) {
        takeAll(inputs, data);
        button.closest("[data-day-box]").remove();
      })
      .catch(function () { button.disabled = false; failed(); });
  });

  // Neustart-Karte wegklicken: bleibt weg bis zur naechsten Pause, auf allen Geraeten
  if ($("neustart-zu")) $("neustart-zu").addEventListener("click", function () {
    var card = $("neustart");
    card.classList.add("weg", "sofort");
    post("/api/neustart/ausblenden").catch(function () { card.classList.remove("weg", "sofort"); failed(); });
  });

  // ------------------------------------------------------------ Formulare

  document.addEventListener("submit", function (event) {
    var ask = (event.submitter && event.submitter.dataset.confirm) || event.target.dataset.confirm;
    if (ask && !confirm(ask)) event.preventDefault();
  });

  // Plan-Zeile im Supplement-Formular (und Gewichtserinnerung) optisch mitschalten
  document.addEventListener("change", function (event) {
    var input = event.target.closest('.slot-row input[type="checkbox"][name^="slot_"], .slot-row input[type="checkbox"][name="weight_reminder_enabled"]');
    if (input) input.closest(".slot-row").classList.toggle("on", input.checked);
  });

  // ------------------------------------------------------------ Hinweise am Blister

  (function () {
    var tip = null;
    function hide() { if (tip) { tip.remove(); tip = null; } }
    function open(event) {
      var el = event.target.closest && event.target.closest("[data-tip]");
      hide();
      if (!el) return;
      tip = document.createElement("div");
      tip.className = "tip";
      tip.textContent = el.dataset.tip;
      document.body.appendChild(tip);
      var box = el.getBoundingClientRect(), half = tip.offsetWidth / 2 + 8;
      tip.style.left = Math.min(Math.max(box.left + box.width / 2, half), document.documentElement.clientWidth - half) + "px";
      tip.style.top = box.top - 7 + "px";
    }
    document.addEventListener("pointerover", open);
    document.addEventListener("focusin", open);
    document.addEventListener("scroll", hide, true);
    // Auf schmalen Schirmen steht der Blister beim neuesten Tag
    var blister = document.querySelector(".blister");
    if (blister) blister.scrollLeft = blister.scrollWidth;
  })();

  // ------------------------------------------------------------ 3D

  // Fertige Pillen-Bilder bleiben im Browser liegen: nach dem ersten Besuch braucht eine
  // Seite mit nur kleinen Bildern die 3D-Bibliothek gar nicht mehr.
  var CACHE = "supbot.pille2:";
  function paintThumb(el, url) {
    var img = new Image();
    img.alt = "";
    img.src = url;
    img.decode().then(function () { el.textContent = ""; el.appendChild(img); el.classList.add("ready"); })
      .catch(function () { /* SVG bleibt stehen */ });
  }
  function thumbs() {
    var missing = {};
    document.querySelectorAll("[data-pille]").forEach(function (el) {
      var d = el.dataset, key = [d.shape, d.color, d.color2, d.n].join("|"), url = null;
      try { url = localStorage.getItem(CACHE + key); } catch (e) { /* kein Speicher */ }
      if (url) return paintThumb(el, url);
      (missing[key] = missing[key] || []).push(el);
    });
    var keys = Object.keys(missing);
    if (!keys.length) return Promise.resolve();
    return import("pillen").then(function (m) {
      var urls = m.bilder(keys.map(function (key) {
        var k = key.split("|");
        return { shape: k[0], color: k[1], color2: k[2], anzahl: Number(k[3]) };
      }));
      keys.forEach(function (key, i) {
        try { localStorage.setItem(CACHE + key, urls[i]); } catch (e) { /* voll: dann eben jedes Mal neu */ }
        missing[key].forEach(function (el) { paintThumb(el, urls[i]); });
      });
    });
  }

  function startBowl() {
    var canvas = $("schale-canvas");
    if (!canvas) return Promise.resolve();
    var items = JSON.parse($("schale-daten").textContent);
    var name = $("schale-name"), nameTimer = null;
    return import("pillen").then(function (m) {
      // Was waehrend des Ladens abgehakt wurde, gehoert nicht mehr in die Schale
      items.forEach(function (p) {
        var input = document.querySelector('input[data-intake="' + p.id + '"]');
        if (input) p.taken = input.checked;
      });
      // Erst sichtbar machen: eine ausgeblendete Zeichenflaeche hat keine Groesse
      $("schale").classList.add("in3d");
      schale = m.schale(canvas, items, {
        anzeigen: function (id) {
          clearTimeout(nameTimer);
          var p = items.find(function (x) { return x.id === id; });
          name.hidden = !p;
          if (!p) return;
          name.textContent = p.name + " · " + p.text;
          replay(name, "bump");
          buzz(6);
          var input = document.querySelector('input[data-intake="' + id + '"]');
          if (input) replay(input.closest(".check"), "hint");
          nameTimer = setTimeout(function () { name.hidden = true; }, 2600);
        }
      });
    }).catch(function (err) {
      $("schale").classList.remove("in3d");
      $("schale").classList.add("ohne3d");
      throw err;
    });
  }

  function startJars() {
    var jars = document.querySelectorAll("[data-dose]");
    if (!jars.length) return Promise.resolve();
    jarDialog();
    return import("pillen").then(function (m) { pillen = m; regal = m.dosen(Array.prototype.slice.call(jars)); });
  }

  // ------------------------------------------------------------ Dose im Grossformat, Produktsuche per KI
  var pillen = null, regal = null;

  function jarDialog() {
    var dialog = $("dose-dialog"), form = $("dose-ki"), stand = $("dose-stand");
    var view = null, canvas = null, card = null, data = null, timer = null;
    var url = function () { return "/api/behaelter/" + data.id; };

    function say(text, cls) {
      if (!stand) return;
      stand.hidden = !text;
      stand.textContent = text || "";
      stand.className = "dose-stand" + (cls ? " " + cls : "");
      if (text) stand.scrollIntoView({ block: "nearest" });
    }

    function cell(row, tag, text) { var el = document.createElement(tag); el.textContent = text; row.appendChild(el); }

    function fill() {
      var c = data.container, box = $("dose-werte");
      $("dose-name").textContent = data.name;
      $("dose-marke").textContent = [data.brand || (c && c.brand), data.packung, c && c.dose].filter(Boolean).join(" · ");
      box.textContent = "";
      if (c && c.facts.length) {
        var table = document.createElement("table");
        table.className = "dose-werte";
        table.createCaption().textContent = "Pro Tagesdosis laut " + (c.origin === "foto" ? "Foto" : "Produktseite");
        c.facts.forEach(function (f) { var row = table.insertRow(); cell(row, "th", f.name); cell(row, "td", f.amount); });
        box.appendChild(table);
      }
      var link = $("dose-quelle");
      link.hidden = !(c && /^https:\/\//.test(c.source_url));
      if (!link.hidden) link.href = c.source_url;
      if (form) {
        $("dose-ki-titel").textContent = c ? "Nicht deine Dose?" : "Echtes Etikett holen";
        $("dose-weg").hidden = !c;
      }
    }

    function show() {
      if (!pillen) return;
      try {
        canvas = document.createElement("canvas");
        canvas.tabIndex = 0;
        canvas.setAttribute("role", "img");
        canvas.setAttribute("aria-label", "3D-Ansicht. Ziehen dreht, Antippen öffnet den Deckel.");
        canvas.addEventListener("dose", function (event) { $("dose-deckel").textContent = event.detail ? "Zumachen" : "Aufmachen"; });
        $("dose-buehne").prepend(canvas);
        view = pillen.ansicht(canvas, data);
      } catch (err) { console.warn("3D nicht verfügbar:", err); canvas.remove(); view = null; }
      $("dose-buehne").hidden = !view;
      $("dose-deckel").textContent = "Aufmachen";
    }

    function busy(on) { if (form) form.querySelectorAll("button, input").forEach(function (el) { el.disabled = on; }); }

    // Neues Ergebnis in Karte und Ansicht uebernehmen
    function apply(container) {
      data.container = container;
      card.dataset.dose = JSON.stringify(data);
      if (regal) regal.erneuern(card);
      if (view) view.setzen(data);
      fill();
    }

    function answer(r) {
      return r.json().catch(function () { return {}; }).then(function (body) {
        if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Das hat nicht geklappt.");
        return body;
      });
    }

    function follow(state) {
      clearTimeout(timer);
      if (state.running) {
        busy(true);
        say(state.step + " …", "laeuft");
        var id = data.id;
        timer = setTimeout(function () {
          fetch(url()).then(answer).then(function (next) {
            if (!dialog.open || data.id !== id) return;
            follow(next);
            if (!next.running && !next.error) { apply(next.container); say("Fertig. So sieht deine Dose aus."); buzz(20); }
          }).catch(function () { timer = setTimeout(function () { if (dialog.open) follow(state); }, 4000); });
        }, 1500);
        return;
      }
      busy(false);
      say(state.error, state.error ? "fehler" : "");
    }

    // Handyfotos sind zu gross fuer nginx (1 MB); 2000 px reichen fuer ein scharfes Etikett
    function shrink(file) {
      return createImageBitmap(file).then(function (bitmap) {
        var scale = Math.min(1, 2000 / Math.max(bitmap.width, bitmap.height)), c = document.createElement("canvas");
        c.width = Math.round(bitmap.width * scale);
        c.height = Math.round(bitmap.height * scale);
        c.getContext("2d").drawImage(bitmap, 0, 0, c.width, c.height);
        return new Promise(function (resolve, reject) {
          (function attempt(quality) {
            c.toBlob(function (blob) {
              if (!blob) reject(new Error("toBlob"));
              else if (blob.size > 950000 && quality > 0.35) attempt(quality - 0.12);
              else resolve(blob);
            }, "image/jpeg", quality);
          })(0.86);
        });
      });
    }

    function send(path, body) {
      busy(true);
      fetch(url() + path, { method: "POST", body: body }).then(answer).then(follow)
        .catch(function (err) { busy(false); say(err.message, "fehler"); });
    }

    document.querySelectorAll("[data-dose-auf]").forEach(function (button) {
      button.addEventListener("click", function () {
        card = button.querySelector("canvas");
        data = JSON.parse(card.dataset.dose);
        if (form) form.reset();
        say("");
        busy(false);
        fill();
        dialog.showModal();
        dialog.scrollTop = 0;
        show();
        if (form) fetch(url()).then(answer).then(function (state) { if (dialog.open && state.running) follow(state); }).catch(function () {});
      });
    });
    dialog.addEventListener("close", function () {
      clearTimeout(timer);
      if (view) view.ende();
      if (canvas) canvas.remove();
      view = canvas = null;
    });
    dialog.addEventListener("click", function (event) { if (event.target === dialog) dialog.close(); });
    $("dose-zu").addEventListener("click", function () { dialog.close(); });
    $("dose-deckel").addEventListener("click", function () { if (view) view.oeffnen(); });
    if (!form) return;
    form.addEventListener("submit", function (event) { event.preventDefault(); send("/suchen", new FormData(form)); });
    $("dose-foto").addEventListener("change", function () {
      if (!this.files.length) return;
      busy(true);
      say("Foto wird vorbereitet …", "laeuft");
      shrink(this.files[0]).then(function (blob) {
        var body = new FormData();
        body.append("image", blob, "dose.jpg");
        send("/foto", body);
      }).catch(function () { busy(false); say("Das Foto lässt sich nicht lesen.", "fehler"); });
      this.value = "";
    });
    $("dose-weg").addEventListener("click", function () {
      fetch(url(), { method: "DELETE" }).then(answer).then(function () { apply(null); say(""); }).catch(function (err) { say(err.message, "fehler"); });
    });
  }

  function startPreview() {
    var canvas = $("vorschau"), form = $("sup-form");
    if (!canvas) return Promise.resolve();
    var look = function () {
      return { shape: form.elements.shape.value, color: form.elements.color.value, color2: form.elements.color2.value };
    };
    var second = function () { $("color2-label").hidden = ["kapsel", "pulver", "softgel"].indexOf(look().shape) < 0; };
    second();
    return import("pillen").then(function (m) {
      var paint = m.vorschau(canvas, look());
      form.addEventListener("input", function (event) {
        if (["shape", "color", "color2"].indexOf(event.target.name) < 0) return;
        second();
        paint(look());
      });
    });
  }

  // Ohne WebGL (oder altem Browser) bleibt die Seite mit SVG-Bildern und Balken voll nutzbar
  [startBowl, startJars, startPreview, thumbs].reduce(function (chain, start) {
    return chain.then(start).catch(function (err) { console.warn("3D nicht verfügbar:", err); });
  }, Promise.resolve()).then(function () { document.documentElement.classList.add("bereit"); });
})();
