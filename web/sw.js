// MeshFix Web: the service worker. It keeps the program for offline use,
// and it takes the files that another app shares to the program
// (share_target in manifest.webmanifest).
//
// VERSION changes with each release (tools/build_web.py writes it), so a
// new release replaces the old files.

const VERSION = "dev";
const CACHE = "meshfix-web-" + VERSION;
const FILES = [
  "./", "index.html", "style.css", "app.js", "view.js", "formats.js", "i18n.js", "worker.js",
  "pkg/meshfix_wasm.js", "pkg/meshfix_wasm_bg.wasm", "manifest.webmanifest",
  "icons/icon.svg", "icons/icon-192.png", "icons/icon-512.png", "icons/icon-maskable-512.png",
];

self.addEventListener("install", (ev) => {
  ev.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILES)));
});

self.addEventListener("activate", (ev) => {
  ev.waitUntil((async () => {
    for (const k of await caches.keys()) {
      if (k.startsWith("meshfix-web-") && k !== CACHE) await caches.delete(k);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("message", (ev) => {
  if (ev.data === "skip-waiting") self.skipWaiting();
});

self.addEventListener("fetch", (ev) => {
  const url = new URL(ev.request.url);
  if (ev.request.method === "POST" && url.pathname.endsWith("/share")) {
    ev.respondWith((async () => {
      const form = await ev.request.formData();
      const cache = await caches.open("meshfix-shared");
      let i = 0;
      for (const f of form.getAll("files")) {
        if (typeof f === "string") continue;
        await cache.put(`shared/${Date.now()}-${i++}`, new Response(f, {
          headers: { "x-name": encodeURIComponent(f.name || "shared.stl") },
        }));
      }
      return Response.redirect("./?shared=1", 303);
    })());
    return;
  }
  if (ev.request.method !== "GET" || url.origin !== location.origin) return;
  ev.respondWith((async () => {
    const hit = await caches.match(ev.request, { ignoreSearch: true });
    if (hit) return hit;
    return fetch(ev.request);
  })());
});
