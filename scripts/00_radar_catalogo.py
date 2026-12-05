#!/usr/bin/env python3
"""
Paso 0: Radar ligero de metadatos del BOE.
Consulta el catálogo global una sola vez, filtra rangos excluidos y normas
ya descartadas en leyes/descartadas_boe.js, y genera leyes/cola_descarga.js
con la cola priorizada para 01_sync_lote.py.
"""

from __future__ import annotations

import sys
import unicodedata
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

ANOS_RETENCION_DEROGADAS = 5
DESCARTADAS_FILE = core.LEYES_DIR / "descartadas_boe.js"
COLA_FILE = core.LEYES_DIR / "cola_descarga.js"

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


def normalizar_item_catalogo_boe(item: dict) -> dict | None:
    id_boe = (
        item.get("identificador")
        or item.get("id")
        or item.get("id_norma")
        or ""
    ).strip().upper()
    if not id_boe.startswith("BOE-"):
        return None

    rango = item.get("rango")
    if isinstance(rango, dict):
        rango = rango.get("texto") or rango.get("nombre") or ""

    ambito = item.get("ambito")
    if isinstance(ambito, dict):
        ambito = ambito.get("texto") or ambito.get("nombre") or ""

    return {
        "idBoe": id_boe,
        "titulo": " ".join(str(item.get("titulo") or id_boe).split()),
        "rango": str(rango or ""),
        "ambito": str(ambito or ""),
        "fechaDisposicion": str(item.get("fecha_disposicion") or ""),
        "fechaPublicacion": str(item.get("fecha_publicacion") or ""),
        "fechaActualizacionBoe": str(item.get("fecha_actualizacion") or ""),
        "estatusDerogacion": str(item.get("estatus_derogacion") or ""),
        "fechaDerogacion": str(item.get("fecha_derogacion") or ""),
        "estatusAnulacion": str(item.get("estatus_anulacion") or ""),
        "fechaAnulacion": str(item.get("fecha_anulacion") or ""),
        "fechaVigencia": str(item.get("fecha_vigencia") or ""),
        "vigenciaAgotada": str(item.get("vigencia_agotada") or ""),
        "urlEli": str(item.get("url_eli") or ""),
    }


def es_excluida_por_derogacion_antigua(meta: dict, ref_dt: datetime) -> bool:
    for campo in ("fechaDerogacion", "fechaAnulacion"):
        f_fin = meta.get(campo, "")
        if f_fin and hace_mas_de_n_anos(f_fin, ref_dt, ANOS_RETENCION_DEROGADAS):
            return True
    return False


def prioridad_ambito(meta: dict) -> int:
    amb = (meta.get("ambito") or "").lower()
    if "auton" in amb:
        return 2
    if "estatal" in amb or "europ" in amb:
        return 0
    return 1


def main() -> int:
    ahora = core.ahora_utc()
    hoy_aaaammdd = ahora.strftime("%Y%m%d")

    print("Radar BOE: consultando catálogo global de legislación consolidada...")
    lista_raw = core.obtener_catalogo_remoto_boe()
    if not lista_raw:
        print("[ERROR] Radar BOE: no se recibieron datos del catálogo.")
        return 1

    catalogo_local = core.cargar_catalogo()
    descartadas = core.leer_js_global(DESCARTADAS_FILE, {})
    if not isinstance(descartadas, dict):
        descartadas = {}

    pendientes: list[dict] = []
    excluidas_rango = 0
    excluidas_derog = 0
    saltadas_cache_descartes = 0

    for item_raw in lista_raw:
        meta = normalizar_item_catalogo_boe(item_raw)
        if not meta:
            continue
        if es_rango_excluido(meta):
            excluidas_rango += 1
            continue
        if es_excluida_por_derogacion_antigua(meta, ahora):
            excluidas_derog += 1
            continue

        id_boe = meta["idBoe"]
        prev = catalogo_local.get(id_boe)

        # Si ya fue descartada antes y el BOE no ha cambiado su fecha de actualización, saltar en 0 ms
        if prev is None and id_boe in descartadas:
            reg_desc = descartadas[id_boe]
            if isinstance(reg_desc, dict) and reg_desc.get("fechaAct") == meta["fechaActualizacionBoe"]:
                saltadas_cache_descartes += 1
                continue

        if prev is None:
            pendientes.append(meta)
            continue

        for campo_fecha in ("fechaDerogacion", "fechaAnulacion", "fechaVigencia", "estatusDerogacion", "estatusAnulacion"):
            if prev.get(campo_fecha) and not meta.get(campo_fecha):
                meta[campo_fecha] = prev[campo_fecha]

        if es_excluida_por_derogacion_antigua(meta, ahora):
            excluidas_derog += 1
            continue

        prev["estatusDerogacion"] = meta["estatusDerogacion"]
        prev["fechaDerogacion"] = meta["fechaDerogacion"]
        prev["estatusAnulacion"] = meta["estatusAnulacion"]
        prev["fechaAnulacion"] = meta["fechaAnulacion"]
        prev["fechaVigencia"] = meta["fechaVigencia"]
        prev["vigenciaAgotada"] = meta["vigenciaAgotada"]

        vence_vacatio = bool(prev.get("proximaVigenciaBoe") and prev["proximaVigenciaBoe"] <= hoy_aaaammdd)
        cambio_boe = prev.get("fechaActualizacionBoe") != meta["fechaActualizacionBoe"]
        falta_indice = not prev.get("sinArticulado") and not (core.LEYES_DIR / id_boe / "indice.js").exists()

        if cambio_boe or vence_vacatio or falta_indice:
            meta["metadatosAuditados"] = False
            pendientes.append(meta)

    pendientes.sort(
        key=lambda m: (
            0 if m["idBoe"] in catalogo_local else 1,
            prioridad_ambito(m),
            -(int(m["fechaActualizacionBoe"]) if m["fechaActualizacionBoe"].isdigit() else 0),
        )
    )

    cola_payload = {
        "actualizado": ahora.isoformat(),
        "totalRemoto": len(lista_raw),
        "excluidasRango": excluidas_rango,
        "excluidasDerogadas": excluidas_derog,
        "saltadasDescartadas": saltadas_cache_descartes,
        "pendientes": pendientes,
    }
    core.escribir_js_global(
        COLA_FILE,
        "window.BOE_COLA_DESCARGA",
        cola_payload,
        "Cola priorizada de normas pendientes generada por 00_radar_catalogo.py.",
    )
    core.guardar_catalogo(catalogo_local)

    pend_aut = sum(1 for m in pendientes if prioridad_ambito(m) == 2)
    print(
        f"Radar BOE: {len(lista_raw)} totales | {excluidas_rango} excluidas rango | "
        f"{saltadas_cache_descartes} saltadas por lista negra | "
        f"{len(pendientes)} en cola ({len(pendientes) - pend_aut} estatales/otros, {pend_aut} autonómicas)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
