(() => {
  "use strict";

  const STATE = {
    catalogo: null,
    indices: {},
    remisiones: null,
    novedades: null,
    tablon: null,
    loadedScripts: new Set(),
    activeObserver: null,
    mdCache: new Map(), // Caché en memoria de .md ya descargados para snippets instantáneos
  };

  const CODIGOS_DESTACADOS = [
    "BOE-A-1978-31229", // Constitución Española
    "BOE-A-1889-4763",  // Código Civil
    "BOE-A-1995-25444", // Código Penal
    "BOE-A-2000-323",   // Ley de Enjuiciamiento Civil
    "BOE-A-1882-6036",  // Ley de Enjuiciamiento Criminal
    "BOE-A-2015-10565", // LPACAP 39/2015
    "BOE-A-2015-10566", // LRJSP 40/2015
    "BOE-A-2015-11430", // Estatuto de los Trabajadores
  ];

  // -------------------------------------------------------------------------
  // Carga dinámica de scripts .js estáticos (sin fetch JSON / sin CORS)
  // -------------------------------------------------------------------------

  function loadScriptOnce(src) {
    if (STATE.loadedScripts.has(src)) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      s.async = true;
      s.onload = () => {
        STATE.loadedScripts.add(src);
        resolve();
      };
      s.onerror = () => reject(new Error(`No se pudo cargar ${src}`));
      document.head.appendChild(s);
    });
  }

  async function fetchArticuloMd(rutaRelativa) {
    if (STATE.mdCache.has(rutaRelativa)) return STATE.mdCache.get(rutaRelativa);
    try {
      const r = await fetch(rutaRelativa);
      if (!r.ok) return "";
      const txt = await r.text();
      STATE.mdCache.set(rutaRelativa, txt);
      return txt;
    } catch {
      return "";
    }
  }

  async function ensureCatalogo() {
    if (!STATE.catalogo) {
      await loadScriptOnce("leyes/catalogo_boe.js");
      STATE.catalogo = window.BOE_CATALOGO || { normas: {} };
    }
    return STATE.catalogo;
  }

  async function ensureIndiceNorma(idBoe) {
    if (STATE.indices[idBoe]) return STATE.indices[idBoe];
    await loadScriptOnce(`leyes/${idBoe}/indice.js`);
    window.BOE_INDICES = window.BOE_INDICES || {};
    STATE.indices[idBoe] = window.BOE_INDICES[idBoe] || null;
    return STATE.indices[idBoe];
  }

  async function ensureRemisiones() {
    if (!STATE.remisiones) {
      try {
        await loadScriptOnce("leyes/remisiones.js");
        STATE.remisiones = window.BOE_REMISIONES || { normas: {} };
      } catch {
        STATE.remisiones = { normas: {} };
      }
    }
    return STATE.remisiones;
  }

  async function ensureNovedades() {
    if (!STATE.novedades) {
      try {
        await loadScriptOnce("leyes/novedades_30d.js");
        STATE.novedades = window.BOE_NOVEDADES_30D || { items: [] };
      } catch {
        STATE.novedades = { items: [] };
      }
    }
    return STATE.novedades;
  }

  async function ensureTablon() {
    if (!STATE.tablon) {
      try {
        await loadScriptOnce("leyes/tablon_cambios.js");
        STATE.tablon = window.BOE_TABLON_CAMBIOS || { entradas: [] };
      } catch {
        STATE.tablon = { entradas: [] };
      }
    }
    return STATE.tablon;
  }

  // -------------------------------------------------------------------------
  // Gestión SEO Dinámica (Title, Description, Canonical, Robots, JSON-LD)
  // -------------------------------------------------------------------------

  function updateSEO({ title, description, canonicalPath, noindex = false, jsonLd = null }) {
    document.title = title;

    const metaDesc = document.querySelector('meta[name="description"]');
    if (metaDesc) metaDesc.setAttribute("content", description);

    const metaRobots = document.querySelector('meta[name="robots"]');
    if (metaRobots) {
      metaRobots.setAttribute("content", noindex ? "noindex, follow" : "index, follow");
    }

    const linkCanon = document.querySelector('link[rel="canonical"]');
    if (linkCanon) {
      const origin = window.location.origin;
      const cleanPath = canonicalPath.startsWith("/") ? canonicalPath : `/${canonicalPath}`;
      linkCanon.setAttribute("href", `${origin}${cleanPath}`);
    }

    const oldLd = document.getElementById("seo-jsonld");
    if (oldLd) oldLd.remove();
    if (jsonLd) {
      const script = document.createElement("script");
      script.id = "seo-jsonld";
      script.type = "application/ld+json";
      script.textContent = JSON.stringify(jsonLd);
      document.head.appendChild(script);
    }
  }

  // -------------------------------------------------------------------------
  // Agrupación inteligente de artículos en Bloques / Títulos (title1, title2...)
  // -------------------------------------------------------------------------

  function agruparEnBloques(articulos) {
    const grupos = [];
    const mapa = new Map();

    const tieneTitulos = articulos.some((a) => a.tituloNorma);
    const tieneLibros = articulos.some((a) => a.libro);
    const tieneCapitulos = articulos.some((a) => a.capitulo);

    for (const art of articulos) {
      let etiqueta = "Articulado";
      if (tieneTitulos) {
        etiqueta = art.tituloNorma || art.libro || "Disposiciones preliminares / finales";
      } else if (tieneLibros) {
        etiqueta = art.libro || "Disposiciones generales";
      } else if (tieneCapitulos) {
        etiqueta = art.capitulo || "Disposiciones generales";
      }

      if (!mapa.has(etiqueta)) {
        const idx = grupos.length + 1;
        const bloque = {
          slug: `title${idx}`,
          nombre: etiqueta,
          articulos: [],
        };
        mapa.set(etiqueta, bloque);
        grupos.push(bloque);
      }
      mapa.get(etiqueta).articulos.push(art);
    }

    return grupos;
  }

  // -------------------------------------------------------------------------
  // Parser ligero de Markdown + subrayado de búsqueda (insensible a tildes)
  // -------------------------------------------------------------------------

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function accentInsensitivePattern(term) {
    const map = {
      a: "[aáàäâ]",
      e: "[eéèëê]",
      i: "[iíìïî]",
      o: "[oóòöô]",
      u: "[uúùüû]",
      n: "[nñ]",
    };
    const norm = term
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
    return norm
      .split("")
      .map((ch) => map[ch] || ch.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
      .join("");
  }

  function highlightTerms(html, terms) {
    const list = Array.isArray(terms) ? terms : terms ? [terms] : [];
    const valid = list.map((t) => t.trim()).filter((t) => t.length >= 2);
    if (!valid.length) return html;

    const pattern = valid.map(accentInsensitivePattern).join("|");
    const rx = new RegExp(`(${pattern})(?![^<]*>)`, "gi");
    return html.replace(rx, "<mark>$1</mark>");
  }

  function renderMarkdown(md, searchTerms = []) {
    const lines = md.split(/\r?\n/);
    const out = [];
    let inList = false;
    let inTable = false;
    let tableRows = [];

    const flushList = () => {
      if (inList) {
        out.push("</ul>");
        inList = false;
      }
    };

    const flushTable = () => {
      if (!inTable || !tableRows.length) return;
      let html = "<table><thead><tr>";
      tableRows[0].forEach((c) => { html += `<th>${escapeHtml(c)}</th>`; });
      html += "</tr></thead><tbody>";
      for (let i = 2; i < tableRows.length; i++) {
        html += "<tr>";
        tableRows[i].forEach((c) => { html += `<td>${escapeHtml(c)}</td>`; });
        html += "</tr>";
      }
      html += "</tbody></table>";
      out.push(html);
      inTable = false;
      tableRows = [];
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) {
        flushList();
        flushTable();
        continue;
      }

      if (i === 0 && line.startsWith("# ")) continue;

      if (line.startsWith("|") && line.endsWith("|")) {
        flushList();
        inTable = true;
        const cells = line.slice(1, -1).split("|").map((c) => c.trim());
        tableRows.push(cells);
        continue;
      } else {
        flushTable();
      }

      if (line.startsWith("- ")) {
        if (!inList) {
          out.push("<ul>");
          inList = true;
        }
        out.push(`<li>${escapeHtml(line.slice(2))}</li>`);
        continue;
      } else {
        flushList();
      }

      if (line.startsWith("### ")) {
        out.push(`<h4>${escapeHtml(line.slice(4))}</h4>`);
      } else if (line.startsWith("> ")) {
        out.push(`<blockquote>${escapeHtml(line.slice(2))}</blockquote>`);
      } else if (line === "---") {
        out.push("<hr>");
      } else {
        out.push(`<p>${escapeHtml(line)}</p>`);
      }
    }

    flushList();
    flushTable();
    return highlightTerms(out.join("\n"), searchTerms);
  }

  // -------------------------------------------------------------------------
  // Enrutador (History API + Anclas #art=400 y ?q=termino)
  // -------------------------------------------------------------------------

  function parseRoute() {
    const path = window.location.pathname.replace(/^\/+|\/+$/g, "");
    const hash = window.location.hash.replace(/^#/, "");
    const hashParams = new URLSearchParams(hash);
    const searchParams = new URLSearchParams(window.location.search);
    const artParam = hashParams.get("art");
    const qParam = hashParams.get("q") || searchParams.get("q") || "";

    if (!path) return { view: "home" };
    if (path === "tablon") return { view: "tablon" };
    if (path === "novedades") return { view: "novedades" };

    const parts = path.split("/");
    if (/^BOE-[A-Z]-\d{4}-\d+$/i.test(parts[0])) {
      return {
        view: "norma",
        idBoe: parts[0].toUpperCase(),
        subVista: (parts[1] || "").toLowerCase(),
        targetArt: artParam ? normalizeArtSlug(artParam) : null,
        highlightQuery: qParam,
      };
    }

    return { view: "notfound", path };
  }

  function normalizeArtSlug(raw) {
    const clean = raw.trim().toLowerCase();
    return clean.startsWith("art-") ? clean : `art-${clean.replace(/\s+/g, "-")}`;
  }

  function navigate(url, replace = false) {
    if (replace) {
      window.history.replaceState({}, "", url);
    } else {
      window.history.pushState({}, "", url);
    }
    renderCurrentRoute();
  }

  // -------------------------------------------------------------------------
  // Vista 1: Portada (Buscador + Códigos Clave + Últimas Reformas)
  // -------------------------------------------------------------------------

  async function renderHome() {
    const cat = await ensureCatalogo();
    const normas = cat.normas || {};
    const total = Object.keys(normas).length;

    updateSEO({
      title: "Legislación Consolidada — Código Jurídico Interactivo",
      description: `Consulta gratuita y rápida de ${total} normas consolidadas del BOE con historial de redacciones y concordancias.`,
      canonicalPath: "/",
    });

    const sidebar = document.getElementById("sidebar");
    sidebar.innerHTML = `
      <div class="sidebar-section-title">Navegación rápida</div>
      <a href="/" class="toc-link active" data-link>Inicio y buscador</a>
      <a href="/novedades" class="toc-link" data-link>Novedades (últimos 30 días)</a>
      <a href="/tablon" class="toc-link" data-link>Tablón de cambios normativos</a>
      <div class="sidebar-section-title">Estado del índice</div>
      <p style="font-size:0.82rem;color:var(--text-muted);margin:6px 0;">
        <strong>${total}</strong> normas indexadas en local.<br>
        Actualizado: ${(cat.actualizado || "").slice(0, 10) || "pendiente"}
      </p>
    `;

    const destacadas = CODIGOS_DESTACADOS
      .map((id) => normas[id])
      .filter(Boolean);

    const recientes = Object.values(normas)
      .filter((n) => !n.sinArticulado)
      .sort((a, b) => (b.fechaActualizacionBoe || "").localeCompare(a.fechaActualizacionBoe || ""))
      .slice(0, 12);

    const history = getSearchHistory();

    const reader = document.getElementById("reader");
    reader.innerHTML = `
      <section class="norma-header">
        <h1 class="norma-title">Legislación Consolidada para Estudio y Práctica Jurídica</h1>
        <p style="margin:0;color:var(--text-muted);font-size:0.95rem;">
          Lectura limpia por Títulos o texto íntegro deslizable, historial de versiones derogadas en cada precepto y enlaces internos entre artículos.
        </p>
      </section>

      <div id="search-results-area">
        ${history.length ? `
          <div style="margin-bottom:20px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
            <span style="font-size:0.78rem;color:var(--text-muted);">Búsquedas recientes:</span>
            ${history.map((h) => `<button type="button" class="art-btn btn-recent-search" data-q="${escapeHtml(h)}">${escapeHtml(h)}</button>`).join("")}
          </div>
        ` : ""}
      </div>

      ${destacadas.length ? `
        <h2>Códigos y Leyes Fundamentales</h2>
        <div class="grid-cards" style="margin-bottom:32px;">
          ${destacadas.map((n) => renderLawCard(n)).join("")}
        </div>
      ` : ""}

      <h2>Últimas normas actualizadas en el BOE</h2>
      <div class="grid-cards">
        ${recientes.length
          ? recientes.map((n) => renderLawCard(n)).join("")
          : `<p style="color:var(--text-muted);">Aún no hay normas descargadas. Ejecuta el workflow de GitHub Actions para poblar el catálogo.</p>`}
      </div>
    `;

    bindRecentSearchButtons(reader);

    const searchInput = document.getElementById("global-search");
    if (searchInput && searchInput.value.trim()) {
      handleGlobalSearch(searchInput.value);
    }
  }

  function renderLawCard(n) {
    const derogada = n.estatusDerogacion === "S" || n.vigenciaAgotada === "S";
    return `
      <a href="/${n.idBoe}/title1" class="law-card" data-link>
        <div>
          <div class="norma-meta-tags">
            <span class="tag">${escapeHtml(n.idBoe)}</span>
            ${n.rango ? `<span class="tag">${escapeHtml(n.rango)}</span>` : ""}
            <span class="tag ${derogada ? "derogada" : "vigente"}">${derogada ? "Derogada" : "Vigente"}</span>
          </div>
          <h3>${escapeHtml(n.titulo || n.idBoe)}</h3>
        </div>
        <div style="font-size:0.8rem;color:var(--text-muted);">
          ${n.totalArticulos || 0} artículos · Act. BOE: ${escapeHtml(n.fechaActualizacionBoe || "-")}
        </div>
      </a>
    `;
  }

  // -------------------------------------------------------------------------
  // Vista 2: Visor de Norma (Por Bloques / TitleX o Ley Completa Deslizable)
  // -------------------------------------------------------------------------

  async function renderNorma(route) {
    const { idBoe, subVista, targetArt, highlightQuery } = route;
    const reader = document.getElementById("reader");
    reader.innerHTML = `<p style="color:var(--text-muted);">Cargando ${escapeHtml(idBoe)}...</p>`;

    let indice;
    try {
      indice = await ensureIndiceNorma(idBoe);
    } catch {
      reader.innerHTML = `<div class="norma-header"><h1>Norma no disponible aún</h1><p>La disposición <strong>${escapeHtml(idBoe)}</strong> aún no se ha descargado en este repositorio o no existe.</p><a href="/" data-link>Volver al inicio</a></div>`;
      return;
    }

    if (!indice || !indice.articulos) {
      reader.innerHTML = `<p>Índice vacío para ${escapeHtml(idBoe)}.</p>`;
      return;
    }

    const bloques = agruparEnBloques(indice.articulos);
    const esCompleta = subVista === "completa";

    let bloqueActivo = bloques[0];
    if (!esCompleta) {
      if (subVista) {
        const encontrado = bloques.find((b) => b.slug === subVista);
        if (encontrado) bloqueActivo = encontrado;
      } else if (targetArt) {
        const conArt = bloques.find((b) => b.articulos.some((a) => a.id === targetArt));
        if (conArt) bloqueActivo = conArt;
      }
    }

    const bloqueCanonico = esCompleta
      ? (targetArt ? bloques.find((b) => b.articulos.some((a) => a.id === targetArt)) || bloques[0] : bloques[0])
      : bloqueActivo;

    const canonicalUrl = `/${idBoe}/${bloqueCanonico.slug}`;
    const tituloPagina = esCompleta
      ? `${indice.titulo} (Texto Completo) — Código Jurídico`
      : `${bloqueActivo.nombre} — ${indice.titulo}`;

    updateSEO({
      title: tituloPagina,
      description: `${indice.titulo}. ${bloqueActivo.nombre} (${indice.idBoe}). Texto consolidado vigente, historial de reformas y concordancias.`,
      canonicalPath: canonicalUrl,
      noindex: esCompleta,
      jsonLd: {
        "@context": "https://schema.org",
        "@type": "Legislation",
        "name": indice.titulo,
        "legislationIdentifier": indice.idBoe,
        "datePublished": indice.fechaPublicacion,
        "dateModified": indice.fechaActualizacionBoe,
        "inLanguage": "es",
      },
    });

    const articulosVista = esCompleta ? indice.articulos : bloqueActivo.articulos;
    const sidebar = document.getElementById("sidebar");
    sidebar.innerHTML = `
      <div class="sidebar-section-title">Modo de lectura</div>
      <a href="/${idBoe}/${bloqueActivo.slug}" class="toc-link ${!esCompleta ? "active" : ""}" data-link>
        📑 Por Títulos / Bloques
      </a>
      <a href="/${idBoe}/completa" class="toc-link ${esCompleta ? "active" : ""}" data-link>
        📜 Ley completa deslizable (${indice.articulos.length})
      </a>

      <div class="sidebar-section-title">Estructura (${bloques.length})</div>
      ${bloques.map((b) => `
        <a href="/${idBoe}/${b.slug}" class="toc-link ${!esCompleta && b.slug === bloqueActivo.slug ? "active" : ""}" data-link>
          ${escapeHtml(b.nombre)} <span style="opacity:0.6;font-size:0.75rem;">(${b.articulos.length})</span>
        </a>
      `).join("")}

      <div class="sidebar-section-title">Salto rápido (${articulosVista.length} arts.)</div>
      <div class="toc-art-grid">
        ${articulosVista.slice(0, 250).map((a) => `
          <a href="#art=${encodeURIComponent(a.id.replace(/^art-/, ""))}"
             class="toc-art-chip ${a.derogado ? "derogado" : ""}"
             title="${escapeHtml(a.titulo)}">${escapeHtml(a.id.replace(/^art-/, ""))}</a>
        `).join("")}
      </div>
    `;

    const derogada = indice.estatusDerogacion === "S" || indice.vigenciaAgotada === "S";
    reader.innerHTML = `
      <header class="norma-header">
        <div class="norma-meta-tags">
          <span class="tag">${escapeHtml(indice.idBoe)}</span>
          ${indice.rango ? `<span class="tag">${escapeHtml(indice.rango)}</span>` : ""}
          <span class="tag ${derogada ? "derogada" : "vigente"}">${derogada ? "Derogada" : "Vigente"}</span>
          ${indice.proximaVigenciaBoe ? `<span class="tag vacatio">Vacatio legis: ${escapeHtml(indice.proximaVigenciaBoe)}</span>` : ""}
        </div>
        <h1 class="norma-title">${escapeHtml(indice.titulo)}</h1>
        <div class="norma-toolbar">
          <input type="search" id="in-law-filter" class="filter-input" placeholder="Filtrar en esta vista (ej. prescripción, 1902)...">
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="chk-hide-derogados"> Ocultar derogados
          </label>
          ${!esCompleta
            ? `<a href="/${idBoe}/completa" class="nav-pill" data-link>Ver toda la ley deslizable</a>`
            : `<a href="/${idBoe}/title1" class="nav-pill" data-link>Volver a vista por Títulos</a>`}
        </div>
      </header>

      <div id="articles-container"></div>
      <div id="scroll-sentinel" style="height:40px;"></div>
    `;

    const container = document.getElementById("articles-container");
    const remisionesData = await ensureRemisiones();
    const remNorma = (remisionesData.normas && remisionesData.normas[idBoe]) || {};
    const initialTerms = highlightQuery ? highlightQuery.split(/\s+/).filter((w) => w.length >= 3) : [];

    let renderedCount = 0;
    const BATCH_SIZE = esCompleta ? 45 : articulosVista.length;
    let lastJerarquia = "";

    async function renderNextBatch(minTargetIndex = 0) {
      const targetEnd = Math.min(
        articulosVista.length,
        Math.max(renderedCount + BATCH_SIZE, minTargetIndex + 15)
      );
      if (renderedCount >= targetEnd) return;

      const slice = articulosVista.slice(renderedCount, targetEnd);
      const texts = await Promise.all(
        slice.map((art) =>
          fetchArticuloMd(art.archivo).then((t) => t || `# ${art.titulo}\n\n(Error cargando artículo)`)
        )
      );

      const frag = document.createDocumentFragment();
      slice.forEach((art, idx) => {
        const jerarquiaActual = [art.libro, art.tituloNorma, art.capitulo, art.seccion]
          .filter(Boolean)
          .join(" › ");
        if (jerarquiaActual && jerarquiaActual !== lastJerarquia) {
          lastJerarquia = jerarquiaActual;
          const banner = document.createElement("div");
          banner.className = "jerarquia-banner";
          banner.textContent = jerarquiaActual;
          frag.appendChild(banner);
        }

        const rawMd = texts[idx];
        const [vigenteMd, historialMd] = rawMd.split("<!-- HISTORIAL_BOE -->");
        const citasArt = (remNorma.articulos && remNorma.articulos[art.id]) || [];

        const card = document.createElement("article");
        card.className = `articulo-card ${art.derogado ? "derogado" : ""}`;
        card.id = art.id;
        card.dataset.rawVigente = vigenteMd.trim();
        card.dataset.titulo = art.titulo;

        card.innerHTML = `
          <div class="articulo-head">
            <h2 class="articulo-titulo">${escapeHtml(art.titulo)}</h2>
            <div class="articulo-actions">
              ${citasArt.length ? `<button class="art-btn has-data btn-concordancias" data-art="${art.id}">Concordancias (${citasArt.length})</button>` : ""}
              <button class="art-btn btn-copy-cita" data-art="${art.id}" title="Copiar cita y enlace">Citar</button>
            </div>
          </div>
          <div class="articulo-body">${renderMarkdown(vigenteMd.trim(), initialTerms)}</div>
          ${historialMd ? `
            <details class="historial-details">
              <summary>📜 Ver redacciones anteriores (Historial BOE)</summary>
              <div class="historial-content">${renderMarkdown(historialMd.replace(/^[\s\S]*?## 📜 Historial de redacciones anteriores/, "").trim())}</div>
            </details>
          ` : ""}
        `;
        frag.appendChild(card);
      });

      container.appendChild(frag);
      renderedCount = targetEnd;
    }

    let targetIndex = 0;
    if (targetArt) {
      const foundIdx = articulosVista.findIndex((a) => a.id === targetArt);
      if (foundIdx >= 0) targetIndex = foundIdx;
    }

    await renderNextBatch(targetIndex);

    if (targetArt) {
      focusArticle(targetArt);
    }

    if (STATE.activeObserver) STATE.activeObserver.disconnect();
    if (esCompleta && renderedCount < articulosVista.length) {
      const sentinel = document.getElementById("scroll-sentinel");
      STATE.activeObserver = new IntersectionObserver(async (entries) => {
        if (entries[0].isIntersecting && renderedCount < articulosVista.length) {
          await renderNextBatch();
        }
      }, { rootMargin: "400px" });
      STATE.activeObserver.observe(sentinel);
    }

    const filterInput = document.getElementById("in-law-filter");
    const chkDerogados = document.getElementById("chk-hide-derogados");

    const applyInLawFilter = async () => {
      const q = filterInput.value.trim().toLowerCase();
      const hideDer = chkDerogados.checked;
      if (q && renderedCount < articulosVista.length) {
        await renderNextBatch(articulosVista.length);
      }
      container.querySelectorAll(".articulo-card").forEach((card) => {
        const isDer = card.classList.contains("derogado");
        const text = (card.dataset.titulo + " " + card.dataset.rawVigente).toLowerCase();
        const visible = (!hideDer || !isDer) && (!q || text.includes(q));
        card.style.display = visible ? "" : "none";
        if (visible) {
          card.querySelector(".articulo-body").innerHTML = renderMarkdown(card.dataset.rawVigente, q ? [q] : initialTerms);
        }
      });
    };

    filterInput.addEventListener("input", applyInLawFilter);
    chkDerogados.addEventListener("change", applyInLawFilter);

    container.addEventListener("click", (ev) => {
      const btnCopy = ev.target.closest(".btn-copy-cita");
      if (btnCopy) {
        const artId = btnCopy.dataset.art;
        const card = document.getElementById(artId);
        const numLimpio = artId.replace(/^art-/, "");
        const urlCompartir = `${window.location.origin}/${idBoe}/${bloqueActivo.slug}#art=${numLimpio}`;
        const textoCita = `${card.dataset.titulo} (${indice.titulo} - ${idBoe})\n${urlCompartir}\n\n${card.dataset.rawVigente.replace(/^#.*\n+/, "")}`;
        navigator.clipboard.writeText(textoCita);
        btnCopy.textContent = "Copiado ✓";
        setTimeout(() => { btnCopy.textContent = "Citar"; }, 1600);
      }

      const btnConc = ev.target.closest(".btn-concordancias");
      if (btnConc) {
        openConcordanciasDrawer(idBoe, btnConc.dataset.art, remNorma);
      }
    });
  }

  function focusArticle(artSlug) {
    document.querySelectorAll(".articulo-card.focused").forEach((el) => el.classList.remove("focused"));
    const el = document.getElementById(artSlug);
    if (el) {
      el.classList.add("focused");
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  async function openConcordanciasDrawer(idBoe, artSlug, remNorma) {
    const drawer = document.getElementById("drawer");
    const cat = await ensureCatalogo();
    const normas = cat.normas || {};
    const citas = (remNorma.articulos && remNorma.articulos[artSlug]) || [];
    const citadaPor = remNorma.citadaPor || [];

    drawer.hidden = false;
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <strong>Concordancias (${escapeHtml(artSlug)})</strong>
        <button id="btn-close-drawer" class="icon-btn">✕</button>
      </div>

      <div class="sidebar-section-title">Preceptos citados en este artículo (${citas.length})</div>
      ${citas.length ? citas.map((c) => {
        const destMeta = normas[c.idBoe];
        const num = c.articulo.replace(/^art-/, "");
        const href = c.idBoe === idBoe ? `#art=${num}` : `/${c.idBoe}#art=${num}`;
        return `
          <a href="${href}" class="toc-link" ${c.idBoe !== idBoe ? "data-link" : ""}>
            <strong>${escapeHtml(c.texto)}</strong><br>
            <span style="font-size:0.76rem;color:var(--text-muted);">${escapeHtml(destMeta ? destMeta.titulo : c.idBoe)}</span>
          </a>
        `;
      }).join("") : `<p style="font-size:0.84rem;color:var(--text-muted);">Sin remisiones directas detectadas.</p>`}

      <div class="sidebar-section-title" style="margin-top:20px;">Normas que modifican o citan esta ley (${citadaPor.length})</div>
      ${citadaPor.slice(0, 20).map((ref) => {
        const refMeta = normas[ref.idBoe];
        return `
          <a href="/${ref.idBoe}/title1" class="toc-link" data-link>
            <span class="tag">${escapeHtml(ref.relacion)}</span> ${escapeHtml(ref.idBoe)}<br>
            <span style="font-size:0.76rem;color:var(--text-muted);">${escapeHtml(refMeta ? refMeta.titulo : "")}</span>
          </a>
        `;
      }).join("")}
    `;

    document.getElementById("btn-close-drawer").onclick = () => { drawer.hidden = true; };
  }

  // -------------------------------------------------------------------------
  // Vista 3: Novedades (30 días) y Tablón de Cambios Normativos
  // -------------------------------------------------------------------------

  async function renderNovedades() {
    const nov = await ensureNovedades();
    updateSEO({
      title: "Novedades Normativas (Últimos 30 días) — Código Jurídico",
      description: "Últimas leyes publicadas, reformas consolidadas y próximas entradas en vigor (vacatio legis).",
      canonicalPath: "/novedades",
    });

    const reader = document.getElementById("reader");
    const items = nov.items || [];
    reader.innerHTML = `
      <header class="norma-header">
        <h1 class="norma-title">Novedades Normativas (Últimos 30 días y Vacatio Legis)</h1>
        <p style="margin:0;color:var(--text-muted);">Periodo: ${escapeHtml(nov.desde || "")} a ${escapeHtml(nov.hasta || "")} (${items.length} alertas)</p>
      </header>
      ${items.length ? items.map((it) => `
        <article class="articulo-card">
          <div class="norma-meta-tags">
            <span class="tag">${escapeHtml(it.fecha)}</span>
            <span class="tag ${it.tipo === "derogacion" ? "derogada" : "vigente"}">${escapeHtml(it.tipo.replace(/_/g, " "))}</span>
            <span class="tag">${escapeHtml(it.idBoe)}</span>
          </div>
          <h3 style="margin:6px 0;"><a href="/${it.idBoe}/title1" data-link style="color:var(--primary);text-decoration:none;">${escapeHtml(it.titulo)}</a></h3>
          ${it.cambios && it.cambios.length ? `
            <ul style="font-size:0.86rem;color:var(--text-muted);margin:8px 0 0;">
              ${it.cambios.map((c) => `<li><a href="/${it.idBoe}#art=${c.slug.replace(/^art-/, "")}" data-link>${escapeHtml(c.titulo)}</a>: ${escapeHtml(c.nota || "")}</li>`).join("")}
            </ul>
          ` : ""}
        </article>
      `).join("") : `<p>Sin novedades registradas en los últimos 30 días.</p>`}
    `;
  }

  async function renderTablon() {
    const tab = await ensureTablon();
    updateSEO({
      title: "Tablón de Cambios Normativos — Código Jurídico",
      description: "Historial cronológico de reformas legislativas consolidadas en el BOE.",
      canonicalPath: "/tablon",
    });

    const reader = document.getElementById("reader");
    const entradas = tab.entradas || [];
    reader.innerHTML = `
      <header class="norma-header">
        <h1 class="norma-title">Tablón de Cambios Normativos</h1>
        <p style="margin:0;color:var(--text-muted);">Registro cronológico de disposiciones modificadas, nuevas o derogadas.</p>
      </header>
      ${entradas.length ? entradas.map((e) => `
        <article class="articulo-card">
          <div class="norma-meta-tags">
            <span class="tag">${escapeHtml(e.fecha)}</span>
            <span class="tag ${e.estado === "Derogada" ? "derogada" : "vigente"}">${escapeHtml(e.estado)}</span>
            <span class="tag">${escapeHtml(e.idBoe)}</span>
            ${e.rango ? `<span class="tag">${escapeHtml(e.rango)}</span>` : ""}
          </div>
          <h3 style="margin:6px 0;"><a href="/${e.idBoe}/title1" data-link style="color:var(--primary);text-decoration:none;">${escapeHtml(e.titulo)}</a></h3>
        </article>
      `).join("") : `<p>El tablón aún no contiene entradas.</p>`}
    `;
  }

  // -------------------------------------------------------------------------
  // Buscador híbrido: Fuzzy Levenshtein + Shards + Extractos en vivo desde .md
  // -------------------------------------------------------------------------

  const SEARCH_HISTORY_KEY = "lex_search_history_v1";
  const MAX_SEARCH_HISTORY = 15;

  function getSearchHistory() {
    try {
      const raw = JSON.parse(localStorage.getItem(SEARCH_HISTORY_KEY) || "[]");
      return Array.isArray(raw) ? raw : [];
    } catch {
      return [];
    }
  }

  function saveSearchHistory(term) {
    const clean = term.trim();
    if (clean.length < 3) return;
    const prev = getSearchHistory().filter((x) => x.toLowerCase() !== clean.toLowerCase());
    prev.unshift(clean);
    localStorage.setItem(SEARCH_HISTORY_KEY, JSON.stringify(prev.slice(0, MAX_SEARCH_HISTORY)));
  }

  function bindRecentSearchButtons(rootEl) {
    rootEl.querySelectorAll(".btn-recent-search").forEach((btn) => {
      btn.onclick = () => {
        const input = document.getElementById("global-search");
        input.value = btn.dataset.q;
        handleGlobalSearch(btn.dataset.q);
      };
    });
  }

  function normalizeSearchToken(word) {
    return word
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]/g, "");
  }

  function levenshtein(a, b) {
    if (Math.abs(a.length - b.length) > 2) return 99;
    const dp = Array.from({ length: a.length + 1 }, (_, i) => i);
    for (let j = 1; j <= b.length; j++) {
      let prev = dp[0];
      dp[0] = j;
      for (let i = 1; i <= a.length; i++) {
        const temp = dp[i];
        dp[i] = a[i - 1] === b[j - 1]
          ? prev
          : 1 + Math.min(prev, dp[i], dp[i - 1]);
        prev = temp;
      }
    }
    return dp[a.length];
  }

  async function queryShardIndex(query) {
    const rawWords = query.split(/\s+/).map(normalizeSearchToken).filter((w) => w.length >= 3);
    if (!rawWords.length) return { refs: [], effectiveTerms: [], corrections: [] };

    window.BOE_SEARCH_SHARDS = window.BOE_SEARCH_SHARDS || {};
    const shardsNeeded = [...new Set(rawWords.map((w) => w.slice(0, 2)))];

    await Promise.all(
      shardsNeeded.map((sh) => loadScriptOnce(`search/${sh}.js`).catch(() => null))
    );

    const candidateSets = [];
    const effectiveTerms = [];
    const corrections = [];

    for (const w of rawWords) {
      const sh = w.slice(0, 2);
      const bucket = window.BOE_SEARCH_SHARDS[sh] || {};
      const matches = [];

      // 1. Búsqueda exacta o por prefijo
      for (const [tok, refs] of Object.entries(bucket)) {
        if (tok === w || tok.startsWith(w)) {
          matches.push(...refs);
        }
      }

      if (matches.length) {
        effectiveTerms.push(w);
        candidateSets.push(matches);
        continue;
      }

      // 2. Fallback Fuzzy (corrección de erratas tipo "hipotca" -> "hipoteca")
      const maxDist = w.length >= 8 ? 2 : 1;
      let bestTok = "";
      let bestDist = maxDist + 1;
      let bestCount = -1;

      for (const [tok, refs] of Object.entries(bucket)) {
        const d = levenshtein(w, tok);
        if (d <= maxDist && (d < bestDist || (d === bestDist && refs.length > bestCount))) {
          bestDist = d;
          bestTok = tok;
          bestCount = refs.length;
        }
      }

      if (bestTok) {
        corrections.push({ original: w, corrected: bestTok });
        effectiveTerms.push(bestTok);
        candidateSets.push(bucket[bestTok]);
      } else {
        effectiveTerms.push(w);
        candidateSets.push([]);
      }
    }

    if (!candidateSets.length || candidateSets.some((s) => !s.length)) {
      return { refs: [], effectiveTerms, corrections };
    }

    const scored = new Map();
    candidateSets.forEach((list, termIdx) => {
      const seenInTerm = new Set();
      for (const ref of list) {
        const key = `${ref[0]}::${ref[2]}`;
        if (seenInTerm.has(key)) continue;
        seenInTerm.add(key);
        const entry = scored.get(key) || { ref, score: 0 };
        entry.score += termIdx === 0 ? 2 : 1;
        scored.set(key, entry);
      }
    });

    const refs = [...scored.values()]
      .filter((item) => item.score >= candidateSets.length)
      .sort((a, b) => b.score - a.score)
      .slice(0, 40)
      .map((item) => item.ref);

    return { refs, effectiveTerms, corrections };
  }

  function extraerExtractoMd(rawMd, terms) {
    const vigente = rawMd.split("<!-- HISTORIAL_BOE -->")[0] || "";
    // Quitamos encabezado H1 y limpiamos marcas de tabla/lista para lectura corrida
    const cuerpo = vigente
      .replace(/^#[^\n]*\n+/, "")
      .replace(/\|/g, " ")
      .replace(/\s+/g, " ")
      .trim();

    if (!cuerpo) return "";

    const cuerpoNorm = cuerpo
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();

    let pos = -1;
    for (const t of terms) {
      const idx = cuerpoNorm.indexOf(t);
      if (idx !== -1 && (pos === -1 || idx < pos)) {
        pos = idx;
      }
    }

    const ventana = 240;
    const inicio = pos > 60 ? Math.max(0, pos - 60) : 0;
    const fin = Math.min(cuerpo.length, inicio + ventana);
    let recorte = cuerpo.slice(inicio, fin).trim();
    if (inicio > 0) recorte = "…" + recorte;
    if (fin < cuerpo.length) recorte = recorte + "…";

    return highlightTerms(escapeHtml(recorte), terms);
  }

  async function enriquecerConSnippets(refs, effectiveTerms, containerEl) {
    const loteInicial = refs.slice(0, 12);
    await Promise.all(
      loteInicial.map(async ([idBoe, , artSlug]) => {
        const md = await fetchArticuloMd(`leyes/${idBoe}/${artSlug}.md`);
        const slot = containerEl.querySelector(`[data-snippet="${idBoe}::${artSlug}"]`);
        if (!slot) return;
        const extracto = extraerExtractoMd(md, effectiveTerms);
        if (extracto) {
          slot.innerHTML = extracto;
        } else {
          slot.remove();
        }
      })
    );
  }

  async function handleGlobalSearch(query) {
    const q = query.trim();
    if (!q) {
      const area = document.getElementById("search-results-area");
      if (area) area.innerHTML = "";
      return;
    }

    if (parseRoute().view !== "home") {
      navigate("/", true);
    }

    const cat = await ensureCatalogo();
    const normasMap = cat.normas || {};
    const normas = Object.values(normasMap);
    const qLower = q.toLowerCase();

    // 1. Coincidencias por título o ID de norma (soporta también errata leve si hay corrección)
    const { refs: articleRefs, effectiveTerms, corrections } = await queryShardIndex(q);

    const terminosNorma = [qLower, ...effectiveTerms];
    const lawMatches = normas
      .filter((n) => {
        const tit = (n.titulo || "").toLowerCase();
        const id = (n.idBoe || "").toLowerCase();
        return terminosNorma.some((t) => t.length >= 3 && (tit.includes(t) || id.includes(t)));
      })
      .slice(0, 12);

    if (lawMatches.length || articleRefs.length) {
      saveSearchHistory(q);
    }

    const area = document.getElementById("search-results-area");
    if (!area) return;

    const history = getSearchHistory();
    const qHighlight = encodeURIComponent(effectiveTerms.join(" ") || q);

    area.innerHTML = `
      ${history.length ? `
        <div style="margin-bottom:14px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
          <span style="font-size:0.78rem;color:var(--text-muted);">Búsquedas recientes:</span>
          ${history.map((h) => `<button type="button" class="art-btn btn-recent-search" data-q="${escapeHtml(h)}">${escapeHtml(h)}</button>`).join("")}
        </div>
      ` : ""}

      ${corrections.length ? `
        <div style="margin-bottom:16px;padding:10px 14px;border-radius:8px;background:var(--primary-soft);font-size:0.88rem;">
          Mostrando resultados para <strong>${escapeHtml(corrections.map((c) => c.corrected).join(", "))}</strong>
          (corrección automática de <em>${escapeHtml(corrections.map((c) => c.original).join(", "))}</em>).
        </div>
      ` : ""}

      ${lawMatches.length ? `
        <h2>Normas coincidentes (${lawMatches.length})</h2>
        <div class="grid-cards" style="margin-bottom:28px;">
          ${lawMatches.map((n) => renderLawCard(n)).join("")}
        </div>
      ` : ""}

      <h2>Artículos coincidentes (${articleRefs.length}${articleRefs.length === 40 ? "+" : ""})</h2>
      ${articleRefs.length ? `
        <div id="article-hits-list" style="display:flex;flex-direction:column;gap:10px;margin-bottom:32px;">
          ${articleRefs.map(([idBoe, bloqueSlug, artSlug, artTitulo]) => {
            const metaNorma = normasMap[idBoe];
            const numArt = artSlug.replace(/^art-/, "");
            return `
              <a href="/${idBoe}/${bloqueSlug}#art=${encodeURIComponent(numArt)}&q=${qHighlight}" class="law-card" data-link>
                <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">
                  <strong style="color:var(--primary);">${escapeHtml(artTitulo || artSlug)}</strong>
                  <span class="tag">${escapeHtml(idBoe)}</span>
                </div>
                <div style="font-size:0.82rem;font-weight:600;color:var(--text-muted);">
                  ${escapeHtml(metaNorma ? metaNorma.titulo : idBoe)}
                </div>
                <p data-snippet="${escapeHtml(idBoe)}::${escapeHtml(artSlug)}"
                   style="margin:4px 0 0;font-family:var(--font-legal);font-size:0.9rem;color:var(--text);line-height:1.5;">
                  Cargando extracto…
                </p>
              </a>
            `;
          }).join("")}
        </div>
      ` : `<p style="color:var(--text-muted);margin-bottom:28px;">Sin coincidencias en el índice de texto completo.</p>`}
    `;

    bindRecentSearchButtons(area);

    const hitsList = document.getElementById("article-hits-list");
    if (hitsList && articleRefs.length) {
      enriquecerConSnippets(articleRefs, effectiveTerms, hitsList);
    }
  }

  // -------------------------------------------------------------------------
  // Enrutado y arranque UI
  // -------------------------------------------------------------------------

  async function renderCurrentRoute() {
    const route = parseRoute();
    document.getElementById("drawer").hidden = true;

    if (route.view === "home") await renderHome();
    else if (route.view === "norma") await renderNorma(route);
    else if (route.view === "novedades") await renderNovedades();
    else if (route.view === "tablon") await renderTablon();
    else await renderHome();
  }

  function initUI() {
    const savedTheme = localStorage.getItem("lex_theme");
    if (savedTheme) document.documentElement.dataset.theme = savedTheme;

    document.getElementById("btn-theme").onclick = () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      localStorage.setItem("lex_theme", next);
    };

    document.getElementById("btn-toggle-sidebar").onclick = () => {
      document.getElementById("sidebar").classList.toggle("collapsed");
    };

    document.getElementById("btn-tablon").onclick = () => navigate("/tablon");
    document.getElementById("btn-novedades").onclick = () => navigate("/novedades");

    document.addEventListener("click", (ev) => {
      const link = ev.target.closest("a[data-link]");
      if (!link) return;
      ev.preventDefault();
      navigate(link.getAttribute("href"));
    });

    window.addEventListener("hashchange", () => {
      const route = parseRoute();
      if (route.view === "norma" && route.targetArt) {
        if (document.getElementById(route.targetArt)) {
          focusArticle(route.targetArt);
        } else {
          renderCurrentRoute();
        }
      }
    });

    window.addEventListener("popstate", renderCurrentRoute);

    const searchInput = document.getElementById("global-search");
    let debounceTimer;
    searchInput.addEventListener("input", () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => handleGlobalSearch(searchInput.value), 200);
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "/" && document.activeElement.tagName !== "INPUT") {
        ev.preventDefault();
        searchInput.focus();
      }
    });

    ensureNovedades().then((nov) => {
      const badge = document.getElementById("badge-novedades");
      if (badge && nov.items && nov.items.length > 0) {
        badge.textContent = String(nov.items.length);
        badge.hidden = false;
      }
    });

    renderCurrentRoute();
  }

  document.addEventListener("DOMContentLoaded", initUI);
})();
