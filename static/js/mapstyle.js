/* Shared MapLibre style for Cornerwatch maps. No glyphs or sprites are needed, so the
   map renders without any third-party service; a raster basemap is optional. */
(function (global) {
  "use strict";

  function absolute(url) {
    if (!url) return url;
    if (/^https?:\/\//.test(url)) return url;
    return global.location.origin + url;
  }

  function matchExpression(property, colors, fallback) {
    var expr = ["match", ["coalesce", ["get", property], ""]];
    Object.keys(colors).forEach(function (key) {
      if (key === "") return;
      expr.push(key, colors[key]);
    });
    expr.push(fallback);
    return expr;
  }

  function style(config) {
    var sources = {};
    var layers = [
      { id: "background", type: "background", paint: { "background-color": "#eef0ec" } },
    ];

    if (config.basemapTiles) {
      sources.basemap = {
        type: "raster",
        tiles: [config.basemapTiles],
        tileSize: 256,
        maxzoom: 19,
        attribution: config.basemapAttribution || "",
      };
      layers.push({
        id: "basemap",
        type: "raster",
        source: "basemap",
        paint: { "raster-saturation": -0.35, "raster-opacity": 0.9 },
      });
    }

    if (config.referenceTiles) {
      sources.reference = { type: "vector", tiles: [absolute(config.referenceTiles)], minzoom: 0, maxzoom: 20 };
      layers.push(
        {
          id: "reference-fill",
          type: "fill",
          source: "reference",
          "source-layer": "reference",
          filter: ["==", ["get", "dim"], 2],
          paint: { "fill-color": ["get", "color"], "fill-opacity": 0.28 },
        },
        {
          id: "reference-outline",
          type: "line",
          source: "reference",
          "source-layer": "reference",
          filter: ["==", ["get", "dim"], 2],
          minzoom: 13,
          paint: { "line-color": "#c5ccd2", "line-width": 0.6 },
        },
        {
          id: "reference-casing",
          type: "line",
          source: "reference",
          "source-layer": "reference",
          filter: ["==", ["get", "dim"], 1],
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#ffffff",
            "line-width": ["interpolate", ["exponential", 1.6], ["zoom"], 12, 2, 16, 14, 19, 46],
          },
        },
        {
          id: "reference-line",
          type: "line",
          source: "reference",
          "source-layer": "reference",
          filter: ["==", ["get", "dim"], 1],
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": ["get", "color"],
            "line-width": ["interpolate", ["exponential", 1.6], ["zoom"], 12, 0.6, 16, 2.2, 19, 5],
          },
        }
      );
    }

    sources.monuments = { type: "vector", tiles: [absolute(config.monumentTiles)], minzoom: 0, maxzoom: 20 };
    var statusColor = matchExpression("status", config.statusColors, config.statusColors[""] || "#5c6b7a");
    layers.push(
      {
        id: "monuments-halo",
        type: "circle",
        source: "monuments",
        "source-layer": "monuments",
        filter: ["!=", ["get", "status"], ""],
        paint: {
          "circle-color": statusColor,
          "circle-opacity": 0.18,
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 12, 5, 16, 13, 19, 22],
        },
      },
      {
        id: "monuments-circle",
        type: "circle",
        source: "monuments",
        "source-layer": "monuments",
        paint: {
          "circle-color": statusColor,
          "circle-radius": [
            "interpolate", ["linear"], ["zoom"],
            10, ["case", ["==", ["get", "status"], ""], 1.4, 2.6],
            15, ["case", ["==", ["get", "status"], ""], 3.6, 6],
            19, ["case", ["==", ["get", "status"], ""], 7, 10],
          ],
          "circle-stroke-color": ["case", ["boolean", ["get", "priority"], false], "#e0b55a", "#ffffff"],
          "circle-stroke-width": ["case", ["boolean", ["get", "priority"], false], 2.5, 1.2],
          "circle-opacity": ["case", ["==", ["get", "status"], ""], 0.75, 1],
        },
      }
    );

    return { version: 8, sources: sources, layers: layers };
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      if (key === "text") node.textContent = attrs[key];
      else if (key === "class") node.className = attrs[key];
      else node.setAttribute(key, attrs[key]);
    });
    (children || []).forEach(function (child) {
      if (child == null) return;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function progress(filed, referenced, total, waiting) {
    var pct = function (n) { return total ? Math.round((n * 100) / total) : 0; };
    var bar = el("div", { class: "progress" }, [
      el("i", { class: "p-filed", style: "width:" + pct(filed) + "%" }),
      el("i", { class: "p-ref", style: "width:" + pct(Math.max(referenced - filed, 0)) + "%" }),
      el("i", { class: "p-wait", style: "width:" + pct(waiting) + "%" }),
    ]);
    var label = el("div", {
      class: "progress-label",
      text: filed + "/" + total + " filed" + (waiting ? " · " + waiting + " waiting" : ""),
    });
    var wrap = el("div", {}, [bar, label]);
    return wrap;
  }

  function countdownText(p) {
    if (p.urgency === "closed" || p.urgency === "ready") return "✓";
    if (p.urgency === "clear") return "–";
    if (p.days === null || p.days === undefined) return "?";
    if (p.days === 0) return "today";
    if (p.days > 0) return p.days + "d";
    return Math.abs(p.days) + "d in";
  }

  function countdownParts(p) {
    if (p.urgency === "closed") return { number: "✓", label: "closed" };
    if (p.urgency === "ready") return { number: "✓", label: "ready" };
    if (p.urgency === "clear") return { number: "–", label: "clear" };
    if (p.days === null || p.days === undefined) return { number: "?", label: "no date" };
    if (p.days === 0) return { number: "0", label: "today" };
    if (p.days > 0) return { number: String(p.days), label: p.days === 1 ? "day left" : "days left" };
    return { number: String(-p.days), label: p.days === -1 ? "day in" : "days in" };
  }

  global.Cornerwatch = {
    countdownParts: countdownParts,
    style: style,
    el: el,
    progress: progress,
    absolute: absolute,
    countdownText: countdownText,
  };
})(window);
