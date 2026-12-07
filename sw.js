const CORE_CACHE = 'lex-core-v3';
const CONTENT_CACHE = 'lex-content-v3';
const META_CACHE = 'lex-meta-v3';
const ACTIVE_CACHES = new Set([CORE_CACHE, CONTENT_CACHE, META_CACHE]);

const ORIGIN = self.location.origin;

const CORE_STATIC_PATHS = [
  '/index.html',
  '/404.html',
  '/styles.css',
  '/app.js',
  '/app-pwa.js',
  '/app-personalizer.js',
  '/leyes/catalogo_boe.js',
  '/leyes/novedades_30d.js',
  '/leyes/tablon_cambios.js',
  '/leyes/remisiones.js'
];

const BYPASS_PREFIXES = ['/scripts/'];
const BYPASS_EXACT = new Set([
  '/sw.js',
  '/robots.txt',
  '/sitemap.xml',
  '/llms.txt'
]);

const CONCURRENCY = 6;
let isSyncing = false;

function toCanonicalUrl(relPath) {
  const clean = relPath.startsWith('/') ? relPath : '/' + relPath.replace(/^\/+/, '');
  return ORIGIN + clean;
}

function isMarkdownPath(pathname) {
  return pathname.toLowerCase().endsWith('.md');
}

function shouldBypass(pathname) {
  if (BYPASS_EXACT.has(pathname)) return true;
  return BYPASS_PREFIXES.some((p) => pathname.startsWith(p));
}

function broadcast(payload) {
  return self.clients
    .matchAll({ type: 'window', includeUncontrolled: true })
    .then((clients) => clients.forEach((c) => c.postMessage(payload)))
    .catch(() => {});
}

async function getMeta(key, fallback = null) {
  const meta = await caches.open(META_CACHE);
  const res = await meta.match(key);
  return res ? await res.json() : fallback;
}

async function setMeta(key, value) {
  const meta = await caches.open(META_CACHE);
  await meta.put(
    key,
    new Response(JSON.stringify(value), {
      headers: { 'Content-Type': 'application/json' }
    })
  );
}

async function downloadPool(urls, targetCache, onProgress) {
  if (!urls.length) return { ok: 0, fail: 0 };
  let cursor = 0;
  let ok = 0;
  let fail = 0;

  async function worker() {
    while (true) {
      const idx = cursor++;
      if (idx >= urls.length) return;
      const url = urls[idx];
      try {
        const res = await fetch(url, { cache: 'no-store' });
        if (res && res.status === 200) {
          await targetCache.put(url, res);
          ok++;
        } else {
          fail++;
        }
      } catch {
        fail++;
      }
      if (onProgress) onProgress(ok + fail, urls.length);
    }
  }

  const workers = Array.from({ length: Math.min(CONCURRENCY, urls.length) }, () => worker());
  await Promise.all(workers);
  return { ok, fail };
}

/**
 * Sincroniza el núcleo ligero + todos los shards de búsqueda (search/xx.js)
 * + los bloques titleN.md de las leyes marcadas como favoritas por el usuario.
 */
async function syncSelectiveOffline({ favorites = [], shardPaths = [], force = false } = {}) {
  if (isSyncing) return;
  isSyncing = true;

  try {
    const coreCache = await caches.open(CORE_CACHE);
    const contentCache = await caches.open(CONTENT_CACHE);
    const syncedMeta = await getMeta('/synced-laws', {}); // { idBoe: fechaActualizacionBoe }

    // 1. Núcleo + Shards de búsqueda global
    const coreUrls = [
      ...CORE_STATIC_PATHS.map(toCanonicalUrl),
      ...shardPaths.map(toCanonicalUrl)
    ];

    broadcast({ type: 'LEX_SYNC_STATUS', text: 'Actualizando buscador offline...', busy: true });
    await downloadPool(coreUrls, coreCache);

    // 2. Eliminar de caché las leyes que el usuario quitó de favoritas
    const favMap = new Map(favorites.map((f) => [f.idBoe, f]));
    for (const cachedId of Object.keys(syncedMeta)) {
      if (!favMap.has(cachedId)) {
        const allKeys = await contentCache.keys();
        const prefix = `${ORIGIN}/leyes/${cachedId}/`;
        await Promise.all(
          allKeys.filter((req) => req.url.startsWith(prefix)).map((req) => contentCache.delete(req))
        );
        await coreCache.delete(`${ORIGIN}/leyes/${cachedId}/indice.js`);
        delete syncedMeta[cachedId];
      }
    }

    // 3. Descargar o actualizar leyes favoritas cuyo fechaActualizacionBoe haya cambiado
    let updatedLaws = 0;
    const totalFavs = favorites.length;

    for (let i = 0; i < totalFavs; i++) {
      const fav = favorites[i];
      const { idBoe, fechaAct, titulo } = fav;
      const indiceUrl = toCanonicalUrl(`leyes/${idBoe}/indice.js`);
      const alreadySynced = !force && syncedMeta[idBoe] === fechaAct && (await coreCache.match(indiceUrl));

      if (alreadySynced) continue;

      broadcast({
        type: 'LEX_SYNC_STATUS',
        text: `Descargando favorita (${i + 1}/${totalFavs}): ${titulo.slice(0, 32)}...`,
        busy: true
      });

      const idxRes = await fetch(indiceUrl, { cache: 'no-store' }).catch(() => null);
      if (!idxRes || !idxRes.ok) continue;

      const idxText = await idxRes.clone().text();
      await coreCache.put(indiceUrl, idxRes);

      const m = idxText.match(/=\s*(\{[\s\S]*\})\s*;?\s*$/);
      if (!m) continue;

      let indiceObj;
      try {
        indiceObj = JSON.parse(m[1]);
      } catch {
        continue;
      }

      // Deduplicamos los titleN.md (cada Título comparte un único archivo .md)
      const uniqueMdPaths = [
        ...new Set(
          (indiceObj.articulos || [])
            .map((a) => a.archivo)
            .filter(Boolean)
        )
      ];
      const mdUrls = uniqueMdPaths.map(toCanonicalUrl);

      const resPool = await downloadPool(mdUrls, contentCache, (done, total) => {
        broadcast({
          type: 'LEX_SYNC_STATUS',
          text: `${idBoe}: ${done}/${total} bloques guardados`,
          busy: true
        });
      });

      if (resPool.fail === 0) {
        syncedMeta[idBoe] = fechaAct || 'ok';
        updatedLaws++;
      }
    }

    await setMeta('/synced-laws', syncedMeta);

    const syncedCount = Object.keys(syncedMeta).length;
    broadcast({
      type: 'LEX_SYNC_DONE',
      syncedLaws: syncedCount,
      updatedLaws,
      timestamp: new Date().toISOString()
    });
  } catch (err) {
    console.warn('[SW] Error en syncSelectiveOffline:', err);
    broadcast({ type: 'LEX_SYNC_ERROR' });
  } finally {
    isSyncing = false;
  }
}

