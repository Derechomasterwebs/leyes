#!/usr/bin/env python3
"""
Orquestador padre del repositorio de Legislación Consolidada del BOE.
Ejecuta en cascada los módulos necesarios según el estado del catálogo.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def lanzar_script(nombre_script: str, *args: str) -> int:
    ruta = SCRIPTS_DIR / nombre_script
    if not ruta.exists():
        print(f"[SKIP] {nombre_script} aún no implementado.")
        return 0
    print(f"\n{'=' * 60}\n>>> Ejecutando {nombre_script} {' '.join(args)}\n{'=' * 60}")
    res = subprocess.run([sys.executable, str(ruta), *args], check=False)
    return res.returncode


def main() -> int:
    # 0. Radar ligero de metadatos: actualiza cola priorizada y filtra lista negra
    rc = lanzar_script("00_radar_catalogo.py")
    if rc != 0:
        return rc

    # 1. Descargar/actualizar hasta 50 normas desde la cola priorizada
    rc = lanzar_script("01_sync_lote.py", "--limite", "50")
    if rc != 0:
        return rc

    # 2. Completar historiales si quedó alguna norma pendiente
    lanzar_script("02_historial.py", "--limite", "50")

    # 3. Generar feed de novedades (últimos 30 días) y tablón de cambios normativos
    lanzar_script("03_novedades_tablon.py")

    # 4. Secretario auditor: completar metadatos faltantes (fechas de vigencia/derogación/anulación)
    lanzar_script("07_auditor_metadatos.py", "--limite", "300")

    # 5. Garbage collector: purgar normas que hayan superado los 5 años derogadas/anuladas
    lanzar_script("04_garbage_collector.py")

    # 6. Actualizar grafo bidireccional de remisiones y concordancias entre artículos/leyes
    lanzar_script("05_remisiones.py")

    # 6b. Enriquecedor diario de alias vía Groq (se autocontrola a 1 vez cada 24h)
    lanzar_script("08_alias_groq.py")

    # 7. Actualizar relevancia/alias, API estática, robots.txt, sitemap.xml, prerender SEO y shards
    lanzar_script("06_seo_y_buscador.py")

    print("\nPipeline finalizado correctamente.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
