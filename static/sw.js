/*
 * MamieTV service worker.
 *
 * Makes the app installable and usable offline: the page shell is cached on
 * install, static assets use stale-while-revalidate, and the guide
 * (`data/*.json`) is network-first so a returning user gets the latest
 * program and the previous one only when offline.
 *
 * The build replaces the __CACHE_HASH__, __CSS_HASH__ and __JS_HASH__
 * placeholders, so each release gets its own cache (older ones are purged on
 * activate) and the precached URLs match the `?v=` ones the page requests.
 */

const CACHE = "mamietv-__CACHE_HASH__";

const CORE = [
	"./",
	"index.html",
	"manifest.webmanifest",
	"css/style.css?v=__CSS_HASH__",
	"js/app.js?v=__JS_HASH__",
	"icons/icon-192.png",
	"icons/icon-512.png",
	"icons/apple-touch-icon.png",
	"icons/tv.png",
	"favicon.ico",
];

self.addEventListener("install", (event) => {
	event.waitUntil(
		caches
			.open(CACHE)
			.then((cache) => cache.addAll(CORE))
			.then(() => self.skipWaiting()),
	);
});

self.addEventListener("activate", (event) => {
	event.waitUntil(
		caches
			.keys()
			.then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
			.then(() => self.clients.claim()),
	);
});

function offlineResponse(message) {
	return new Response(message, {
		status: 503,
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
}

// Query strings such as `?t=...` must not fragment the cache: keep one entry
// per path and find it again when the network is unavailable.
function canonicalCacheKey(url) {
	return new Request(url.origin + url.pathname, { method: "GET" });
}

self.addEventListener("fetch", (event) => {
	const request = event.request;
	if (request.method !== "GET") return;

	const url = new URL(request.url);
	if (url.origin !== self.location.origin) return;

	if (request.mode === "navigate") {
		event.respondWith(networkFirst(request, "index.html", true));
		return;
	}
	if (url.pathname.includes("/data/")) {
		event.respondWith(networkFirst(request, null, true, canonicalCacheKey(url)));
		return;
	}
	event.respondWith(staleWhileRevalidate(request));
});

async function networkFirst(request, fallbackUrl, noStore, cacheKey) {
	const cache = await caches.open(CACHE);
	const key = cacheKey || request;
	try {
		const response = await fetch(request, noStore ? { cache: "no-store" } : {});
		if (response && response.ok) cache.put(key, response.clone());
		return response;
	} catch (error) {
		const cached = (await cache.match(key)) || (fallbackUrl && (await cache.match(fallbackUrl)));
		if (cached) return cached;
		return offlineResponse("Hors ligne — le programme n'est pas encore disponible.");
	}
}

async function staleWhileRevalidate(request) {
	const cache = await caches.open(CACHE);
	const cached = await cache.match(request);
	const network = fetch(request)
		.then((response) => {
			if (response && response.ok) cache.put(request, response.clone());
			return response;
		})
		.catch(() => cached || offlineResponse("Hors ligne."));
	return cached || network;
}
