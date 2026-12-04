#!/usr/bin/env python3
"""
Auditor de Metadatos BOE (Red de Seguridad / Secretario Final).
Consulta /id/{id}/metadatos (payload ligero) en lotes de hasta 300 normas
para completar fechaVigencia, estatusDerogacion, fechaDerogacion, estatusAnulacion
y fechaAnulacion tanto en catalogo_boe.js como en leyes/{idBoe}/indice.js.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

LOTE_AUDITORIA = 300


def necesita_auditoria(meta: dict) -> bool:
    if not meta.get("metadatosAuditados"):
        return True
    if not meta.get("fechaVigencia"):
        return True
    es_baja = (
        meta.get("vigenciaAgotada") == "S"
        or meta.get("estatusDerogacion") == "S"
        or meta.get("estatusAnulacion") == "S"
    )
    if es_baja and not meta.get("fechaDerogacion") and not meta.get("fechaAnulacion"):
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditor de metadatos BOE")
    parser.add_argument("--limite", type=int, default=LOTE_AUDITORIA)
    args = parser.parse_args()

    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Auditor Metadatos: catálogo vacío.")
        return 0

    candidatas = [meta for meta in catalogo.values() if necesita_auditoria(meta)]
    if not candidatas:
        print("Auditor Metadatos: 100 % del catálogo auditado y completo.")
        return 0

    # Priorizamos normas marcadas con vigenciaAgotada == "S" para que el GC las purgue cuanto antes
    candidatas.sort(
        key=lambda m: (
            0 if m.get("vigenciaAgotada") == "S" else 1,
            0 if not m.get("fechaVigencia") else 1,
        )
    )

    lote = candidatas[: args.limite]
    print(f"Auditor Metadatos: {len(candidatas)} normas por auditar, procesando lote de {len(lote)}...")

    auditadas = 0
    enriquecidas = 0

    for idx, meta in enumerate(lote, start=1):
        id_boe = meta["idBoe"]
        md = core.descargar_metadatos_json(id_boe)
        if not md:
            continue

        cambio = False
        mapeo = {
            "estatus_derogacion": "estatusDerogacion",
            "fecha_derogacion": "fechaDerogacion",
            "estatus_anulacion": "estatusAnulacion",
            "fecha_anulacion": "fechaAnulacion",
            "fecha_vigencia": "fechaVigencia",
            "fecha_disposicion": "fechaDisposicion",
            "url_eli": "urlEli",
        }

        for clave_api, clave_local in mapeo.items():
            val = str(md.get(clave_api) or "").strip()
            if val and meta.get(clave_local) != val:
                meta[clave_local] = val
                cambio = True

        meta["metadatosAuditados"] = True
        auditadas += 1

        if cambio:
            enriquecidas += 1
            ruta_indice = core.LEYES_DIR / id_boe / "indice.js"
            indice = core.leer_js_global(ruta_indice, None)
            if isinstance(indice, dict):
                for campo in ("estatusDerogacion", "fechaDerogacion", "estatusAnulacion", "fechaAnulacion", "fechaVigencia", "fechaDisposicion", "urlEli"):
                    if meta.get(campo):
                        indice[campo] = meta[campo]
                core.escribir_js_global(
                    ruta_indice,
                    f'window.BOE_INDICES["{id_boe}"]',
                    indice,
                    f"Índice de artículos de {id_boe} agrupados por Título.",
                )

        if idx < len(lote):
            time.sleep(0.12)

    core.guardar_catalogo(catalogo, {"ultimaAuditoriaMetadatos": auditadas})
    print(
        f"Auditor Metadatos: {auditadas} normas auditadas ({enriquecidas} con datos nuevos) | "
        f"Pendientes de auditar: {max(0, len(candidatas) - len(lote))}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
