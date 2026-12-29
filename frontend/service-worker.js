const CACHE_NAME = "smart-study-shell-v10";
const APP_SHELL = [
  "/",
  "/manifest.webmanifest",
  "/assets/css/style.css",
  "/assets/css/auth.css",
  "/assets/css/chat-contrast.css",
  "/assets/css/atelier.css",
  "/assets/css/focus.css",
  "/assets/css/aesthetic.css",
  "/assets/css/polish.css",
  "/assets/css/studio.css",
  "/assets/css/timer.css",
  "/assets/js/auth.js",
  "/assets/js/app.js",
  "/assets/js/focus.js",
  "/assets/js/timer.js",
  "/assets/icons/smart-study.svg",
  "/assets/icons/study-orbit.svg",
  "/assets/icons/ui.svg",
  "/assets/icons/smart-study-192.png",
  "/assets/icons/smart-study-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key.startsWith("smart-study-shell-") && key !== CACHE_NAME)
        .map((key) => caches.delete(key))
    ))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;

  if (request.mode === "navigate") {
    event.respondWith(fetch(request).then((response) => {
      const copy = response.clone();
      caches.open(CACHE_NAME).then((cache) => cache.put("/", copy));
      return response;
    }).catch(async () => (await caches.match("/")) || Response.error()));
    return;
  }

  // Network-first for assets so UI updates appear immediately while keeping offline fallback.
  event.respondWith(fetch(request).then((response) => {
    if (response.ok) {
      const copy = response.clone();
      caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
    }
    return response;
  }).catch(async () => (await caches.match(request)) || Response.error()));
});
