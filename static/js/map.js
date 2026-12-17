/* Cornerwatch work-zone map: projects with countdowns, monuments by lifecycle status. */
(function () {
  "use strict";

  var config = JSON.parse(document.getElementById("map-config").textContent);
  var CW = window.Cornerwatch;
  var el = CW.el;
  var listEl = document.getElementById("project-list");
  var summaryEl = document.getElementById("map-summary");
  var features = [];
  var markers = [];
  var activeId = null;
  var popup = null;
  var filter = "action";

  var URGENCY_ORDER = ["overdue", "critical", "warning", "unscheduled", "scheduled", "referenced", "construction", "ready", "clear"];

  var map = new maplibregl.Map({
    container: "map",
    style: CW.style(config),
    center: config.center,
    zoom: config.zoom,
    attributionControl: { compact: true },
    hash: false,
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-left");
  window.cornerwatchMap = map;

  function urgencyColor(key) {
    return config.urgencyColors[key] || "#6b7f99";
  }

  function matches(p) {
    if (filter === "all") return true;
    if (filter === "upcoming") return p.days !== null && p.days >= 0 && ["ready", "clear"].indexOf(p.urgency) === -1;
    return (
      ["identified", "requested", "ready"].indexOf(p.stage) !== -1 ||
      ["overdue", "critical"].indexOf(p.urgency) !== -1
    );
  }

  function sortKey(p) {
    var u = URGENCY_ORDER.indexOf(p.urgency);
    var d = p.days === null || p.days === undefined ? 9999 : p.days;
    return [u === -1 ? 99 : u, d];
  }

  function sorted(list) {
    return list.slice().sort(function (a, b) {
      var ka = sortKey(a.properties), kb = sortKey(b.properties);
      if (filter === "upcoming") return (a.properties.days || 0) - (b.properties.days || 0);
      return ka[0] - kb[0] || ka[1] - kb[1];
    });
  }

  function renderList() {
    listEl.textContent = "";
    var counts = { action: 0, upcoming: 0, all: 0 };
    var saved = filter;
    ["action", "upcoming", "all"].forEach(function (f) {
      filter = f;
      counts[f] = features.filter(function (x) { return matches(x.properties); }).length;
    });
    filter = saved;
    document.querySelectorAll("[data-count]").forEach(function (node) {
      node.textContent = counts[node.getAttribute("data-count")];
    });
    var visible = sorted(features.filter(function (f) { return matches(f.properties); }));
    if (!visible.length) {
      listEl.appendChild(el("li", { class: "empty", text: "No projects match this filter." }));
      return;
    }
    visible.forEach(function (f) {
      var p = f.properties;
      var parts = CW.countdownParts(p);
      var chip = el("span", { class: "countdown u-" + p.urgency }, [
        el("b", { text: parts.number }),
        el("span", { text: parts.label }),
      ]);
      var body = el("div", {}, [
        el("div", { class: "map-item__title", text: p.name }),
        el("div", { class: "map-item__meta", text: p.number + " · " + p.urgencyLabel + " · " + p.total + " monument" + (p.total === 1 ? "" : "s") }),
        p.total ? CW.progress(p.filed, p.referenced, p.total, p.waiting) : el("div", { class: "progress-label", text: "No monuments in the work zone" }),
      ]);
      var item = el("li", { class: "map-item" + (p.id === activeId ? " is-active" : ""), tabindex: "0", "data-id": p.id }, [chip, body]);
      item.addEventListener("click", function () { select(p.id, true); });
      item.addEventListener("keydown", function (e) { if (e.key === "Enter") select(p.id, true); });
      listEl.appendChild(item);
    });
  }

  function popupFor(p) {
    var links = el("div", { class: "btn-row" }, [
      el("a", { class: "btn btn--sm btn--primary", href: p.url, text: "Open project" }),
      p.total ? el("a", { class: "btn btn--sm", href: p.fieldUrl, text: "Field packet" }) : null,
    ]);
    return el("div", { class: "popup" }, [
      el("h3", { text: p.name }),
      el("p", { class: "muted", text: p.number + " · " + p.kind }),
      el("p", {}, [
        el("span", { class: "pill pill--" + p.urgency, text: p.urgencyLabel }),
        " ",
        el("span", { text: p.countdown }),
      ]),
      p.total ? CW.progress(p.filed, p.referenced, p.total, p.waiting) : el("p", { text: "No monuments in the work zone." }),
      el("p", { class: "muted small", text: p.stageLabel + (p.engineer ? " · " + p.engineer : "") }),
      links,
    ]);
  }

  function select(id, fly) {
    var feature = features.find(function (f) { return f.properties.id === id; });
    if (!feature) return;
    if (activeId !== null) map.setFeatureState({ source: "projects", id: activeId }, { active: false });
    activeId = id;
    map.setFeatureState({ source: "projects", id: id }, { active: true });
    var p = feature.properties;
    if (fly) {
      var b = p.bbox;
      map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 90, maxZoom: 17, duration: 700 });
    }
    if (popup) popup.remove();
    popup = new maplibregl.Popup({ offset: 14, maxWidth: "300px" })
      .setLngLat(p.label)
      .setDOMContent(popupFor(p))
      .addTo(map);
    listEl.querySelectorAll(".map-item").forEach(function (node) {
      node.classList.toggle("is-active", String(node.getAttribute("data-id")) === String(id));
    });
    var activeNode = listEl.querySelector(".is-active");
    if (activeNode && activeNode.scrollIntoView) activeNode.scrollIntoView({ block: "nearest" });
  }

  function addMarkers() {
    markers.forEach(function (m) { m.remove(); });
    markers = [];
    features.forEach(function (f) {
      var p = f.properties;
      if (p.urgency === "clear") return;
      var node = el("div", { class: "cd-marker", style: "--cd:" + urgencyColor(p.urgency), title: p.name + " — " + p.countdown, text: CW.countdownText(p) });
      node.addEventListener("click", function (e) { e.stopPropagation(); select(p.id, false); });
      markers.push(new maplibregl.Marker({ element: node, anchor: "bottom", offset: [0, -4] }).setLngLat(p.label).addTo(map));
    });
  }

  function fitAll() {
    if (!features.length) return;
    var b = [Infinity, Infinity, -Infinity, -Infinity];
    features.forEach(function (f) {
      var x = f.properties.bbox;
      b = [Math.min(b[0], x[0]), Math.min(b[1], x[1]), Math.max(b[2], x[2]), Math.max(b[3], x[3])];
    });
    map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 60, duration: 0, maxZoom: 16 });
  }

  function monumentPopup(e) {
    var f = e.features[0];
    var p = f.properties;
    var statusLabel = p.status ? config.statusLabels[p.status] : "Not in an open project";
    var url = config.monumentUrl.replace("{id}", p.id);
    new maplibregl.Popup({ offset: 8, maxWidth: "260px" })
      .setLngLat(f.geometry.coordinates)
      .setDOMContent(
        el("div", { class: "popup" }, [
          el("h3", { class: "mono", text: p.identifier }),
          el("p", {}, [el("span", { class: "pill pill--" + (p.status || "excluded"), text: statusLabel })]),
          p.priority ? el("p", {}, [el("span", { class: "tag", text: "Priority corner" })]) : null,
          el("a", { class: "btn btn--sm", href: url, text: "Monument history" }),
        ])
      )
      .addTo(map);
  }

  map.on("load", function () {
    fetch(config.projectsUrl, { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        features = data.features;
        map.addSource("projects", { type: "geojson", data: data, promoteId: "id" });
        var color = ["match", ["get", "urgency"]];
        Object.keys(config.urgencyColors).forEach(function (k) { color.push(k, config.urgencyColors[k]); });
        color.push("#6b7f99");
        map.addLayer(
          {
            id: "projects-fill",
            type: "fill",
            source: "projects",
            paint: {
              "fill-color": color,
              "fill-opacity": ["case", ["boolean", ["feature-state", "active"], false], 0.5, ["boolean", ["feature-state", "hover"], false], 0.4, 0.26],
            },
          },
          "monuments-halo"
        );
        map.addLayer(
          {
            id: "projects-line",
            type: "line",
            source: "projects",
            paint: {
              "line-color": color,
              "line-width": ["case", ["boolean", ["feature-state", "active"], false], 3, 1.6],
            },
          },
          "monuments-halo"
        );
        var hovered = null;
        map.on("mousemove", "projects-fill", function (e) {
          map.getCanvas().style.cursor = "pointer";
          var id = e.features[0].id;
          if (hovered !== null && hovered !== id) map.setFeatureState({ source: "projects", id: hovered }, { hover: false });
          hovered = id;
          map.setFeatureState({ source: "projects", id: id }, { hover: true });
        });
        map.on("mouseleave", "projects-fill", function () {
          map.getCanvas().style.cursor = "";
          if (hovered !== null) map.setFeatureState({ source: "projects", id: hovered }, { hover: false });
          hovered = null;
        });
        map.on("click", "projects-fill", function (e) {
          if (map.queryRenderedFeatures(e.point, { layers: ["monuments-circle"] }).length) return;
          select(e.features[0].properties.id, false);
        });
        map.on("click", "monuments-circle", monumentPopup);
        map.on("mouseenter", "monuments-circle", function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", "monuments-circle", function () { map.getCanvas().style.cursor = ""; });

        var open = features.filter(function (f) { return f.properties.urgency !== "clear"; }).length;
        var waiting = features.reduce(function (n, f) { return n + (f.properties.waiting || 0); }, 0);
        summaryEl.textContent = open + " open project" + (open === 1 ? "" : "s") + " · " + waiting + " monument" + (waiting === 1 ? "" : "s") + " waiting for references";
        renderList();
        addMarkers();
        if (config.focusProject) select(config.focusProject, true);
        else fitAll();
        document.documentElement.setAttribute("data-map-ready", "1");
      })
      .catch(function () {
        summaryEl.textContent = "Projects could not be loaded. Check your connection.";
      });
  });

  document.querySelectorAll("[data-filter]").forEach(function (button) {
    button.addEventListener("click", function () {
      filter = button.getAttribute("data-filter");
      document.querySelectorAll("[data-filter]").forEach(function (b) {
        b.setAttribute("aria-pressed", String(b === button));
      });
      renderList();
    });
  });
})();