async function cacheOneFavoriteNow(fav) {
  if (!fav || !fav.idBoe) return;
  const currentMeta = await getMeta('/synced-laws', {});
  const favorites = Object.keys(currentMeta).map((id) => ({
    idBoe: id,
    fechaAct: currentMeta[id],
    titulo: id
  }));
  if (!favorites.some((f) => f.idBoe === fav.idBoe)) {
    favorites.push(fav);
  }
  await syncSelectiveOffline({ favorites, shardPaths: [], force: true });
}

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => !ACTIVE_CACHES.has(k)).map((k) => caches.delete(k)));
      await self.clients.claim();
    })()
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== ORIGIN) return;
  if (shouldBypass(url.pathname)) return;

  event.respondWith(
    (async () => {
      const isMd = isMarkdownPath(url.pathname);
      const targetCache = await caches.open(isMd ? CONTENT_CACHE : CORE_CACHE);

      // Para archivos .js del catálogo/índices: Network-First con fallback a caché
      const isDynamicDataJs =
        url.pathname.startsWith('/leyes/') && url.pathname.endsWith('.js');

      if (isDynamicDataJs) {
        try {
          const netRes = await fetch(req, { cache: 'no-cache' });
          if (netRes && netRes.status === 200) {
            targetCache.put(url.origin + url.pathname, netRes.clone()).catch(() => {});
            return netRes;
          }
        } catch {}
        const cachedJs = await targetCache.match(url.origin + url.pathname);
        if (cachedJs) return cachedJs;
        return new Response('', { status: 503 });
      }

      // Para navegación SPA (/l/BOE-A-.../title1): red primero, fallback a index.html cacheado
      if (req.mode === 'navigate') {
        try {
          const netNav = await fetch(req);
          if (netNav && netNav.status === 200) return netNav;
        } catch {}
        const core = await caches.open(CORE_CACHE);
        const shell = await core.match(ORIGIN + '/index.html');
        if (shell) return shell;
      }

      // Network-First para núcleo HTML/CSS/JS propio para evitar versiones viejas tras un deploy
      const isCoreAsset = CORE_STATIC_PATHS.includes(url.pathname);
      const exactKey = url.origin + url.pathname;

      if (isCoreAsset) {
        try {
          const netCore = await fetch(req, { cache: 'no-cache' });
          if (netCore && netCore.status === 200) {
            targetCache.put(exactKey, netCore.clone()).catch(() => {});
            return netCore;
          }
        } catch {}
        const cachedCore = await targetCache.match(exactKey);
        if (cachedCore) return cachedCore;
      }

      // Cache-First para shards y bloques titleN.md de favoritas
      const cached = await targetCache.match(exactKey);
      if (cached) return cached;

      try {
        const netRes = await fetch(req);
        if (netRes && netRes.status === 200 && !isMd) {
          targetCache.put(exactKey, netRes.clone()).catch(() => {});
        }
        return netRes;
      } catch {
        if (isMd) {
          return new Response('__OFFLINE_NOT_CACHED__', {
            status: 503,
            headers: { 'Content-Type': 'text/plain; charset=utf-8' }
          });
        }
        throw new Error('Offline');
      }
    })()
  );
});

self.addEventListener('message', (event) => {
  const data = event.data;
  if (!data) return;

  if (data.type === 'LEX_SYNC_SELECTIVE') {
    event.waitUntil(syncSelectiveOffline(data));
  } else if (data.type === 'LEX_CACHE_FAVORITE') {
    event.waitUntil(cacheOneFavoriteNow(data.favorite));
  }
});
