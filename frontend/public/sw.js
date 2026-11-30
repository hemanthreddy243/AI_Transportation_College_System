// Smart Bus service worker: makes the app installable and opens fast on a weak connection.
// Never caches /api (live data, payments). Pages: network first, falling back to the cached shell.
const CACHE = "smartbus-v2";
const SHELL = ["/", "/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png", "/favicon.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Phone notifications (Web Push): fee reminders, announcements, "your bus is ~20 min away".
self.addEventListener("push", (e) => {
  let n = { title: "Smart Bus", body: "", url: "/" };
  try { n = { ...n, ...e.data.json() }; } catch { /* plain text */ if (e.data) n.body = e.data.text(); }
  e.waitUntil(self.registration.showNotification(n.title, {
    body: n.body, icon: "/icons/icon-192.png", badge: "/icons/icon-192.png", tag: n.tag, renotify: true, data: { url: n.url },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = e.notification.data?.url || "/";
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    const open = list.find((c) => new URL(c.url).origin === location.origin);
    return open ? open.focus() : clients.openWindow(url);
  }));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")) return;

  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(() => caches.match("/")));
    return;
  }
  if (url.pathname.startsWith("/assets/") || url.pathname.startsWith("/icons/")) {
    // hashed build files never change: cache first
    e.respondWith(
      caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      }))
    );
  }
});
