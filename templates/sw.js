{% load static %}/* Cornerwatch service worker ({{ cache_version }}).
 * - App shell (CSS, scripts, icons, offline page) is precached.
 * - Field packets are network-first and fall back to the copy saved on this device.
 * - Photos and static files are cache-first.
 * Observations are queued by field.js in IndexedDB, not here.
 */
const SHELL = "cornerwatch-shell-{{ cache_version|slugify }}";
const FIELD = "cornerwatch-field";
const OFFLINE_URL = "{% url 'offline' %}";
const PRECACHE = [
  OFFLINE_URL,
  "{% static 'css/cornerwatch.css' %}",
  "{% static 'js/field.js' %}",
  "{% static 'img/logo.svg' %}",
  "{% static 'img/favicon.svg' %}",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("cornerwatch-shell-") && k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function isFieldPacket(url) {
  return /^\/projects\/\d+\/field\/$/.test(url.pathname);
}

async function networkFirst(request, cacheName) {
  try {
    const response = await fetch(request);
    if (response.ok && cacheName) {
      const cache = await caches.open(cacheName);
      cache.put(request, response.clone());
    }
    return response;
  } catch (err) {
    const cached = await caches.match(request, { ignoreSearch: true });
    if (cached) return cached;
    if (request.mode === "navigate") return caches.match(OFFLINE_URL);
    throw err;
  }
}

async function cacheFirst(request, cacheName) {
  const cached = await caches.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (response.ok) {
    const cache = await caches.open(cacheName);
    cache.put(request, response.clone());
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.mode === "navigate") {
    event.respondWith(networkFirst(request, isFieldPacket(url) ? FIELD : null));
  } else if (url.pathname.startsWith("/static/")) {
    event.respondWith(cacheFirst(request, SHELL));
  } else if (url.pathname.startsWith("/files/photos/")) {
    event.respondWith(cacheFirst(request, FIELD));
  }
});
