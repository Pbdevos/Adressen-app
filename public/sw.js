const CACHE_NAME = "adressen-shell-v1.5.0";
const SHELL = [
  "/",
  "/index.html",
  "/styles.css?v=1.5.0",
  "/app.js?v=1.5.0",
  "/manifest.webmanifest",
  "/icon-192.png?v=1.5.0",
  "/icon-512.png?v=1.5.0",
  "/icon-maskable-192.png?v=1.5.0",
  "/icon-maskable-512.png?v=1.5.0"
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

self.addEventListener("push", event => {
  let payload = {};
  if (event.data) {
    try {
      const parsed = event.data.json();
      payload = parsed && typeof parsed === "object" ? parsed : { body: String(parsed) };
    } catch {
      payload = { body: event.data.text() };
    }
  }
  event.waitUntil(self.registration.showNotification(payload.title || "Adressen", {
    body: payload.body || "Test pushbericht",
    icon: payload.icon || "/icon-192.png",
    badge: "/icon-maskable-192.png",
    tag: payload.tag || "adressen-debug",
    data: payload.data || { url: "/" },
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  let requested;
  try {
    requested = new URL(event.notification.data?.url || "/", self.location.origin);
  } catch {
    requested = new URL("/", self.location.origin);
  }
  const target = requested.origin === self.location.origin ? requested.href : `${self.location.origin}/`;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(clients => {
      const client = clients.find(candidate => new URL(candidate.url).origin === self.location.origin);
      if (client) {
        return client.navigate(target).then(() => client.focus());
      }
      return self.clients.openWindow(target);
    })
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
