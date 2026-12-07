#!/usr/bin/env python3
"""
Núcleo compartido para la API de Legislación Consolidada del BOE.
100% librería estándar de Python y salida estática en .js + .md agrupados por Título.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LEYES_DIR = BASE_DIR / "leyes"

CATALOGO_FILE = LEYES_DIR / "catalogo_boe.js"
NOVEDADES_FILE = LEYES_DIR / "novedades_30d.js"
TABLON_FILE = LEYES_DIR / "tablon_cambios.js"
REMISIONES_FILE = LEYES_DIR / "remisiones.js"

API_LISTA = "https://www.boe.es/datosabiertos/api/legislacion-consolidada"
API_ID_BASE = "https://www.boe.es/datosabiertos/api/legislacion-consolidada/id"

MARCADOR_HISTORIAL = "<!-- HISTORIAL_BOE -->"
CABECERA_HISTORIAL = "## 📜 Historial de redacciones anteriores"
RX_MARCADOR_ART = re.compile(r"(?m)^<!--\s*ART:([a-zA-Z0-9_-]+)\s*-->\s*$")

HEADERS_BASE = {
    "User-Agent": "Mozilla/5.0 (compatible; BCloudLegislacion/2.0; +https://github.com)"
}

ORDINAL_LATINO = (
    r"(?:bis|ter|qu[aá]ter|quinquies|sexies|septies|octies|"
    r"novies|decies|undecies|duodecies|terdecies|quaterdecies)"
)

PATRON_ARTICULO_INICIO = re.compile(r"^(?:art[íi]culos?|arts?\.?)\b", re.IGNORECASE)

PATRON_DEROGADO = re.compile(
    r"\b(?:derogad[oa]s?|suprimid[oa]s?|sin\s+contenido|anulad[oa]s?|"
    r"declarad[oa]s?\s+inconstitucional(?:es)?|dejado\s+sin\s+efecto)\b",
    re.IGNORECASE,
)

PALABRAS_NOTA_MOD = (
    "modifica", "añade", "redacción", "deroga", "suprime",
    "renumera", "anula", "inconstitucional", "corrección de errores",
)


# ---------------------------------------------------------------------------
# Utilidades de serialización JS estática (cero CORS en GitHub Pages)
# ---------------------------------------------------------------------------


def escribir_js_global(ruta_js: Path, expresion_destino: str, datos: object, comentario: str = "") -> None:
    ruta_js.parent.mkdir(parents=True, exist_ok=True)
    cabecera = f"// {comentario}\n" if comentario else "// Generado automáticamente. No editar a mano.\n"
    prefijo = ""
    if "[" in expresion_destino:
        objeto_padre = expresion_destino.split("[", 1)[0]
        prefijo = f"{objeto_padre} = {objeto_padre} || {{}};\n"

    cuerpo = json.dumps(datos, ensure_ascii=False, indent=2)
    ruta_js.write_text(f"{cabecera}{prefijo}{expresion_destino} = {cuerpo};\n", encoding="utf-8")


def leer_js_global(ruta_js: Path, por_defecto: object = None) -> object:
    if not ruta_js.exists():
        return por_defecto
    try:
        txt = ruta_js.read_text(encoding="utf-8")
        m = re.search(r"=\s*([\{\[].*[\}\]])\s*;?\s*$", txt, re.DOTALL)
        if not m:
            return por_defecto
        return json.loads(m.group(1))
    except Exception:
        return por_defecto


# ---------------------------------------------------------------------------
# Utilidades de fechas, texto y slugs jurídicos
# ---------------------------------------------------------------------------


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def fmt_fecha(aaaammdd: str) -> str:
    if len(aaaammdd) == 8 and aaaammdd.isdigit():
        return f"{aaaammdd[:4]}-{aaaammdd[4:6]}-{aaaammdd[6:]}"
    return aaaammdd


def hace_mas_de_10_anos(fecha_aaaammdd: str, ref_dt: datetime | None = None) -> bool:
    if not fecha_aaaammdd or len(fecha_aaaammdd) != 8 or not fecha_aaaammdd.isdigit():
        return False
    ref = ref_dt or ahora_utc()
    try:
        limite = ref.replace(year=ref.year - 10)
    except ValueError:
        limite = ref.replace(year=ref.year - 10, day=28)
    return fecha_aaaammdd < limite.strftime("%Y%m%d")


def slugify(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    texto = re.sub(r"[^a-zA-Z0-9]+", "-", texto.lower()).strip("-")
    return texto or "item"


def slug_articulo(encabezado: str) -> str:
    m = re.search(
        rf"(?:art[íi]culo|art\.?)\s+"
        rf"(\d+(?:\s+{ORDINAL_LATINO}(?:\s+(?:[a-z]|\d+)(?=\s*[\.\-\–\—\:\(\[]|\s*$))?|"
        rf"\s+[a-z](?=\s*[\.\-\–\—\:\(\[]|\s*$))?)",
        encabezado,
        re.IGNORECASE,
    )
    if m:
        return f"art-{slugify(m.group(1))}"
    return slugify(encabezado.strip().rstrip("."))[:60]


def extraer_numeros_agrupados(titulo: str) -> list[int]:
    m = re.match(
        r"^(?:art[íi]culos|arts\.?)\s+([\d\s,yal]+?)"
        r"(?=\s*(?:[\.\(\[\-\–\—\:]|derogad|suprimid|sin\s+contenido|anulad)|\s*$)",
        titulo,
        re.IGNORECASE,
    )
    if not m:
        return []
    expr = m.group(1).strip()
    if not re.search(r"\b(?:a|al|y)\b|,", expr, re.IGNORECASE):
        return []

    numeros: list[int] = []
    for parte in re.split(r"\s*,\s*|\s+y\s+", expr, flags=re.IGNORECASE):
        parte = parte.strip()
        if not parte:
            continue
        rango = re.fullmatch(r"(\d+)\s+(?:a|al)\s+(\d+)", parte, re.IGNORECASE)
        if rango:
            ini, fin = int(rango.group(1)), int(rango.group(2))
            if ini <= fin and (fin - ini) <= 300:
                numeros.extend(range(ini, fin + 1))
            else:
                return []
        elif parte.isdigit():
            numeros.append(int(parte))
        else:
            return []
    return numeros if len(numeros) > 1 else []


def es_articulo_derogado(titulo: str, cuerpo: str) -> bool:
    if PATRON_DEROGADO.search(titulo):
        return True
    if len(cuerpo) <= 120 and PATRON_DEROGADO.search(cuerpo):
        return True
    return False


def texto_derogado_por_defecto(titulo: str) -> str:
    m = re.search(r"\(([^)]+)\)", titulo)
    if m and PATRON_DEROGADO.search(m.group(1)):
        return f"({m.group(1).strip()})"
    return "(Derogado)"


def normalizar_hash(texto: str) -> str:
    limpio = re.sub(r"\s+", " ", texto).strip()
    return hashlib.sha256(limpio.encode("utf-8")).hexdigest()


def tabla_a_markdown(filas: list[list[str]]) -> str:
    filas_limpias = [
        [c.replace("|", "\\|").strip() for c in fila]
        for fila in filas
        if any(c.strip() for c in fila)
    ]
    if not filas_limpias:
        return ""
    num_cols = max(len(f) for f in filas_limpias)
    normalizadas = [f + [""] * (num_cols - len(f)) for f in filas_limpias]
    lineas = [
        "| " + " | ".join(normalizadas[0]) + " |",
        "| " + " | ".join(["---"] * num_cols) + " |",
    ]
    for fila in normalizadas[1:]:
        lineas.append("| " + " | ".join(fila) + " |")
    return "\n".join(lineas)


# ---------------------------------------------------------------------------
# Cliente HTTP API BOE
# ---------------------------------------------------------------------------


def http_get(url: str, accept: str = "application/json", timeout: int = 40, reintentos: int = 3) -> str:
    headers = dict(HEADERS_BASE)
    headers["Accept"] = accept
    ultimo_error: Exception | None = None

    for intento in range(reintentos):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500 and exc.code != 429:
                raise
            ultimo_error = exc
        except Exception as exc:
            ultimo_error = exc

        if intento < reintentos - 1:
            time.sleep(2.0 * (intento + 1))

    raise ultimo_error  # type: ignore[misc]


def obtener_catalogo_remoto_boe() -> list[dict]:
    raw = http_get(f"{API_LISTA}?limit=-1", accept="application/json", timeout=60)
    payload = json.loads(raw)
    data = payload.get("data")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for clave in ("lista", "normas", "items", "resultados"):
            if isinstance(data.get(clave), list):
                return data[clave]
    return []


def descargar_texto_xml(id_boe: str) -> str:
    return http_get(f"{API_ID_BASE}/{id_boe}/texto", accept="application/xml", timeout=45)


def descargar_metadatos_json(id_boe: str) -> dict:
    """Consulta /id/{id}/metadatos donde el BOE devuelve estatus_derogacion, fecha_derogacion y fecha_anulacion."""
    try:
        raw = http_get(f"{API_ID_BASE}/{id_boe}/metadatos", accept="application/json", timeout=25)
        payload = json.loads(raw)
        data = payload.get("data") or {}
        if isinstance(data, dict) and isinstance(data.get("metadatos"), dict):
            return data["metadatos"]
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def descargar_analisis_json(id_boe: str) -> dict:
    try:
        raw = http_get(f"{API_ID_BASE}/{id_boe}/analisis", accept="application/json", timeout=25)
        payload = json.loads(raw)
        data = payload.get("data") or {}
        if isinstance(data, dict) and isinstance(data.get("analisis"), dict):
            return data["analisis"]
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Parser XML del BOE (Vigente + Vacatio Legis por artículo + Historial)
# ---------------------------------------------------------------------------


def tag_local(el: ET.Element) -> str:
    return el.tag.split("}")[-1].lower() if isinstance(el.tag, str) else ""


def limpiar_texto_xml(el: ET.Element) -> str:
    partes: list[str] = []

    def recorrer(nodo: ET.Element) -> None:
        if tag_local(nodo) == "br":
            partes.append(" ")
        if nodo.text:
            partes.append(nodo.text)
        for hijo in nodo:
            recorrer(hijo)
            if hijo.tail:
                partes.append(hijo.tail)

    recorrer(el)
    return " ".join("".join(partes).split())


def tabla_xml_a_markdown(table_el: ET.Element) -> str:
    filas: list[list[str]] = []
    for tr in table_el.iter():
        if tag_local(tr) != "tr":
            continue
        celdas = [limpiar_texto_xml(td) for td in tr if tag_local(td) in ("th", "td")]
        if celdas:
            filas.append(celdas)
    return tabla_a_markdown(filas)


def actualizar_jerarquia_por_texto(jerarquia: dict[str, str], texto: str) -> None:
    t = texto.strip()
    if not t:
        return
    if re.match(r"^LIBRO\b", t, re.IGNORECASE):
        jerarquia.update({"libro": t, "titulo": "", "capitulo": "", "seccion": ""})
    elif re.match(r"^T[ÍI]TULO\b", t, re.IGNORECASE):
        jerarquia.update({"titulo": t, "capitulo": "", "seccion": ""})
    elif re.match(r"^CAP[ÍI]TULO\b", t, re.IGNORECASE):
        jerarquia.update({"capitulo": t, "seccion": ""})
    elif re.match(r"^SECCI[ÓO]N\b", t, re.IGNORECASE):
        jerarquia["seccion"] = t


def actualizar_jerarquia_xml(jerarquia: dict[str, str], version_el: ET.Element, titulo_bloque: str) -> None:
    p_elems = [el for el in version_el.iter() if tag_local(el) == "p"]

    def buscar_por_clase(patron: str) -> list[str]:
        rx = re.compile(patron, re.IGNORECASE)
        return [
            limpiar_texto_xml(p)
            for p in p_elems
            if rx.search(p.attrib.get("class", "")) and limpiar_texto_xml(p)
        ]

    libro_p = buscar_por_clase(r"\blibro(?:_num|_tit)?\b")
    tit_p = buscar_por_clase(r"\btitulo_num\b") + buscar_por_clase(r"\btitulo_tit\b")
    cap_p = buscar_por_clase(r"\bcapitulo_num\b") + buscar_por_clase(r"\bcapitulo_tit\b")
    sec_p = buscar_por_clase(r"\bseccion(?:_num|_tit)?\b")

    actualizado = False
    if libro_p:
        jerarquia.update({"libro": " — ".join(libro_p), "titulo": "", "capitulo": "", "seccion": ""})
        actualizado = True
    if tit_p:
        jerarquia.update({"titulo": " — ".join(tit_p), "capitulo": "", "seccion": ""})
        actualizado = True
    if cap_p:
        jerarquia.update({"capitulo": " — ".join(cap_p), "seccion": ""})
        actualizado = True
    if sec_p:
        jerarquia["seccion"] = " — ".join(sec_p)
        actualizado = True

    if not actualizado:
        textos = [limpiar_texto_xml(p) for p in p_elems if limpiar_texto_xml(p)]
        actualizar_jerarquia_por_texto(jerarquia, " — ".join(textos) if textos else titulo_bloque)


def extraer_nota_mod_xml(version_el: ET.Element) -> str:
    notas: list[str] = []
    for child in version_el:
        if tag_local(child) == "blockquote":
            for p in child.iter():
                if tag_local(p) == "p":
                    txt = limpiar_texto_xml(p)
                    if txt:
                        notas.append(txt)
            if not notas:
                txt_bq = limpiar_texto_xml(child)
                if txt_bq:
                    notas.append(txt_bq)

    for nota in notas:
        if any(k in nota.lower() for k in PALABRAS_NOTA_MOD):
            return nota
    if notas:
        return notas[0]

    id_norma = (version_el.attrib.get("id_norma") or "").strip()
    f_vig = (version_el.attrib.get("fecha_vigencia") or "").strip()
    if id_norma and len(f_vig) == 8:
        return f"Ref. {id_norma} (vigencia {fmt_fecha(f_vig)})"
    return ""


def _renderizar_version_xml(version_el: ET.Element, titulo_fallback: str) -> tuple[str, str, str]:
    titulo_el = None
    for child in version_el:
        if tag_local(child) == "p" and re.search(r"\barticulo\b", child.attrib.get("class", ""), re.I):
            titulo_el = child
            break

    titulo = limpiar_texto_xml(titulo_el) if titulo_el is not None else titulo_fallback
    if not PATRON_ARTICULO_INICIO.match(titulo):
        return "", "", ""

    nota_mod = extraer_nota_mod_xml(version_el)
    parrafos_md: list[str] = []

    for child in version_el:
        if child is titulo_el:
            continue
        tag = tag_local(child)
        if tag == "blockquote":
            continue
        if tag == "table":
            md_t = tabla_xml_a_markdown(child)
            if md_t:
                parrafos_md.extend([md_t, ""])
            continue
        if tag in ("ul", "ol"):
            for li in child.iter():
                if tag_local(li) == "li":
                    txt_li = limpiar_texto_xml(li)
                    if txt_li:
                        parrafos_md.append(f"- {txt_li}")
            parrafos_md.append("")
            continue
        if tag == "p":
            clases = child.attrib.get("class", "").lower().split()
            if any(c in ("pie_unico", "nota", "nota_pie", "linksubir") for c in clases):
                continue
            txt = limpiar_texto_xml(child)
            if txt:
                parrafos_md.extend([txt, ""])

    cuerpo = "\n".join(parrafos_md).strip()
    if not cuerpo and PATRON_DEROGADO.search(titulo):
        cuerpo = texto_derogado_por_defecto(titulo)

    return titulo, cuerpo, nota_mod


def parsear_norma_xml_completa(xml_str: str, hoy_aaaammdd: str) -> tuple[list[dict], str]:
    root = ET.fromstring(xml_str)
    status_code = root.findtext("./status/code")
    if status_code and status_code.strip() != "200":
        raise RuntimeError(f"API BOE devolvió status {status_code}")

    texto_node = root.find("./data/texto")
    if texto_node is None:
        return [], ""

    articulos: list[dict] = []
    historial_caducados: dict[str, list[str]] = {}
    hashes_caducados: dict[str, set[str]] = {}
    proxima_vigencia_ley = ""
    jerarquia = {"libro": "", "titulo": "", "capitulo": "", "seccion": ""}

    for bloque in texto_node:
        if tag_local(bloque) != "bloque":
            continue

        tipo = (bloque.attrib.get("tipo") or "").strip().lower()
        titulo_attr = " ".join((bloque.attrib.get("titulo") or "").split())
        fecha_cad = (bloque.attrib.get("fecha_caducidad") or "").strip()

        if len(fecha_cad) == 8 and fecha_cad.isdigit() and fecha_cad <= hoy_aaaammdd:
            if tipo in ("precepto", "parte_dispositiva", ""):
                vers_cad = [
                    ((v.attrib.get("fecha_vigencia") or v.attrib.get("fecha_publicacion") or "").strip(), idx, v)
                    for idx, v in enumerate(bloque)
                    if tag_local(v) == "version"
                ]
                vers_cad.sort(key=lambda item: (item[0], item[1]))
                for i in range(len(vers_cad) - 1, -1, -1):
                    f_ini, _, ver_ant = vers_cad[i]
                    f_fin = vers_cad[i + 1][0] if i + 1 < len(vers_cad) else fecha_cad
                    tit_ant, cuerpo_ant, nota_ant = _renderizar_version_xml(ver_ant, titulo_attr)
                    if not tit_ant or not cuerpo_ant:
                        continue
                    if es_articulo_derogado(tit_ant, cuerpo_ant) and len(cuerpo_ant) <= 40:
                        continue
                    slug_cad = slug_articulo(tit_ant)
                    md_ant = f"# {tit_ant}\n\n{cuerpo_ant}".strip()
                    h_ant = normalizar_hash(md_ant)
                    seen_h = hashes_caducados.setdefault(slug_cad, set())
                    if h_ant in seen_h:
                        continue
                    seen_h.add(h_ant)

                    id_norma_ant = (ver_ant.attrib.get("id_norma") or "").strip()
                    info_extra = []
                    if f_ini:
                        info_extra.append(f"en vigor desde {fmt_fecha(f_ini)}")
                    if id_norma_ant:
                        info_extra.append(f"redacción {id_norma_ant}")
                    if nota_ant and not nota_ant.startswith("Ref. BOE-"):
                        info_extra.append(nota_ant)
                    sufijo = f" — {' | '.join(info_extra)}" if info_extra else ""
                    cierre = fmt_fecha(f_fin) if f_fin else fmt_fecha(fecha_cad)
                    historial_caducados.setdefault(slug_cad, []).append(
                        f"### Anterior (vigente hasta el {cierre}{sufijo})\n\n{md_ant}"
                    )
            continue
        versiones = [el for el in bloque if tag_local(el) == "version"]
        if not versiones:
            continue

        vigentes: list[tuple[str, int, ET.Element]] = []
        futuras: list[tuple[str, int, ET.Element]] = []

        for idx, ver in enumerate(versiones):
            f_vig = (ver.attrib.get("fecha_vigencia") or "").strip()
            f_pub = (ver.attrib.get("fecha_publicacion") or "").strip()
            if len(f_vig) == 8 and f_vig.isdigit() and f_vig > hoy_aaaammdd:
                futuras.append((f_vig, idx, ver))
            else:
                vigentes.append((f_vig or f_pub or "", idx, ver))

        prox_vig_bloque = min((f for f, _, _ in futuras), default="")
        if prox_vig_bloque and (not proxima_vigencia_ley or prox_vig_bloque < proxima_vigencia_ley):
            proxima_vigencia_ley = prox_vig_bloque

        if vigentes:
            vigentes.sort(key=lambda item: (item[0], item[1]))
            ver_actual = vigentes[-1][2]
            versiones_pasadas = vigentes[:-1]
        else:
            futuras.sort(key=lambda item: (item[0], item[1]))
            ver_actual = futuras[0][2]
            versiones_pasadas = []

        if tipo == "encabezado":
            actualizar_jerarquia_xml(jerarquia, ver_actual, titulo_attr)
            continue

        if tipo not in ("precepto", "parte_dispositiva", ""):
            continue

        titulo, cuerpo, nota_mod = _renderizar_version_xml(ver_actual, titulo_attr)
        if not titulo or not cuerpo:
            continue

        entradas_hist: list[str] = []
        hashes_hist: set[str] = {normalizar_hash(f"# {titulo}\n\n{cuerpo}")}

        for i in range(len(versiones_pasadas) - 1, -1, -1):
            f_ini, _, ver_ant = versiones_pasadas[i]
            f_fin = vigentes[i + 1][0]
            tit_ant, cuerpo_ant, nota_ant = _renderizar_version_xml(ver_ant, titulo_attr)
            if not tit_ant or not cuerpo_ant:
                continue

            md_ant = f"# {tit_ant}\n\n{cuerpo_ant}".strip()
            h_ant = normalizar_hash(md_ant)
            if h_ant in hashes_hist:
                continue
            hashes_hist.add(h_ant)

            id_norma_ant = (ver_ant.attrib.get("id_norma") or "").strip()
            info_extra = []
            if f_ini:
                info_extra.append(f"en vigor desde {fmt_fecha(f_ini)}")
            if id_norma_ant:
                info_extra.append(f"redacción {id_norma_ant}")
            if nota_ant and not nota_ant.startswith("Ref. BOE-"):
                info_extra.append(nota_ant)

            sufijo = f" — {' | '.join(info_extra)}" if info_extra else ""
            cierre = fmt_fecha(f_fin) if f_fin else "reforma anterior"
            entradas_hist.append(
                f"### Anterior (vigente hasta el {cierre}{sufijo})\n\n{md_ant}"
            )

        nums_agrupados = extraer_numeros_agrupados(titulo)
        if nums_agrupados:
            derogado = es_articulo_derogado(titulo, cuerpo)
            for num in nums_agrupados:
                tit_ind = f"Artículo {num}."
                articulos.append({
                    "slug": f"art-{num}",
                    "titulo": tit_ind,
                    "markdown": f"# {tit_ind}\n\n{cuerpo}",
                    "historial_md": list(entradas_hist),
                    "libro": jerarquia["libro"],
                    "tituloNorma": jerarquia["titulo"],
                    "capitulo": jerarquia["capitulo"],
                    "seccion": jerarquia["seccion"],
                    "notaMod": nota_mod,
                    "derogado": derogado,
                    "proximaVigencia": prox_vig_bloque,
                })
        else:
            articulos.append({
                "slug": slug_articulo(titulo),
                "titulo": titulo,
                "markdown": f"# {titulo}\n\n{cuerpo}".strip(),
                "historial_md": list(entradas_hist),
                "libro": jerarquia["libro"],
                "tituloNorma": jerarquia["titulo"],
                "capitulo": jerarquia["capitulo"],
                "seccion": jerarquia["seccion"],
                "notaMod": nota_mod,
                "derogado": es_articulo_derogado(titulo, cuerpo),
                "proximaVigencia": prox_vig_bloque,
            })

    if historial_caducados:
        for art in articulos:
            extras = historial_caducados.get(art["slug"])
            if not extras:
                continue
            existentes = {normalizar_hash(h) for h in art["historial_md"]}
            for ent in extras:
                if normalizar_hash(ent) not in existentes:
                    art["historial_md"].append(ent)
                    existentes.add(normalizar_hash(ent))

    vistos: dict[str, int] = {}
    for art in articulos:
        base = art["slug"]
        if base in vistos:
            vistos[base] += 1
            art["slug"] = f"{base}-{vistos[base]}"
        else:
            vistos[base] = 1

    return articulos, proxima_vigencia_ley


# ---------------------------------------------------------------------------
# Agrupación por Título/Bloque y lectura/escritura compacta en titleN.md
# ---------------------------------------------------------------------------


def agrupar_articulos_por_titulo(articulos: list[dict]) -> list[dict]:
    """Agrupa los artículos en bloques lógicos (title1, title2...) para compartir un único .md."""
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


def parsear_bloque_md(contenido_md: str) -> dict[str, str]:
    """Divide un titleN.md con marcadores <!-- ART:slug --> en {slug: markdown_completo}."""
    matches = list(RX_MARCADOR_ART.finditer(contenido_md))
    if not matches:
        return {}
    resultado: dict[str, str] = {}
    for i, m in enumerate(matches):
        slug = m.group(1)
        ini = m.end()
        fin = matches[i + 1].start() if i + 1 < len(matches) else len(contenido_md)
        resultado[slug] = contenido_md[ini:fin].strip()
    return resultado


def leer_articulos_norma_md(carpeta_norma: Path) -> dict[str, str]:
    """
    Carga todos los artículos de una norma desde sus titleN.md agrupados
    (y soporta archivos individuales art-*.md heredados si aún existieran).
    """
    articulos_md: dict[str, str] = {}
    if not carpeta_norma.exists():
        return articulos_md

    for ruta_title in sorted(carpeta_norma.glob("title*.md")):
        parsed = parsear_bloque_md(ruta_title.read_text(encoding="utf-8"))
        articulos_md.update(parsed)

    for ruta_art in sorted(carpeta_norma.glob("*.md")):
        if ruta_art.name.startswith("title"):
            continue
        slug = ruta_art.stem
        if slug not in articulos_md:
            articulos_md[slug] = ruta_art.read_text(encoding="utf-8").strip()

    return articulos_md


def construir_contenido_articulo_md(
    contenido_previo_art: str,
    nuevo_md: str,
    entradas_hist_xml: list[str],
    fecha_hoy: str,
    nota_mod: str = "",
) -> tuple[str, bool, bool]:
    """Genera el bloque Markdown de un artículo individual (vigente + <!-- HISTORIAL_BOE -->)."""
    vigente_anterior = ""
    historial_previo = ""

    if contenido_previo_art:
        if MARCADOR_HISTORIAL in contenido_previo_art:
            vigente_anterior, historial_previo = contenido_previo_art.split(MARCADOR_HISTORIAL, 1)
            vigente_anterior = vigente_anterior.strip()
            historial_previo = historial_previo.strip()
            if historial_previo.startswith(CABECERA_HISTORIAL):
                historial_previo = historial_previo[len(CABECERA_HISTORIAL):].strip()
        else:
            vigente_anterior = contenido_previo_art.strip()

    cambio_vigente = not vigente_anterior or (
        normalizar_hash(vigente_anterior) != normalizar_hash(nuevo_md)
    )

    bloques_historial: list[str] = []

    if vigente_anterior and cambio_vigente:
        detalle = f" — Nota BOE: {nota_mod}" if nota_mod else ""
        bloques_historial.append(
            f"### Anterior (redacción modificada aprox. el {fecha_hoy}{detalle})\n\n{vigente_anterior}"
        )

    if historial_previo:
        bloques_historial.append(historial_previo)
    elif entradas_hist_xml:
        bloques_historial.extend(entradas_hist_xml)

    tiene_hist = bool(bloques_historial)
    if tiene_hist:
        cuerpo_hist = "\n\n---\n\n".join(bloques_historial)
        final_art = f"{nuevo_md.strip()}\n\n{MARCADOR_HISTORIAL}\n\n{CABECERA_HISTORIAL}\n\n{cuerpo_hist}"
    else:
        final_art = nuevo_md.strip()

    hubo_cambio = contenido_previo_art.strip() != final_art.strip()
    return final_art, hubo_cambio, tiene_hist


def guardar_bloque_title_md(ruta_title: Path, entradas_articulos: list[tuple[str, str]]) -> bool:
    """Escribe un archivo titleN.md con todos sus artículos delimitados por <!-- ART:slug -->."""
    secciones = [f"<!-- ART:{slug} -->\n{contenido.strip()}" for slug, contenido in entradas_articulos]
    final_md = "\n\n".join(secciones).strip() + "\n"
    if ruta_title.exists() and ruta_title.read_text(encoding="utf-8") == final_md:
        return False
    ruta_title.parent.mkdir(parents=True, exist_ok=True)
    ruta_title.write_text(final_md, encoding="utf-8")
    return True


def cargar_catalogo() -> dict[str, dict]:
    data = leer_js_global(CATALOGO_FILE, {})
    if isinstance(data, dict):
        return data.get("normas", {})
    return {}


def guardar_catalogo(normas: dict[str, dict], meta_extra: dict | None = None) -> None:
    payload = {
        "actualizado": ahora_utc().isoformat(),
        "totalNormas": len(normas),
        "meta": meta_extra or {},
        "normas": normas,
    }
    escribir_js_global(
        CATALOGO_FILE,
        "window.BOE_CATALOGO",
        payload,
        "Catálogo maestro de legislación consolidada BOE.",
    )
