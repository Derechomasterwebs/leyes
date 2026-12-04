(function () {
  "use strict";

  const PROFILE_KEY = "lex_user_profile_v2";
  const TOUR_SEEN_KEY = "lex_tour_seen_v1";
  const HALF_LIFE_DAYS = 21; // Decaimiento temporal: lo reciente pesa más

  const RAMAS_KEYWORDS = [
    "penal", "civil", "mercantil", "laboral", "trabajo", "administrativo",
    "tributario", "fiscal", "constitucional", "procesal", "enjuiciamiento",
    "hipotecario", "concursal", "consumidores", "datos", "seguridad social",
    "extranjeria", "trafico", "urbanismo", "contratos", "sociedades", "sucesiones",
    "arrendamientos", "propiedad", "penitenciario", "jurisdiccion", "contencioso"
  ];

  const STOPWORDS_SEMANTICAS = new Set([
    "ley", "organica", "real", "decreto", "legislativo", "reglamento", "norma",
    "titulo", "capitulo", "seccion", "libro", "disposiciones", "generales",
    "preliminar", "finales", "adicionales", "transitorias", "derogatorias",
    "del", "las", "los", "por", "para", "con", "sin", "sobre", "entre", "hasta",
    "desde", "que", "cual", "como", "donde", "cuando", "este", "esta", "estos",
    "estas", "ese", "esa", "unos", "unas", "otro", "otra", "otros", "otras",
    "todo", "toda", "todos", "todas", "cada", "mismo", "misma", "articulado",
    "espana", "espanola", "estado", "comunidad", "autonoma", "medidas", "regimen",
    "juridico", "publico", "publica", "procedimiento", "administracion", "modifica"
  ]);

  function loadProfile() {
    try {
      const raw = JSON.parse(localStorage.getItem(PROFILE_KEY) || "null");
      if (raw && typeof raw === "object") {
        return {
          version: 2,
          updatedAt: raw.updatedAt || Date.now(),
          laws: raw.laws || {},               // { idBoe: { score, lastTs, hits } }
          relatedLaws: raw.relatedLaws || {}, // { idBoe: { score, lastTs, reason } }
          topics: raw.topics || {},           // { rama: score }
          terms: raw.terms || {},             // { tokenJuridico: score }
          ambitos: raw.ambitos || {},         // { ambito: score }
        };
      }
    } catch {}
    return {
      version: 2,
      updatedAt: Date.now(),
      laws: {},
      relatedLaws: {},
      topics: {},
      terms: {},
      ambitos: {},
    };
  }

  function saveProfile(profile) {
    profile.updatedAt = Date.now();
    localStorage.setItem(PROFILE_KEY, JSON.stringify(profile));
  }

  function decayFactor(lastTs) {
    if (!lastTs) return 1;
    const days = Math.max(0, (Date.now() - lastTs) / (1000 * 60 * 60 * 24));
    return Math.pow(0.5, days / HALF_LIFE_DAYS);
  }

  function normalizeText(text) {
    return (text || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function extractTopics(text) {
    if (!text) return [];
    const norm = normalizeText(text);
    return RAMAS_KEYWORDS.filter((kw) => norm.includes(kw));
  }

  function extractSemanticTokens(text) {
    if (!text) return [];
    const norm = normalizeText(text);
    const rawWords = norm.match(/[a-z0-9]{4,}/g) || [];
    const unique = [];
    const seen = new Set();
    for (const w of rawWords) {
      if (STOPWORDS_SEMANTICAS.has(w) || /^\d+$/.test(w)) continue;
      if (!seen.has(w)) {
        seen.add(w);
        unique.push(w);
      }
    }
    return unique.slice(0, 6);
  }

  function loadShardSilent(prefix) {
    window.BOE_SEARCH_SHARDS = window.BOE_SEARCH_SHARDS || {};
    if (window.BOE_SEARCH_SHARDS[prefix]) {
      return Promise.resolve(window.BOE_SEARCH_SHARDS[prefix]);
    }
    return new Promise((resolve) => {
      const src = `search/${prefix}.js`;
      if (document.querySelector(`script[src="${src}"]`)) {
        setTimeout(() => resolve(window.BOE_SEARCH_SHARDS[prefix] || {}), 120);
        return;
      }
      const s = document.createElement("script");
      s.src = src;
      s.async = true;
      s.onload = () => resolve(window.BOE_SEARCH_SHARDS[prefix] || {});
      s.onerror = () => resolve({});
      document.head.appendChild(s);
    });
  }

  /**
   * Consulta silenciosamente los shards del buscador para encontrar otras leyes
   * que comparten los mismos conceptos jurídicos que la ley o el Título visitado,
   * y les asigna puntuación por cercanía semántica.
   */
  async function expandAffinityViaSearchIndex(sourceIdBoe, tokens, weight) {
    if (!tokens.length) return;
    const targetTokens = tokens.slice(0, 4);
    const prefixes = [...new Set(targetTokens.map((t) => t.slice(0, 2)))];

    await Promise.all(prefixes.map((p) => loadShardSilent(p)));

    const neighborCounts = new Map(); // idBoe -> hits ponderados

    for (const tok of targetTokens) {
      const bucket = (window.BOE_SEARCH_SHARDS && window.BOE_SEARCH_SHARDS[tok.slice(0, 2)]) || {};
      const matchedRefs = [];

      for (const [indexTok, refs] of Object.entries(bucket)) {
        if (indexTok === tok || indexTok.startsWith(tok)) {
          matchedRefs.push(...refs);
        }
      }

      const seenLawsInToken = new Map();
      for (const ref of matchedRefs) {
        const refIdBoe = ref[0];
        if (!refIdBoe || refIdBoe === sourceIdBoe) continue;
        seenLawsInToken.set(refIdBoe, (seenLawsInToken.get(refIdBoe) || 0) + 1);
      }

      // Afinidad tipo IDF suave: cuantos más artículos coincidentes tenga esa ley en el concepto, más cercana es
      for (const [otherId, count] of seenLawsInToken.entries()) {
        const contribution = Math.min(2.5, 0.4 + Math.log2(count + 1) * 0.6);
        neighborCounts.set(otherId, (neighborCounts.get(otherId) || 0) + contribution);
      }
    }

    if (!neighborCounts.size) return;

    const profile = loadProfile();
    const now = Date.now();

    const topNeighbors = [...neighborCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 15);

    for (const [otherId, rawAffinity] of topNeighbors) {
      const prev = profile.relatedLaws[otherId] || { score: 0, lastTs: now };
      const decayed = prev.score * decayFactor(prev.lastTs);
      const boost = Math.min(1.8, rawAffinity * 0.28 * weight);
      profile.relatedLaws[otherId] = {
        score: Number((decayed + boost).toFixed(3)),
        lastTs: now,
      };
    }

    // Mantener top 150 leyes relacionadas para no engordar localStorage
    const trimmedRelated = Object.entries(profile.relatedLaws)
      .sort((a, b) => b[1].score - a[1].score)
      .slice(0, 150);
    profile.relatedLaws = Object.fromEntries(trimmedRelated);

    saveProfile(profile);
  }

  /**
   * Registra una interacción del usuario (visita a ley, visita a Título concreto, cita o favorita)
   * y lanza en segundo plano la expansión por cercanía usando el buscador.
   */
  function recordInteraction(idBoe, metaNorma = null, weight = 1, bloqueNombre = "") {
    if (!idBoe) return;
    const profile = loadProfile();
    const now = Date.now();

    const prevLaw = profile.laws[idBoe] || { score: 0, lastTs: now, hits: 0 };
    const decayedScore = prevLaw.score * decayFactor(prevLaw.lastTs);
    profile.laws[idBoe] = {
      score: Number((decayedScore + weight).toFixed(3)),
      lastTs: now,
      hits: prevLaw.hits + 1,
    };

    const textoCombinado = [
      metaNorma ? metaNorma.titulo : "",
      bloqueNombre || "",
    ].filter(Boolean).join(" ");

    const topics = extractTopics(textoCombinado);
    for (const t of topics) {
      profile.topics[t] = Number(((profile.topics[t] || 0) * 0.96 + weight * 0.5).toFixed(3));
    }

    const semanticTokens = extractSemanticTokens(textoCombinado);
    for (const tok of semanticTokens) {
      profile.terms[tok] = Number(((profile.terms[tok] || 0) * 0.95 + weight * 0.4).toFixed(3));
    }

    if (metaNorma && metaNorma.ambito) {
      const amb = metaNorma.ambito.toLowerCase();
      profile.ambitos[amb] = Number(((profile.ambitos[amb] || 0) * 0.96 + weight * 0.4).toFixed(3));
    }

    // Limitar tamaño del perfil a las 120 normas con mayor afinidad directa
    const sortedEntries = Object.entries(profile.laws)
      .sort((a, b) => b[1].score - a[1].score)
      .slice(0, 120);
    profile.laws = Object.fromEntries(sortedEntries);

    const sortedTerms = Object.entries(profile.terms)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 60);
    profile.terms = Object.fromEntries(sortedTerms);

    saveProfile(profile);

    // Expansión asíncrona en el índice invertido (cero impacto en el renderizado)
    const tokensParaExpandir = [
      ...extractSemanticTokens(bloqueNombre),
      ...extractSemanticTokens(metaNorma ? metaNorma.titulo : ""),
    ];
    const dedupTokens = [...new Set(tokensParaExpandir)].slice(0, 4);
    if (dedupTokens.length) {
      expandAffinityViaSearchIndex(idBoe, dedupTokens, weight).catch(() => {});
    }
  }

  /**
   * Devuelve hasta `limit` normas recomendadas combinando:
   * 1. Uso directo reciente
   * 2. Cercanía semántica calculada vía índice invertido (relatedLaws)
   * 3. Coincidencia con ramas y términos aprendidos en Títulos visitados
   */
  function getPersonalizedLaws(normasMap, fallbackIds = [], limit = 8) {
    const profile = loadProfile();
    const allNormas = Object.values(normasMap || {}).filter((n) => n && !n.sinArticulado);
    if (!allNormas.length) return { items: [], isPersonalized: false };

    const scored = [];
    let hasUserSignal = false;

    for (const n of allNormas) {
      const id = n.idBoe;
      let totalScore = 0;

      // 1. Afinidad directa por visitas/citas del usuario
      const lawEntry = profile.laws[id];
      if (lawEntry) {
        const eff = lawEntry.score * decayFactor(lawEntry.lastTs);
        if (eff > 0.25) {
          totalScore += eff * 3.0;
          hasUserSignal = true;
        }
      }

      // 2. Afinidad por cercanía en el buscador respecto a leyes/Títulos visitados
      const relEntry = profile.relatedLaws[id];
      if (relEntry) {
        const effRel = relEntry.score * decayFactor(relEntry.lastTs);
        if (effRel > 0.2) {
          totalScore += Math.min(7.5, effRel * 2.2);
          hasUserSignal = true;
        }
      }

      // 3. Bonus por ramas y términos jurídicos aprendidos
      const normTitle = normalizeText(n.titulo || "");
      const topics = extractTopics(normTitle);
      for (const t of topics) {
        if (profile.topics[t]) {
          totalScore += Math.min(3.5, profile.topics[t] * 0.35);
        }
      }

      for (const [term, termScore] of Object.entries(profile.terms)) {
        if (termScore > 0.3 && normTitle.includes(term)) {
          totalScore += Math.min(3.0, termScore * 0.45);
        }
      }

      if (totalScore > 0.45) {
        scored.push({ norma: n, score: totalScore });
      }
    }

    scored.sort((a, b) => b.score - a.score);
    const chosen = [];
    const seen = new Set();

    for (const item of scored) {
      if (chosen.length >= limit) break;
      chosen.push(item.norma);
      seen.add(item.norma.idBoe);
    }

    // Completamos hasta `limit` con los códigos clásicos si faltan huecos
    for (const fbId of fallbackIds) {
      if (chosen.length >= limit) break;
      if (!seen.has(fbId) && normasMap[fbId]) {
        chosen.push(normasMap[fbId]);
        seen.add(fbId);
      }
    }

    return { items: chosen, isPersonalized: hasUserSignal };
  }

  // -------------------------------------------------------------------------
  // Exportar / Importar Perfil Completo (Preferencias + Favoritas + Tendencias)
  // -------------------------------------------------------------------------

  function exportUserBackup() {
    const backup = {
      app: "bcloud-legislacion",
      exportedAt: new Date().toISOString(),
      theme: localStorage.getItem("lex_theme") || "light",
      profile: loadProfile(),
      favorites: JSON.parse(localStorage.getItem("lex_favorite_laws_v1") || "{}"),
      searchHistory: JSON.parse(localStorage.getItem("lex_search_history_v1") || "[]"),
    };

    const blob = new Blob([JSON.stringify(backup, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `perfil-juridico-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function importUserBackup(file) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const data = JSON.parse(String(reader.result || "{}"));
        if (data.app !== "bcloud-legislacion" || !data.profile) {
          alert("El archivo seleccionado no es un respaldo válido de este portal.");
          return;
        }
        localStorage.setItem(PROFILE_KEY, JSON.stringify(data.profile));
        if (data.favorites && typeof data.favorites === "object") {
          localStorage.setItem("lex_favorite_laws_v1", JSON.stringify(data.favorites));
        }
        if (Array.isArray(data.searchHistory)) {
          localStorage.setItem("lex_search_history_v1", JSON.stringify(data.searchHistory.slice(0, 15)));
        }
        if (data.theme) {
          localStorage.setItem("lex_theme", data.theme);
        }
        alert("Perfil jurídico restaurado correctamente. La página se recargará para aplicar tus preferencias.");
        window.location.reload();
      } catch {
        alert("No se pudo leer el archivo JSON de preferencias.");
      }
    };
    reader.readAsText(file);
  }

  // -------------------------------------------------------------------------
  // Mini Tour Interactivo (adaptado a Web vs App PWA instalada)
  // -------------------------------------------------------------------------

  function startGuidedTour() {
    const isPwa = Boolean(window.LEX_PWA && window.LEX_PWA.isStandalone);

    const steps = isPwa
      ? [
          {
            selector: "#global-search",
            title: "1. Buscador Offline Universal",
            text: "Estás en modo App instalada: el índice de búsqueda funciona incluso en modo avión y corrige erratas tipográficas automáticamente."
          },
          {
            selector: "#case-date-input",
            title: "2. Máquina del Tiempo Jurídica",
            text: "Introduce la fecha de los hechos de tu caso para ver la redacción exacta vigente aquel día, ocultando reformas posteriores."
          },
          {
            selector: "#lex-pwa-badge",
            title: "3. Descarga Selectiva de Favoritas",
            text: "Marca cualquier ley con '☆ Guardar offline' para descargar todo su articulado e historial y consultarlo sin internet."
          },
          {
            selector: "#btn-tablon",
            title: "4. Tablón y Novedades BOE",
            text: "Revisa las reformas consolidadas de los últimos 30 días y las normas en periodo de vacatio legis."
          }
        ]
      : [
          {
            selector: "#global-search",
            title: "1. Buscador Jurídico Instantáneo (Atajo: /)",
            text: "Busca por ley, identificador BOE o términos dentro del articulado. A medida que consultas normas y Títulos, la portada aprende leyes afines automáticamente."
          },
          {
            selector: "#case-date-input",
            title: "2. Máquina del Tiempo por Fecha del Caso",
            text: "Selecciona una fecha pasada y el visor reconstruirá la ley tal como estaba vigente ese día."
          },
          {
            selector: "#btn-novedades",
            title: "3. Alertas de Reformas y Vacatio Legis",
            text: "Consulta los cambios normativos recientes y las leyes aprobadas pendientes de entrada en vigor."
          },
          {
            selector: "#lex-footer-bar",
            title: "4. Perfil Portable y Modo App",
            text: "Desde aquí puedes exportar tus tendencias y favoritas a otro ordenador, o instalar la App para lectura sin conexión."
          }
        ];

    let stepIdx = 0;

    const overlay = document.createElement("div");
    overlay.id = "lex-tour-overlay";
    Object.assign(overlay.style, {
      position: "fixed",
      inset: "0",
      background: "rgba(15, 23, 42, 0.58)",
      zIndex: "10000",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      padding: "16px"
    });

    const card = document.createElement("div");
    Object.assign(card.style, {
      background: "var(--surface, #ffffff)",
      color: "var(--text, #0f172a)",
      border: "1px solid var(--border, #e2e8f0)",
      borderRadius: "14px",
      maxWidth: "430px",
      width: "100%",
      padding: "22px",
      boxShadow: "0 20px 40px rgba(0,0,0,0.3)",
      fontFamily: "var(--font-sans, system-ui, sans-serif)"
    });

    overlay.appendChild(card);
    document.body.appendChild(overlay);

    let highlightedEl = null;

    function clearHighlight() {
      if (highlightedEl) {
        highlightedEl.style.outline = "";
        highlightedEl.style.outlineOffset = "";
        highlightedEl = null;
      }
    }

    function renderStep() {
      clearHighlight();
      const s = steps[stepIdx];
      const target = document.querySelector(s.selector);
      if (target) {
        highlightedEl = target;
        target.style.outline = "3px solid #3b82f6";
        target.style.outlineOffset = "4px";
        target.scrollIntoView({ behavior: "smooth", block: "center" });
      }

      card.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <span style="font-size:0.75rem;font-weight:700;text-transform:uppercase;color:var(--primary, #1d4ed8);">
            Guía rápida (${isPwa ? "Modo App" : "Modo Web"}) · ${stepIdx + 1}/${steps.length}
          </span>
          <button type="button" id="tour-close" style="background:none;border:none;font-size:1.1rem;cursor:pointer;color:inherit;">✕</button>
        </div>
        <h3 style="margin:0 0 8px;font-size:1.08rem;">${s.title}</h3>
        <p style="margin:0 0 18px;font-size:0.9rem;line-height:1.55;color:var(--text-muted, #475569);">${s.text}</p>
        <div style="display:flex;justify-content:space-between;gap:8px;">
          <button type="button" id="tour-prev" class="art-btn" ${stepIdx === 0 ? "disabled" : ""}>← Anterior</button>
          <button type="button" id="tour-next" class="nav-pill active">
            ${stepIdx === steps.length - 1 ? "Finalizar ✓" : "Siguiente →"}
          </button>
        </div>
      `;

      card.querySelector("#tour-close").onclick = closeTour;
      card.querySelector("#tour-prev").onclick = () => {
        if (stepIdx > 0) { stepIdx--; renderStep(); }
      };
      card.querySelector("#tour-next").onclick = () => {
        if (stepIdx < steps.length - 1) {
          stepIdx++;
          renderStep();
        } else {
          closeTour();
        }
      };
    }

    function closeTour() {
      clearHighlight();
      overlay.remove();
      localStorage.setItem(TOUR_SEEN_KEY, "1");
    }

    renderStep();
  }

  // -------------------------------------------------------------------------
  // Barra discreta inferior (Exportar/Importar Perfil + Tour)
  // -------------------------------------------------------------------------

  function mountDiscreteFooter() {
    if (document.getElementById("lex-footer-bar")) return;

    const footer = document.createElement("footer");
    footer.id = "lex-footer-bar";
    Object.assign(footer.style, {
      borderTop: "1px solid var(--border, #e2e8f0)",
      background: "var(--surface, #ffffff)",
      padding: "12px 20px",
      fontSize: "0.78rem",
      color: "var(--text-muted, #475569)",
      display: "flex",
      flexWrap: "wrap",
      justifyContent: "space-between",
      alignItems: "center",
      gap: "10px"
    });

    footer.innerHTML = `
      <span>Legislación consolidada BOE · Aprendizaje de preferencias 100% local</span>
      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
        <button type="button" id="btn-export-profile" class="art-btn" title="Descargar archivo con tus tendencias, favoritas e historial">
          ⬇ Exportar perfil
        </button>
        <label class="art-btn" style="cursor:pointer;margin:0;" title="Cargar archivo de perfil desde otro dispositivo">
          ⬆ Importar perfil
          <input type="file" id="input-import-profile" accept="application/json" hidden>
        </label>
        <button type="button" id="btn-start-tour" class="art-btn" title="Ver recorrido guiado por las funciones del portal">
          ? Mini tour
        </button>
      </div>
    `;

    document.body.appendChild(footer);

    document.getElementById("btn-export-profile").onclick = exportUserBackup;
    document.getElementById("input-import-profile").onchange = (ev) => {
      const file = ev.target.files && ev.target.files[0];
      importUserBackup(file);
    };
    document.getElementById("btn-start-tour").onclick = startGuidedTour;
  }

  // API global para app.js
  window.LEX_PERSONALIZER = {
    recordInteraction,
    getPersonalizedLaws,
    startTour: startGuidedTour,
  };

  document.addEventListener("DOMContentLoaded", mountDiscreteFooter);
})();
