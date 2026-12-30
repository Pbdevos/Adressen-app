const CACHE_NAME = "adressen-shell-v1.2.0";
const SHELL = [
  "/",
  "/index.html",
  "/styles.css?v=1.2.0",
  "/app.js?v=1.2.0",
  "/manifest.webmanifest",
  "/icon-192.png?v=1.2.0",
  "/icon-512.png?v=1.2.0",
  "/icon-maskable-192.png?v=1.2.0",
  "/icon-maskable-512.png?v=1.2.0"
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return;
  }
  if (event.request.method !== "GET") {
    return;
  }
  event.respondWith(
    fetch(event.request).then(response => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE_NAME).then(cache => cache.put(event.request, copy));
      }
      return response;
    }).catch(async () => {
      const cached = await caches.match(event.request);
      if (cached) {
        return cached;
      }
      if (event.request.mode === "navigate") {
        const shell = await caches.match("/index.html");
        if (shell) {
          return shell;
        }
      }
      return new Response("Offline", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    })
  );
});
