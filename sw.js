// SPDX-FileCopyrightText: 2026 ddelange
// SPDX-License-Identifier: BSD-3-Clause
// Serves the writer's current symbol from Cache Storage at a URL that ends in .png or .webp,
// so "open image in new tab" and "save image as" get a real file name instead of a blob: URL.
// Only symbol/ requests are answered here; the page itself always comes from the network.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  if (!new URL(e.request.url).pathname.startsWith(new URL("symbol/", self.registration.scope).pathname)) return;
  e.respondWith(caches.match(e.request).then((r) => r ?? new Response("This symbol is gone: make it again in the writer.", { status: 404 })));
});
