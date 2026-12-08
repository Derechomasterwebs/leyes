(() => {
  "use strict";

  const STATE = {
    catalogo: null,
    indices: {},
    remisiones: null,
    notasTs: null,
    novedades: null,
    tablon: null,
    loadedScripts: new Set(),
    activeObserver: null,
    fileCache: new Map(),
    inFlightFiles: new Map(),
    parsedBlockCache: new Map(),
    caseDate: "",
    ambitoFilter: "all",
    lastPathname: "",
    renderToken: 0,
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
  // Carga dinámica de scripts y bloques Markdown agrupados (titleN.md)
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

  function parsearBloqueTitleMd(rawFileTxt) {
    const normalized = String(rawFileTxt || "").replace(/\r\n/g, "\n");
    const map = new Map();
    const rx = /^<!--\s*ART:([^\s>]+)\s*-->\s*$/gm;
    const matches = [...normalized.matchAll(rx)];
    if (!matches.length) return map;

    for (let i = 0; i < matches.length; i++) {
      const slug = matches[i][1].trim();
      const ini = matches[i].index + matches[i][0].length;
      const fin = i + 1 < matches.length ? matches[i + 1].index : normalized.length;
      map.set(slug, normalized.slice(ini, fin).trim());
    }
    return map;
  }

  async function ensureBloqueFileLoaded(rutaArchivo) {
    if (STATE.fileCache.has(rutaArchivo)) return STATE.fileCache.get(rutaArchivo);
    if (STATE.inFlightFiles.has(rutaArchivo)) return STATE.inFlightFiles.get(rutaArchivo);

    const reqPromise = (async () => {
      try {
        const r = await fetch(rutaArchivo, { cache: "no-cache" });
        const txt = await r.text();
        if (txt === "__OFFLINE_NOT_CACHED__" || !r.ok) {
          STATE.fileCache.set(rutaArchivo, "__OFFLINE_NOT_CACHED__");
        } else {
          const normalized = txt.replace(/\r\n/g, "\n");
          STATE.fileCache.set(rutaArchivo, normalized);
          const parsed = parsearBloqueTitleMd(normalized);
          if (parsed.size > 0) {
            STATE.parsedBlockCache.set(rutaArchivo, parsed);
          }
        }
      } catch {
        STATE.fileCache.set(rutaArchivo, "__OFFLINE_NOT_CACHED__");
      } finally {
        STATE.inFlightFiles.delete(rutaArchivo);
      }
      return STATE.fileCache.get(rutaArchivo);
    })();

    STATE.inFlightFiles.set(rutaArchivo, reqPromise);
    return reqPromise;
  }

  async function fetchArticuloFromBloque(rutaArchivo, artSlug) {
    const cachedRaw = await ensureBloqueFileLoaded(rutaArchivo);
    if (!cachedRaw || cachedRaw === "__OFFLINE_NOT_CACHED__") {
      return "__OFFLINE_NOT_CACHED__";
    }

    const blockMap = STATE.parsedBlockCache.get(rutaArchivo);
    if (blockMap) {
      return blockMap.get(artSlug) || "";
    }
    if (cachedRaw.includes("<!-- ART:")) {
      return "";
    }
    return cachedRaw;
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

  async function ensureNotasTs() {
    if (!STATE.notasTs) {
      try {
        await loadScriptOnce("j/notas_ts.js");
        STATE.notasTs = window.BOE_NOTAS_TS || { notas: {}, normas: {} };
      } catch {
        STATE.notasTs = { notas: {}, normas: {} };
      }
    }
    return STATE.notasTs;
  }

  function obtenerAnioNota(n) {
    if (!n) return 0;
    const mEcli = String(n.ecli || "").match(/ECLI:ES:TS:(\d{4}):/i);
    if (mEcli) return Number(mEcli[1]);
    const mAnio = String(n.anio || "").match(/(\d{4})$/);
    return mAnio ? Number(mAnio[1]) : 0;
  }

  function filtrarNotasPorFecha(notaIds, notasDict) {
    const lista = Array.isArray(notaIds) ? [...notaIds] : [];
    let filtrada = lista;
    if (STATE.caseDate) {
      const anioCorte = Number(String(STATE.caseDate).slice(0, 4));
      if (anioCorte) {
        filtrada = lista.filter((id) => {
          const n = notasDict[id];
          if (!n) return false;
          const anioNota = obtenerAnioNota(n);
          return !anioNota || anioNota <= anioCorte;
        });
      }
    }
    return filtrada.sort((idA, idB) => {
      const a = notasDict[idA];
      const b = notasDict[idB];
      const diff = obtenerAnioNota(b) - obtenerAnioNota(a);
      if (diff !== 0) return diff;
      return String((b && b.ecli) || "").localeCompare(String((a && a.ecli) || ""));
    });
  }

  function renderJurisprudenciaItemsHtml(notaIds, notasDict) {
    const anioRef = STATE.caseDate
      ? Number(String(STATE.caseDate).slice(0, 4)) || new Date().getFullYear()
      : new Date().getFullYear();
    return (notaIds || []).map((id) => {
      const n = notasDict[id];
      if (!n) return "";
      const anioNota = obtenerAnioNota(n);
      const esAntigua = anioNota > 0 && (anioRef - anioNota) >= 3;
      return `
        <div class="jurisprudencia-card">
          <div class="jurisprudencia-meta">
            <span class="jurisprudencia-badge">Crónica ${escapeHtml(n.anio || "")}</span>
            <span class="jurisprudencia-badge">${escapeHtml(n.sala || "TS")}</span>
            ${n.resolucion ? `<span class="jurisprudencia-res">${escapeHtml(n.resolucion)}</span>` : ""}
            ${n.ecli ? `<button type="button" class="art-btn btn-copy-ecli" data-ecli="${escapeHtml(n.ecli)}" title="Copiar ECLI">${escapeHtml(n.ecli)}</button>` : ""}
          </div>
          <div class="jurisprudencia-title">${escapeHtml(n.titulo || "")}</div>
          ${n.ideaClave ? `<div class="jurisprudencia-idea">${escapeHtml(n.ideaClave)}</div>` : ""}
          ${esAntigua ? `<div class="jurisprudencia-aviso">Doctrina de ${escapeHtml(n.anio)} · comprobar posibles reformas posteriores.</div>` : ""}
          ${n.archivo ? `
            <details class="jurisprudencia-full" data-archivo="${escapeHtml(n.archivo)}">
              <summary>Ver reseña completa</summary>
              <div class="jurisprudencia-full-body">Cargando reseña...</div>
            </details>
          ` : ""}
        </div>
      `;
    }).join("");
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
  // Sistema de Fechas, Vigencias y Máquina del Tiempo
  // -------------------------------------------------------------------------

  function normalizarFechaIso(str) {
    if (!str) return "";
    const clean = str.trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(clean)) return clean;
    if (/^\d{8}$/.test(clean)) return `${clean.slice(0, 4)}-${clean.slice(4, 6)}-${clean.slice(6, 8)}`;
    return "";
  }

  function formatearFechaHumana(iso) {
    const norm = normalizarFechaIso(iso);
    if (!norm) return "";
    const [y, m, d] = norm.split("-");
    return `${d}/${m}/${y}`;
  }

  function formatearFechaHoraComprobacion(isoTimestamp, fallbackDateIso = "") {
    if (isoTimestamp && isoTimestamp.includes("T")) {
      const dt = new Date(isoTimestamp);
      if (!Number.isNaN(dt.getTime())) {
        const d = String(dt.getDate()).padStart(2, "0");
        const m = String(dt.getMonth() + 1).padStart(2, "0");
        const y = dt.getFullYear();
        const hh = String(dt.getHours()).padStart(2, "0");
        const mm = String(dt.getMinutes()).padStart(2, "0");
        return `${d}/${m}/${y} ${hh}:${mm}`;
      }
    }
    return formatearFechaHumana(fallbackDateIso);
  }

  function hoyIsoLocal() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function obtenerFechaBajaNorma(meta) {
    if (!meta) return "";
    return normalizarFechaIso(
      meta.fechaDerogacion || meta.fechaAnulacion || meta.fechaVigenciaAgotada || ""
    );
  }

  function esNormaBaja(meta) {
    if (!meta) return false;
    return (
      meta.estatusDerogacion === "S"
      || meta.estatusAnulacion === "S"
      || meta.vigenciaAgotada === "S"
    );
  }

  function parsearHistorialBloques(cuerpoHist, fechaPubNormaIso, limiteSuperiorActual) {
    if (!cuerpoHist) return [];
    const bloques = cuerpoHist.split(/\n(?=### Anterior \()/);
    const parsed = [];

    for (const bloque of bloques) {
      const lines = bloque.trim().split(/\r?\n/);
      const header = lines[0] || "";
      const body = lines.slice(1).join("\n").trim();

      const mHasta = header.match(/vigente hasta el (\d{4}-\d{2}-\d{2})/i)
        || header.match(/modificada aprox\. el (\d{4}-\d{2}-\d{2})/i);
      const mDesde = header.match(/en vigor desde (\d{4}-\d{2}-\d{2})/i);
      const mRef = header.match(/redacción\s+(BOE-[A-Z]-\d{4}-\d+)/i);

      const hasta = mHasta ? mHasta[1] : limiteSuperiorActual;
      const desde = mDesde ? mDesde[1] : (fechaPubNormaIso || "");

      let tituloFormateado = "Redacción anterior";
      if (desde && hasta && hasta !== "9999-12-31") {
        tituloFormateado = `Vigente desde ${formatearFechaHumana(desde)} hasta ${formatearFechaHumana(hasta)}`;
      } else if (hasta && hasta !== "9999-12-31") {
        tituloFormateado = `Vigente hasta ${formatearFechaHumana(hasta)}`;
      } else if (desde) {
        tituloFormateado = `En vigor desde ${formatearFechaHumana(desde)}`;
      }
      if (mRef) {
        tituloFormateado += ` (${mRef[1]})`;
      }

      parsed.push({
        headerOriginal: header,
        tituloFormateado,
        body,
        desde: desde || "0000-01-01",
        hasta,
      });
    }
    return parsed;
  }

  function formatearHistorialParaRender(listaVersiones) {
    if (!listaVersiones.length) return "";
    return listaVersiones
      .map((v) => `### ${v.tituloFormateado}\n\n${v.body}`)
      .join("\n\n---\n\n");
  }

  function resolverVersionPorFecha(
    rawMd,
    caseDate,
    fechaPubNormaIso = "",
    fechaBajaNormaIso = "",
    fechaVigenciaInicioNormaIso = "",
    fechaFuturoArticuloIso = ""
  ) {
    const [vigenteHoyRaw, historialRaw] = rawMd.split("<!-- HISTORIAL_BOE -->");
    const vigenteHoy = (vigenteHoyRaw || "").trim();
    const cuerpoHist = historialRaw
      ? historialRaw.replace(/^[\s\S]*?## 📜 Historial de redacciones anteriores/, "").trim()
      : "";

    const limiteSuperiorActual = fechaBajaNormaIso || "9999-12-31";
    const parsedHist = parsearHistorialBloques(cuerpoHist, fechaPubNormaIso, limiteSuperiorActual);

    // 1. Vista por defecto (fecha actual, sin Máquina del Tiempo)
    if (!caseDate) {
      const esDerogadoHoy = Boolean(fechaBajaNormaIso && fechaBajaNormaIso <= hoyIsoLocal())
        || /\((?:derogad|suprimid|sin contenido|anulad)/i.test(vigenteHoy);

      const ultimaModDesde = parsedHist.length && parsedHist[0].hasta !== "9999-12-31"
        ? parsedHist[0].hasta
        : (fechaVigenciaInicioNormaIso || fechaPubNormaIso || "");

      let reformaPendienteIso = "";
      if (fechaFuturoArticuloIso && fechaFuturoArticuloIso > hoyIsoLocal()) {
        reformaPendienteIso = fechaFuturoArticuloIso;
      }

      return {
        vigenteMd: vigenteHoy,
        historialPrevioMd: formatearHistorialParaRender(parsedHist),
        esDerogado: esDerogadoHoy,
        fechaBajaArtIso: esDerogadoHoy
          ? (fechaBajaNormaIso || (parsedHist[0]?.hasta !== "9999-12-31" ? parsedHist[0]?.hasta : ""))
          : "",
        vigenteDesdeIso: ultimaModDesde,
        reformaPendienteIso,
        etiquetaVigencia: "",
        noExistiaEnFecha: false,
      };
    }

    // 2. Modo Máquina del Tiempo (caseDate seleccionada)
    const fechaNacimientoNorma = fechaVigenciaInicioNormaIso || fechaPubNormaIso;
    if (fechaNacimientoNorma && caseDate < fechaNacimientoNorma) {
      return {
        vigenteMd: "",
        historialPrevioMd: "",
        esDerogado: true,
        fechaBajaArtIso: "",
        vigenteDesdeIso: "",
        reformaPendienteIso: "",
        etiquetaVigencia: `Aún no en vigor en ${formatearFechaHumana(caseDate)} (entrada en vigor: ${formatearFechaHumana(fechaNacimientoNorma)})`,
        noExistiaEnFecha: true,
      };
    }

    if (!parsedHist.length) {
      const yaDerogadoEnFecha = Boolean(fechaBajaNormaIso && fechaBajaNormaIso <= caseDate)
        || /\((?:derogad|suprimid|sin contenido|anulad)/i.test(vigenteHoy);

      const rangoTxt = yaDerogadoEnFecha
        ? (fechaBajaNormaIso ? `Derogado desde ${formatearFechaHumana(fechaBajaNormaIso)}` : "Derogado")
        : (fechaBajaNormaIso
          ? `Vigente desde ${formatearFechaHumana(fechaNacimientoNorma || fechaPubNormaIso)} hasta ${formatearFechaHumana(fechaBajaNormaIso)}`
          : `Vigente desde ${formatearFechaHumana(fechaNacimientoNorma || fechaPubNormaIso)} (redacción originaria)`);

      return {
        vigenteMd: vigenteHoy,
        historialPrevioMd: "",
        esDerogado: yaDerogadoEnFecha,
        fechaBajaArtIso: yaDerogadoEnFecha ? fechaBajaNormaIso : "",
        vigenteDesdeIso: fechaNacimientoNorma || fechaPubNormaIso,
        reformaPendienteIso: "",
        etiquetaVigencia: rangoTxt,
        noExistiaEnFecha: false,
      };
    }

    const inicioVigenteHoy = parsedHist[0].hasta !== "9999-12-31"
      ? parsedHist[0].hasta
      : (fechaNacimientoNorma || "0000-01-01");

    const versiones = [
      {
        tituloFormateado: "Redacción actual",
        body: vigenteHoy,
        desde: inicioVigenteHoy,
        hasta: limiteSuperiorActual,
      },
      ...parsedHist,
    ];

    let idxSeleccionada = versiones.findIndex((v) => v.desde <= caseDate && caseDate < v.hasta);

    if (idxSeleccionada === -1) {
      const masAntigua = versiones[versiones.length - 1];
      if (caseDate < masAntigua.desde) {
        return {
          vigenteMd: "",
          historialPrevioMd: "",
          esDerogado: true,
          fechaBajaArtIso: "",
          vigenteDesdeIso: "",
          reformaPendienteIso: "",
          etiquetaVigencia: `Precepto no vigente en ${formatearFechaHumana(caseDate)} (introducido el ${formatearFechaHumana(masAntigua.desde)})`,
          noExistiaEnFecha: true,
        };
      }
      idxSeleccionada = 0;
    }

    const elegida = versiones[idxSeleccionada];
    const anterioresAElegida = versiones.slice(idxSeleccionada + 1);
    const esDerogadoEnEsaVersion = Boolean(fechaBajaNormaIso && fechaBajaNormaIso <= caseDate)
      || /\((?:derogad|suprimid|sin contenido|anulad)/i.test(elegida.body);

    let infoRango = "";
    if (esDerogadoEnEsaVersion) {
      const fDerArt = elegida.desde !== "0000-01-01" ? elegida.desde : fechaBajaNormaIso;
      infoRango = fDerArt ? `Derogado desde ${formatearFechaHumana(fDerArt)}` : "Derogado";
    } else if (elegida.hasta === "9999-12-31") {
      infoRango = elegida.desde !== "0000-01-01"
        ? `Vigente en ${formatearFechaHumana(caseDate)} (desde ${formatearFechaHumana(elegida.desde)})`
        : `Vigente en ${formatearFechaHumana(caseDate)}`;
    } else {
      infoRango = elegida.desde !== "0000-01-01"
        ? `Vigente entre ${formatearFechaHumana(elegida.desde)} y ${formatearFechaHumana(elegida.hasta)}`
        : `Vigente hasta ${formatearFechaHumana(elegida.hasta)}`;
    }

    return {
      vigenteMd: elegida.body,
      historialPrevioMd: formatearHistorialParaRender(anterioresAElegida),
      esDerogado: esDerogadoEnEsaVersion,
      fechaBajaArtIso: esDerogadoEnEsaVersion ? (fechaBajaNormaIso || elegida.desde) : "",
      vigenteDesdeIso: elegida.desde !== "0000-01-01" ? elegida.desde : "",
      reformaPendienteIso: "",
      etiquetaVigencia: infoRango,
      noExistiaEnFecha: false,
    };
  }

  // -------------------------------------------------------------------------
  // Gestión SEO Dinámica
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
  // Agrupación inteligente de artículos en Bloques / Títulos (con Libro y rango)
  // -------------------------------------------------------------------------

  function resumirRangoArticulos(articulos) {
    if (!articulos || !articulos.length) return "";
    const numerados = articulos.filter((a) => /^art-\d/i.test(a.id || ""));
    if (numerados.length === 1) {
      const n = numerados[0].id.replace(/^art-/i, "").replace(/-/g, " ");
      return `Art. ${n}`;
    }
    if (numerados.length > 1) {
      const primero = numerados[0].id.replace(/^art-/i, "").replace(/-/g, " ");
      const ultimo = numerados[numerados.length - 1].id.replace(/^art-/i, "").replace(/-/g, " ");
      return primero === ultimo
        ? `Art. ${primero} (${articulos.length})`
        : `Arts. ${primero} a ${ultimo} · ${articulos.length} arts.`;
    }
    return `${articulos.length} precepto${articulos.length === 1 ? "" : "s"}`;
  }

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
          libro: (tieneTitulos && tieneLibros && art.libro && art.libro !== etiqueta) ? art.libro : "",
          articulos: [],
        };
        mapa.set(etiqueta, bloque);
        grupos.push(bloque);
      }
      const b = mapa.get(etiqueta);
      if (!b.libro && tieneTitulos && tieneLibros && art.libro && art.libro !== etiqueta) {
        b.libro = art.libro;
      }
      b.articulos.push(art);
    }

    for (const b of grupos) {
      b.rangoTexto = resumirRangoArticulos(b.articulos);
    }

    return grupos;
  }

  // -------------------------------------------------------------------------
  // Parser ligero de Markdown + subrayado de búsqueda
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

  function renderInlineMd(texto) {
    let html = escapeHtml(texto || "");
    html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/(^|[\s(])\*([^*\n]+)\*(?=$|[\s).,;:])/g, "$1<em>$2</em>");
    return html;
  }

  function renderJurisprudenciaMarkdown(md) {
    const lines = String(md || "").split(/\r?\n/);
    const out = [];
    let inList = false;

    const flushList = () => {
      if (inList) {
        out.push("</ul>");
        inList = false;
      }
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) {
        flushList();
        continue;
      }
      if (i === 0 && line.startsWith("# ")) continue;

      if (line.startsWith("- ")) {
        if (!inList) {
          out.push("<ul>");
          inList = true;
        }
        out.push(`<li>${renderInlineMd(line.slice(2))}</li>`);
        continue;
      } else {
        flushList();
      }

      if (line.startsWith("### ")) {
        out.push(`<h4>${renderInlineMd(line.slice(4))}</h4>`);
      } else if (line.startsWith("## ")) {
        out.push(`<h3>${renderInlineMd(line.slice(3))}</h3>`);
      } else if (line.startsWith("> ")) {
        out.push(`<blockquote>${renderInlineMd(line.slice(2))}</blockquote>`);
      } else if (line === "---") {
        out.push("<hr>");
      } else {
        out.push(`<p>${renderInlineMd(line)}</p>`);
      }
    }

    flushList();
    return out.join("\n");
  }

  function limpiarTextoPlanoParaCita(rawMd) {
    return (rawMd || "")
      .replace(/^#[^\n]*\n+/, "")
      .replace(/^\|\s*[-:|\s]+\|\s*$/gm, "")
      .replace(/\|/g, " · ")
      .replace(/^[-*]\s+/gm, "• ")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  // -------------------------------------------------------------------------
  // Enrutador y filtros de ámbito/fecha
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
    if (parts[0] === "l" && parts[1] && /^BOE-[A-Z]-\d{4}-\d+$/i.test(parts[1])) {
      return {
        view: "norma",
        idBoe: parts[1].toUpperCase(),
        subVista: (parts[2] || "").toLowerCase(),
        targetArt: artParam ? normalizeArtSlug(artParam) : null,
        highlightQuery: qParam,
      };
    }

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
    window.scrollTo({ top: 0, behavior: "instant" });
    renderCurrentRoute();
  }

  function cumpleFiltroAmbito(metaNorma) {
    if (!metaNorma || STATE.ambitoFilter === "all") return true;
    const amb = (metaNorma.ambito || "").toLowerCase();
    if (STATE.ambitoFilter === "estatal") return amb.includes("estatal");
    if (STATE.ambitoFilter === "autonomico") return amb.includes("auton");
    if (STATE.ambitoFilter === "europeo") return amb.includes("europ");
    return true;
  }

  function cumpleFiltroFechaNorma(metaNorma) {
    if (!metaNorma || !STATE.caseDate) return true;
    const fPub = normalizarFechaIso(metaNorma.fechaPublicacion);
    if (fPub && STATE.caseDate < fPub) return false;
    return true;
  }

  function construirEtiquetaEstadoNorma(meta) {
    const derogada = esNormaBaja(meta);
    const fBaja = obtenerFechaBajaNorma(meta);
    const fVigGlobal = normalizarFechaIso(meta.fechaVigencia || "");
    const hoy = hoyIsoLocal();

    if (STATE.caseDate) {
      if (derogada && fBaja && fBaja <= STATE.caseDate) {
        return { texto: `Derogada desde ${formatearFechaHumana(fBaja)}`, clase: "derogada" };
      }
      if (derogada && fBaja && STATE.caseDate < fBaja) {
        return { texto: `Vigente hasta ${formatearFechaHumana(fBaja)}`, clase: "vigente" };
      }
      if (fVigGlobal && STATE.caseDate < fVigGlobal) {
        return { texto: `Vacatio legis (en vigor el ${formatearFechaHumana(fVigGlobal)})`, clase: "vacatio" };
      }
      return { texto: `Vigente en ${formatearFechaHumana(STATE.caseDate)}`, clase: "vigente" };
    }

    if (derogada) {
      return {
        texto: fBaja ? `Derogada (${formatearFechaHumana(fBaja)})` : "Derogada",
        clase: "derogada",
      };
    }

    if (fVigGlobal && fVigGlobal > hoy) {
      return {
        texto: `Vacatio legis (en vigor el ${formatearFechaHumana(fVigGlobal)})`,
        clase: "vacatio",
      };
    }

    return { texto: "Vigente actualmente", clase: "vigente" };
  }

  // -------------------------------------------------------------------------
  // Vista 1: Portada
  // -------------------------------------------------------------------------

  async function renderHome(token) {
    const cat = await ensureCatalogo();
    if (token !== STATE.renderToken) return;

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
        <strong>${total}</strong> normas indexadas.<br>
        Comprobado: ${formatearFechaHoraComprobacion(cat.actualizado || "") || "pendiente"}
      </p>
    `;

    const isPwa = Boolean(window.LEX_PWA && window.LEX_PWA.isStandalone);
    const favoritasRaw = isPwa ? window.LEX_PWA.getFavorites() : [];
    const favoritas = favoritasRaw
      .map((f) => normas[f.idBoe] || {
        idBoe: f.idBoe,
        titulo: f.titulo,
        fechaActualizacionBoe: f.fechaAct,
        totalArticulos: 0,
      })
      .filter((n) => cumpleFiltroFechaNorma(n));

    let destacadas = [];
    let tituloDestacadas = "Códigos y Leyes Fundamentales";
    if (window.LEX_PERSONALIZER) {
      const res = window.LEX_PERSONALIZER.getPersonalizedLaws(normas, CODIGOS_DESTACADOS, 8);
      destacadas = res.items.filter((n) => cumpleFiltroFechaNorma(n));
      if (res.isPersonalized) {
        tituloDestacadas = "★ Relevantes para tu práctica y estudio";
      }
    } else {
      destacadas = CODIGOS_DESTACADOS
        .map((id) => normas[id])
        .filter((n) => n && cumpleFiltroFechaNorma(n));
    }

    const recientes = Object.values(normas)
      .filter((n) => !n.sinArticulado && cumpleFiltroAmbito(n) && cumpleFiltroFechaNorma(n))
      .sort((a, b) => (b.fechaActualizacionBoe || "").localeCompare(a.fechaActualizacionBoe || ""))
      .slice(0, 12);

    const history = getSearchHistory();

    const reader = document.getElementById("reader");
    reader.innerHTML = `
      <section class="norma-header">
        <h1 class="norma-title">Legislación Consolidada para Estudio y Práctica Jurídica</h1>
        <p style="margin:0 0 12px;color:var(--text-muted);font-size:0.95rem;">
          Lectura limpia por Títulos o texto íntegro deslizable, historial de versiones derogadas en cada precepto y máquina del tiempo por fecha del caso.
        </p>
        <div class="norma-toolbar">
          <span style="font-size:0.82rem;font-weight:600;color:var(--text-muted);">Ámbito de aplicación:</span>
          <button type="button" class="nav-pill scope-pill ${STATE.ambitoFilter === "all" ? "active" : ""}" data-scope="all">Todos</button>
          <button type="button" class="nav-pill scope-pill ${STATE.ambitoFilter === "estatal" ? "active" : ""}" data-scope="estatal">Estatal</button>
          <button type="button" class="nav-pill scope-pill ${STATE.ambitoFilter === "autonomico" ? "active" : ""}" data-scope="autonomico">Autonómico</button>
          <button type="button" class="nav-pill scope-pill ${STATE.ambitoFilter === "europeo" ? "active" : ""}" data-scope="europeo">Europeo</button>
        </div>
      </section>

      <div id="search-results-area">
        ${history.length ? `
          <div style="margin-bottom:20px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
            <span style="font-size:0.78rem;color:var(--text-muted);">Búsquedas recientes:</span>
            ${history.map((h) => `<button type="button" class="art-btn btn-recent-search" data-q="${escapeHtml(h)}">${escapeHtml(h)}</button>`).join("")}
          </div>
        ` : ""}
      </div>

      ${favoritas.length ? `
        <h2>★ Mis Leyes Favoritas (Disponibles Offline)</h2>
        <div class="grid-cards" style="margin-bottom:32px;">
          ${favoritas.map((n) => renderLawCard(n)).join("")}
        </div>
      ` : ""}

      ${destacadas.length ? `
        <h2>${escapeHtml(tituloDestacadas)}</h2>
        <div class="grid-cards" style="margin-bottom:32px;">
          ${destacadas.map((n) => renderLawCard(n)).join("")}
        </div>
      ` : ""}

      <h2>Últimas normas actualizadas en el BOE</h2>
      <div class="grid-cards">
        ${recientes.length
          ? recientes.map((n) => renderLawCard(n)).join("")
          : `<p style="color:var(--text-muted);">Aún no hay normas descargadas para este filtro.</p>`}
      </div>

      <footer style="margin-top:36px;padding-top:14px;border-top:1px solid var(--border);font-size:0.76rem;color:var(--text-muted);display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;">
        <span>Fuente: BOE Datos Abiertos (texto consolidado).</span>
        <span>
          Agentes y API:
          <a href="/openapi.json" target="_blank" rel="noopener noreferrer" style="color:inherit;">OpenAPI 3.1</a> ·
          <a href="/llms.txt" target="_blank" rel="noopener noreferrer" style="color:inherit;">llms.txt</a>
        </span>
      </footer>
    `;

    bindRecentSearchButtons(reader);

    reader.querySelectorAll(".scope-pill").forEach((btn) => {
      btn.onclick = () => {
        STATE.ambitoFilter = btn.dataset.scope;
        const searchInput = document.getElementById("global-search");
        if (searchInput && searchInput.value.trim()) {
          reader.querySelectorAll(".scope-pill").forEach((p) => p.classList.toggle("active", p === btn));
          handleGlobalSearch(searchInput.value);
        } else {
          renderHome(STATE.renderToken);
        }
      };
    });

    const searchInput = document.getElementById("global-search");
    if (searchInput && searchInput.value.trim()) {
      handleGlobalSearch(searchInput.value);
    }
  }

  function renderLawCard(n) {
    const estado = construirEtiquetaEstadoNorma(n);
    const isPwa = Boolean(window.LEX_PWA && window.LEX_PWA.isStandalone);
    const esFav = isPwa && window.LEX_PWA.isFavorite(n.idBoe);
    const fPub = formatearFechaHumana(n.fechaPublicacion);
    const fAct = formatearFechaHumana(n.fechaActualizacionBoe);
    return `
      <a href="/l/${n.idBoe}/title1" class="law-card" data-link>
        <div>
          <div class="norma-meta-tags">
            <span class="tag">${escapeHtml(n.idBoe)}</span>
            ${esFav ? `<span class="tag" style="background:var(--primary-soft);color:var(--primary);">★ Offline</span>` : ""}
            ${n.ambito ? `<span class="tag">${escapeHtml(n.ambito)}</span>` : ""}
            ${n.rango ? `<span class="tag">${escapeHtml(n.rango)}</span>` : ""}
            <span class="tag ${estado.clase}">${escapeHtml(estado.texto)}</span>
          </div>
          <h3>${escapeHtml(n.titulo || n.idBoe)}</h3>
        </div>
        <div style="font-size:0.8rem;color:var(--text-muted);">
          ${n.totalArticulos || 0} arts. · Pub: ${escapeHtml(fPub || "-")} · Act: ${escapeHtml(fAct || "-")}
        </div>
      </a>
    `;
  }

  // -------------------------------------------------------------------------
  // Buscador propio de la norma en el sidebar (por número de art. o término)
  // -------------------------------------------------------------------------

  function mountSidebarLawSearch({
    idBoe,
    indice,
    bloques,
    bloqueActivo,
    esCompleta,
    fechaPubIso,
    fechaBajaIso,
    fechaVigInicioIso,
    token,
  }) {
    const input = document.getElementById("sidebar-law-search-input");
    const resultsBox = document.getElementById("sidebar-law-search-results");
    if (!input || !resultsBox) return;

    const artToBloque = new Map();
    for (const b of bloques) {
      for (const a of b.articulos) {
        artToBloque.set(a.id, b);
      }
    }

    let timer = null;
    let searchSeq = 0;

    function buildHrefForArt(art, queryTerm = "") {
      const num = art.id.replace(/^art-/i, "");
      const bloque = artToBloque.get(art.id) || bloqueActivo;
      const qSuffix = queryTerm ? `&q=${encodeURIComponent(queryTerm)}` : "";
      if (esCompleta) {
        return `/l/${idBoe}/completa#art=${encodeURIComponent(num)}${qSuffix}`;
      }
      return `/l/${idBoe}/${bloque.slug}#art=${encodeURIComponent(num)}${qSuffix}`;
    }

    function jumpToArt(art, queryTerm = "") {
      const bloque = artToBloque.get(art.id) || bloqueActivo;
      const num = art.id.replace(/^art-/i, "");
      const qSuffix = queryTerm ? `&q=${encodeURIComponent(queryTerm)}` : "";
      const mismoBloque = esCompleta || bloque.slug === bloqueActivo.slug;
      if (mismoBloque && !queryTerm) {
        window.history.replaceState(null, "", `#art=${encodeURIComponent(num)}`);
        if (!focusArticle(art.id)) {
          navigate(buildHrefForArt(art, queryTerm), false);
        }
      } else {
        navigate(buildHrefForArt(art, queryTerm), false);
      }
    }

    function matchByNumberOrTitle(rawQ) {
      const qTrim = rawQ.trim();
      const qLower = qTrim.toLowerCase();
      const sinPrefijo = qLower.replace(/^(?:art(?:[íi]culo|\.?)\s*)/i, "").trim();
      const slugExacto = `art-${sinPrefijo.replace(/\s+/g, "-")}`;
      const esSoloNumero = /^\d+(?:\s+[a-z]+)?$/i.test(sinPrefijo);

      const exactos = [];
      const parciales = [];

      for (const art of indice.articulos) {
        const idLow = (art.id || "").toLowerCase();
        const titLow = (art.titulo || "").toLowerCase();
        if (idLow === slugExacto || idLow === qLower) {
          exactos.push(art);
        } else if (sinPrefijo && idLow.startsWith(slugExacto)) {
          parciales.push(art);
        } else if (!esSoloNumero && qLower.length >= 2 && titLow.includes(qLower)) {
          parciales.push(art);
        }
      }
      return { exactos, parciales, esSoloNumero };
    }

    function renderResultItems(items, queryTerm = "", statusMsg = "") {
      if (statusMsg) {
        resultsBox.innerHTML = `<div style="font-size:0.76rem;color:var(--text-muted);padding:4px 2px;">${escapeHtml(statusMsg)}</div>`;
        return;
      }
      if (!items.length) {
        resultsBox.innerHTML = `<div style="font-size:0.76rem;color:var(--text-muted);padding:4px 2px;">Sin coincidencias en esta ley.</div>`;
        return;
      }
      resultsBox.innerHTML = items.map(({ art, snippet }) => {
        const b = artToBloque.get(art.id);
        const href = buildHrefForArt(art, queryTerm);
        return `
          <a href="${href}" class="toc-link" data-link style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;line-height:1.3;">
            <div style="font-weight:600;font-size:0.8rem;${art.derogado && !STATE.caseDate ? "text-decoration:line-through;opacity:0.7;" : ""}">
              ${escapeHtml(art.titulo)}
            </div>
            ${b ? `<div style="font-size:0.71rem;color:var(--text-muted);margin-top:2px;">${escapeHtml(b.nombre.slice(0, 56))}${b.nombre.length > 56 ? "…" : ""}</div>` : ""}
            ${snippet ? `<div style="font-size:0.74rem;color:var(--text);margin-top:3px;opacity:0.9;">${snippet}</div>` : ""}
          </a>
        `;
      }).join("");
    }

    async function runSearch(rawQ) {
      const seq = ++searchSeq;
      const q = rawQ.trim();
      if (!q) {
        resultsBox.innerHTML = "";
        return;
      }

      const { exactos, parciales, esSoloNumero } = matchByNumberOrTitle(q);
      const porTitulo = [...exactos, ...parciales];

      if (esSoloNumero || q.length < 3) {
        renderResultItems(
          porTitulo.slice(0, 20).map((art) => ({ art, snippet: "" })),
          ""
        );
        return;
      }

      // Mostramos primero coincidencias rápidas por título mientras cargamos bloques
      if (porTitulo.length) {
        renderResultItems(
          porTitulo.slice(0, 12).map((art) => ({ art, snippet: "" })),
          q
        );
      } else {
        renderResultItems([], q, "Buscando en toda la ley…");
      }

      const archivosUnicos = [...new Set(indice.articulos.map((a) => a.archivo).filter(Boolean))];
      await Promise.all(archivosUnicos.map((ruta) => ensureBloqueFileLoaded(ruta)));
      if (token !== STATE.renderToken || seq !== searchSeq) return;

      const qNorm = q.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
      const vistos = new Set();
      const resultados = [];

      for (const art of porTitulo) {
        vistos.add(art.id);
        resultados.push({ art, snippet: "" });
        if (resultados.length >= 25) break;
      }

      if (resultados.length < 25) {
        for (const art of indice.articulos) {
          if (vistos.has(art.id)) continue;
          const md = await fetchArticuloFromBloque(art.archivo, art.id);
          if (!md || md === "__OFFLINE_NOT_CACHED__") continue;

          const version = resolverVersionPorFecha(
            md,
            STATE.caseDate,
            fechaPubIso,
            fechaBajaIso,
            fechaVigInicioIso
          );
          if (version.noExistiaEnFecha || version.esDerogado) continue;

          const textoNorm = (version.vigenteMd || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .toLowerCase();

          if (textoNorm.includes(qNorm)) {
            const snippet = extraerExtractoMd(md, [qNorm], fechaPubIso, fechaBajaIso, fechaVigInicioIso);
            resultados.push({ art, snippet: snippet ? snippet.slice(0, 220) : "" });
            vistos.add(art.id);
            if (resultados.length >= 25) break;
          }
        }
      }

      if (token !== STATE.renderToken || seq !== searchSeq) return;
      renderResultItems(resultados, q);
    }

    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => runSearch(input.value), 220);
    });

    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        const { exactos, parciales } = matchByNumberOrTitle(input.value);
        const primero = exactos[0] || parciales[0];
        if (primero) {
          jumpToArt(primero, "");
        } else {
          runSearch(input.value);
        }
      } else if (ev.key === "Escape") {
        input.value = "";
        resultsBox.innerHTML = "";
        input.blur();
      }
    });
  }

  // -------------------------------------------------------------------------
  // Vista 2: Visor de Norma
  // -------------------------------------------------------------------------

  async function renderNorma(route, token) {
    const { idBoe, subVista, targetArt, highlightQuery } = route;
    const reader = document.getElementById("reader");
    reader.innerHTML = `<p style="color:var(--text-muted);">Cargando ${escapeHtml(idBoe)}...</p>`;

    const cat = await ensureCatalogo().catch(() => ({ normas: {} }));
    if (token !== STATE.renderToken) return;
    const metaCatalogo = (cat.normas && cat.normas[idBoe]) || {};

    let indice;
    try {
      indice = await ensureIndiceNorma(idBoe);
    } catch {
      if (token !== STATE.renderToken) return;
      reader.innerHTML = `<div class="norma-header"><h1>Norma no disponible aún</h1><p>La disposición <strong>${escapeHtml(idBoe)}</strong> aún no se ha descargado en este repositorio o no existe.</p><a href="/" data-link>Volver al inicio</a></div>`;
      return;
    }

    if (token !== STATE.renderToken) return;
    if (!indice || !indice.articulos) {
      reader.innerHTML = `<p>Índice vacío para ${escapeHtml(idBoe)}.</p>`;
      return;
    }

    const metaCombinada = { ...metaCatalogo, ...indice };
    const fechaPubIso = normalizarFechaIso(metaCombinada.fechaPublicacion);
    const fechaVigInicioIso = normalizarFechaIso(metaCombinada.fechaVigencia);
    const fechaBajaIso = obtenerFechaBajaNorma(metaCombinada);
    const comprobadoEnTexto = formatearFechaHoraComprobacion(
      cat.actualizado || "",
      metaCombinada.actualizadoLocal || ""
    );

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

    const bloqueIdx = bloques.findIndex((b) => b.slug === bloqueActivo.slug);
    const bloqueAnterior = !esCompleta && bloqueIdx > 0 ? bloques[bloqueIdx - 1] : null;
    const bloqueSiguiente = !esCompleta && bloqueIdx >= 0 && bloqueIdx < bloques.length - 1 ? bloques[bloqueIdx + 1] : null;

    const bloqueCanonico = esCompleta
      ? (targetArt ? bloques.find((b) => b.articulos.some((a) => a.id === targetArt)) || bloques[0] : bloques[0])
      : bloqueActivo;

    if (window.LEX_PERSONALIZER) {
      window.LEX_PERSONALIZER.recordInteraction(
        idBoe,
        metaCombinada,
        targetArt ? 1.5 : 1.0,
        esCompleta ? "" : bloqueActivo.nombre
      );
    }

    const canonicalUrl = `/l/${idBoe}/${bloqueCanonico.slug}`;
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

    // Construimos el índice de Estructura agrupando por Libro cuando exista
    let ultimoLibroSidebar = "";
    const estructuraHtml = bloques.map((b) => {
      let cabeceraLibro = "";
      if (b.libro && b.libro !== ultimoLibroSidebar) {
        ultimoLibroSidebar = b.libro;
        cabeceraLibro = `<div style="font-size:0.72rem;font-weight:700;text-transform:uppercase;letter-spacing:0.03em;color:var(--primary);margin:12px 0 4px;padding:4px 6px;border-left:2px solid var(--primary);opacity:0.9;">${escapeHtml(b.libro)}</div>`;
      }
      return `
        ${cabeceraLibro}
        <a href="/l/${idBoe}/${b.slug}" class="toc-link ${!esCompleta && b.slug === bloqueActivo.slug ? "active" : ""}" data-link style="display:block;">
          <div>${escapeHtml(b.nombre)}</div>
          <div style="opacity:0.65;font-size:0.73rem;margin-top:2px;">${escapeHtml(b.rangoTexto)}</div>
        </a>
      `;
    }).join("");

    const sidebar = document.getElementById("sidebar");
    sidebar.innerHTML = `
      <div class="sidebar-section-title">Modo de lectura</div>
      <a href="/l/${idBoe}/${bloqueActivo.slug}" class="toc-link ${!esCompleta ? "active" : ""}" data-link>
        📑 Por Títulos / Bloques
      </a>
      <a href="/l/${idBoe}/completa" class="toc-link ${esCompleta ? "active" : ""}" data-link>
        📜 Ley completa deslizable (${indice.articulos.length})
      </a>

      <div class="sidebar-section-title">Buscar en esta ley</div>
      <div style="margin:6px 0 12px;">
        <input type="search" id="sidebar-law-search-input" class="filter-input" style="width:100%;box-sizing:border-box;" placeholder="Nº art. (ej. 1902) o término..." autocomplete="off">
        <div id="sidebar-law-search-results" style="margin-top:6px;max-height:280px;overflow-y:auto;display:flex;flex-direction:column;gap:4px;"></div>
      </div>

      <div class="sidebar-section-title">Estructura (${bloques.length})</div>
      ${estructuraHtml}
    `;

    mountSidebarLawSearch({
      idBoe,
      indice,
      bloques,
      bloqueActivo,
      esCompleta,
      fechaPubIso,
      fechaBajaIso,
      fechaVigInicioIso,
      token,
    });

    const estadoNorma = construirEtiquetaEstadoNorma(metaCombinada);
    const noExistiaNormaEnFecha = Boolean(STATE.caseDate && fechaPubIso && STATE.caseDate < fechaPubIso);
    const yaDerogadaEnFecha = Boolean(
      STATE.caseDate &&
      esNormaBaja(metaCombinada) &&
      fechaBajaIso &&
      fechaBajaIso <= STATE.caseDate
    );
    const normaDerogadaHoy = esNormaBaja(metaCombinada) && (!fechaBajaIso || fechaBajaIso <= hoyIsoLocal());

    const isPwa = Boolean(window.LEX_PWA && window.LEX_PWA.isStandalone);
    const isFavInitial = isPwa && window.LEX_PWA.isFavorite(idBoe);
    const fActHumana = formatearFechaHumana(indice.fechaActualizacionBoe);

    reader.innerHTML = `
      <header class="norma-header">
        <div class="norma-meta-tags">
          <span class="tag">${escapeHtml(indice.idBoe)}</span>
          ${indice.ambito ? `<span class="tag">${escapeHtml(indice.ambito)}</span>` : ""}
          ${indice.rango ? `<span class="tag">${escapeHtml(indice.rango)}</span>` : ""}
          <span class="tag ${estadoNorma.clase}">${escapeHtml(estadoNorma.texto)}</span>
          ${fechaPubIso ? `<span class="tag">Publicada: ${escapeHtml(formatearFechaHumana(fechaPubIso))}</span>` : ""}
          ${fActHumana ? `<span class="tag">Últ. actualización BOE: ${escapeHtml(fActHumana)}</span>` : ""}
          ${comprobadoEnTexto && !STATE.caseDate ? `<span class="tag">Comprobado: ${escapeHtml(comprobadoEnTexto)}</span>` : ""}
        </div>
        <h1 class="norma-title">${escapeHtml(indice.titulo)}</h1>
        ${noExistiaNormaEnFecha ? `
          <div style="padding:12px;border-radius:8px;background:var(--danger-soft);color:var(--danger);font-weight:600;margin-bottom:12px;">
            ⚠️ Esta norma se publicó el ${escapeHtml(formatearFechaHumana(fechaPubIso))}, por lo que NO existía ni era aplicable en la fecha seleccionada del caso (${escapeHtml(formatearFechaHumana(STATE.caseDate))}).
          </div>
        ` : ""}
        ${yaDerogadaEnFecha ? `
          <div style="padding:12px;border-radius:8px;background:var(--danger-soft);color:var(--danger);font-weight:600;margin-bottom:12px;">
            ⚠️ Esta norma fue derogada el ${escapeHtml(formatearFechaHumana(fechaBajaIso))}, por lo que ya NO estaba vigente en la fecha seleccionada del caso (${escapeHtml(formatearFechaHumana(STATE.caseDate))}).
          </div>
        ` : ""}
        <div class="norma-toolbar">
          <input type="search" id="in-law-filter" class="filter-input" placeholder="Filtrar en esta vista (ej. prescripción, 1902)...">
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="chk-hide-derogados"> Ocultar derogados
          </label>
          ${isPwa ? `
            <button type="button" id="btn-toggle-fav" class="nav-pill ${isFavInitial ? "active" : ""}">
              ${isFavInitial ? "★ Guardada offline" : "☆ Guardar offline"}
            </button>
          ` : ""}
          ${!esCompleta
            ? `<a href="/l/${idBoe}/completa" class="nav-pill" data-link>Ver toda la ley deslizable</a>`
            : `<a href="/l/${idBoe}/title1" class="nav-pill" data-link>Volver a vista por Títulos</a>`}
          <button type="button" id="btn-download-pdf" class="nav-pill" title="Descargar toda la ley en PDF (versión actual o fecha del caso)">📄 Descargar PDF</button>
          <a href="https://www.boe.es/buscar/act.php?id=${encodeURIComponent(idBoe)}" target="_blank" rel="noopener noreferrer" class="nav-pill" title="Abrir texto consolidado oficial en BOE.es">BOE.es ↗</a>
        </div>
      </header>

      <div id="jurisprudencia-general-container"></div>
      <div id="articles-container"></div>
      <div id="scroll-sentinel" style="height:24px;"></div>

      ${(bloqueAnterior || bloqueSiguiente) ? `
        <nav aria-label="Navegación entre títulos" style="display:flex;justify-content:space-between;gap:12px;margin:24px 0 12px;flex-wrap:wrap;">
          ${bloqueAnterior
            ? `<a href="/l/${idBoe}/${bloqueAnterior.slug}" class="nav-pill" data-link>← ${escapeHtml(bloqueAnterior.nombre.slice(0, 48))}${bloqueAnterior.nombre.length > 48 ? "…" : ""}</a>`
            : `<span></span>`}
          ${bloqueSiguiente
            ? `<a href="/l/${idBoe}/${bloqueSiguiente.slug}" class="nav-pill active" data-link>${escapeHtml(bloqueSiguiente.nombre.slice(0, 48))}${bloqueSiguiente.nombre.length > 48 ? "…" : ""} →</a>`
            : `<span></span>`}
        </nav>
      ` : ""}
    `;

    const btnFav = document.getElementById("btn-toggle-fav");
    if (btnFav && isPwa) {
      btnFav.onclick = async () => {
        const added = await window.LEX_PWA.toggleFavorite(metaCombinada);
        btnFav.textContent = added ? "★ Guardada offline" : "☆ Guardar offline";
        btnFav.classList.toggle("active", added);
        if (added && window.LEX_PERSONALIZER) {
          window.LEX_PERSONALIZER.recordInteraction(idBoe, metaCombinada, 3.0, bloqueActivo.nombre);
        }
      };
    }

    const btnPdf = document.getElementById("btn-download-pdf");
    if (btnPdf) {
      btnPdf.onclick = async () => {
        if (btnPdf.disabled) return;
        const prevText = btnPdf.textContent;
        btnPdf.disabled = true;
        try {
          const totalBloques = bloques.length;
          const rutasUnicas = [...new Set(
            bloques.flatMap((b) => (b.articulos || []).map((a) => a.archivo || `leyes/${idBoe}/${b.slug}.md`))
          )];

          // Limpiar posibles marcas previas de fallo offline para forzar descarga real
          for (const ruta of rutasUnicas) {
            if (STATE.fileCache.get(ruta) === "__OFFLINE_NOT_CACHED__") {
              STATE.fileCache.delete(ruta);
            }
          }

          // Descargar todos los bloques (cacheados o de red) en lotes de 4 con progreso
          let descargados = 0;
          const BATCH_DL = 4;
          for (let i = 0; i < rutasUnicas.length; i += BATCH_DL) {
            const lote = rutasUnicas.slice(i, i + BATCH_DL);
            btnPdf.textContent = `⏳ Descargando (${Math.min(descargados, rutasUnicas.length)}/${rutasUnicas.length})...`;
            await Promise.all(lote.map((ruta) => ensureBloqueFileLoaded(ruta)));
            descargados += lote.length;
          }

          btnPdf.textContent = "⏳ Maquetando libro PDF...";
          const bloquesData = [];
          const sumarioItems = [];
          let totalArtsPdf = 0;
          let bloquesSinDatos = 0;
          let lastJerarquiaPdf = "";

          for (let i = 0; i < totalBloques; i++) {
            const b = bloques[i];
            const artsHtml = [];
            let bloqueTuvoFallo = false;

            for (const artItem of b.articulos || []) {
              const rutaArt = artItem.archivo || `leyes/${idBoe}/${b.slug}.md`;
              const rawArtMd = await fetchArticuloFromBloque(rutaArt, artItem.id);
              if (!rawArtMd || rawArtMd === "__OFFLINE_NOT_CACHED__") {
                bloqueTuvoFallo = true;
                continue;
              }
              const fFutArt = normalizarFechaIso(artItem.proximaVigencia || "");
              const ver = resolverVersionPorFecha(
                rawArtMd,
                STATE.caseDate,
                fechaPubIso,
                fechaBajaIso,
                fechaVigInicioIso,
                fFutArt
              );
              if (STATE.caseDate && ver.noExistiaEnFecha) continue;
              const esDer = ver.noExistiaEnFecha || yaDerogadaEnFecha || ver.esDerogado || (!STATE.caseDate && (artItem.derogado || normaDerogadaHoy));

              const jerarquiaActual = [artItem.libro, artItem.tituloNorma, artItem.capitulo, artItem.seccion]
                .filter(Boolean)
                .join(" › ");
              let jerarquiaHtml = "";
              if (jerarquiaActual && jerarquiaActual !== lastJerarquiaPdf) {
                lastJerarquiaPdf = jerarquiaActual;
                jerarquiaHtml = `<div class="pdf-jerarquia">${escapeHtml(jerarquiaActual)}</div>`;
              }

              const badgePdf = esDer
                ? `<span class="pdf-badge pdf-badge-der">Derogado</span>`
                : (STATE.caseDate ? `<span class="pdf-badge">Vigente a ${escapeHtml(formatearFechaHumana(STATE.caseDate))}</span>` : "");

              artsHtml.push(
                `${jerarquiaHtml}<article class="pdf-art ${esDer ? "pdf-derogado" : ""}">` +
                `<div class="pdf-art-head"><h3 class="pdf-art-title">${escapeHtml(artItem.titulo)}</h3>${badgePdf}</div>` +
                `<div class="pdf-art-body">${renderMarkdown(ver.vigenteMd || "")}</div>` +
                `</article>`
              );
              totalArtsPdf++;
            }

            if (bloqueTuvoFallo && artsHtml.length === 0) {
              bloquesSinDatos++;
            }
            if (artsHtml.length) {
              sumarioItems.push(
                `<li><strong>${escapeHtml(b.nombre)}</strong>${b.rangoTexto ? ` <span>(${escapeHtml(b.rangoTexto)})</span>` : ""}</li>`
              );
              bloquesData.push(
                `<section class="pdf-bloque-section">${artsHtml.join("")}</section>`
              );
            }
          }

          if (totalArtsPdf === 0) {
            alert("No se pudieron descargar los artículos de esta ley (comprueba tu conexión a internet).");
            return;
          }
          if (bloquesSinDatos > 0) {
            alert(`Aviso: ${bloquesSinDatos} bloque(s) no estaban en caché ni pudieron descargarse; el PDF se generará con los bloques disponibles.`);
          }

          let sheet = document.getElementById("pdf-print-sheet");
          if (sheet) sheet.remove();
          sheet = document.createElement("section");
          sheet.id = "pdf-print-sheet";
          const fechaEtiqueta = STATE.caseDate
            ? `Edición Máquina del Tiempo (redacción vigente a ${formatearFechaHumana(STATE.caseDate)})`
            : `Edición consolidada vigente (${formatearFechaHumana(hoyIsoLocal())})`;
          sheet.innerHTML = `
            <div class="pdf-cover">
              <div class="pdf-kicker">CÓDIGO JURÍDICO · LEGISLACIÓN ESPAÑOLA CONSOLIDADA</div>
              <h1>${escapeHtml(metaCombinada.titulo || idBoe)}</h1>
              <div class="pdf-meta-grid">
                <div><strong>Identificador BOE:</strong> ${escapeHtml(idBoe)}</div>
                <div><strong>Rango / Ámbito:</strong> ${escapeHtml([metaCombinada.rango, metaCombinada.ambito].filter(Boolean).join(" · ") || "Estatal")}</div>
                <div><strong>Vigencia:</strong> ${escapeHtml(fechaEtiqueta)}</div>
                <div><strong>Contenido:</strong> ${totalArtsPdf} preceptos · ${sumarioItems.length} bloques</div>
              </div>
              <div class="pdf-source">Fuente canónica: https://bcloud.es.eu.org/l/${escapeHtml(idBoe)}/title1</div>
              ${sumarioItems.length > 1 ? `
                <div class="pdf-toc">
                  <h2>Sumario de estructura</h2>
                  <ol>${sumarioItems.join("")}</ol>
                </div>
              ` : ""}
            </div>
            <div class="pdf-book-body">
              ${bloquesData.join("")}
            </div>
          `;
          document.body.appendChild(sheet);

          const cleanup = () => {
            const s = document.getElementById("pdf-print-sheet");
            if (s) s.remove();
            window.removeEventListener("afterprint", cleanup);
          };
          window.addEventListener("afterprint", cleanup);
          window.print();
        } catch (err) {
          alert("No se pudo generar el PDF completo: " + (err && err.message ? err.message : err));
        } finally {
          btnPdf.disabled = false;
          btnPdf.textContent = prevText;
        }
      };
    }

    const container = document.getElementById("articles-container");
    const [remisionesData, notasTsData] = await Promise.all([
      ensureRemisiones(),
      ensureNotasTs(),
    ]);
    if (token !== STATE.renderToken) return;

    const remNorma = (remisionesData.normas && remisionesData.normas[idBoe]) || {};
    const notasNorma = (notasTsData.normas && notasTsData.normas[idBoe]) || {};
    const notasDict = notasTsData.notas || {};

    const genContainer = document.getElementById("jurisprudencia-general-container");
    const notasGeneralesFiltradas = filtrarNotasPorFecha(notasNorma.generales, notasDict);
    if (genContainer && notasGeneralesFiltradas.length) {
      genContainer.innerHTML = `
        <details class="jurisprudencia-details jurisprudencia-general">
          <summary>⚖️ Jurisprudencia TS sobre esta norma (${notasGeneralesFiltradas.length})</summary>
          <div class="jurisprudencia-list">
            ${renderJurisprudenciaItemsHtml(notasGeneralesFiltradas, notasDict)}
          </div>
        </details>
      `;
    }
    const initialTerms = highlightQuery ? highlightQuery.split(/\s+/).filter((w) => w.length >= 3) : [];

    let renderedCount = 0;
    const BATCH_SIZE = esCompleta ? 45 : articulosVista.length;
    let lastJerarquia = "";

    async function renderNextBatch(minTargetIndex = 0) {
      if (token !== STATE.renderToken) return;
      const targetEnd = Math.min(
        articulosVista.length,
        Math.max(renderedCount + BATCH_SIZE, minTargetIndex + 15)
      );
      if (renderedCount >= targetEnd) return;

      const slice = articulosVista.slice(renderedCount, targetEnd);
      const texts = await Promise.all(
        slice.map((art) => fetchArticuloFromBloque(art.archivo, art.id))
      );
      if (token !== STATE.renderToken) return;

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
        const card = document.createElement("article");
        card.className = `articulo-card ${art.derogado ? "derogado" : ""}`;
        card.id = art.id;
        card.dataset.titulo = art.titulo;

        if (!rawMd || rawMd === "__OFFLINE_NOT_CACHED__") {
          card.dataset.rawVigente = "";
          card.innerHTML = `
            <div class="articulo-head">
              <h2 class="articulo-titulo">${escapeHtml(art.titulo)}</h2>
            </div>
            <div class="articulo-body" style="font-family:var(--font-sans);font-size:0.9rem;color:var(--text-muted);">
              📴 <strong>No disponible sin conexión.</strong> Esta norma no está guardada en tus favoritas offline.
            </div>
          `;
          frag.appendChild(card);
          return;
        }

        const fechaFuturoArt = normalizarFechaIso(art.proximaVigencia || "");
        const versionResuelta = resolverVersionPorFecha(
          rawMd,
          STATE.caseDate,
          fechaPubIso,
          fechaBajaIso,
          fechaVigInicioIso,
          fechaFuturoArt
        );
        const citasArt = (remNorma.articulos && remNorma.articulos[art.id]) || [];

        const esDerogadoEnVista = versionResuelta.noExistiaEnFecha
          || yaDerogadaEnFecha
          || versionResuelta.esDerogado
          || (!STATE.caseDate && (art.derogado || normaDerogadaHoy));

        card.className = `articulo-card ${esDerogadoEnVista ? "derogado" : ""}`;
        card.dataset.rawVigente = esDerogadoEnVista ? "" : (versionResuelta.vigenteMd || "");

        let badgesHtml = "";
        if (STATE.caseDate) {
          if (versionResuelta.noExistiaEnFecha) {
            badgesHtml += `<span class="tag derogada">${escapeHtml(versionResuelta.etiquetaVigencia)}</span>`;
          } else if (esDerogadoEnVista) {
            const txtDer = versionResuelta.fechaBajaArtIso
              ? `Derogado desde ${formatearFechaHumana(versionResuelta.fechaBajaArtIso)}`
              : "Derogado";
            badgesHtml += `<span class="tag derogada">${escapeHtml(txtDer)}</span>`;
          } else {
            badgesHtml += `<span class="tag vigente">${escapeHtml(versionResuelta.etiquetaVigencia)}</span>`;
          }
        } else {
          if (esDerogadoEnVista) {
            const txtDer = versionResuelta.fechaBajaArtIso
              ? `Derogado (${formatearFechaHumana(versionResuelta.fechaBajaArtIso)})`
              : "Derogado";
            badgesHtml += `<span class="tag derogada">${escapeHtml(txtDer)}</span>`;
          } else {
            const txtComp = comprobadoEnTexto ? ` · Comprobado el ${comprobadoEnTexto}` : "";
            badgesHtml += `<span class="tag vigente">Vigente${escapeHtml(txtComp)}</span>`;
            if (versionResuelta.reformaPendienteIso) {
              badgesHtml += `<span class="tag vacatio">Modificado · En vigor desde ${escapeHtml(formatearFechaHumana(versionResuelta.reformaPendienteIso))}</span>`;
            }
          }
        }

        const cuerpoHtml = esDerogadoEnVista
          ? ""
          : `<div class="articulo-body">${renderMarkdown(versionResuelta.vigenteMd, initialTerms)}</div>`;

        const notasArtIds = filtrarNotasPorFecha(
          notasNorma.articulos && notasNorma.articulos[art.id],
          notasDict
        );

        card.innerHTML = `
          <div class="articulo-head">
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;">
              <h2 class="articulo-titulo" style="margin:0;">${escapeHtml(art.titulo)}</h2>
              ${badgesHtml}
            </div>
            <div class="articulo-actions">
              ${citasArt.length ? `<button class="art-btn has-data btn-concordancias" data-art="${art.id}">Concordancias (${citasArt.length})</button>` : ""}
              ${!esDerogadoEnVista ? `<button class="art-btn btn-copy-cita" data-art="${art.id}" title="Copiar texto limpio con cita forense para escrito">Citar</button>` : ""}
              <button class="art-btn btn-copy-link" data-art="${art.id}" title="Copiar enlace directo a este artículo">Enlace</button>
            </div>
          </div>
          ${cuerpoHtml}
          ${versionResuelta.historialPrevioMd ? `
            <details class="historial-details">
              <summary>📜 Ver redacciones anteriores ${STATE.caseDate ? `(anteriores a ${escapeHtml(formatearFechaHumana(STATE.caseDate))})` : "(Historial de vigencias)"}</summary>
              <div class="historial-content">${renderMarkdown(versionResuelta.historialPrevioMd)}</div>
            </details>
          ` : ""}
          ${notasArtIds.length ? `
            <details class="jurisprudencia-details">
              <summary>⚖️ Jurisprudencia TS (${notasArtIds.length})</summary>
              <div class="jurisprudencia-list">
                ${renderJurisprudenciaItemsHtml(notasArtIds, notasDict)}
              </div>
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
    if (token !== STATE.renderToken) return;

    if (targetArt) {
      focusArticle(targetArt);
    }

    if (esCompleta && renderedCount < articulosVista.length) {
      const sentinel = document.getElementById("scroll-sentinel");
      STATE.activeObserver = new IntersectionObserver(async (entries) => {
        if (token !== STATE.renderToken) return;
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
        if (token !== STATE.renderToken) return;
      }
      container.querySelectorAll(".articulo-card").forEach((card) => {
        const isDer = card.classList.contains("derogado");
        const rawVig = card.dataset.rawVigente || "";
        const histText = card.querySelector(".historial-content")?.textContent || "";
        const text = (card.dataset.titulo + " " + rawVig + " " + histText).toLowerCase();
        const visible = (!hideDer || !isDer) && (!q || text.includes(q));
        card.style.display = visible ? "" : "none";
        const bodyEl = card.querySelector(".articulo-body");
        if (visible && bodyEl && rawVig) {
          bodyEl.innerHTML = renderMarkdown(rawVig, q ? [q] : initialTerms);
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
        const cuerpoLimpio = limpiarTextoPlanoParaCita(card.dataset.rawVigente);
        const notaFecha = STATE.caseDate ? ` [Redacción vigente a ${formatearFechaHumana(STATE.caseDate)}]` : "";
        const textoCita = `${card.dataset.titulo} — ${indice.titulo} (${idBoe})${notaFecha}:\n\n«${cuerpoLimpio}»`;
        navigator.clipboard.writeText(textoCita);
        if (window.LEX_PERSONALIZER) {
          window.LEX_PERSONALIZER.recordInteraction(idBoe, metaCombinada, 2.0, bloqueActivo.nombre);
        }
        btnCopy.textContent = "Copiado ✓";
        setTimeout(() => { btnCopy.textContent = "Citar"; }, 1600);
        return;
      }

      const btnLink = ev.target.closest(".btn-copy-link");
      if (btnLink) {
        const artId = btnLink.dataset.art;
        const numLimpio = artId.replace(/^art-/, "");
        const bloqueDelArt = bloques.find((b) => b.articulos.some((a) => a.id === artId)) || bloqueActivo;
        const urlCompartir = `${window.location.origin}/l/${idBoe}/${bloqueDelArt.slug}#art=${numLimpio}`;
        navigator.clipboard.writeText(urlCompartir);
        btnLink.textContent = "URL copiada ✓";
        setTimeout(() => { btnLink.textContent = "Enlace"; }, 1600);
        return;
      }

      const btnConc = ev.target.closest(".btn-concordancias");
      if (btnConc) {
        openConcordanciasDrawer(idBoe, btnConc.dataset.art, remNorma);
      }
    });

    const handleJurisEvents = (rootEl) => {
      if (!rootEl) return;
      rootEl.addEventListener("click", (ev) => {
        const btnEcli = ev.target.closest(".btn-copy-ecli");
        if (!btnEcli) return;
        const ecli = btnEcli.dataset.ecli || "";
        if (!ecli) return;
        navigator.clipboard.writeText(ecli);
        btnEcli.textContent = "ECLI copiado ✓";
        setTimeout(() => { btnEcli.textContent = ecli; }, 1600);
      });

      rootEl.addEventListener("toggle", async (ev) => {
        const det = ev.target;
        if (!det.classList || !det.classList.contains("jurisprudencia-full") || !det.open) return;
        if (det.dataset.loaded === "1") return;
        const archivo = det.dataset.archivo;
        const bodyEl = det.querySelector(".jurisprudencia-full-body");
        if (!archivo || !bodyEl) return;

        const md = await ensureBloqueFileLoaded(archivo);
        if (!md || md === "__OFFLINE_NOT_CACHED__") {
          bodyEl.textContent = "No se pudo cargar la reseña completa.";
          return;
        }
        const sinTitulo = md.replace(/^#\s+.*\n+/, "");
        bodyEl.innerHTML = renderJurisprudenciaMarkdown(sinTitulo);
        det.dataset.loaded = "1";
      }, true);
    };

    handleJurisEvents(container);
    handleJurisEvents(genContainer);
  }

  function focusArticle(artSlug) {
    document.querySelectorAll(".articulo-card.focused").forEach((el) => el.classList.remove("focused"));
    const el = document.getElementById(artSlug);
    if (el) {
      el.classList.add("focused");
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      return true;
    }
    return false;
  }

  async function openConcordanciasDrawer(idBoe, artSlug, remNorma) {
    const drawer = document.getElementById("drawer");
    const cat = await ensureCatalogo();
    const normas = cat.normas || {};
    const citas = (remNorma.articulos && remNorma.articulos[artSlug]) || [];
    const salientes = remNorma.citasSalientes || [];
    const citadaPor = remNorma.citadaPor || [];

    drawer.hidden = false;
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <strong>Concordancias (${escapeHtml(artSlug)})</strong>
        <button id="btn-close-drawer" class="icon-btn" aria-label="Cerrar concordancias">✕</button>
      </div>

      <div class="sidebar-section-title">Preceptos citados en este artículo (${citas.length})</div>
      ${citas.length ? citas.map((c) => {
        const destMeta = normas[c.idBoe];
        const num = c.articulo.replace(/^art-/, "");
        const href = c.idBoe === idBoe ? `#art=${num}` : `/l/${c.idBoe}/title1#art=${num}`;
        return `
          <a href="${href}" class="toc-link" ${c.idBoe !== idBoe ? "data-link" : ""}>
            <strong>${escapeHtml(c.texto)}</strong><br>
            <span style="font-size:0.76rem;color:var(--text-muted);">${escapeHtml(destMeta ? destMeta.titulo : c.idBoe)}</span>
          </a>
        `;
      }).join("") : `<p style="font-size:0.84rem;color:var(--text-muted);">Sin remisiones directas detectadas.</p>`}

      ${salientes.length ? `
        <div class="sidebar-section-title" style="margin-top:20px;">Normas modificadas o citadas por esta ley (${salientes.length})</div>
        ${salientes.slice(0, 20).map((ref) => {
          const refMeta = normas[ref.idBoe];
          return `
            <a href="/l/${ref.idBoe}/title1" class="toc-link" data-link>
              <span class="tag">${escapeHtml(ref.relacion)}</span> ${escapeHtml(ref.idBoe)}<br>
              <span style="font-size:0.76rem;color:var(--text-muted);">${escapeHtml(refMeta ? refMeta.titulo : "")}</span>
            </a>
          `;
        }).join("")}
      ` : ""}

      <div class="sidebar-section-title" style="margin-top:20px;">Normas que modifican o citan esta ley (${citadaPor.length})</div>
      ${citadaPor.length ? citadaPor.slice(0, 20).map((ref) => {
        const refMeta = normas[ref.idBoe];
        return `
          <a href="/l/${ref.idBoe}/title1" class="toc-link" data-link>
            <span class="tag">${escapeHtml(ref.relacion)}</span> ${escapeHtml(ref.idBoe)}<br>
            <span style="font-size:0.76rem;color:var(--text-muted);">${escapeHtml(refMeta ? refMeta.titulo : "")}</span>
          </a>
        `;
      }).join("") : `<p style="font-size:0.84rem;color:var(--text-muted);">Sin referencias posteriores registradas aún.</p>`}
    `;

    document.getElementById("btn-close-drawer").onclick = () => { drawer.hidden = true; };
  }

  // -------------------------------------------------------------------------
  // Vista 3: Novedades (30 días) y Tablón de Cambios Normativos
  // -------------------------------------------------------------------------

  async function renderNovedades(token) {
    const nov = await ensureNovedades();
    if (token !== STATE.renderToken) return;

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
        <p style="margin:0;color:var(--text-muted);">Periodo: ${escapeHtml(formatearFechaHumana(nov.desde))} a ${escapeHtml(formatearFechaHumana(nov.hasta))} (${items.length} alertas)</p>
      </header>
      ${items.length ? items.map((it) => `
        <article class="articulo-card">
          <div class="norma-meta-tags">
            <span class="tag">${escapeHtml(formatearFechaHumana(it.fecha))}</span>
            <span class="tag ${it.tipo === "derogacion" ? "derogada" : "vigente"}">${escapeHtml(it.tipo.replace(/_/g, " "))}</span>
            <span class="tag">${escapeHtml(it.idBoe)}</span>
            ${it.ambito ? `<span class="tag">${escapeHtml(it.ambito)}</span>` : ""}
          </div>
          <h3 style="margin:6px 0;"><a href="/l/${it.idBoe}/title1" data-link style="color:var(--primary);text-decoration:none;">${escapeHtml(it.titulo)}</a></h3>
          ${it.cambios && it.cambios.length ? `
            <ul style="font-size:0.86rem;color:var(--text-muted);margin:8px 0 0;">
              ${it.cambios.map((c) => `<li><a href="/l/${it.idBoe}/title1#art=${c.slug.replace(/^art-/, "")}" data-link>${escapeHtml(c.titulo)}</a>: ${escapeHtml(c.nota || "")}</li>`).join("")}
            </ul>
          ` : ""}
        </article>
      `).join("") : `<p>Sin novedades registradas en los últimos 30 días.</p>`}
    `;
  }

  async function renderTablon(token) {
    const tab = await ensureTablon();
    if (token !== STATE.renderToken) return;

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
            <span class="tag">${escapeHtml(formatearFechaHumana(e.fecha))}</span>
            <span class="tag ${e.estado === "Derogada" ? "derogada" : "vigente"}">${escapeHtml(e.estado)}</span>
            <span class="tag">${escapeHtml(e.idBoe)}</span>
            ${e.ambito ? `<span class="tag">${escapeHtml(e.ambito)}</span>` : ""}
            ${e.rango ? `<span class="tag">${escapeHtml(e.rango)}</span>` : ""}
          </div>
          <h3 style="margin:6px 0;"><a href="/l/${e.idBoe}/title1" data-link style="color:var(--primary);text-decoration:none;">${escapeHtml(e.titulo)}</a></h3>
        </article>
      `).join("") : `<p>El tablón aún no contiene entradas.</p>`}
    `;
  }

  // -------------------------------------------------------------------------
  // Buscador híbrido: Fuzzy Levenshtein + Shards + Filtro Ámbito/Fecha + Snippets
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

  async function queryShardIndex(query, normasMap) {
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
        const metaNorma = normasMap[ref[0]];
        if (!metaNorma || !cumpleFiltroAmbito(metaNorma) || !cumpleFiltroFechaNorma(metaNorma)) {
          continue;
        }
        const key = `${ref[0]}::${ref[2]}`;
        if (seenInTerm.has(key)) continue;
        seenInTerm.add(key);
        const entry = scored.get(key) || { ref, score: 0 };
        entry.score += termIdx === 0 ? 2 : 1;
        entry.score += ((metaNorma.relevancia || 2) - 2) * 0.35;
        if ((metaNorma.ambito || "").toLowerCase().includes("estatal")) {
          entry.score += 0.5;
        }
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

  function extraerExtractoMd(rawMd, terms, fechaPubIso = "", fechaBajaIso = "", fechaVigInicioIso = "") {
    if (!rawMd || rawMd === "__OFFLINE_NOT_CACHED__") return "";
    const versionResuelta = resolverVersionPorFecha(
      rawMd,
      STATE.caseDate,
      fechaPubIso,
      fechaBajaIso,
      fechaVigInicioIso
    );
    if (versionResuelta.noExistiaEnFecha || versionResuelta.esDerogado) return "";

    const fuente = versionResuelta.vigenteMd || rawMd.split("<!-- HISTORIAL_BOE -->")[0] || "";
    const cuerpo = fuente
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

  async function enriquecerConSnippets(refs, effectiveTerms, normasMap, containerEl, token) {
    const loteInicial = refs.slice(0, 12);
    await Promise.all(
      loteInicial.map(async ([idBoe, bloqueSlug, artSlug]) => {
        const rutaBloque = `leyes/${idBoe}/${bloqueSlug || "title1"}.md`;
        const md = await fetchArticuloFromBloque(rutaBloque, artSlug);
        if (token !== STATE.renderToken) return;
        const slot = containerEl.querySelector(`[data-snippet="${idBoe}::${artSlug}"]`);
        if (!slot) return;
        const metaNorma = normasMap[idBoe];
        const fPub = metaNorma ? normalizarFechaIso(metaNorma.fechaPublicacion) : "";
        const fBaja = metaNorma ? obtenerFechaBajaNorma(metaNorma) : "";
        const fVigIni = metaNorma ? normalizarFechaIso(metaNorma.fechaVigencia) : "";
        const extracto = extraerExtractoMd(md, effectiveTerms, fPub, fBaja, fVigIni);
        if (extracto) {
          slot.innerHTML = extracto;
        } else if (md === "__OFFLINE_NOT_CACHED__") {
          slot.textContent = "📴 Artículo no descargado offline (pulsa para abrir si tienes red).";
        } else {
          slot.textContent = STATE.caseDate
            ? "Precepto derogado o no vigente en la fecha seleccionada del caso."
            : "Precepto derogado o sin contenido vigente.";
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
      navigate("/", false);
    }

    const token = STATE.renderToken;
    const cat = await ensureCatalogo();
    if (token !== STATE.renderToken) return;

    const normasMap = cat.normas || {};
    const normas = Object.values(normasMap);
    const qLower = q.toLowerCase();
    const qNorm = normalizeSearchToken(q);

    const { refs: articleRefs, effectiveTerms, corrections } = await queryShardIndex(q, normasMap);
    if (token !== STATE.renderToken) return;

    const terminosNorma = [qLower, ...effectiveTerms];
    const lawMatches = normas
      .map((n) => {
        if (!cumpleFiltroAmbito(n) || !cumpleFiltroFechaNorma(n)) return null;
        const tit = (n.titulo || "").toLowerCase();
        const id = (n.idBoe || "").toLowerCase();
        const aliases = Array.isArray(n.alias) ? n.alias : [];

        let score = 0;

        if (aliases.some((a) => a === qLower || normalizeSearchToken(a) === qNorm)) {
          score += 120;
        } else if (qNorm.length >= 2 && aliases.some((a) => a.startsWith(qLower) || normalizeSearchToken(a).startsWith(qNorm))) {
          score += 55;
        }

        if (id === qLower) score += 100;
        else if (qLower.length >= 3 && id.includes(qLower)) score += 60;

        if (qLower.length >= 3 && tit.includes(qLower)) {
          score += 30;
        } else if (terminosNorma.some((t) => t.length >= 3 && tit.includes(t))) {
          score += 18;
        }

        if (score === 0) return null;

        score += (n.relevancia || 2) * 12;
        if ((n.ambito || "").toLowerCase().includes("estatal")) score += 6;
        if (!STATE.caseDate && esNormaBaja(n)) score -= 18;

        return { norma: n, score };
      })
      .filter(Boolean)
      .sort((a, b) => b.score - a.score)
      .slice(0, 12)
      .map((x) => x.norma);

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
              <a href="/l/${idBoe}/${bloqueSlug}#art=${encodeURIComponent(numArt)}&q=${qHighlight}" class="law-card" data-link>
                <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">
                  <strong style="color:var(--primary);">${escapeHtml(artTitulo || artSlug)}</strong>
                  <div style="display:flex;gap:6px;">
                    ${metaNorma && metaNorma.ambito ? `<span class="tag">${escapeHtml(metaNorma.ambito)}</span>` : ""}
                    <span class="tag">${escapeHtml(idBoe)}</span>
                  </div>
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
      ` : `<p style="color:var(--text-muted);margin-bottom:28px;">Sin coincidencias para los filtros seleccionados.</p>`}
    `;

    bindRecentSearchButtons(area);

    const hitsList = document.getElementById("article-hits-list");
    if (hitsList && articleRefs.length) {
      enriquecerConSnippets(articleRefs, effectiveTerms, normasMap, hitsList, token);
    }
  }

  // -------------------------------------------------------------------------
  // Enrutado y arranque UI
  // -------------------------------------------------------------------------

  function actualizarBannerFechaCaso() {
    const banner = document.getElementById("time-machine-banner");
    const btnClear = document.getElementById("btn-clear-date");
    if (!banner || !btnClear) return;

    if (STATE.caseDate) {
      banner.hidden = false;
      btnClear.hidden = false;
      banner.innerHTML = `⏱ Modo Máquina del Tiempo activo — Fecha del caso: <strong>${escapeHtml(formatearFechaHumana(STATE.caseDate))}</strong> (mostrando redacciones vigentes en esa fecha; reformas posteriores ocultas).`;
    } else {
      banner.hidden = true;
      btnClear.hidden = true;
      banner.innerHTML = "";
    }
  }

  function mountScrollTopButton() {
    if (document.getElementById("btn-scroll-top")) return;
    const btn = document.createElement("button");
    btn.id = "btn-scroll-top";
    btn.type = "button";
    btn.title = "Volver arriba";
    btn.setAttribute("aria-label", "Volver arriba");
    btn.textContent = "↑";
    Object.assign(btn.style, {
      position: "fixed",
      bottom: "52px",
      right: "16px",
      zIndex: "9980",
      width: "36px",
      height: "36px",
      borderRadius: "999px",
      border: "1px solid var(--border, #cbd5e1)",
      background: "var(--surface, #ffffff)",
      color: "var(--text, #0f172a)",
      boxShadow: "0 4px 12px rgba(0,0,0,0.16)",
      cursor: "pointer",
      fontSize: "1rem",
      fontWeight: "700",
      display: "none",
      alignItems: "center",
      justifyContent: "center",
    });

    btn.onclick = () => window.scrollTo({ top: 0, behavior: "smooth" });
    document.body.appendChild(btn);

    window.addEventListener("scroll", () => {
      btn.style.display = window.scrollY > 450 ? "inline-flex" : "none";
    }, { passive: true });
  }

  async function renderCurrentRoute() {
    const token = ++STATE.renderToken;
    if (STATE.activeObserver) {
      STATE.activeObserver.disconnect();
      STATE.activeObserver = null;
    }

    const route = parseRoute();
    STATE.lastPathname = window.location.pathname;
    document.getElementById("drawer").hidden = true;

    if (route.view === "home") await renderHome(token);
    else if (route.view === "norma") await renderNorma(route, token);
    else if (route.view === "novedades") await renderNovedades(token);
    else if (route.view === "tablon") await renderTablon(token);
    else await renderHome(token);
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

    const dateInput = document.getElementById("case-date-input");
    const btnClearDate = document.getElementById("btn-clear-date");
    const savedDate = sessionStorage.getItem("lex_case_date") || "";
    if (savedDate) {
      STATE.caseDate = savedDate;
      dateInput.value = savedDate;
      actualizarBannerFechaCaso();
    }

    dateInput.addEventListener("change", () => {
      STATE.caseDate = dateInput.value || "";
      sessionStorage.setItem("lex_case_date", STATE.caseDate);
      actualizarBannerFechaCaso();
      renderCurrentRoute();
    });

    btnClearDate.onclick = () => {
      STATE.caseDate = "";
      dateInput.value = "";
      sessionStorage.removeItem("lex_case_date");
      actualizarBannerFechaCaso();
      renderCurrentRoute();
    };

    document.addEventListener("click", (ev) => {
      const artChip = ev.target.closest('a[href^="#art="]');
      if (artChip) {
        ev.preventDefault();
        const href = artChip.getAttribute("href");
        window.history.replaceState(null, "", href);
        const slug = normalizeArtSlug(href.replace(/^#art=/, "").split("&")[0]);
        if (!focusArticle(slug)) {
          renderCurrentRoute();
        }
        return;
      }

      const link = ev.target.closest("a[data-link]");
      if (!link) return;
      ev.preventDefault();
      navigate(link.getAttribute("href"));
    });

    window.addEventListener("hashchange", () => {
      const route = parseRoute();
      if (route.view === "norma" && route.targetArt) {
        if (!focusArticle(route.targetArt)) {
          renderCurrentRoute();
        }
      }
    });

    window.addEventListener("popstate", () => {
      if (window.location.pathname === STATE.lastPathname) {
        const route = parseRoute();
        if (route.view === "norma" && route.targetArt) {
          focusArticle(route.targetArt);
        }
        return;
      }
      renderCurrentRoute();
    });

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
      } else if (ev.key === "Escape") {
        const drawer = document.getElementById("drawer");
        if (drawer && !drawer.hidden) {
          drawer.hidden = true;
        } else if (document.activeElement === searchInput) {
          searchInput.blur();
        }
      }
    });

    mountScrollTopButton();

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
