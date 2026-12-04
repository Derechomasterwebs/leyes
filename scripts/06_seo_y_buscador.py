#!/usr/bin/env python3
"""
Paso 6: Generador de SEO estático (prerender HTTP 200 por Título, sitemap.xml,
robots.txt) e índice invertido fragmentado por prefijos en .js (cero servidor).
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

SEARCH_DIR = core.BASE_DIR / "search"
INDEX_HTML_TEMPLATE = core.BASE_DIR / "index.html"
SITEMAP_FILE = core.BASE_DIR / "sitemap.xml"
ROBOTS_FILE = core.BASE_DIR / "robots.txt"

# Ajusta tu dominio final o pásalo por variable de entorno SITE_URL en GitHub Actions
SITE_URL = os.environ.get("SITE_URL", "https://tudominio.es").rstrip("/")

STOPWORDS_ES = {
    "los", "las", "del", "por", "para", "con", "sin", "sobre", "entre", "hasta",
    "desde", "hacia", "segun", "ante", "bajo", "tras", "mediante", "durante",
    "que", "cual", "cuales", "quien", "quienes", "cuyo", "cuya", "cuyos", "cuyas",
    "como", "donde", "cuando", "cuanto", "este", "esta", "estos", "estas", "ese",
    "esa", "esos", "esas", "aquel", "aquella", "aquellos", "aquellas", "esto",
    "eso", "aquello", "uno", "una", "unos", "unas", "otro", "otra", "otros",
    "otras", "todo", "toda", "todos", "todas", "cada", "mismo", "misma", "mismos",
    "mismas", "tan", "tanto", "tanta", "tantos", "tantas", "muy", "mas", "menos",
    "pero", "sino", "aunque", "porque", "pues", "asi", "bien", "mal", "aqui",
    "alli", "ahora", "antes", "despues", "luego", "siempre", "nunca", "tambien",
    "tampoco", "ademas", "incluso", "solo", "solamente", "aun", "todavia",
    "ser", "estar", "haber", "tener", "hacer", "poder", "deber", "ir", "ver",
    "dar", "saber", "querer", "llegar", "pasar", "dejar", "poner", "parecer",
    "quedar", "creer", "hablar", "llevar", "seguir", "encontrar", "llamar",
    "venir", "pensar", "salir", "volver", "tomar", "conocer", "vivir", "sentir",
    "tratar", "mirar", "contar", "empezar", "esperar", "buscar", "existir",
    "entrar", "trabajar", "escribir", "perder", "producir", "ocurrir", "entender",
    "pedir", "recibir", "recordar", "terminar", "permitir", "aparecer", "conseguir",
    "comenzar", "servir", "sacar", "necesitar", "mantener", "resultar", "leer",
    "caer", "cambiar", "presentar", "crear", "abrir", "considerar", "oir", "acabar",
    "mil", "cien", "ciento", "dos", "tres", "cuatro", "cinco", "seis", "siete",
    "ocho", "nueve", "diez", "articulo", "articulos", "apartado", "apartados",
    "parrafo", "parrafos", "letra", "letras", "numero", "numeros", "capitulo",
    "titulo", "seccion", "libro", "disposicion", "ley", "real", "decreto",
}


def normalizar_token(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]", "", sin_tildes.lower())


def tokenizar_texto(texto: str) -> set[str]:
    palabras = re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9]{3,}", texto)
    tokens: set[str] = set()
    for p in palabras:
        tok = normalizar_token(p)
        if len(tok) >= 3 and tok not in STOPWORDS_ES and not tok.isdigit():
            tokens.add(tok)
    return tokens


def agrupar_articulos_en_bloques(articulos: list[dict]) -> list[dict]:
    """Replica exactamente la lógica de agrupación de app.js para sincronizar rutas."""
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


# ---------------------------------------------------------------------------
# 1. Generación de robots.txt y sitemap.xml + Prerender HTML por Título
# ---------------------------------------------------------------------------


def generar_robots_txt() -> None:
    contenido = "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /scripts/",
        "Disallow: /search/",
        "Disallow: /leyes/*.md",
        "Disallow: /leyes/*/*.md",
        "Disallow: /*/completa",
        "",
        f"Sitemap: {SITE_URL}/sitemap.xml",
        "",
    ])
    ROBOTS_FILE.write_text(contenido, encoding="utf-8")


def inyectar_meta_en_plantilla(
    plantilla_html: str,
    title: str,
    description: str,
    canonical_url: str,
    json_ld: dict,
) -> str:
    t_esc = html.escape(title)
    d_esc = html.escape(description)
    c_esc = html.escape(canonical_url)
    ld_str = json.dumps(json_ld, ensure_ascii=False)

    out = re.sub(r"<title>.*?</title>", f"<title>{t_esc}</title>", plantilla_html, count=1, flags=re.S)
    out = re.sub(
        r'<meta\s+name="description"\s+content="[^"]*"\s*/?>',
        f'<meta name="description" content="{d_esc}">',
        out,
        count=1,
    )
    out = re.sub(
        r'<link\s+rel="canonical"\s+href="[^"]*"\s*/?>',
        f'<link rel="canonical" href="{c_esc}">',
        out,
        count=1,
    )
    script_ld = f'  <script id="seo-jsonld" type="application/ld+json">{ld_str}</script>\n</head>'
    out = out.replace("</head>", script_ld, 1)
    return out


def generar_seo_estatico(catalogo: dict[str, dict]) -> int:
    plantilla = INDEX_HTML_TEMPLATE.read_text(encoding="utf-8") if INDEX_HTML_TEMPLATE.exists() else ""
    urls_sitemap: list[tuple[str, str, str]] = [
        (f"{SITE_URL}/", core.ahora_utc().strftime("%Y-%m-%d"), "1.0"),
        (f"{SITE_URL}/novedades", core.ahora_utc().strftime("%Y-%m-%d"), "0.8"),
        (f"{SITE_URL}/tablon", core.ahora_utc().strftime("%Y-%m-%d"), "0.8"),
    ]

    paginas_prerender = 0
    ids_validos = set(catalogo.keys())

    # Limpiar carpetas prerenderizadas de normas purgadas
    for item in core.BASE_DIR.iterdir():
        if item.is_dir() and item.name.startswith("BOE-") and item.name not in ids_validos:
            shutil.rmtree(item)

    for id_boe, meta in sorted(catalogo.items()):
        if meta.get("sinArticulado"):
            continue

        indice_path = core.LEYES_DIR / id_boe / "indice.js"
        indice = core.leer_js_global(indice_path, None)
        if not isinstance(indice, dict) or not indice.get("articulos"):
            continue

        bloques = agrupar_articulos_en_bloques(indice["articulos"])
        lastmod = core.fmt_fecha(meta.get("fechaActualizacionBoe", "")) or core.ahora_utc().strftime("%Y-%m-%d")
        if len(lastmod) != 10:
            lastmod = core.ahora_utc().strftime("%Y-%m-%d")

        # Prioridad mayor para normas vigentes frente a derogadas
        es_derogada = meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S"
        prioridad = "0.4" if es_derogada else "0.7"

        for bloque in bloques:
            ruta_rel = f"{id_boe}/{bloque['slug']}"
            url_canonica = f"{SITE_URL}/{ruta_rel}"
            urls_sitemap.append((url_canonica, lastmod, prioridad))

            # Prerenderizar solo si la norma se actualizó recientemente o aún no tiene su HTML
            destino_html = core.BASE_DIR / id_boe / bloque["slug"] / "index.html"
            if plantilla and (meta.get("seoPendiente", True) or not destino_html.exists()):
                titulo_pag = f"{bloque['nombre']} — {meta.get('titulo', id_boe)}"
                desc_pag = (
                    f"{meta.get('titulo', id_boe)}. {bloque['nombre']} ({id_boe}). "
                    f"Texto consolidado vigente, redacciones anteriores y concordancias."
                )[:160]
                json_ld = {
                    "@context": "https://schema.org",
                    "@type": "Legislation",
                    "name": meta.get("titulo", id_boe),
                    "legislationIdentifier": id_boe,
                    "legislationPart": bloque["nombre"],
                    "dateModified": lastmod,
                    "inLanguage": "es",
                }
                destino_html.parent.mkdir(parents=True, exist_ok=True)
                destino_html.write_text(
                    inyectar_meta_en_plantilla(plantilla, titulo_pag, desc_pag, url_canonica, json_ld),
                    encoding="utf-8",
                )
                paginas_prerender += 1

        meta["seoPendiente"] = False

    # Escribir sitemap.xml (límite estándar 50.000 URLs por archivo)
    lineas_xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod, prio in urls_sitemap[:49000]:
        lineas_xml.append(
            f"  <url><loc>{html.escape(loc)}</loc><lastmod>{lastmod}</lastmod><priority>{prio}</priority></url>"
        )
    lineas_xml.append("</urlset>\n")
    SITEMAP_FILE.write_text("\n".join(lineas_xml), encoding="utf-8")

    return paginas_prerender


# ---------------------------------------------------------------------------
# 2. Índice Invertido Fragmentado por Prefijos (search/xx.js)
# ---------------------------------------------------------------------------


def actualizar_indice_busqueda(catalogo: dict[str, dict], lote_max: int = 80) -> int:
    """
    Construye y actualiza un índice invertido fragmentado en search/{prefijo2letras}.js.
    Cada entrada guarda: [idBoe, bloqueSlug, artSlug, tituloCorto]
    para que la búsqueda de texto completo cargue únicamente 1 archivo .js de pocos KB.
    """
    SEARCH_DIR.mkdir(parents=True, exist_ok=True)
    pendientes = [
        meta for meta in catalogo.values()
        if not meta.get("sinArticulado") and not meta.get("busquedaIndexada")
    ]
    if not pendientes:
        return 0

    lote = pendientes[:lote_max]
    # Agrupamos actualizaciones por prefijo de 2 caracteres (ej. 'pr', 'co', 'de')
    cambios_por_shard: dict[str, dict[str, list[list[str]]]] = defaultdict(lambda: defaultdict(list))

    for meta in lote:
        id_boe = meta["idBoe"]
        carpeta = core.LEYES_DIR / id_boe
        indice = core.leer_js_global(carpeta / "indice.js", None)
        if not isinstance(indice, dict) or not indice.get("articulos"):
            meta["busquedaIndexada"] = True
            continue

        bloques = agrupar_articulos_en_bloques(indice["articulos"])
        art_a_bloque: dict[str, str] = {}
        for b in bloques:
            for a in b["articulos"]:
                art_a_bloque[a["id"]] = b["slug"]

        for art in indice["articulos"]:
            if art.get("derogado"):
                continue
            ruta_md = carpeta / f"{art['id']}.md"
            if not ruta_md.exists():
                continue

            texto_vigente = ruta_md.read_text(encoding="utf-8").split(core.MARCADOR_HISTORIAL, 1)[0]
            tokens = tokenizar_texto(texto_vigente)
            bloque_slug = art_a_bloque.get(art["id"], "title1")
            ref_doc = [id_boe, bloque_slug, art["id"], art.get("titulo", "")[:55]]

            for tok in tokens:
                shard = tok[:2]
                if len(cambios_por_shard[shard][tok]) < 120:
                    cambios_por_shard[shard][tok].append(ref_doc)

        meta["busquedaIndexada"] = True

    # Fusionar con los shards existentes en disco
    for shard, nuevos_tokens in cambios_por_shard.items():
        ruta_shard = SEARCH_DIR / f"{shard}.js"
        existente = core.leer_js_global(ruta_shard, {})
        if not isinstance(existente, dict):
            existente = {}

        for tok, refs in nuevos_tokens.items():
            prev_refs = existente.get(tok, [])
            # Evitar duplicados por (idBoe, artSlug)
            vistos = {(r[0], r[2]) for r in prev_refs if len(r) >= 3}
            for r in refs:
                clave = (r[0], r[2])
                if clave not in vistos:
                    prev_refs.append(r)
                    vistos.add(clave)
            existente[tok] = prev_refs[:150]

        core.escribir_js_global(
            ruta_shard,
            f'window.BOE_SEARCH_SHARDS["{shard}"]',
            existente,
            f"Fragmento de índice invertido ({shard}).",
        )

    return len(lote)


def main() -> int:
    catalogo = core.cargar_catalogo()
    generar_robots_txt()
    if not catalogo:
        print("SEO/Buscador: catálogo vacío, robots.txt generado.")
        return 0

    prerendered = generar_seo_estatico(catalogo)
    indexadas_busq = actualizar_indice_busqueda(catalogo, lote_max=80)
    core.guardar_catalogo(catalogo)

    print(
        f"SEO y Buscador: robots.txt + sitemap.xml actualizados | "
        f"{prerendered} páginas HTML prerenderizadas | "
        f"{indexadas_busq} normas añadidas al índice de búsqueda fragmentado."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
