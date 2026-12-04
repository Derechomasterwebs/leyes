#!/usr/bin/env python3
"""
Paso 2: Recuperador incremental de historial.
Busca normas que aún no tengan marcado historialCompleto y completa sus .md
en bloques de máximo 50 normas por ejecución.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

LOTE_MAXIMO = 50


def main() -> int:
    parser = argparse.ArgumentParser(description="Recuperador de historial BOE pendiente")
    parser.add_argument("--limite", type=int, default=LOTE_MAXIMO)
    args = parser.parse_args()

    ahora = core.ahora_utc()
    fecha_hoy = ahora.strftime("%Y-%m-%d")
    hoy_aaaammdd = ahora.strftime("%Y%m%d")

    catalogo = core.cargar_catalogo()
    sin_historial = [
        meta for meta in catalogo.values()
        if not meta.get("historialCompleto") and not meta.get("sinArticulado")
    ]

    if not sin_historial:
        print("Historial: todas las normas descargadas tienen su historial completo.")
        return 0

    lote = sin_historial[: args.limite]
    print(f"Historial: {len(sin_historial)} normas pendientes, procesando lote de {len(lote)}...")

    completadas = 0
    for idx, meta in enumerate(lote, start=1):
        id_boe = meta["idBoe"]
        carpeta = core.LEYES_DIR / id_boe
        if not carpeta.exists():
            continue

        try:
            xml_str = core.descargar_texto_xml(id_boe)
            articulos, _ = core.parsear_norma_xml_completa(xml_str, hoy_aaaammdd)
            añadidos = 0
            for art in articulos:
                if not art["historial_md"]:
                    continue
                ruta_md = carpeta / f"{art['slug']}.md"
                if not ruta_md.exists():
                    continue
                contenido = ruta_md.read_text(encoding="utf-8")
                if core.MARCADOR_HISTORIAL in contenido:
                    continue
                cambio, _ = core.guardar_articulo_md(
                    ruta_md, art["markdown"], art["historial_md"], fecha_hoy, art["notaMod"]
                )
                if cambio:
                    añadidos += 1

            meta["historialCompleto"] = True
            completadas += 1
            print(f"[{idx}/{len(lote)}] {id_boe}: {añadidos} artículos enriquecidos con historial.")
        except Exception as exc:
            print(f"[{idx}/{len(lote)}] [ERROR] {id_boe}: {exc}")

        if idx < len(lote):
            time.sleep(0.35)

    core.guardar_catalogo(catalogo)
    print(f"Historial completado en {completadas} normas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
