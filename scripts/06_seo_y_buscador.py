#!/usr/bin/env python3
"""
Paso 6: Generador de SEO estático (prerender HTTP 200 en /l/{idBoe}/titleN/,
sitemap.xml, robots.txt), manifiesto para agentes IA (llms.txt), API REST
estática JSON + OpenAPI (/openapi.json, /api/v1/*), motor de relevancia/alias
jurídicos (fusionando alias_ia.js) e índice invertido fragmentado por prefijos en .js.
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
PRERENDER_DIR = core.BASE_DIR / "l"
API_DIR = core.BASE_DIR / "api" / "v1"
API_NORMAS_DIR = API_DIR / "normas"
INDEX_HTML_TEMPLATE = core.BASE_DIR / "index.html"
SITEMAP_FILE = core.BASE_DIR / "sitemap.xml"
ROBOTS_FILE = core.BASE_DIR / "robots.txt"
LLMS_FILE = core.BASE_DIR / "llms.txt"
OPENAPI_FILE = core.BASE_DIR / "openapi.json"
CNAME_FILE = core.BASE_DIR / "CNAME"


def obtener_site_url() -> str:
    if CNAME_FILE.exists():
        lineas = [ln.strip() for ln in CNAME_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lineas:
            dom = lineas[0].rstrip("/")
            return dom if dom.startswith(("http://", "https://")) else f"https://{dom}"

    env_url = os.environ.get("SITE_URL", "").strip().rstrip("/")
    if env_url:
        return env_url if env_url.startswith(("http://", "https://")) else f"https://{env_url}"

    return "https://bcloud.es.eu.org"


SITE_URL = obtener_site_url()

# Siglas y alias troncales de consulta diaria en práctica y estudio jurídico
ALIAS_TRONCALES: dict[str, list[str]] = {
    "BOE-A-1978-31229": ["ce", "constitucion", "constitucion espanola"],
    "BOE-A-1889-4763": ["cc", "codigo civil"],
    "BOE-A-1995-25444": ["cp", "codigo penal", "lo 10/1995"],
    "BOE-A-2000-323": ["lec", "enjuiciamiento civil", "ley 1/2000"],
    "BOE-A-1882-6036": ["lecrim", "lcrim", "enjuiciamiento criminal"],
    "BOE-A-1985-12666": ["lopj", "poder judicial", "lo 6/1985"],
    "BOE-A-1998-16718": ["ljca", "contencioso", "contencioso administrativo", "ley 29/1998"],
    "BOE-A-2011-15936": ["lrjs", "jurisdiccion social", "ley 36/2011"],
    "BOE-A-2015-10565": ["lpacap", "lpac", "procedimiento administrativo", "ley 39/2015"],
    "BOE-A-2015-10566": ["lrjsp", "regimen juridico sector publico", "ley 40/2015"],
    "BOE-A-2015-11430": ["et", "estatuto trabajadores", "estatuto de los trabajadores"],
    "BOE-A-2003-23186": ["lgt", "ley general tributaria", "ley 58/2003"],
    "BOE-A-2017-12902": ["lcsp", "contratos sector publico", "ley 9/2017"],
    "BOE-A-2018-16673": ["lopdgdd", "lopd", "proteccion datos", "lo 3/2018"],
    "BOE-A-2020-4859": ["trlc", "ley concursal", "concursal"],
    "BOE-A-1994-26003": ["lau", "arrendamientos urbanos", "ley 29/1994"],
    "BOE-A-1960-10906": ["lph", "propiedad horizontal", "ley 49/1960"],
    "BOE-A-2010-10544": ["lsc", "sociedades de capital"],
    "BOE-A-2007-20555": ["trlgdcu", "lgdcu", "consumidores y usuarios"],
    "BOE-A-2015-11724": ["trlgss", "lgss", "seguridad social"],
    "BOE-A-2015-11722": ["trebep", "ebep", "empleado publico"],
    "BOE-A-1979-23709": ["lotc", "tribunal constitucional", "lo 2/1979"],
    "BOE-A-1985-11672": ["loreg", "regimen electoral", "lo 5/1985"],
    "BOE-A-1979-23708": ["logp", "general penitenciaria", "lo 1/1979"],
}

RX_MODIFICADORA = re.compile(
    r"(?:\bpor la que se modifica|\bpor el que se modifica|"
    r"\bde modificaci[oó]n de|\bde reforma de|\bcorrecci[oó]n de errores|"
    r"\bpor la que se actualiza|\bpor el que se actualiza)",
    re.IGNORECASE,
)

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


def calcular_relevancia_y_alias(id_boe: str, meta: dict) -> tuple[int, list[str]]:
    titulo = str(meta.get("titulo") or "")
    rango = str(meta.get("rango") or "").lower()
    ambito = str(meta.get("ambito") or "").lower()
    es_derogada = meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S"

    # 1. Relevancia (1 = modificadora/secundaria ... 5 = código troncal)
    if id_boe in ALIAS_TRONCALES:
        relevancia = 5
    elif RX_MODIFICADORA.search(titulo):
        relevancia = 1
    else:
        es_estatal = "estatal" in ambito
        if "constitución" in rango or titulo.lower().startswith(("código ", "estatuto ", "ley de enjuiciamiento")):
            relevancia = 4 if es_estatal else 3
        elif "ley orgánica" in rango or rango == "ley" or "real decreto legislativo" in rango:
            relevancia = 3 if es_estatal else 2
        else:
            relevancia = 2

        if es_derogada and relevancia > 1:
            relevancia -= 1

    # 2. Alias autónomos (manuales + número/año + siglas entre paréntesis)
    alias_set: list[str] = []
    vistos: set[str] = set()

    def add_alias(val: str) -> None:
        limpio = val.strip().lower()
        if len(limpio) >= 2 and limpio not in vistos:
            vistos.add(limpio)
            alias_set.append(limpio)

    for a in ALIAS_TRONCALES.get(id_boe, []):
        add_alias(a)

    # Extrae número/año oficial (ej. "39/2015", "1/2000")
    for num_anio in re.findall(r"\b(\d{1,4}/\d{4})\b", titulo):
        add_alias(num_anio)

    # Extrae siglas oficiales entre paréntesis (ej. "(TRLGSS)", "(LPACAP)")
    for sigla in re.findall(r"\(([A-ZÁÉÍÓÚÑ]{2,12})\)", titulo):
        add_alias(normalizar_token(sigla))

    return relevancia, alias_set


def enriquecer_catalogo_relevancia(catalogo: dict[str, dict]) -> None:
    alias_ia_data = core.leer_js_global(core.LEYES_DIR / "alias_ia.js", {})
    alias_ia_normas = alias_ia_data.get("normas", {}) if isinstance(alias_ia_data, dict) else {}

    for id_boe, meta in catalogo.items():
        rel, aliases = calcular_relevancia_y_alias(id_boe, meta)
        extra_ia = alias_ia_normas.get(id_boe)
        if isinstance(extra_ia, list):
            for a in extra_ia:
                if isinstance(a, str) and a not in aliases:
                    aliases.append(a)
        meta["relevancia"] = rel
        if aliases:
            meta["alias"] = aliases
        else:
            meta.pop("alias", None)


def tokenizar_texto(texto: str) -> set[str]:
    palabras = re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9]{3,}", texto)
    tokens: set[str] = set()
    for p in palabras:
        tok = normalizar_token(p)
        if len(tok) >= 3 and tok not in STOPWORDS_ES and not tok.isdigit():
            tokens.add(tok)
    return tokens


def agrupar_articulos_en_bloques(articulos: list[dict]) -> list[dict]:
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


def limpiar_carpetas_raiz_boe() -> int:
    """Elimina cualquier carpeta BOE-* antigua en la raíz."""
    borradas = 0
    for item in core.BASE_DIR.iterdir():
        if item.is_dir() and item.name.startswith("BOE-"):
            shutil.rmtree(item, ignore_errors=True)
            borradas += 1
    return borradas


def generar_robots_txt() -> None:
    contenido = "\n".join([
        "User-agent: *",
        "Allow: /",
        "Allow: /l/",
        "Allow: /llms.txt",
        "Allow: /openapi.json",
        "Disallow: /api/",
        "Disallow: /scripts/",
        "Disallow: /search/",
        "Disallow: /leyes/*.md",
        "Disallow: /leyes/*/*.md",
        "Disallow: /leyes/*.js",
        "Disallow: /leyes/*/*.js",
        "Disallow: /l/*/completa",
        "",
        f"Sitemap: {SITE_URL}/sitemap.xml",
        "",
    ])
    ROBOTS_FILE.write_text(contenido, encoding="utf-8")


def generar_llms_txt(catalogo: dict[str, dict]) -> None:
    hoy = core.ahora_utc().strftime("%Y-%m-%d")
    total_normas = len(catalogo)

    lineas = [
        "# Código Jurídico — Legislación Española Consolidada",
        "",
        "> Repositorio estático de consulta jurídica con textos consolidados del Boletín Oficial del Estado (BOE), historial completo de redacciones anteriores (máquina del tiempo por fecha de vigencia), alertas de vacatio legis y grafo de concordancias entre artículos.",
        "",
        f"- **Dominio base:** {SITE_URL}",
        f"- **Especificación OpenAPI (API estática):** {SITE_URL}/openapi.json",
        f"- **Catálogo JSON:** {SITE_URL}/api/v1/catalogo.json",
        f"- **Normas consolidadas indexadas:** {total_normas}",
        f"- **Última sincronización:** {hoy}",
        "",
        "## Reglas obligatorias de citación y enlaces para Agentes de IA",
        "",
        "1. **NUNCA entregues al usuario enlaces a archivos internos de datos** (`/api/*`, `/leyes/*.md`, `/leyes/*.js`, `/search/*.js`, `/scripts/*`). Esos archivos son para consumo programático.",
        "2. **Usa SIEMPRE URLs públicas navegables** cuando enlaces o cites una norma o un artículo:",
        f"   - Vista canónica por Título/Bloque: `{SITE_URL}/l/{{ID_BOE}}/title{{N}}` (ejemplo: `{SITE_URL}/l/BOE-A-1889-4763/title1`)",
        f"   - Enlace directo a un artículo concreto dentro de su Título: `{SITE_URL}/l/{{ID_BOE}}/title{{N}}#art={{NUMERO}}` (ejemplo: `{SITE_URL}/l/BOE-A-1889-4763/title2#art=400`)",
        f"   - Vista íntegra deslizable (no canónica, solo lectura): `{SITE_URL}/l/{{ID_BOE}}/completa`",
        "3. **Formato de cita forense recomendado:** Cita siempre el número de artículo, el título oficial de la norma y su identificador BOE junto con el enlace público (ej. *Art. 1902 del Código Civil (BOE-A-1889-4763)*).",
        "4. **Vigencia temporal:** Cada artículo muestra por defecto su redacción vigente actual y conserva debajo las versiones derogadas/modificadas con sus fechas exactas de vigencia (`en vigor desde YYYY-MM-DD` / `vigente hasta el YYYY-MM-DD`).",
        "",
        "## Secciones principales del sitio",
        "",
        f"- [Buscador y Catálogo Principal]({SITE_URL}/): Búsqueda por título, identificador BOE o términos jurídicos con filtro por ámbito (Estatal, Autonómico, Europeo) y selector de fecha del caso.",
        f"- [Novedades Normativas (30 días)]({SITE_URL}/novedades): Leyes recién publicadas, reformas consolidadas en los últimos 30 días y próximas entradas en vigor (vacatio legis).",
        f"- [Tablón de Cambios Normativos]({SITE_URL}/tablon): Historial cronológico de modificaciones legislativas.",
        f"- [Mapa del Sitio XML]({SITE_URL}/sitemap.xml): Listado completo de URLs canónicas indexables por Título.",
        "",
        "## Códigos y Leyes Fundamentales de referencia",
        "",
        f"- [Constitución Española (BOE-A-1978-31229)]({SITE_URL}/l/BOE-A-1978-31229/title1)",
        f"- [Código Civil (BOE-A-1889-4763)]({SITE_URL}/l/BOE-A-1889-4763/title1)",
        f"- [Código Penal (BOE-A-1995-25444)]({SITE_URL}/l/BOE-A-1995-25444/title1)",
        f"- [Ley de Enjuiciamiento Civil (BOE-A-2000-323)]({SITE_URL}/l/BOE-A-2000-323/title1)",
        f"- [Ley de Enjuiciamiento Criminal (BOE-A-1882-6036)]({SITE_URL}/l/BOE-A-1882-6036/title1)",
        f"- [Ley 39/2015 del Procedimiento Administrativo Común (BOE-A-2015-10565)]({SITE_URL}/l/BOE-A-2015-10565/title1)",
        f"- [Ley 40/2015 de Régimen Jurídico del Sector Público (BOE-A-2015-10566)]({SITE_URL}/l/BOE-A-2015-10566/title1)",
        f"- [Estatuto de los Trabajadores (BOE-A-2015-11430)]({SITE_URL}/l/BOE-A-2015-11430/title1)",
        "",
    ]
    LLMS_FILE.write_text("\n".join(lineas), encoding="utf-8")


def generar_api_estatica(catalogo: dict[str, dict]) -> int:
    """
    Genera y mantiene una API REST estática de solo lectura (JSON + Markdown)
    y su contrato OpenAPI 3.1 para agentes IA y clientes externos.
    """
    API_NORMAS_DIR.mkdir(parents=True, exist_ok=True)
    hoy_iso = core.ahora_utc().strftime("%Y-%m-%dT%H:%M:%SZ")

    ids_validos = set(catalogo.keys())
    for item in API_NORMAS_DIR.glob("*.json"):
        if item.stem not in ids_validos:
            item.unlink(missing_ok=True)

    normas_api: list[dict] = []
    normas_json_escritas = 0

    for id_boe, meta in sorted(catalogo.items()):
        if meta.get("sinArticulado"):
            continue

        normas_api.append({
            "idBoe": id_boe,
            "titulo": meta.get("titulo", id_boe),
            "rango": meta.get("rango", ""),
            "ambito": meta.get("ambito", ""),
            "relevancia": meta.get("relevancia", 2),
            "alias": meta.get("alias", []),
            "fechaPublicacion": meta.get("fechaPublicacion", ""),
            "fechaVigencia": meta.get("fechaVigencia", ""),
            "fechaActualizacionBoe": meta.get("fechaActualizacionBoe", ""),
            "estatusDerogacion": meta.get("estatusDerogacion", ""),
            "fechaDerogacion": meta.get("fechaDerogacion", ""),
            "totalArticulos": meta.get("totalArticulos", 0),
            "totalBloques": meta.get("totalBloques", 1),
            "urlPublica": f"{SITE_URL}/l/{id_boe}/title1",
            "urlApiIndice": f"{SITE_URL}/api/v1/normas/{id_boe}.json",
        })

        destino_norma = API_NORMAS_DIR / f"{id_boe}.json"
        if meta.get("seoPendiente", True) or not destino_norma.exists():
            indice_path = core.LEYES_DIR / id_boe / "indice.js"
            indice = core.leer_js_global(indice_path, None)
            if isinstance(indice, dict) and indice.get("articulos"):
                bloques = agrupar_articulos_en_bloques(indice["articulos"])
                payload_norma = {
                    "idBoe": id_boe,
                    "titulo": indice.get("titulo", meta.get("titulo", id_boe)),
                    "rango": indice.get("rango", ""),
                    "ambito": indice.get("ambito", ""),
                    "relevancia": meta.get("relevancia", 2),
                    "alias": meta.get("alias", []),
                    "fechaPublicacion": indice.get("fechaPublicacion", ""),
                    "fechaVigencia": indice.get("fechaVigencia", ""),
                    "fechaActualizacionBoe": indice.get("fechaActualizacionBoe", ""),
                    "estatusDerogacion": indice.get("estatusDerogacion", ""),
                    "fechaDerogacion": indice.get("fechaDerogacion", ""),
                    "urlPublica": f"{SITE_URL}/l/{id_boe}/title1",
                    "bloques": [
                        {
                            "slug": b["slug"],
                            "nombre": b["nombre"],
                            "totalArticulos": len(b["articulos"]),
                            "urlMarkdown": f"{SITE_URL}/leyes/{id_boe}/{b['slug']}.md",
                            "urlPublica": f"{SITE_URL}/l/{id_boe}/{b['slug']}",
                            "articulos": [
                                {"id": a["id"], "titulo": a["titulo"], "derogado": bool(a.get("derogado"))}
                                for a in b["articulos"]
                            ],
                        }
                        for b in bloques
                    ],
                }
                destino_norma.write_text(
                    json.dumps(payload_norma, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8",
                )
                normas_json_escritas += 1

    catalogo_payload = {
        "actualizado": hoy_iso,
        "siteUrl": SITE_URL,
        "totalNormas": len(normas_api),
        "normas": normas_api,
    }
    (API_DIR / "catalogo.json").write_text(
        json.dumps(catalogo_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    novedades_js = core.LEYES_DIR / "novedades_30d.js"
    if novedades_js.exists():
        nov_data = core.leer_js_global(novedades_js, None)
        if isinstance(nov_data, dict):
            (API_DIR / "novedades.json").write_text(
                json.dumps(nov_data, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )

    openapi_spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "API Estática de Legislación Española Consolidada (BOE)",
            "version": "1.0.0",
            "description": (
                "API estática de solo lectura con legislación consolidada del BOE en JSON y Markdown "
                "agrupado por Títulos, con historial de redacciones anteriores."
            ),
        },
        "servers": [{"url": SITE_URL}],
        "paths": {
            "/api/v1/catalogo.json": {
                "get": {
                    "operationId": "getCatalogo",
                    "summary": "Lista todas las normas consolidadas indexadas, su relevancia y alias.",
                    "responses": {
                        "200": {
                            "description": "Catálogo completo de normas.",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
            },
            "/api/v1/novedades.json": {
                "get": {
                    "operationId": "getNovedades",
                    "summary": "Devuelve las novedades normativas de los últimos 30 días y vacatio legis.",
                    "responses": {
                        "200": {
                            "description": "Listado de novedades recientes.",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
            },
            "/api/v1/normas/{idBoe}.json": {
                "get": {
                    "operationId": "getIndiceNorma",
                    "summary": "Devuelve la estructura por Títulos y artículos de una norma concreta.",
                    "parameters": [
                        {
                            "name": "idBoe",
                            "in": "path",
                            "required": True,
                            "description": "Identificador oficial BOE (ej. BOE-A-1889-4763).",
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "Índice estructurado de la norma.",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
            },
            "/leyes/{idBoe}/{bloque}.md": {
                "get": {
                    "operationId": "getBloqueMarkdown",
                    "summary": "Devuelve el texto consolidado en Markdown (con historial) de un Título/bloque.",
                    "parameters": [
                        {
                            "name": "idBoe",
                            "in": "path",
                            "required": True,
                            "description": "Identificador oficial BOE (ej. BOE-A-1889-4763).",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "bloque",
                            "in": "path",
                            "required": True,
                            "description": "Slug del bloque/Título (ej. title1, title2).",
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Texto consolidado en formato Markdown.",
                            "content": {"text/markdown": {"schema": {"type": "string"}}},
                        }
                    },
                }
            },
        },
    }
    OPENAPI_FILE.write_text(
        json.dumps(openapi_spec, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return normas_json_escritas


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
    PRERENDER_DIR.mkdir(parents=True, exist_ok=True)
    plantilla = INDEX_HTML_TEMPLATE.read_text(encoding="utf-8") if INDEX_HTML_TEMPLATE.exists() else ""
    urls_sitemap: list[tuple[str, str, str]] = [
        (f"{SITE_URL}/", core.ahora_utc().strftime("%Y-%m-%d"), "1.0"),
        (f"{SITE_URL}/novedades", core.ahora_utc().strftime("%Y-%m-%d"), "0.8"),
        (f"{SITE_URL}/tablon", core.ahora_utc().strftime("%Y-%m-%d"), "0.8"),
    ]

    paginas_prerender = 0
    ids_validos = set(catalogo.keys())

    for item in PRERENDER_DIR.iterdir():
        if item.is_dir() and item.name not in ids_validos:
            shutil.rmtree(item, ignore_errors=True)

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

        es_derogada = meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S"
        prioridad = "0.4" if es_derogada else ("0.9" if meta.get("relevancia", 2) >= 5 else "0.7")

        for bloque in bloques:
            ruta_rel = f"l/{id_boe}/{bloque['slug']}"
            url_canonica = f"{SITE_URL}/{ruta_rel}"
            urls_sitemap.append((url_canonica, lastmod, prioridad))

            destino_html = PRERENDER_DIR / id_boe / bloque["slug"] / "index.html"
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
                    "url": url_canonica,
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


def actualizar_indice_busqueda(catalogo: dict[str, dict], lote_max: int = 80) -> int:
    SEARCH_DIR.mkdir(parents=True, exist_ok=True)
    pendientes = [
        meta for meta in catalogo.values()
        if not meta.get("sinArticulado") and not meta.get("busquedaIndexada")
    ]
    if not pendientes:
        return 0

    lote = pendientes[:lote_max]
    cambios_por_shard: dict[str, dict[str, list[list[str]]]] = defaultdict(lambda: defaultdict(list))

    for meta in lote:
        id_boe = meta["idBoe"]
        carpeta = core.LEYES_DIR / id_boe
        indice = core.leer_js_global(carpeta / "indice.js", None)
        if not isinstance(indice, dict) or not indice.get("articulos"):
            meta["busquedaIndexada"] = True
            continue

        articulos_md = core.leer_articulos_norma_md(carpeta)
        bloques = agrupar_articulos_en_bloques(indice["articulos"])
        art_a_bloque: dict[str, str] = {}
        for b in bloques:
            for a in b["articulos"]:
                art_a_bloque[a["id"]] = b["slug"]

        for art in indice["articulos"]:
            if art.get("derogado"):
                continue
            texto_articulo = articulos_md.get(art["id"], "")
            if not texto_articulo:
                continue

            texto_vigente = texto_articulo.split(core.MARCADOR_HISTORIAL, 1)[0]
            tokens = tokenizar_texto(texto_vigente)
            bloque_slug = art_a_bloque.get(art["id"], "title1")
            ref_doc = [id_boe, bloque_slug, art["id"], art.get("titulo", "")[:55]]

            for tok in tokens:
                shard = tok[:2]
                if len(cambios_por_shard[shard][tok]) < 120:
                    cambios_por_shard[shard][tok].append(ref_doc)

        meta["busquedaIndexada"] = True

    for shard, nuevos_tokens in cambios_por_shard.items():
        ruta_shard = SEARCH_DIR / f"{shard}.js"
        existente = core.leer_js_global(ruta_shard, {})
        if not isinstance(existente, dict):
            existente = {}

        for tok, refs in nuevos_tokens.items():
            prev_refs = existente.get(tok, [])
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
    borradas = limpiar_carpetas_raiz_boe()
    generar_robots_txt()
    generar_llms_txt(catalogo)

    if not catalogo:
        print("SEO/Buscador/IA: catálogo vacío, robots.txt y llms.txt generados.")
        return 0

    enriquecer_catalogo_relevancia(catalogo)
    api_escritas = generar_api_estatica(catalogo)
    prerendered = generar_seo_estatico(catalogo)
    indexadas_busq = actualizar_indice_busqueda(catalogo, lote_max=80)
    core.guardar_catalogo(catalogo)

    print(
        f"SEO, IA, API y Buscador: {borradas} carpetas raíz BOE-* limpiadas | "
        f"{api_escritas} índices JSON generados en /api/v1/normas/ | "
        f"{prerendered} páginas HTML prerenderizadas en /l/ | "
        f"{indexadas_busq} normas añadidas al índice de búsqueda fragmentado."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
