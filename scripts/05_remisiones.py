#!/usr/bin/env python3
"""
Paso 5: Motor incremental y bidireccional de remisiones y concordancias jurídicas.
Combina los metadatos oficiales (/analisis de la API BOE) con el análisis
léxico de los artículos vigentes agrupados en titleN.md.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

LOTE_MAXIMO = 50

ALIAS_CODIGOS_CLASICOS = {
    "constitucion espanola": "BOE-A-1978-31229",
    "codigo civil": "BOE-A-1889-4763",
    "codigo penal": "BOE-A-1995-25444",
    "codigo de comercio": "BOE-A-1885-6627",
    "ley de enjuiciamiento civil": "BOE-A-2000-323",
    "ley de enjuiciamiento criminal": "BOE-A-1882-6036",
    "estatuto de los trabajadores": "BOE-A-2015-11430",
    "ley general tributaria": "BOE-A-2003-23186",
}

RX_NORMA_NUM_ANO = re.compile(
    r"\b(?:Ley\s+Org[áa]nica|Ley|Real\s+Decreto[- ]ley|Real\s+Decreto\s+Legislativo|"
    r"Real\s+Decreto|Orden|Reglamento)\s+(\d{1,4}/\d{4})\b",
    re.IGNORECASE,
)

RX_ARTICULO_CITA = re.compile(
    rf"\b(?:art[íi]culos?|arts?\.?)\s+"
    rf"(\d+(?:\s+{core.ORDINAL_LATINO}(?:\s+[a-z])?|\s+[a-z])?)"
    rf"(?:\s+(?:de\s+la\s+presente\s+Ley|de\s+esta\s+Ley|del\s+presente\s+C[óo]digo|"
    rf"de\s+(?:la\s+|el\s+)?([A-ZÁÉÍÓÚÑ][^.;:\n]{{4,90}}?))(?=[,.;:\)\]\n]|$))?",
    re.IGNORECASE,
)


def quitar_tildes(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", txt) if not unicodedata.combining(c)
    ).lower()


def construir_indice_busqueda_normas(catalogo: dict[str, dict]) -> tuple[dict[str, str], dict[str, str]]:
    por_num_ano: dict[str, str] = {}
    for id_boe, meta in catalogo.items():
        titulo = meta.get("titulo", "")
        m = RX_NORMA_NUM_ANO.search(titulo)
        if m:
            clave = m.group(1)
            if clave not in por_num_ano or "estatal" in meta.get("ambito", "").lower():
                por_num_ano[clave] = id_boe
    return por_num_ano, dict(ALIAS_CODIGOS_CLASICOS)


def resolver_destino_norma(
    fragmento_norma: str, por_num_ano: dict[str, str], alias_clasicos: dict[str, str]
) -> str:
    if not fragmento_norma:
        return ""
    m_num = RX_NORMA_NUM_ANO.search(fragmento_norma)
    if m_num and m_num.group(1) in por_num_ano:
        return por_num_ano[m_num.group(1)]

    norm = quitar_tildes(fragmento_norma)
    for alias, id_boe in alias_clasicos.items():
        if alias in norm:
            return id_boe
    return ""


def extraer_relaciones_analisis_boe(analisis: dict, catalogo_ids: set[str]) -> tuple[list[dict], list[dict]]:
    salientes: list[dict] = []
    entrantes: list[dict] = []

    def recolectar(nodo: object, destino: list[dict]) -> None:
        if isinstance(nodo, list):
            for el in nodo:
                recolectar(el, destino)
        elif isinstance(nodo, dict):
            id_ref = (nodo.get("id_norma") or nodo.get("identificador") or "").strip().upper()
            relacion = nodo.get("relacion")
            if isinstance(relacion, dict):
                relacion = relacion.get("texto") or relacion.get("codigo") or ""
            if id_ref.startswith("BOE-") and id_ref in catalogo_ids:
                destino.append({
                    "idBoe": id_ref,
                    "relacion": str(relacion or "referencia"),
                })
            for v in nodo.values():
                if isinstance(v, (dict, list)):
                    recolectar(v, destino)

    anteriores = analisis.get("anteriores") or analisis.get("referencias_anteriores")
    posteriores = analisis.get("posteriores") or analisis.get("referencias_posteriores")
    if anteriores:
        recolectar(anteriores, salientes)
    if posteriores:
        recolectar(posteriores, entrantes)

    def dedup(lista: list[dict]) -> list[dict]:
        vistos = set()
        out = []
        for item in lista:
            clave = (item["idBoe"], item["relacion"])
            if clave not in vistos:
                vistos.add(clave)
                out.append(item)
        return out[:40]

    return dedup(salientes), dedup(entrantes)


def _agregar_ref_unica(lista: list[dict], id_boe: str, relacion: str, limite: int = 40) -> None:
    if any(x.get("idBoe") == id_boe and x.get("relacion") == relacion for x in lista):
        return
    if len(lista) < limite:
        lista.append({"idBoe": id_boe, "relacion": relacion})


def sincronizar_bidireccional(grafo_normas: dict[str, dict], id_origen: str, salientes: list[dict], entrantes: list[dict]) -> None:
    """Garantiza que si A modifica/cita a B, B también refleje a A en citadaPor (y viceversa)."""
    for ref in salientes:
        dest = ref["idBoe"]
        if dest == id_origen:
            continue
        nodo_dest = grafo_normas.setdefault(dest, {"citasSalientes": [], "citadaPor": [], "articulos": {}})
        _agregar_ref_unica(nodo_dest["citadaPor"], id_origen, ref["relacion"])

    for ref in entrantes:
        src = ref["idBoe"]
        if src == id_origen:
            continue
        nodo_src = grafo_normas.setdefault(src, {"citasSalientes": [], "citadaPor": [], "articulos": {}})
        _agregar_ref_unica(nodo_src["citasSalientes"], id_origen, ref["relacion"])


def extraer_citas_articulos_norma(
    id_boe: str,
    por_num_ano: dict[str, str],
    alias_clasicos: dict[str, str],
) -> dict[str, list[dict]]:
    carpeta = core.LEYES_DIR / id_boe
    articulos_md = core.leer_articulos_norma_md(carpeta)
    if not articulos_md:
        return {}

    citas_por_art: dict[str, list[dict]] = {}

    for slug_origen, contenido in sorted(articulos_md.items()):
        texto_vigente = contenido.split(core.MARCADOR_HISTORIAL, 1)[0]
        lineas = texto_vigente.splitlines()
        cuerpo = "\n".join(lineas[1:]) if len(lineas) > 1 else ""
        if not cuerpo:
            continue

        encontradas: list[dict] = []
        vistas: set[tuple[str, str]] = set()

        for m in RX_ARTICULO_CITA.finditer(cuerpo):
            num_art_raw = m.group(1).strip()
            norma_raw = (m.group(2) or "").strip()
            slug_dest = f"art-{core.slugify(num_art_raw)}"

            id_boe_dest = resolver_destino_norma(norma_raw, por_num_ano, alias_clasicos)
            if not id_boe_dest:
                if norma_raw and len(norma_raw) > 12:
                    continue
                id_boe_dest = id_boe

            if id_boe_dest == id_boe and slug_dest == slug_origen:
                continue

            clave = (id_boe_dest, slug_dest)
            if clave in vistas:
                continue
            vistas.add(clave)

            encontradas.append({
                "idBoe": id_boe_dest,
                "articulo": slug_dest,
                "texto": m.group(0).strip()[:100],
            })

        if encontradas:
            citas_por_art[slug_origen] = encontradas[:25]

    return citas_por_art


def main() -> int:
    parser = argparse.ArgumentParser(description="Constructor incremental de remisiones jurídicas")
    parser.add_argument("--limite", type=int, default=LOTE_MAXIMO)
    args = parser.parse_args()

    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Remisiones: catálogo vacío.")
        return 0

    pendientes = [
        meta for meta in catalogo.values()
        if meta.get("remisionesPendientes") and not meta.get("sinArticulado")
    ]

    if not pendientes:
        print("Remisiones: grafo al día (0 normas pendientes).")
        return 0

    lote = pendientes[: args.limite]
    print(f"Remisiones: {len(pendientes)} normas pendientes, procesando lote de {len(lote)}...")

    grafo = core.leer_js_global(core.REMISIONES_FILE, None)
    if not isinstance(grafo, dict) or not isinstance(grafo.get("normas"), dict):
        grafo = {"actualizado": "", "normas": {}}

    por_num_ano, alias_clasicos = construir_indice_busqueda_normas(catalogo)
    catalogo_ids = set(catalogo.keys())
    procesadas = 0

    for idx, meta in enumerate(lote, start=1):
        id_boe = meta["idBoe"]
        try:
            analisis = core.descargar_analisis_json(id_boe)
            salientes, entrantes = extraer_relaciones_analisis_boe(analisis, catalogo_ids)
            citas_articulos = extraer_citas_articulos_norma(id_boe, por_num_ano, alias_clasicos)

            prev_nodo = grafo["normas"].get(id_boe) or {}
            # Conservamos enlaces inversos que otras normas hayan registrado ya hacia id_boe
            for ref_prev in prev_nodo.get("citadaPor", []):
                _agregar_ref_unica(entrantes, ref_prev["idBoe"], ref_prev["relacion"])
            for ref_prev in prev_nodo.get("citasSalientes", []):
                _agregar_ref_unica(salientes, ref_prev["idBoe"], ref_prev["relacion"])

            grafo["normas"][id_boe] = {
                "citasSalientes": salientes,
                "citadaPor": entrantes,
                "articulos": citas_articulos,
            }
            sincronizar_bidireccional(grafo["normas"], id_boe, salientes, entrantes)

            meta["remisionesPendientes"] = False
            procesadas += 1
            print(
                f"[{idx}/{len(lote)}] {id_boe}: {len(salientes)} salientes | "
                f"{len(entrantes)} entrantes | {sum(len(v) for v in citas_articulos.values())} citas artículos."
            )
        except Exception as exc:
            print(f"[{idx}/{len(lote)}] [ERROR] {id_boe}: {exc}")

        if idx < len(lote):
            time.sleep(0.25)

    grafo["actualizado"] = core.ahora_utc().isoformat()
    grafo["totalNormasIndexadas"] = len(grafo["normas"])

    core.escribir_js_global(
        core.REMISIONES_FILE,
        "window.BOE_REMISIONES",
        grafo,
        "Grafo bidireccional de remisiones y concordancias entre normas y artículos.",
    )
    core.guardar_catalogo(catalogo)

    print(f"Remisiones actualizadas: {procesadas} norma(s) indexadas en grafo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
