/* Bills Online Service Worker (version-keyed, CSRF-safe, offline-resilient). */
'use strict';

const CACHE_VERSION = {{ cache_version | tojson }};
const CACHE_PREFIX = 'billsonline-';
const STATIC_CACHE = `${CACHE_PREFIX}static-v${CACHE_VERSION}`;
const RUNTIME_CACHE = `${CACHE_PREFIX}runtime-v${CACHE_VERSION}`;
const OFFLINE_URL = {{ url_for('pwa.offline') | tojson }};
const HOME_URL = {{ url_for('home.index') | tojson }};
const MANIFEST_URL = {{ url_for('pwa.manifest') | tojson }};
const MAX_RUNTIME_ENTRIES = 60;
const REPORTS_TIMEOUT_MS = 12000;

const PRECACHE_URLS = [
  {{ url_for('pwa.offline') | tojson }},
  {{ url_for('pwa.manifest') | tojson }},
  {{ url_for('static', filename='style.css') | tojson }},
  {{ url_for('static', filename='favicon.svg') | tojson }},
  {{ url_for('static', filename='favicon-32.png') | tojson }},
  {{ url_for('static', filename='apple-touch-icon.png') | tojson }},
  {{ url_for('static', filename='icons/icon-192.png') | tojson }},
  {{ url_for('static', filename='icons/icon-512.png') | tojson }},
  {{ url_for('static', filename='icons/icon-maskable-192.png') | tojson }},
  {{ url_for('static', filename='icons/icon-maskable-512.png') | tojson }},
  {{ url_for('static', filename='js/favicon.js') | tojson }},
  {{ url_for('static', filename='js/industry.js') | tojson }},
  {{ url_for('static', filename='js/pwa.js') | tojson }},
  {{ url_for('static', filename='js/month-detail.js') | tojson }},
  {{ url_for('static', filename='js/admin.js') | tojson }},
  {{ url_for('static', filename='js/settings.js') | tojson }},
];

function isCacheableResponse(response) {
  if (!response || !response.ok || response.type !== 'basic' || response.redirected) {
    return false;
  }
  const cacheControl = response.headers.get('cache-control') || '';
  return !/\bno-store\b/i.test(cacheControl);
}

async function trimCache(cacheName, maxEntries) {
  const cache = await caches.open(cacheName);
  const keys = await cache.keys();
  const excess = keys.length - maxEntries;
  for (let i = 0; i < excess; i += 1) {
    await cache.delete(keys[i]);
  }
}

async function putInRuntimeCache(cache, request, response) {
  // Delete before put so recently revisited entries move to the back (LRU order).
  await cache.delete(request);
  await cache.put(request, response);
  await trimCache(RUNTIME_CACHE, MAX_RUNTIME_ENTRIES);
}

function fetchWithTimeout(request, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(request, { signal: controller.signal }).finally(() => clearTimeout(timer));
}

// The first visit loads the home page before this worker controls it, so the
// navigation handler below never sees that request. Fetch it once at install so
// the start URL works offline from the first visit; navigations keep the copy
// fresh. Best effort: it is not in PRECACHE_URLS because addAll() would fail the
// install on an error and would store a flash-bearing (no-store) response.
async function precacheHome() {
  try {
    const response = await fetch(new Request(HOME_URL, { cache: 'reload' }));
    const contentType = response.headers.get('content-type') || '';
    if (isCacheableResponse(response) && contentType.includes('text/html')) {
      const cache = await caches.open(RUNTIME_CACHE);
      await putInRuntimeCache(cache, new Request(HOME_URL), response);
    }
  } catch (_err) {
    // Offline or failing: the next visit under this worker caches it.
  }
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    Promise.all([
      caches.open(STATIC_CACHE).then((cache) =>
        cache.addAll(PRECACHE_URLS.map((url) => new Request(url, { cache: 'reload' })))
      ),
      precacheHome(),
    ])
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((name) => name.startsWith(CACHE_PREFIX) && name !== STATIC_CACHE && name !== RUNTIME_CACHE)
          .map((name) => caches.delete(name))
      );
      await self.clients.claim();
    })()
  );
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

function isBypassedPath(pathname) {
  const lower = pathname.toLowerCase();
  return (
    pathname === '/sw.js' ||
    pathname === '/settings/database' ||
    lower.endsWith('.pdf') ||
    pathname.includes('/photos/') ||
    pathname.endsWith('/reading-photo')
  );
}

function isWriteOnlyFormPath(pathname) {
  return /\/(new|edit)$/.test(pathname);
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  if (isBypassedPath(url.pathname)) {
    return;
  }

  // Static assets & manifest: Stale-While-Revalidate in STATIC_CACHE.
  if (url.pathname.startsWith('/static/') || url.pathname === MANIFEST_URL) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(STATIC_CACHE);
        const cached = await cache.match(request);
        const revalidate = fetch(request).then(async (response) => {
          if (isCacheableResponse(response)) {
            await cache.put(request, response.clone());
          }
          return response;
        });

        if (cached) {
          event.waitUntil(revalidate.catch(() => {}));
          return cached;
        }

        try {
          return await revalidate;
        } catch (_err) {
          return new Response('Offline', {
            status: 503,
            headers: { 'Content-Type': 'text/plain; charset=utf-8' },
          });
        }
      })()
    );
    return;
  }

  // Reports data API: Network-First (12s timeout) with RUNTIME_CACHE fallback and 503 JSON offline response.
  if (url.pathname === '/reports/data') {
    event.respondWith(
      (async () => {
        const cache = await caches.open(RUNTIME_CACHE);
        try {
          const response = await fetchWithTimeout(request, REPORTS_TIMEOUT_MS);
          if (isCacheableResponse(response)) {
            event.waitUntil(putInRuntimeCache(cache, request, response.clone()).catch(() => {}));
          }
          return response;
        } catch (_err) {
          const cached = await cache.match(request);
          if (cached) {
            return cached;
          }
          return new Response(
            JSON.stringify({
              error: 'You are offline and this report range has not been cached yet.',
            }),
            {
              status: 503,
              headers: { 'Content-Type': 'application/json; charset=utf-8' },
            }
          );
        }
      })()
    );
    return;
  }

  // HTML navigations: Network-First, caching safe read pages (no no-store/flashes/?saved=) and falling back to /offline.
  if (request.mode === 'navigate') {
    event.respondWith(
      (async () => {
        const runtimeCache = await caches.open(RUNTIME_CACHE);
        try {
          const response = await fetch(request);
          const contentType = response.headers.get('content-type') || '';
          if (
            isCacheableResponse(response) &&
            contentType.includes('text/html') &&
            url.pathname !== OFFLINE_URL &&
            !isWriteOnlyFormPath(url.pathname) &&
            !url.searchParams.has('saved')
          ) {
            event.waitUntil(putInRuntimeCache(runtimeCache, request, response.clone()).catch(() => {}));
          }
          return response;
        } catch (_err) {
          const cached = await runtimeCache.match(request);
          if (cached) {
            return cached;
          }
          const staticCache = await caches.open(STATIC_CACHE);
          const offlinePage = await staticCache.match(OFFLINE_URL);
          if (offlinePage) {
            return offlinePage;
          }
          return new Response('Offline', {
            status: 503,
            headers: { 'Content-Type': 'text/plain; charset=utf-8' },
          });
        }
      })()
    );
  }
});
