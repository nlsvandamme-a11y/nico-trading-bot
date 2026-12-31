// Cache minimal : l'appli s'ouvre hors ligne, les donnees se rafraichissent des qu'il y a du reseau.
const SHELL = "nico-shell-world-v8-date-valorisation";
const FILES = ["./", "index.html", "world.html", "classic.html", "manifest.webmanifest", "icon-192.png", "icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (e.request.mode === "navigate" || url.pathname.endsWith("world.html") || url.pathname.endsWith("index.html") || url.pathname.endsWith("world_private.json") || url.pathname.endsWith("world_paper.json") || url.pathname.endsWith("latest.json") || url.pathname.endsWith("instruments.json") || url.pathname.endsWith("universe.json")) {
    // donnees : reseau d'abord, cache en secours
    e.respondWith(
      fetch(e.request)
        .then((r) => {
          const copy = r.clone();
          if (r.ok) caches.open(SHELL).then((c) => c.put(e.request, copy));
          return r;
        })
        .catch(() => caches.match(e.request))
    );
    return;
  }
  e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request)));
});

