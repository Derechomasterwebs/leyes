(function () {
  'use strict';

  const FAV_STORAGE_KEY = 'lex_favorite_laws_v1';

  function injectDynamicManifest() {
    const origin = window.location.origin;
    const manifestData = {
      name: 'Código Jurídico — Legislación Consolidada',
      short_name: 'Código Jurídico',
      description: 'Legislación española consolidada del BOE con historial de redacciones y consulta offline de leyes favoritas.',
      start_url: origin + '/index.html',
      scope: origin + '/',
      display: 'standalone',
      background_color: '#f8fafc',
      theme_color: '#1d4ed8',
      orientation: 'any',
      icons: [
        {
          src: origin + '/icons/android/launchericon-192x192.png',
          sizes: '192x192',
          type: 'image/png',
          purpose: 'any maskable'
        },
        {
          src: origin + '/icons/android/launchericon-512x512.png',
          sizes: '512x512',
          type: 'image/png',
          purpose: 'any maskable'
        },
        {
          src: origin + '/icons/windows/Square150x150Logo.scale-100.png',
          sizes: '150x150',
          type: 'image/png'
        },
        {
          src: origin + '/icons/windows/Square44x44Logo.targetsize-256.png',
          sizes: '256x256',
          type: 'image/png'
        },
        {
          src: origin + '/icons/ios/1024.png',
          sizes: '1024x1024',
          type: 'image/png'
        }
      ]
    };

    const blob = new Blob([JSON.stringify(manifestData)], { type: 'application/manifest+json' });
    const manifestUrl = URL.createObjectURL(blob);

    let link = document.querySelector('link[rel="manifest"]');
    if (!link) {
      link = document.createElement('link');
      link.rel = 'manifest';
      document.head.appendChild(link);
    }
    link.href = manifestUrl;
  }

  injectDynamicManifest();

  const isStoreApp = window.__BCLOUD_STORE_APP__ === true;
  const isStandalone =
    isStoreApp ||
    window.matchMedia('(display-mode: standalone)').matches ||
    window.matchMedia('(display-mode: window-controls-overlay)').matches ||
    window.navigator.standalone === true ||
    document.referrer.includes('android-app://') ||
    typeof window.Windows !== 'undefined';

  const isWindows = /Windows NT/i.test(navigator.userAgent);
  const isAndroid = /Android/i.test(navigator.userAgent);
  const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;

  let deferredInstallPrompt = null;

  // -------------------------------------------------------------------------
  // Gestión de Leyes Favoritas (para descarga offline selectiva)
  // -------------------------------------------------------------------------

  function getFavoritesMap() {
    try {
      const raw = JSON.parse(localStorage.getItem(FAV_STORAGE_KEY) || '{}');
      return raw && typeof raw === 'object' ? raw : {};
    } catch {
      return {};
    }
  }

  function saveFavoritesMap(map) {
    localStorage.setItem(FAV_STORAGE_KEY, JSON.stringify(map));
  }

  function isFavoriteLaw(idBoe) {
    return Boolean(getFavoritesMap()[idBoe]);
  }

  async function toggleFavoriteLaw(metaNorma) {
    if (!metaNorma || !metaNorma.idBoe) return false;
    const map = getFavoritesMap();
    const idBoe = metaNorma.idBoe;
    let added = false;

    if (map[idBoe]) {
      delete map[idBoe];
    } else {
      map[idBoe] = {
        idBoe,
        titulo: metaNorma.titulo || idBoe,
        fechaAct: metaNorma.fechaActualizacionBoe || '',
        totalBloques: metaNorma.totalBloques || 1
      };
      added = true;
    }

    saveFavoritesMap(map);
    window.dispatchEvent(new CustomEvent('lex-favorites-changed', { detail: { idBoe, added } }));

    if (isStandalone) {
      if (added) {
        await postToSw({ type: 'LEX_CACHE_FAVORITE', favorite: map[idBoe] });
      } else {
        await triggerSelectiveSync(false);
      }
    }
    return added;
  }

  window.LEX_PWA = {
    isStandalone,
    isFavorite: isFavoriteLaw,
    getFavorites: () => Object.values(getFavoritesMap()),
    toggleFavorite: toggleFavoriteLaw,
    syncNow: () => triggerSelectiveSync(true)
  };

  // -------------------------------------------------------------------------
  // Service Worker y Sincronización Selectiva
  // -------------------------------------------------------------------------

  async function initServiceWorker() {
    if (!('serviceWorker' in navigator)) return null;
    try {
      const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' });
      if (isStandalone && navigator.storage && navigator.storage.persist) {
        navigator.storage.persist().catch(() => {});
      }
      return reg;
    } catch (err) {
      console.warn('[LEX PWA] Error registrando SW:', err);
      return null;
    }
  }

  async function postToSw(payload) {
    if (!('serviceWorker' in navigator)) return;
    try {
      const reg = await navigator.serviceWorker.ready;
      const target = navigator.serviceWorker.controller || reg.active;
      if (target) target.postMessage(payload);
    } catch {}
  }

  function buildAllShardPaths() {
    const letters = 'abcdefghijklmnñopqrstuvwxyz0123456789';
    const paths = [];
    for (let i = 0; i < letters.length; i++) {
      for (let j = 0; j < letters.length; j++) {
        paths.push(`search/${letters[i]}${letters[j]}.js`);
      }
    }
    return paths;
  }

  async function triggerSelectiveSync(force = false) {
    if (!isStandalone || !navigator.onLine) return;
    const favs = Object.values(getFavoritesMap());
    const catNormas = (window.BOE_CATALOGO && window.BOE_CATALOGO.normas) || {};
    const enrichedFavs = favs.map((f) => ({
      idBoe: f.idBoe,
      titulo: (catNormas[f.idBoe] && catNormas[f.idBoe].titulo) || f.titulo,
      fechaAct: (catNormas[f.idBoe] && catNormas[f.idBoe].fechaActualizacionBoe) || f.fechaAct,
      totalBloques: (catNormas[f.idBoe] && catNormas[f.idBoe].totalBloques) || f.totalBloques || 1
    }));

    const includeShards = force || !localStorage.getItem('lex_shards_cached_v1');
    await postToSw({
      type: 'LEX_SYNC_SELECTIVE',
      favorites: enrichedFavs,
      shardPaths: includeShards ? buildAllShardPaths() : [],
      force
    });
    if (includeShards) {
      localStorage.setItem('lex_shards_cached_v1', '1');
    }
  }

  // -------------------------------------------------------------------------
  // Badge discreto en modo App + Botón Instalar en modo Navegador
  // -------------------------------------------------------------------------

  function mountDiscreetBadge() {
    const badge = document.createElement('div');
    badge.id = 'lex-pwa-badge';
    Object.assign(badge.style, {
      position: 'fixed',
      bottom: '12px',
      right: '14px',
      zIndex: '9990',
      fontFamily: 'system-ui, -apple-system, sans-serif',
      fontSize: '11px',
      padding: '5px 11px',
      borderRadius: '999px',
      background: 'rgba(15, 23, 42, 0.88)',
      color: '#f8fafc',
      boxShadow: '0 4px 12px rgba(0,0,0,0.2)',
      cursor: 'pointer',
      opacity: '0.85',
      transition: 'opacity 0.2s'
    });

    const updateIdleText = () => {
      const count = Object.keys(getFavoritesMap()).length;
      if (!navigator.onLine) {
        badge.textContent = `App · Sin conexión (${count} leyes offline)`;
        badge.style.background = '#92400e';
      } else {
        badge.textContent = `App · Buscador + ${count} fav. offline`;
        badge.style.background = 'rgba(15, 23, 42, 0.88)';
      }
    };

    updateIdleText();
    badge.title = 'Clic para sincronizar buscador y leyes favoritas offline';
    badge.onclick = () => {
      badge.textContent = 'Sincronizando offline...';
      triggerSelectiveSync(true);
    };

    window.addEventListener('online', () => {
      updateIdleText();
      triggerSelectiveSync(false);
    });
    window.addEventListener('offline', updateIdleText);
    window.addEventListener('lex-favorites-changed', updateIdleText);

    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.addEventListener('message', (ev) => {
        const d = ev.data;
        if (!d) return;
        if (d.type === 'LEX_SYNC_STATUS') {
          badge.textContent = d.text;
        } else if (d.type === 'LEX_SYNC_DONE') {
          updateIdleText();
        } else if (d.type === 'LEX_SYNC_ERROR') {
          badge.textContent = 'App · Error sincronizando (reintentar)';
        }
      });
    }

    document.body.appendChild(badge);
  }

  function mountInstallButton() {
    if (isStandalone) return;
    if (!isWindows && !isAndroid && !isIOS) return;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '⬇ Instalar App';
    btn.setAttribute('aria-label', 'Instalar aplicación para lectura offline');
    Object.assign(btn.style, {
      position: 'fixed',
      bottom: '54px',
      left: '14px',
      zIndex: '9995',
      background: '#0f172a',
      color: '#ffffff',
      border: '1px solid rgba(255,255,255,0.18)',
      borderRadius: '999px',
      padding: '7px 14px',
      fontSize: '12px',
      fontWeight: '600',
      fontFamily: 'system-ui, -apple-system, sans-serif',
      cursor: 'pointer',
      boxShadow: '0 4px 12px rgba(0,0,0,0.22)',
      display: isWindows || isIOS ? 'inline-flex' : 'none',
      alignItems: 'center',
      gap: '6px'
    });

    btn.addEventListener('click', async () => {
      if (deferredInstallPrompt) {
        deferredInstallPrompt.prompt();
        const choice = await deferredInstallPrompt.userChoice;
        if (choice.outcome === 'accepted') btn.remove();
        deferredInstallPrompt = null;
      } else if (isIOS) {
        alert('En Safari: pulsa el botón Compartir y selecciona "Añadir a pantalla de inicio".');
      } else if (isWindows) {
        alert('En Edge/Chrome: pulsa el icono de instalar (+) en la barra de direcciones para usar el Código Jurídico como aplicación con leyes favoritas offline.');
      }
    });

    document.body.appendChild(btn);

    window.addEventListener('beforeinstallprompt', (e) => {
      e.preventDefault();
      deferredInstallPrompt = e;
      btn.style.display = 'inline-flex';
    });

    window.addEventListener('appinstalled', () => {
      btn.remove();
      deferredInstallPrompt = null;
    });
  }

  window.addEventListener('DOMContentLoaded', () => {
    if (isStandalone) {
      mountDiscreetBadge();
    } else {
      mountInstallButton();
    }
  });

  window.addEventListener('load', () => {
    setTimeout(async () => {
      await initServiceWorker();
      if (isStandalone && navigator.onLine) {
        setTimeout(() => triggerSelectiveSync(false), 1800);
      }
    }, isStandalone ? 250 : 1200);
  });
})();
