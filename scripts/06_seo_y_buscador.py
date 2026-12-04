#!/usr/bin/env python3
"""
Paso 6: Generador SEO (robots.txt, sitemaps XML, cascarones HTTP 200 por Título)
e Índice Invertido Particionado (Sharded Search Index en .js) para búsqueda
instantánea de artículos sin servidor.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

SEARCH_IDX_DIR = core.LEYES_DIR / "search_idx"
SITE_URL = os.environ.get("SITE_URL", "https://tudominio.es").rstrip("/")

STOPWORDS_ES = {
    "de", "la", "que", "el", "en", "y", "a", "los", "del", "se", "las", "por",
    "un", "para", "con", "no", "una", "su", "al", "lo", "como", "mas", "pero",
    "sus", "le", "ya", "o", "este", "si", "porque", "esta", "entre", "cuando",
    "muy", "sin", "sobre", "tambien", "me", "hasta", "hay", "donde", "quien",
    "desde", "todo", "nos", "durante", "todos", "uno", "les", "ni", "contra",
    "otros", "ese", "eso", "ante", "ellos", "e", "esto", "mi", "antes", "algunos",
    "unos", "yo", "otro", "otras", "otra", "el", "tanto", "esa", "estos", "mucho",
    "quienes", "nada", "muchos", "cual", "poco", "ella", "estar", "estas", "algunas",
    "algo", "nosotros", "articulo", "articulos", "ley", "real", "decreto", "apartado",
    "numero", "dispuesto", "establecido", "previsto", "conforme", "efecto", "efectos",
    "caso", "casos", "plazo", "forma", "terminos", "disposicion", "presente",
}


def normalizar_token(palabra: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", palabra) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]", "", sin_tildes.lower())


def tokenizar_texto(texto: str) -> set[str]:
    tokens = set()
    for raw in re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ]{3,}", texto):
        tok = normalizar_token(raw)
        if len(tok) >= 3 and tok not in STOPWORDS_ES and not tok.isdigit():
            tokens.add(tok)
    return tokens


def agrupar_bloques_seo(articulos: list[dict]) -> list[dict]:
    """Replica exacta de la agrupación en Títulos/Bloques de app.js."""
    grupos: list[dict] = []
    mapa: dict[str, dict] = {}

    tiene_titulos = any(a.get("tituloNorma") for a in articulos)
    tiene_libros = any(a.get("libro") for a in articulos)
    tiene_capitulos = any(a.get("capitulo") for a in articulos)

    for art in articulos:
        if tiene_titulos:
            etiqueta = art.get("tituloNorma") or art.get("libro") or "Disposiciones preliminares / finales"
        elif tiene_libros:
            etiqueta = art.get("libro") or "Disposiciones generales"
        elif tiene_capitulos:
            etiqueta = art.get("capitulo") or "Disposiciones generales"
        else:
            etiqueta = "Articulado"

        if etiqueta not in mapa:
            bloque = {
                "slug": f"title{len(grupos) + 1}",
                "nombre": etiqueta,
                "articulos": [],
            }
            mapa[etiqueta] = bloque
            grupos.append(bloque)
        mapa[etiqueta]["articulos"].append(art)

    return grupos


def generar_robots_txt() -> None:
    contenido = "\n".join([
        "User-agent: *",
        "Allow: /",
        "",
        "# Bloquear archivos internos de datos, scripts y Markdown crudo",
        "Disallow: /leyes/",
        "Disallow: /scripts/",
        "Disallow: /.github/",
        "Disallow: /*/completa$",
        "Disallow: /*/completa/",
        "",
        f"Sitemap: {SITE_URL}/sitemap.xml",
        "",
    ])
    (core.BASE_DIR / "robots.txt").write_text(contenido, encoding="utf-8")


def generar_cascaron_html_seo(
    ruta_destino: Path,
    titulo: str,
    descripcion: str,
    canonical_url: str,
    json_ld: dict,
    resumen_texto: str = "",
) -> None:
    ruta_destino.parent.mkdir(parents=True, exist_ok=True)
    html_out = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <base href="/">
  <title>{html.escape(titulo)}</title>
  <meta name="description" content="{html.escape(descripcion)}">
  <meta name="robots" content="index, follow">
  <link rel="canonical" href="{html.escape(canonical_url)}">
  <link rel="stylesheet" href="styles.css">
  <script id="seo-jsonld" type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
  <script src="app.js" defer></script>
</head>
<body>
  <div id="app-shell">
    <header id="topbar">
      <div class="topbar-left">
        <button id="btn-toggle-sidebar" class="icon-btn" aria-label="Abrir índice">☰</button>
        <a href="/" class="brand" data-link>
          <span class="brand-badge">LEX</span>
          <span class="brand-title">Legislación Consolidada</span>
        </a>
      </div>
      <div class="topbar-center">
        <div class="search-box">
          <input type="search" id="global-search" placeholder="Buscar ley o término jurídico (ej. prescripción, desahucio)..." autocomplete="off">
          <kbd class="kbd-hint">/</kbd>
        </div>
      </div>
      <div class="topbar-right">
        <button id="btn-tablon" class="nav-pill">Tablón</button>
        <button id="btn-novedades" class="nav-pill">Novedades <span id="badge-novedades" class="badge" hidden>0</span></button>
        <button id="btn-theme" class="icon-btn">◐</button>
      </div>
    </header>
    <div id="workspace">
      <aside id="sidebar"></aside>
      <main id="reader">
        <noscript>
          <h1>{html.escape(titulo)}</h1>
          <p>{html.escape(descripcion)}</p>
          <p>{html.escape(resumen_texto)}</p>
        </noscript>
      </main>
      <aside id="drawer" hidden></aside>
    </div>
  </div>
</body>
</html>
"""
    ruta_destino.write_text(html_out, encoding="utf-8")


