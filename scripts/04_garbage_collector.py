#!/usr/bin/env python3
"""
Paso 4: Garbage Collector.
Purga del repositorio aquellas normas descargadas que lleven más de 10 años
derogadas, borrando su carpeta leyes/{idBoe}/ y limpiando sus referencias.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core


def main() -> int:
    ahora = core.ahora_utc()
    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Garbage Collector: catálogo vacío.")
        return 0

    a_purgar: list[str] = []

    for id_boe, meta in catalogo.items():
        f_der = meta.get("fechaDerogacion", "")
        if f_der and core.hace_mas_de_10_anos(f_der, ahora):
            a_purgar.append(id_boe)
            continue

        if meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S":
            f_act = meta.get("fechaActualizacionBoe", "")
            if f_act and core.hace_mas_de_10_anos(f_act, ahora):
                a_purgar.append(id_boe)

    if not a_purgar:
        print("Garbage Collector: 0 normas superan los 10 años de derogación.")
        return 0

    for id_boe in a_purgar:
        carpeta = core.LEYES_DIR / id_boe
        if carpeta.exists() and carpeta.is_dir():
            shutil.rmtree(carpeta)
        catalogo.pop(id_boe, None)
        print(f"   -> Purgada norma {id_boe} (> 10 años derogada).")

    core.guardar_catalogo(catalogo, {"ultimaPurga": len(a_purgar)})

    # Limpieza de nodos huérfanos en remisiones.js si ya existe
    remisiones = core.leer_js_global(core.REMISIONES_FILE, None)
    if isinstance(remisiones, dict) and isinstance(remisiones.get("normas"), dict):
        purgados_set = set(a_purgar)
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
