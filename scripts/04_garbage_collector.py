#!/usr/bin/env python3
"""
Paso 4: Garbage Collector.
Purga del repositorio aquellas normas descargadas que:
- Pertenezcan a rangos excluidos (Órdenes, Circulares, Resoluciones...),
- Lleven más de 5 años derogadas o anuladas, o
- Estén marcadas como derogadas/anuladas/vigencia agotada sin fecha de baja informada.
"""

from __future__ import annotations

import shutil
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

ANOS_RETENCION_DEROGADAS = 5

RANGOS_EXCLUIDOS_PREFIJOS = (
    "orden",
    "resolucion",
    "circular",
    "instruccion",
    "acuerdo",
    "convenio",
    "correccion",
    "anuncio",
)


def _norm_str(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return sin_tildes.strip().lower()


def hace_mas_de_n_anos(fecha_str: str, ref_dt: datetime, anos: int = ANOS_RETENCION_DEROGADAS) -> bool:
    limpia = "".join(ch for ch in (fecha_str or "") if ch.isdigit())
    if len(limpia) < 8:
        return False
    try:
        dt_fecha = datetime.strptime(limpia[:8], "%Y%m%d").replace(tzinfo=ref_dt.tzinfo)
    except ValueError:
        return False
    return (ref_dt - dt_fecha).days > int(anos * 365.25)


def es_rango_excluido(meta: dict) -> bool:
    rango_norm = _norm_str(meta.get("rango", ""))
    if not rango_norm:
        return False
    return any(rango_norm.startswith(pref) for pref in RANGOS_EXCLUIDOS_PREFIJOS)


def main() -> int:
    ahora = core.ahora_utc()
    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Garbage Collector: catálogo vacío.")
        return 0

    a_purgar: list[tuple[str, str]] = []
    actualizado_catalogo = False

    for id_boe, meta in catalogo.items():
        if es_rango_excluido(meta):
            a_purgar.append((id_boe, f"rango excluido: {meta.get('rango')}"))
            continue

        es_baja = (
            meta.get("estatusDerogacion") == "S"
            or meta.get("estatusAnulacion") == "S"
            or meta.get("vigenciaAgotada") == "S"
        )
        f_baja = meta.get("fechaDerogacion") or meta.get("fechaAnulacion") or ""

        if es_baja and not f_baja:
            md = core.descargar_metadatos_json(id_boe)
            if md:
                if md.get("estatus_derogacion"):
                    meta["estatusDerogacion"] = str(md["estatus_derogacion"]).strip()
                if md.get("fecha_derogacion"):
                    meta["fechaDerogacion"] = str(md["fecha_derogacion"]).strip()
                if md.get("estatus_anulacion"):
                    meta["estatusAnulacion"] = str(md["estatus_anulacion"]).strip()
                if md.get("fecha_anulacion"):
                    meta["fechaAnulacion"] = str(md["fecha_anulacion"]).strip()
                actualizado_catalogo = True
                f_baja = meta.get("fechaDerogacion") or meta.get("fechaAnulacion") or ""
            time.sleep(0.15)

        if f_baja and hace_mas_de_n_anos(f_baja, ahora, ANOS_RETENCION_DEROGADAS):
            a_purgar.append((id_boe, f"derogada/anulada el {core.fmt_fecha(f_baja)} (>{ANOS_RETENCION_DEROGADAS} años)"))
        elif es_baja and not f_baja:
            a_purgar.append((id_boe, "derogada/vigencia agotada sin fecha informada en BOE"))

    if not a_purgar:
        if actualizado_catalogo:
            core.guardar_catalogo(catalogo)
        print(f"Garbage Collector: 0 normas para purgar.")
        return 0

    for id_boe, motivo in a_purgar:
        carpeta = core.LEYES_DIR / id_boe
        if carpeta.exists() and carpeta.is_dir():
            shutil.rmtree(carpeta)
        catalogo.pop(id_boe, None)
        print(f"   -> Purgada norma {id_boe} ({motivo}).")

    core.guardar_catalogo(catalogo, {"ultimaPurga": len(a_purgar)})

    remisiones = core.leer_js_global(core.REMISIONES_FILE, None)
    if isinstance(remisiones, dict) and isinstance(remisiones.get("normas"), dict):
        purgados_set = {id_b for id_b, _ in a_purgar}
        for id_boe in purgados_set:
            remisiones["normas"].pop(id_boe, None)
        for nodo in remisiones["normas"].values():
            if isinstance(nodo.get("modificaA"), list):
                nodo["modificaA"] = [x for x in nodo["modificaA"] if x.get("idBoe") not in purgados_set]
            if isinstance(nodo.get("modificadaPor"), list):
                nodo["modificadaPor"] = [x for x in nodo["modificadaPor"] if x.get("idBoe") not in purgados_set]
            if isinstance(nodo.get("citasSalientes"), list):
                nodo["citasSalientes"] = [x for x in nodo["citasSalientes"] if x.get("idBoe") not in purgados_set]
            if isinstance(nodo.get("citadaPor"), list):
                nodo["citadaPor"] = [x for x in nodo["citadaPor"] if x.get("idBoe") not in purgados_set]
        core.escribir_js_global(
            core.REMISIONES_FILE,
            "window.BOE_REMISIONES",
            remisiones,
            "Grafo de remisiones y concordancias entre normas y artículos.",
        )

    print(f"Garbage Collector: {len(a_purgar)} norma(s) purgada(s) correctamente.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
