/* Ratsinfo-Archiv Aldersbach - map component.
 * Hand-edited source: tools/site/map.js (copied to archive/assets/ by the build).
 *
 * Every element with [data-map] becomes a Leaflet map once it scrolls into view:
 *   data-map="all"    all pins, clustered, filterable via <select id="map-topic">
 *   data-map="items"  only the pins of the item ids in data-items (JSON array)
 *   data-map="research"  the shapes in data-shapes; checkboxes [data-feature] switch them
 *   data-map="wiki"   one pin per wiki article (data-pins); follows the "wikifilter" event of app.js
 * Leaflet + markercluster are vendored (vendor/) and loaded on first use only.
 * Tiles: first reachable provider of basemap.de -> OSM-DE -> CARTO -> OSM.org.
 * Data: window.ARCHIVE_GEO from data/map-data.js (tools/build_archive.py). */
(function () {
  "use strict";

  var ROOT = document.documentElement.getAttribute("data-root") || "";
  var SITE = document.documentElement.getAttribute("data-site") || ROOT;
  var LANG = document.documentElement.getAttribute("data-lang") || "de";
  var STR = {
    en: { open: "Open decision", pdf: "Source PDF", article: "Open article",
          fail: "The map could not be loaded (offline, or the tile services are blocked). The place links on each decision still open OpenStreetMap." },
    de: { open: "Beschluss öffnen", pdf: "Quell-PDF", article: "Artikel öffnen",
          fail: "Die Karte konnte nicht geladen werden (offline oder die Tile-Services sind blockiert). Die Ortslinks bei jedem Beschluss öffnen weiterhin OpenStreetMap." }
  }[LANG] || {};
  var PROVIDERS = [
    { tiles: "https://sgx.geodatenzentrum.de/wmts_basemapde/tile/1.0.0/de_basemapde_web_raster_farbe/default/GLOBAL_WEBMERCATOR/{z}/{y}/{x}.png",
      attr: 'Hintergrund &copy; GeoBasis-DE / BKG (<a href="https://www.basemap.de">basemap.de</a>) | Flurst&uuml;cke &copy; BayernAtlas (ALKIS)' },
    { tiles: "https://tile.openstreetmap.de/{z}/{x}/{y}.png",
      attr: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende | Flurst&uuml;cke &copy; BayernAtlas (ALKIS)' },
    { tiles: "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
      attr: '&copy; OpenStreetMap contributors &copy; CARTO | Flurst&uuml;cke &copy; BayernAtlas (ALKIS)' },
    { tiles: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      attr: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | Flurst&uuml;cke &copy; BayernAtlas (ALKIS)' }
  ];
  var CENTER = [48.587, 13.09];
  var leafletP = null, clusterP = null, providerP = null;

  function esc(s) {
    s = (s === undefined || s === null) ? "" : String(s);
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function items() { return (window.ARCHIVE_GEO && window.ARCHIVE_GEO.items) || []; }

  // resolves once the stylesheet has applied: Leaflet measures the container on creation
  function loadCss(href) {
    return new Promise(function (resolve) {
      var l = document.createElement("link"); l.rel = "stylesheet"; l.href = SITE + href;
      l.onload = resolve; l.onerror = resolve;
      document.head.appendChild(l);
    });
  }
  function loadJs(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement("script"); s.src = SITE + src; s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  function loadLeaflet() {
    if (!leafletP) {
      leafletP = Promise.all([loadCss("vendor/leaflet/leaflet.css"), loadJs("vendor/leaflet/leaflet.js")]);
      leafletP.catch(function () { leafletP = null; });
    }
    return leafletP;
  }
  function loadCluster() {
    if (!clusterP) {
      clusterP = Promise.all([
        loadCss("vendor/markercluster/MarkerCluster.css"),
        loadCss("vendor/markercluster/MarkerCluster.Default.css"),
        loadLeaflet().then(function () { return loadJs("vendor/markercluster/leaflet.markercluster.js"); })
      ]);
      clusterP.catch(function () { clusterP = null; });
    }
    return clusterP;
  }

  function probe(url) {
    return new Promise(function (resolve) {
      var img = new Image(), done = false;
      var t = setTimeout(function () { if (!done) { done = true; resolve(false); } }, 5000);
      img.onload = function () { if (!done) { done = true; clearTimeout(t); resolve(true); } };
      img.onerror = function () { if (!done) { done = true; clearTimeout(t); resolve(false); } };
      img.src = url;
    });
  }
  function pickProvider() {
    if (providerP) return providerP;
    var i = 0;
    function next() {
      if (i >= PROVIDERS.length) return Promise.resolve(null);
      var p = PROVIDERS[i++];
      return probe(p.tiles.replace("{z}", "12").replace("{y}", "1413").replace("{x}", "2199"))
        .then(function (ok) { return ok ? p : next(); });
    }
    providerP = next();
    return providerP;
  }

  function cssVar(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }
  function pinColor(pin) {
    if (!pin.local) return cssVar("--pin-ext", "#8a8f98");
    return pin.approx ? cssVar("--pin-approx", "#c47a12") : cssVar("--pin-exact", "#1d5c63");
  }

  function makeMap(el, provider) {
    var map = L.map(el, { scrollWheelZoom: false, zoomControl: true });
    L.Icon.Default.imagePath = SITE + "vendor/leaflet/images/";
    L.tileLayer(provider.tiles, { maxZoom: 19, attribution: provider.attr }).addTo(map);
    // wheel zoom only after the user has engaged with the map (no scroll traps)
    map.once("focus click", function () { map.scrollWheelZoom.enable(); });
    return map;
  }

  function marker(item, pin) {
    var c = pinColor(pin);
    var label = LANG === "de" ? (item.g || item.s) : item.s;
    var m = L.circleMarker([pin.lat, pin.lon], {
      color: c, weight: 2, fillColor: c, fillOpacity: 0.4, radius: pin.local ? (pin.approx ? 7 : 8) : 6
    });
    m.bindPopup(
      "<div class='bamap-popup'><b>" + esc(pin.name) + (pin.approx ? " *" : "") + "</b>" +
      "<span class='k'>" + esc(item.d) + " &middot; TOP " + esc(item.t) + "</span><br>" +
      esc(label).slice(0, 170) + "<br>" +
      "<a href='" + esc(ROOT + item.p) + "'>" + esc(STR.open) + "</a> &middot; " +
      "<a href='" + esc(SITE + item.pg) + "'>" + esc(STR.pdf) + "</a></div>", { maxWidth: 300 });
    return m;
  }

  function fail(host) {
    host.innerHTML = "<div class='bamap-note'><p>" + esc(STR.fail) + "</p></div>";
  }

  function mountAll(host) {
    var sel = document.getElementById("map-topic");
    var cluster = null;
    function fill() {
      var topic = sel ? sel.value : "";
      cluster.clearLayers();
      items().forEach(function (it) {
        if (topic && it.tp !== topic) return;
        (it.geo || []).forEach(function (pin) { cluster.addLayer(marker(it, pin)); });
      });
    }
    loadCluster().then(pickProvider).then(function (provider) {
      if (!provider) throw new Error("no tiles");
      host.innerHTML = "";
      var map = makeMap(host, provider);
      map.setView(CENTER, 12);
      cluster = L.markerClusterGroup({ maxClusterRadius: 38, showCoverageOnHover: false });
      fill();
      map.addLayer(cluster);
      if (sel) sel.addEventListener("change", fill);
    }).catch(function () { fail(host); });
  }

  function mountItems(host) {
    var ids;
    try { ids = JSON.parse(host.getAttribute("data-items") || "[]"); } catch (e) { ids = []; }
    var wanted = items().filter(function (it) { return ids.indexOf(it.id) !== -1; });
    if (!wanted.length) { host.hidden = true; return; }
    loadLeaflet().then(pickProvider).then(function (provider) {
      if (!provider) throw new Error("no tiles");
      host.innerHTML = "";
      var map = makeMap(host, provider);
      var pts = [];
      wanted.forEach(function (it) {
        (it.geo || []).forEach(function (pin) {
          if (host.hasAttribute("data-local-only") && !pin.local && wanted.length > 1) return;
          marker(it, pin).addTo(map);
          pts.push([pin.lat, pin.lon]);
        });
      });
      if (pts.length === 1) map.setView(pts[0], 16);
      else map.fitBounds(L.latLngBounds(pts), { padding: [28, 28], maxZoom: 16 });
    }).catch(function () { fail(host); });
  }

  function mountResearch(host) {
    var shapes = JSON.parse(host.getAttribute("data-shapes") || "[]");
    loadLeaflet().then(pickProvider).then(function (provider) {
      if (!provider) throw new Error("no tiles");
      host.innerHTML = "";
      var map = makeMap(host, provider), layers = {}, bands = [], all = [];
      shapes.forEach(function (s) {
        var group = L.layerGroup(), line = null;
        if (s.kind === "area" && !(s.areas && s.areas.length)) line = L.polygon(s.points, { color: s.colour, weight: 2, fillOpacity: 0.2 });
        else if (s.kind === "corridor") {
          line = L.polyline(s.points, { color: s.colour, opacity: 0.35, lineCap: "butt" });
          bands.push({ line: line, width: s.width || 200 });
        } else if (s.kind === "line") line = L.polyline(s.points, { color: s.colour, weight: 4 });
        if (line) group.addLayer(line.bindTooltip(esc(s.name), { sticky: true }));
        if (s.labels || s.kind === "points" || (s.areas && s.areas.length)) s.points.forEach(function (p, i) {
          var area = s.areas && s.areas[i];
          if (area) {
            group.addLayer(L.polygon(area.ring, { color: s.colour, weight: 2, fillOpacity: 0.3 }).bindTooltip(esc(s.labels[i]), { sticky: true }));
            all = all.concat(area.ring);
            if (!area.dot) return;
          }
          group.addLayer(L.circleMarker(p, { radius: 4, color: "#fff", weight: 1, fillColor: s.colour, fillOpacity: 1 })
            .bindTooltip(esc(s.name) + (s.labels ? ": " + esc(s.labels[i]) : "")));
        });
        layers[s.id] = group.addTo(map);
        all = all.concat(s.points);
      });
      // a corridor is as wide on the screen as on the ground
      function widths() {
        var metres = 40075016.686 * Math.cos(map.getCenter().lat * Math.PI / 180) / Math.pow(2, map.getZoom() + 8);
        bands.forEach(function (b) { 
          b.line.setStyle({ weight: Math.max(5, b.width / metres) });
          if (map.hasLayer(b.line)) b.line.bringToBack();  // the exact lines stay on top
        });
      }
      map.on("zoomend", widths);
      map.fitBounds(L.latLngBounds(all), { padding: [24, 24], maxZoom: 16 });
      widths();
      Array.prototype.forEach.call(document.querySelectorAll("[data-feature]"), function (box) {
        function apply() {
          var g = layers[box.getAttribute("data-feature")];
          if (g) { if (box.checked) g.addTo(map); else map.removeLayer(g); widths(); }
        }
        box.addEventListener("change", apply);
        apply();
      });
    }).catch(function () { fail(host); });
  }

  function mountWiki(host) {
    var pins = JSON.parse(host.getAttribute("data-pins") || "[]");
    loadLeaflet().then(pickProvider).then(function (provider) {
      if (!provider) throw new Error("no tiles");
      host.innerHTML = "";
      var map = makeMap(host, provider), marks = {}, pts = [];
      pins.forEach(function (p) {
        var chip = document.querySelector(".wchip.cat-" + p.cat + " svg");
        var icon = L.divIcon({ className: "", iconSize: [26, 26], iconAnchor: [13, 13],
          html: "<span class='wpin cat-" + esc(p.cat) + "'>" + (chip ? chip.outerHTML : "") + "</span>" });
        marks[p.slug] = L.marker([p.lat, p.lon], { icon: icon, title: p.title })
          .bindPopup("<div class='bamap-popup'><b>" + esc(p.title) + "</b>" + (p.status ? "<br>" + esc(p.status) : "") +
                     "<br><a href='" + esc(p.slug) + ".html'>" + esc(STR.article) + "</a></div>").addTo(map);
        pts.push([p.lat, p.lon]);
      });
      if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 15 }); else map.setView(CENTER, 12);
      function only(shown) {
        Object.keys(marks).forEach(function (slug) {
          if (shown.indexOf(slug) !== -1) marks[slug].addTo(map); else map.removeLayer(marks[slug]);
        });
      }
      document.addEventListener("wikifilter", function (e) { only(e.detail); });
      only(Array.prototype.map.call(document.querySelectorAll("[data-wgrid] .wcard:not([hidden])"), function (c) { return c.dataset.slug; }));
    }).catch(function () { fail(host); });
  }

  function mount(host) {
    if (host._mounted) return;
    host._mounted = true;
    var kind = host.getAttribute("data-map");
    if (kind === "all") mountAll(host); else if (kind === "research") mountResearch(host); else if (kind === "wiki") mountWiki(host); else mountItems(host);
  }

  function boot() {
    if (!window.ARCHIVE_GEO) return;
    var hosts = Array.prototype.slice.call(document.querySelectorAll("[data-map]"));
    if (!hosts.length) return;
    // fill the topic filter of the overview map
    var sel = document.getElementById("map-topic");
    if (sel) {
      var topics = {};
      items().forEach(function (it) { topics[it.tp] = 1; });
      Object.keys(topics).sort().forEach(function (t) { sel.add(new Option(t, t)); });
    }
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) { if (e.isIntersecting) { io.unobserve(e.target); mount(e.target); } });
      }, { rootMargin: "250px" });
      hosts.forEach(function (h) { io.observe(h); });
    } else {
      hosts.forEach(mount);
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
