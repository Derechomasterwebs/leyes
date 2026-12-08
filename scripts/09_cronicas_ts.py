#!/usr/bin/env python3
"""
Paso 9 (manual y autónomo): Ingesta de Crónicas Anuales de Jurisprudencia del TS.
- Crea `entradas_cronicas/` con `LEEME.txt` en la primera ejecución.
- Procesa cada PDF colocado en `entradas_cronicas/`, extrae las reseñas/notas,
  las maqueta en Markdown dentro de `j/<anio>/<sala>/` y las vincula con las
  leyes y artículos del catálogo en `j/notas_ts.js`.
- Usa Groq API de forma inteligente (solo en notas huérfanas o largas) con
  control de tamaño y cuota, sin depender de ella si no hay clave o hay 429.
- Borra cada PDF una vez procesado correctamente.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

ENTRADAS_DIR = core.BASE_DIR / "entradas_cronicas"
LEEME_FILE = ENTRADAS_DIR / "LEEME.txt"
JURIS_DIR = core.BASE_DIR / "j"
NOTAS_JS_FILE = JURIS_DIR / "notas_ts.js"

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
PAUSA_GROQ_SEG = 2.2
MAX_CHARS_GROQ = 1800

# Siglas jurídicas frecuentes en Crónicas del TS -> idBoe
ALIAS_JURISPRUDENCIA: dict[str, str] = {
    "ce": "BOE-A-1978-31229",
    "constitucion": "BOE-A-1978-31229",
    "constitucion espanola": "BOE-A-1978-31229",
    "cc": "BOE-A-1889-4763",
    "codigo civil": "BOE-A-1889-4763",
    "cp": "BOE-A-1995-25444",
    "codigo penal": "BOE-A-1995-25444",
    "ccom": "BOE-A-1885-6627",
    "codigo de comercio": "BOE-A-1885-6627",
    "lec": "BOE-A-2000-323",
    "ley de enjuiciamiento civil": "BOE-A-2000-323",
    "lecrim": "BOE-A-1882-6036",
    "lcrim": "BOE-A-1882-6036",
    "ley de enjuiciamiento criminal": "BOE-A-1882-6036",
    "lopj": "BOE-A-1985-12666",
    "ljca": "BOE-A-1998-16718",
    "lrjs": "BOE-A-2011-15936",
    "lpac": "BOE-A-2015-10565",
    "lpacap": "BOE-A-2015-10565",
    "lrjsp": "BOE-A-2015-10566",
    "et": "BOE-A-2015-11430",
    "estatuto de los trabajadores": "BOE-A-2015-11430",
    "lgt": "BOE-A-2003-23186",
    "ley general tributaria": "BOE-A-2003-23186",
    "lcsp": "BOE-A-2017-12902",
    "lopdgdd": "BOE-A-2018-16673",
    "lopd": "BOE-A-2018-16673",
    "trlc": "BOE-A-2020-4859",
    "lc": "BOE-A-2020-4859",
    "ley concursal": "BOE-A-2020-4859",
    "lau": "BOE-A-1994-26003",
    "lph": "BOE-A-1960-10906",
    "lsc": "BOE-A-2010-10544",
    "trlgdcu": "BOE-A-2007-20555",
    "lgdcu": "BOE-A-2007-20555",
    "trlgss": "BOE-A-2015-11724",
    "lgss": "BOE-A-2015-11724",
    "trebep": "BOE-A-2015-11722",
    "ebep": "BOE-A-2015-11722",
    "lotc": "BOE-A-1979-23709",
    "loreg": "BOE-A-1985-11672",
    "logp": "BOE-A-1979-23708",
    "cpm": "BOE-A-2015-11070",
    "codigo penal militar": "BOE-A-2015-11070",
    "lh": "BOE-A-1946-2453",
    "ley hipotecaria": "BOE-A-1946-2453",
    "lpi": "BOE-A-1996-8930",
    "lcs": "BOE-A-1980-22501",
    "ley de contrato de seguro": "BOE-A-1980-22501",
}

RX_NORMA_NUM_ANO = re.compile(
    r"\b(?:Ley\s+Org[áa]nica|LO|Ley|Real\s+Decreto[- ]ley|RDL|"
    r"Real\s+Decreto\s+Legislativo|RDLeg|Real\s+Decreto|RD|Orden|Reglamento)\s+"
    r"(\d{1,4}/\d{4})\b",
    re.IGNORECASE,
)

RX_ECLI = re.compile(r"\b(ECLI:ES:TS:\d{4}:[A-Z0-9]+)\b", re.IGNORECASE)

RX_RESOLUCION = re.compile(
    r"\b((?:STS|ATS)\s+(?:de\s+\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4}|"
    r"\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d+/\d{4})(?:\s*\([^)]{2,40}\))?)",
    re.IGNORECASE,
)

RX_EPIGRAFE = re.compile(
    r"(?m)^(?:\s*)(\d+(?:\.\d+){0,3})\.\s+([A-ZÁÉÍÓÚÑ0-9].{6,})$"
)

RX_CITA_ARTS = re.compile(
    r"\b(?:art[íi]culos?|arts?\.?)\s+"
    r"(\d+(?:\s*(?:y|,|a|al|-)\s*\d+)*(?:\s+(?:bis|ter|qu[aá]ter|quinquies))?)"
    r"(?:\.\d+(?:\.\d+)?)?"
    r"(?:\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?"
    r"([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ0-9/\.\- ]{1,75}?))(?=[,.;:\)\]\n]|$)",
    re.IGNORECASE,
)


def quitar_tildes(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", txt) if not unicodedata.combining(c)
    ).lower()


def inicializar_entorno_entradas() -> None:
    ENTRADAS_DIR.mkdir(parents=True, exist_ok=True)
    JURIS_DIR.mkdir(parents=True, exist_ok=True)
    if not LEEME_FILE.exists():
        LEEME_FILE.write_text(
            "Carpeta de entrada para Crónicas Anuales de Jurisprudencia del Tribunal Supremo.\n"
            "1. Coloca aquí los archivos .pdf descargados (ej. '20260722 CrónicaJurisprudencia 2025-2026 Sala 1.pdf').\n"
            "2. Ejecuta `python3 scripts/09_cronicas_ts.py` (o la GitHub Action manual).\n"
            "3. Cada PDF procesado se convierte en notas .md dentro de /j/ y el PDF se borra automáticamente.\n",
            encoding="utf-8",
        )


def extraer_texto_pdf(ruta_pdf: Path) -> list[str]:
    """Extrae texto página a página usando PyMuPDF (fitz) o pypdf."""
    try:
        import fitz  # type: ignore

        paginas: list[str] = []
        with fitz.open(str(ruta_pdf)) as doc:
            for page in doc:
                paginas.append(page.get_text("text") or "")
        return paginas
    except ImportError:
        pass

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(ruta_pdf))
        return [(p.extract_text() or "") for p in reader.pages]
    except ImportError:
        raise RuntimeError(
            "Falta librería PDF. Instala `pymupdf` (`pip install pymupdf`) o `pypdf`."
        )


def limpiar_texto_paginas(paginas: list[str]) -> str:
    """Limpia cabeceras/pies repetidos, números de página sueltos y cortes de guion."""
    lineas_limpias: list[str] = []
    rx_pag = re.compile(r"^\s*(?:p[áa]g\.?\s*)?\d{1,3}(?:\s*/\s*\d{1,3})?\s*$", re.IGNORECASE)
    rx_cabecera_ts = re.compile(
        r"^\s*(?:Cr[óo]nica\s+de\s+(?:la\s+)?Jurisprudencia\s+del\s+Tribunal\s+Supremo|"
        r"Gabinete\s+T[ée]cnico\s+del\s+Tribunal\s+Supremo)\s*$",
        re.IGNORECASE,
    )

    for pag in paginas:
        for ln in pag.splitlines():
            s = ln.strip()
            if not s:
                lineas_limpias.append("")
                continue
            if rx_pag.match(s) or rx_cabecera_ts.match(s):
                continue
            lineas_limpias.append(s)

    texto = "\n".join(lineas_limpias)
    texto = re.sub(r"(\w)-\n(\w)", r"\1\2", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    return texto.strip()


def detectar_anio_y_sala(nombre_archivo: str, texto_inicio: str) -> tuple[str, str]:
    muestra = f"{nombre_archivo}\n{texto_inicio[:2500]}"

    m_anio = re.search(r"\b(20\d{2}\s*[-–]\s*20\d{2})\b", muestra)
    if m_anio:
        anio = re.sub(r"\s*[-–]\s*", "-", m_anio.group(1))
    else:
        m_y = re.search(r"\b(20\d{2})\b", nombre_archivo)
        anio = m_y.group(1) if m_y else "sin-anio"

    sala = "Tribunal Supremo"
    m_sala = re.search(
        r"\bSala\s+(Primera|Segunda|Tercera|Cuarta|Quinta|1[ªa]?|2[ªa]?|3[ªa]?|4[ªa]?|5[ªa]?)\b",
        muestra,
        re.IGNORECASE,
    )
    if m_sala:
        val = m_sala.group(1).lower()
        mapa = {
            "primera": "Sala 1ª", "1": "Sala 1ª", "1ª": "Sala 1ª", "1a": "Sala 1ª",
            "segunda": "Sala 2ª", "2": "Sala 2ª", "2ª": "Sala 2ª", "2a": "Sala 2ª",
            "tercera": "Sala 3ª", "3": "Sala 3ª", "3ª": "Sala 3ª", "3a": "Sala 3ª",
            "cuarta": "Sala 4ª", "4": "Sala 4ª", "4ª": "Sala 4ª", "4a": "Sala 4ª",
            "quinta": "Sala 5ª", "5": "Sala 5ª", "5ª": "Sala 5ª", "5a": "Sala 5ª",
        }
        sala = mapa.get(val, f"Sala {m_sala.group(1)}")
    elif re.search(r"art[íi]culo\s+39\s+LOPJ|Sala\s+de\s+Conflictos", muestra, re.IGNORECASE):
        sala = "Sala Conflictos (art. 39 LOPJ)"
    elif re.search(r"art[íi]culo\s+42\s+LOPJ", muestra, re.IGNORECASE):
        sala = "Sala Especial (art. 42 LOPJ)"
    elif re.search(r"art[íi]culo\s+61\s+LOPJ", muestra, re.IGNORECASE):
        sala = "Sala Especial (art. 61 LOPJ)"
    elif re.search(r"art[íi]culo\s+38\s+LOPJ|Tribunal\s+de\s+Conflictos", muestra, re.IGNORECASE):
        sala = "Tribunal Conflictos (art. 38 LOPJ)"

    return anio, sala


def trocear_notas(texto: str) -> list[dict]:
    """
    Trocea el texto de la crónica en bloques de reseñas reales,
    descartando entradas cortas de portada o índice inicial.
    """
    matches = list(RX_EPIGRAFE.finditer(texto))
    notas: list[dict] = []

    for i, m in enumerate(matches):
        inicio = m.end()
        fin = matches[i + 1].start() if i + 1 < len(matches) else len(texto)
        cuerpo = texto[inicio:fin].strip()
        num_epigrafe = m.group(1).strip()
        titulo_epigrafe = re.sub(r"\s+", " ", m.group(2).strip())

        # Exigir ECLI obligatorio para descartar introducciones, índices o trozos inocuos
        m_ecli = RX_ECLI.search(cuerpo)
        if not m_ecli:
            continue
        ecli = m_ecli.group(1).upper()

        m_res = RX_RESOLUCION.search(cuerpo)
        resolucion = re.sub(r"\s+", " ", m_res.group(1).strip()) if m_res else ""

        notas.append({
            "epigrafe": num_epigrafe,
            "titulo": titulo_epigrafe,
            "cuerpo": cuerpo,
            "ecli": ecli,
            "resolucion": resolucion,
        })

    # Fallback si el PDF no sigue numeración estándar
    if not notas and len(texto) > 300:
        bloques_ecli = re.split(r"(?=(?:STS|ATS)\s+(?:de\s+\d|[\d/]+))", texto)
        for idx, b in enumerate(bloques_ecli, start=1):
            b = b.strip()
            if len(b) < 220:
                continue
            m_ecli = RX_ECLI.search(b)
            if not m_ecli:
                continue
            m_res = RX_RESOLUCION.search(b)
            primera_linea = b.splitlines()[0][:140].strip()
            notas.append({
                "epigrafe": str(idx),
                "titulo": primera_linea,
                "cuerpo": b,
                "ecli": m_ecli.group(1).upper(),
                "resolucion": re.sub(r"\s+", " ", m_res.group(1).strip()) if m_res else "",
            })

    return notas


def construir_indices_normas(catalogo: dict[str, dict]) -> tuple[dict[str, str], dict[str, str]]:
    por_num_ano: dict[str, str] = {}
    for id_boe, meta in catalogo.items():
        titulo = meta.get("titulo", "")
        m = RX_NORMA_NUM_ANO.search(titulo)
        if m:
            clave = m.group(1)
            if clave not in por_num_ano or "estatal" in meta.get("ambito", "").lower():
                por_num_ano[clave] = id_boe

    alias_map = dict(ALIAS_JURISPRUDENCIA)
    alias_ia_data = core.leer_js_global(core.LEYES_DIR / "alias_ia.js", {})
    if isinstance(alias_ia_data, dict):
        normas_ia = alias_ia_data.get("normas") or {}
        for id_boe, vals in normas_ia.items():
            if isinstance(vals, list):
                for al in vals:
                    norm = quitar_tildes(str(al)).strip()
                    if len(norm) >= 2 and norm not in alias_map:
                        alias_map[norm] = id_boe

    return por_num_ano, alias_map


def resolver_norma(texto_norma: str, por_num_ano: dict[str, str], alias_map: dict[str, str]) -> str:
    if not texto_norma:
        return ""
    m_num = RX_NORMA_NUM_ANO.search(texto_norma)
    if m_num and m_num.group(1) in por_num_ano:
        return por_num_ano[m_num.group(1)]

    norm = quitar_tildes(texto_norma).strip()
    # Coincidencia exacta de sigla primero
    tokens = re.findall(r"[a-z0-9]+", norm)
    for tok in tokens:
        if tok in alias_map:
            return alias_map[tok]

    for alias, id_boe in sorted(alias_map.items(), key=lambda x: -len(x[0])):
        if len(alias) >= 4 and alias in norm:
            return id_boe
    return ""


def extraer_citas_regex(
    texto: str,
    por_num_ano: dict[str, str],
    alias_map: dict[str, str],
) -> tuple[list[str], dict[str, set[str]]]:
    """
    Devuelve:
      - normas_generales: lista de idBoe citados sin artículo concreto
      - por_articulo: dict[idBoe, set[artSlug]]
    """
    por_articulo: dict[str, set[str]] = {}
    normas_citadas: set[str] = set()

    # 1. Normas citadas por número/año en cualquier parte del texto
    for m in RX_NORMA_NUM_ANO.finditer(texto):
        id_boe = por_num_ano.get(m.group(1))
        if id_boe:
            normas_citadas.add(id_boe)

    # 2. Citas explícitas de artículos + norma
    for m in RX_CITA_ARTS.finditer(texto):
        nums_raw = m.group(1).strip()
        norma_raw = (m.group(2) or "").strip()
        id_boe = resolver_norma(norma_raw, por_num_ano, alias_map)
        if not id_boe:
            continue

        normas_citadas.add(id_boe)
        # Separar "24 y 37" o "24, 25 y 37"
        numeros = re.findall(r"\d+(?:\s+(?:bis|ter|qu[aá]ter|quinquies))?", nums_raw, re.IGNORECASE)
        for num in numeros:
            art_slug = f"art-{core.slugify(num)}"
            por_articulo.setdefault(id_boe, set()).add(art_slug)

    generales = [id_b for id_b in sorted(normas_citadas) if id_b not in por_articulo]
    return generales, por_articulo


def consultar_groq_nota(
    api_key: str,
    modelo: str,
    titulo: str,
    cuerpo: str,
) -> dict | None:
    """
    Pide a Groq un resumen breve (tituloCorto, ideaClave) y citas jurídicas
    usando JSON Schema estricto sobre un recorte acotado del texto.
    """
    recorte = f"{titulo}\n\n{cuerpo}"[:MAX_CHARS_GROQ]
    system_prompt = (
        "Eres un jurista español experto en legislación del BOE y jurisprudencia del TS. "
        "Analiza este fragmento de Crónica del TS y extrae exclusivamente:\n"
        "1) tituloCorto: titular descriptivo breve (máx. 12 palabras) sin resumir ni alterar el contenido.\n"
        "2) citas: lista de leyes y artículos españoles aplicables o citados (ej. ley='CP' o 'Ley 57/1968', articulo='178' o '' si es general)."
    )
    schema = {
        "name": "nota_jurisprudencia_ts",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "tituloCorto": {"type": "string"},
                "citas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "ley": {"type": "string"},
                            "articulo": {"type": "string"},
                        },
                        "required": ["ley", "articulo"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["tituloCorto", "citas"],
            "additionalProperties": False,
        },
    }

    payload: dict = {
        "model": modelo,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": recorte},
        ],
        "response_format": {"type": "json_schema", "json_schema": schema},
        "temperature": 0,
        "max_completion_tokens": 700,
    }
    if "gpt-oss" in modelo.lower():
        payload["reasoning_effort"] = "low"
        payload["include_reasoning"] = False
    elif "qwen" in modelo.lower():
        payload["reasoning_effort"] = "low"

    req = urllib.request.Request(
        GROQ_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "CodigoJuridicoBOE/1.0",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Respuesta de Groq sin 'choices'.")
        content = (choices[0].get("message") or {}).get("content") or ""
        if not content.strip():
            raise RuntimeError("Respuesta de Groq con 'content' vacío.")
        return json.loads(content)


def maquetar_markdown(nota: dict, anio: str, sala: str) -> str:
    lineas = [f"# {nota['tituloCorto']}"]
    meta_parts = [f"**Crónica TS:** {anio}", f"**Órgano:** {sala}"]
    if nota.get("resolucion"):
        meta_parts.append(f"**Resolución:** {nota['resolucion']}")
    if nota.get("ecli"):
        meta_parts.append(f"**ECLI:** `{nota['ecli']}`")
    lineas.append(" · ".join(meta_parts))
    lineas.append("")
    if nota.get("ideaClave"):
        lineas.append(f"> **Criterio clave:** {nota['ideaClave']}")
        lineas.append("")
    if nota.get("titulo") and nota["titulo"] != nota["tituloCorto"]:
        lineas.append(f"### {nota['epigrafe']}. {nota['titulo']}")
        lineas.append("")

    # Recomponer párrafos limpios
    parrafos = [re.sub(r"\s*\n\s*", " ", p).strip() for p in nota["cuerpo"].split("\n\n") if p.strip()]
    lineas.extend(parrafos)
    return "\n\n".join(lineas).strip() + "\n"


def cargar_indice_notas() -> dict:
    data = core.leer_js_global(NOTAS_JS_FILE, None)
    if not isinstance(data, dict) or not isinstance(data.get("notas"), dict):
        return {"actualizado": "", "totalNotas": 0, "notas": {}, "normas": {}}
    if not isinstance(data.get("normas"), dict):
        data["normas"] = {}
    return data


def guardar_indice_notas(indice: dict) -> None:
    indice["actualizado"] = core.ahora_utc().isoformat()
    indice["totalNotas"] = len(indice["notas"])
    core.escribir_js_global(
        NOTAS_JS_FILE,
        "window.BOE_NOTAS_TS",
        indice,
        "Índice de notas de jurisprudencia del Tribunal Supremo vinculadas a leyes y artículos.",
    )


def registrar_vinculo(indice: dict, id_boe: str, art_slug: str | None, nota_id: str) -> None:
    nodo = indice["normas"].setdefault(id_boe, {"generales": [], "articulos": {}})
    if art_slug:
        lista = nodo["articulos"].setdefault(art_slug, [])
        if nota_id not in lista:
            lista.append(nota_id)
    else:
        if nota_id not in nodo["generales"]:
            nodo["generales"].append(nota_id)


def purgar_notas_sin_ecli(indice: dict) -> int:
    """Elimina notas antiguas sin ECLI (introducciones/trozos inocuos) y sus .md asociados."""
    notas = indice.get("notas") or {}
    ids_sin_ecli = [nid for nid, meta in notas.items() if not str(meta.get("ecli") or "").strip()]
    if not ids_sin_ecli:
        return 0

    conjunto_borrar = set(ids_sin_ecli)
    for nid in ids_sin_ecli:
        meta = notas.pop(nid, {})
        archivo = meta.get("archivo")
        if archivo:
            ruta_md = core.BASE_DIR / archivo
            if ruta_md.exists():
                ruta_md.unlink()

    normas = indice.get("normas") or {}
    for id_boe in list(normas.keys()):
        nodo = normas[id_boe]
        nodo["generales"] = [nid for nid in (nodo.get("generales") or []) if nid not in conjunto_borrar]
        arts = nodo.get("articulos") or {}
        for art_slug in list(arts.keys()):
            arts[art_slug] = [nid for nid in arts[art_slug] if nid not in conjunto_borrar]
            if not arts[art_slug]:
                del arts[art_slug]
        if not nodo["generales"] and not arts:
            del normas[id_boe]

    guardar_indice_notas(indice)
    return len(ids_sin_ecli)


def main() -> int:
    parser = argparse.ArgumentParser(description="Procesador de Crónicas de Jurisprudencia TS")
    parser.add_argument("--usar-ia", action="store_true", help="Usar Groq API solo en notas huérfanas sin cita detectada")
    parser.add_argument("--completar-ia", action="store_true", help="Reintentar notas previas con iaPendiente")
    parser.add_argument("--max-ia", type=int, default=40, help="Máximo de llamadas a Groq por ejecución")
    args = parser.parse_args()

    inicializar_entorno_entradas()

    indice = cargar_indice_notas()
    purgadas = purgar_notas_sin_ecli(indice)
    if purgadas:
        print(f"Limpieza: {purgadas} nota(s) antiguas sin ECLI eliminadas de /j/.")

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    usar_ia = bool(args.usar_ia and api_key)
    if args.usar_ia and not api_key:
        print("[AVISO] --usar-ia activado pero falta GROQ_API_KEY; se procesará solo con regex.")

    pdfs = sorted(ENTRADAS_DIR.glob("*.pdf"))
    if not pdfs and not args.completar_ia:
        print(f"No hay PDFs pendientes en {ENTRADAS_DIR.name}/.")
        return 0

    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("[ERROR] No se pudo cargar el catálogo del BOE.")
        return 1

    por_num_ano, alias_map = construir_indices_normas(catalogo)

    llamadas_ia = 0
    ia_bloqueada = False
    notas_nuevas = 0

    for pdf_path in pdfs:
        print(f"\n>>> Procesando PDF: {pdf_path.name}")
        try:
            paginas = extraer_texto_pdf(pdf_path)
            texto_limpio = limpiar_texto_paginas(paginas)
            anio, sala = detectar_anio_y_sala(pdf_path.name, texto_limpio)
            notas_raw = trocear_notas(texto_limpio)
            print(f"    Detectado: Crónica {anio} | {sala} | {len(notas_raw)} notas extraídas.")

            carpeta_destino = JURIS_DIR / core.slugify(anio) / core.slugify(sala)
            carpeta_destino.mkdir(parents=True, exist_ok=True)

            for item in notas_raw:
                base_id = item["ecli"] or f"{anio}-{sala}-{item['epigrafe']}-{item['titulo'][:40]}"
                nota_id = core.slugify(base_id)[:80]
                if not nota_id:
                    nota_id = hashlib.sha1(item["cuerpo"][:200].encode("utf-8")).hexdigest()[:16]

                generales, por_art = extraer_citas_regex(
                    f"{item['titulo']}\n{item['cuerpo']}", por_num_ano, alias_map
                )
                es_huerfana = (not generales and not por_art)

                titulo_corto = item["titulo"][:110].rstrip(".")
                idea_clave = ""
                ia_pendiente = False

                if usar_ia and not ia_bloqueada and es_huerfana and llamadas_ia < args.max_ia:
                    try:
                        res_ia = consultar_groq_nota(api_key, DEFAULT_MODEL, item["titulo"], item["cuerpo"])
                        llamadas_ia += 1
                        if res_ia:
                            if res_ia.get("tituloCorto"):
                                titulo_corto = res_ia["tituloCorto"].strip()[:120]
                            for cita in res_ia.get("citas") or []:
                                id_boe_ia = resolver_norma(cita.get("ley", ""), por_num_ano, alias_map)
                                if not id_boe_ia:
                                    continue
                                art_raw = str(cita.get("articulo", "")).strip()
                                if art_raw:
                                    nums = re.findall(r"\d+(?:\s+(?:bis|ter|qu[aá]ter))?", art_raw, re.IGNORECASE)
                                    for n in nums:
                                        por_art.setdefault(id_boe_ia, set()).add(f"art-{core.slugify(n)}")
                                elif id_boe_ia not in por_art and id_boe_ia not in generales:
                                    generales.append(id_boe_ia)
                        time.sleep(PAUSA_GROQ_SEG)
                    except urllib.error.HTTPError as exc:
                        detalle = exc.read().decode("utf-8", errors="ignore")[:180]
                        print(f"    [IA] HTTP {exc.code} en {nota_id} ({detalle}); se continúa con regex.")
                        ia_pendiente = True
                        if exc.code in (401, 403, 429):
                            ia_bloqueada = True
                    except Exception as exc:
                        print(f"    [IA] Error en {nota_id}: {exc}")
                        ia_pendiente = True
                elif es_huerfana:
                    ia_pendiente = True

                item_completo = {**item, "tituloCorto": titulo_corto, "ideaClave": idea_clave}
                ruta_md = carpeta_destino / f"{nota_id}.md"
                ruta_md.write_text(maquetar_markdown(item_completo, anio, sala), encoding="utf-8")

                rel_md = ruta_md.relative_to(core.BASE_DIR).as_posix()
                indice["notas"][nota_id] = {
                    "id": nota_id,
                    "anio": anio,
                    "sala": sala,
                    "ecli": item["ecli"],
                    "resolucion": item["resolucion"],
                    "titulo": titulo_corto,
                    "ideaClave": idea_clave,
                    "archivo": rel_md,
                    "iaPendiente": ia_pendiente,
                }

                for id_b, arts in por_art.items():
                    for art_slug in sorted(arts):
                        registrar_vinculo(indice, id_b, art_slug, nota_id)
                for id_b in generales:
                    if id_b not in por_art:
                        registrar_vinculo(indice, id_b, None, nota_id)

                notas_nuevas += 1

            guardar_indice_notas(indice)
            # Regla solicitada: PDF procesado -> PDF borrado
            pdf_path.unlink()
            print(f"    [OK] {len(notas_raw)} notas guardadas en /j/ y PDF borrado: {pdf_path.name}")

        except Exception as exc:
            print(f"    [ERROR] No se pudo procesar {pdf_path.name} (se conserva el PDF): {exc}")

    print(f"\nFinalizado: {notas_nuevas} nota(s) procesadas | {llamadas_ia} consulta(s) a Groq.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