def actualizar_indice_busqueda_sharded(catalogo: dict[str, dict]) -> int:
    """
    Reconstruye/actualiza los shards léxicos (leyes/search_idx/{prefijo}.js)
    para búsqueda instantánea de texto completo sin servidor.
    """
    SEARCH_IDX_DIR.mkdir(parents=True, exist_ok=True)
    # prefijo (2 letras) -> token -> lista de entradas compactas: [idBoe, artSlug, tituloCorto, snippet]
    shards: dict[str, dict[str, list[list[str]]]] = defaultdict(lambda: defaultdict(list))
    docs_indexados = 0

    for id_boe, meta in catalogo.items():
        if meta.get("sinArticulado"):
            continue
        # No indexamos en buscador normas derogadas para evitar ruido en práctica jurídica
        if meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S":
            continue

        carpeta = core.LEYES_DIR / id_boe
        if not carpeta.exists():
            continue

        titulo_norma_corto = meta.get("titulo", id_boe)[:90]

        for ruta_md in carpeta.glob("*.md"):
            contenido = ruta_md.read_text(encoding="utf-8")
            vigente = contenido.split(core.MARCADOR_HISTORIAL, 1)[0].strip()
            lineas = [l.strip() for l in vigente.splitlines() if l.strip()]
            if not lineas:
                continue

            encabezado = lineas[0].lstrip("#").strip()
            cuerpo = " ".join(lineas[1:])
            if not cuerpo or core.es_articulo_derogado(encabezado, cuerpo):
                continue

            tokens = tokenizar_texto(f"{encabezado} {cuerpo}")
            if not tokens:
                continue

            snippet = cuerpo[:140] + ("…" if len(cuerpo) > 140 else "")
            entrada = [id_boe, ruta_md.stem, f"{encabezado} · {titulo_norma_corto}", snippet]
            docs_indexados += 1

            for tok in tokens:
                prefijo = tok[:2]
                lista_tok = shards[prefijo][tok]
                # Limitamos a 120 mejores coincidencias por palabra para mantener shards ligeros (<60KB)
                if len(lista_tok) < 120:
                    lista_tok.append(entrada)

    for prefijo, mapa_tokens in shards.items():
        core.escribir_js_global(
            SEARCH_IDX_DIR / f"{prefijo}.js",
            f'window.BOE_SEARCH_SHARDS["{prefijo}"]',
            mapa_tokens,
            f"Índice léxico shard '{prefijo}'.",
        )

    return docs_indexados


def generar_sitemaps_y_cascarones(catalogo: dict[str, dict]) -> int:
    urls_sitemap: list[tuple[str, str]] = [
        (f"{SITE_URL}/", "1.0"),
        (f"{SITE_URL}/novedades", "0.8"),
        (f"{SITE_URL}/tablon", "0.8"),
    ]
    paginas_html = 0

    for id_boe, meta in catalogo.items():
        if meta.get("sinArticulado"):
            continue
        indice = core.leer_js_global(core.LEYES_DIR / id_boe / "indice.js", None)
        if not isinstance(indice, dict) or not indice.get("articulos"):
            continue

        bloques = agrupar_bloques_seo(indice["articulos"])
        titulo_ley = indice.get("titulo", id_boe)

        for bloque in bloques:
            ruta_rel = f"{id_boe}/{bloque['slug']}"
            canonical = f"{SITE_URL}/{ruta_rel}"
            urls_sitemap.append((canonical, "0.7"))

            ruta_html = core.BASE_DIR / id_boe / bloque["slug"] / "index.html"
            # Solo regeneramos si no existe o si la norma se actualizó hoy
            if not ruta_html.exists() or meta.get("modificadosUltimaPasada", 0) > 0:
                arts_preview = ", ".join(a["titulo"] for a in bloque["articulos"][:6])
                desc = f"{bloque['nombre']} — {titulo_ley} ({id_boe}). Contiene: {arts_preview}."
                titulo_doc = f"{bloque['nombre']} — {titulo_ley}"
                json_ld = {
                    "@context": "https://schema.org",
                    "@type": "Legislation",
                    "name": titulo_doc,
                    "legislationIdentifier": id_boe,
                    "dateModified": indice.get("fechaActualizacionBoe", ""),
                    "inLanguage": "es",
                }
                generar_cascaron_html_seo(
                    ruta_destino=ruta_html,
                    titulo=titulo_doc,
                    descripcion=desc[:260],
                    canonical_url=canonical,
                    json_ld=json_ld,
                    resumen_texto=arts_preview,
                )
                paginas_html += 1

    # Escribir sitemap.xml (soporta hasta 45.000 URLs en un archivo estándar)
    lineas_xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, prio in urls_sitemap[:45000]:
        lineas_xml.append(f"  <url><loc>{html.escape(loc)}</loc><priority>{prio}</priority></url>")
    lineas_xml.append("</urlset>\n")
    (core.BASE_DIR / "sitemap.xml").write_text("\n".join(lineas_xml), encoding="utf-8")

    return paginas_html


def main() -> int:
    catalogo = core.cargar_catalogo()
    generar_robots_txt()

    if not catalogo:
        print("SEO/Buscador: catálogo vacío, generado robots.txt base.")
        return 0

    paginas = generar_sitemaps_y_cascarones(catalogo)
    docs = actualizar_indice_busqueda_sharded(catalogo)
    print(f"SEO/Buscador: robots.txt + sitemap.xml listos | {paginas} HTML SEO nuevos | {docs} artículos en buscador.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
