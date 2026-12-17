/* Work-zone map on the project page. */
(function () {
  "use strict";
  var node = document.getElementById("minimap");
  if (!node || !window.maplibregl) return;
  var config = JSON.parse(document.getElementById("map-config").textContent);
  var CW = window.Cornerwatch;
  var style = CW.style(config);
  // On the project page the monuments come from the project GeoJSON, coloured by status.
  style.layers = style.layers.filter(function (l) { return l.source !== "monuments"; });
  delete style.sources.monuments;

  var map = new maplibregl.Map({
    container: node,
    style: style,
    center: config.center,
    zoom: config.zoom,
    attributionControl: { compact: true },
    cooperativeGestures: true,
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-left");

  var statusColor = ["match", ["get", "status"]];
  Object.keys(config.statusColors).forEach(function (k) { if (k) statusColor.push(k, config.statusColors[k]); });
  statusColor.push("#5c6b7a");
  var urgencyColor = ["match", ["get", "urgency"]];
  Object.keys(config.urgencyColors).forEach(function (k) { urgencyColor.push(k, config.urgencyColors[k]); });
  urgencyColor.push("#6b7f99");

  map.on("load", function () {
    fetch(config.projectUrl, { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        map.addSource("project", { type: "geojson", data: data });
        map.addLayer({ id: "zone-fill", type: "fill", source: "project", filter: ["==", ["get", "role"], "zone"], paint: { "fill-color": urgencyColor, "fill-opacity": 0.22 } });
        map.addLayer({ id: "zone-line", type: "line", source: "project", filter: ["==", ["get", "role"], "zone"], paint: { "line-color": urgencyColor, "line-width": 2 } });
        map.addLayer({
          id: "monuments",
          type: "circle",
          source: "project",
          filter: ["==", ["get", "role"], "monument"],
          paint: {
            "circle-color": statusColor,
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 13, 4, 17, 8, 20, 12],
            "circle-stroke-color": "#fff",
            "circle-stroke-width": 1.5,
          },
        });
        var zone = data.features[0];
        if (zone) {
          var b = zone.properties.bbox;
          map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, duration: 0, maxZoom: 18 });
        }
        map.on("click", "monuments", function (e) {
          var p = e.features[0].properties;
          new maplibregl.Popup({ offset: 8 })
            .setLngLat(e.features[0].geometry.coordinates)
            .setDOMContent(
              CW.el("div", { class: "popup" }, [
                CW.el("h3", { class: "mono", text: p.identifier }),
                CW.el("p", {}, [CW.el("span", { class: "pill pill--" + p.status, text: p.statusLabel })]),
                CW.el("a", { href: p.url, text: "Monument history" }),
              ])
            )
            .addTo(map);
        });
        map.on("mouseenter", "monuments", function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", "monuments", function () { map.getCanvas().style.cursor = ""; });
        document.documentElement.setAttribute("data-map-ready", "1");
      });
  });
})();
