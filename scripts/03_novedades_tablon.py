#!/usr/bin/env python3
"""
Paso 3: Genera leyes/novedades_30d.js (notificaciones últimos 30 días)
y leyes/tablon_cambios.js (tablón estructurado de cambios normativos).
"""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core


def parsear_fecha_flexible(valor: str) -> str:
    """Normaliza 'YYYYMMDD' o 'YYYY-MM-DD' a 'YYYY-MM-DD'."""
    v = (valor or "").strip()
    if len(v) == 8 and v.isdigit():
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    if len(v) >= 10 and v[4] == "-" and v[7] == "-":
        return v[:10]
    return ""


def main() -> int:
    ahora = core.ahora_utc()
    hoy_iso = ahora.strftime("%Y-%m-%d")
    hace_30d_iso = (ahora - timedelta(days=30)).strftime("%Y-%m-%d")
    en_30d_iso = (ahora + timedelta(days=30)).strftime("%Y-%m-%d")

    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Novedades/Tablón: catálogo vacío, nada que generar.")
        return 0

    notificaciones: list[dict] = []
    entradas_tablon: list[dict] = []

    for id_boe, meta in catalogo.items():
        if meta.get("sinArticulado"):
            continue

        f_pub = parsear_fecha_flexible(meta.get("fechaPublicacion", ""))
        f_act = parsear_fecha_flexible(meta.get("fechaActualizacionBoe", ""))
        f_der = parsear_fecha_flexible(meta.get("fechaDerogacion", ""))
        f_prox = parsear_fecha_flexible(meta.get("proximaVigenciaBoe", ""))

        # 1. Notificaciones últimos 30 días (publicación, reforma o derogación)
        tipo_evento = ""
        fecha_evento = ""

        if f_der and hace_30d_iso <= f_der <= hoy_iso:
            tipo_evento = "derogacion"
            fecha_evento = f_der
        elif f_pub and hace_30d_iso <= f_pub <= hoy_iso:
            tipo_evento = "nueva_norma"
            fecha_evento = f_pub
        elif f_act and hace_30d_iso <= f_act <= hoy_iso:
            tipo_evento = "reforma_consolidada"
            fecha_evento = f_act

        if tipo_evento:
            notificaciones.append({
                "idBoe": id_boe,
                "titulo": meta.get("titulo", id_boe),
                "rango": meta.get("rango", ""),
                "ambito": meta.get("ambito", ""),
                "tipo": tipo_evento,
                "fecha": fecha_evento,
                "totalArticulos": meta.get("totalArticulos", 0),
                "modificados": meta.get("modificadosUltimaPasada", 0),
                "cambios": meta.get("ultimosCambios", [])[:10],
                "indiceScript": meta.get("indiceScript", f"leyes/{id_boe}/indice.js"),
            })

        # 2. Alertas de vacatio legis próxima (en los próximos 30 días)
        if f_prox and hoy_iso < f_prox <= en_30d_iso:
            notificaciones.append({
                "idBoe": id_boe,
                "titulo": meta.get("titulo", id_boe),
                "rango": meta.get("rango", ""),
                "ambito": meta.get("ambito", ""),
                "tipo": "proxima_entrada_vigor",
                "fecha": f_prox,
                "totalArticulos": meta.get("totalArticulos", 0),
                "modificados": 0,
                "cambios": [],
                "indiceScript": meta.get("indiceScript", f"leyes/{id_boe}/indice.js"),
            })

        # 3. Entradas para el tablón de cambios normativos (últimos 180 días de reformas)
        hace_180d_iso = (ahora - timedelta(days=180)).strftime("%Y-%m-%d")
        fecha_ref_tablon = f_der or f_act or f_pub
        if fecha_ref_tablon and fecha_ref_tablon >= hace_180d_iso:
            estado = (
                "Derogada"
                if (meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S")
                else ("Nueva" if f_pub == fecha_ref_tablon else "Modificada")
            )
            entradas_tablon.append({
                "fecha": fecha_ref_tablon,
                "idBoe": id_boe,
                "titulo": meta.get("titulo", id_boe),
                "rango": meta.get("rango", ""),
                "ambito": meta.get("ambito", ""),
                "estado": estado,
                "proximaVigencia": f_prox,
                "articulosAfectados": meta.get("ultimosCambios", []),
                "indiceScript": meta.get("indiceScript", f"leyes/{id_boe}/indice.js"),
            })

    notificaciones.sort(key=lambda x: (x["fecha"], x["idBoe"]), reverse=True)
    entradas_tablon.sort(key=lambda x: (x["fecha"], x["idBoe"]), reverse=True)

    core.escribir_js_global(
        core.NOVEDADES_FILE,
        "window.BOE_NOVEDADES_30D",
        {
            "generado": ahora.isoformat(),
            "desde": hace_30d_iso,
            "hasta": hoy_iso,
            "total": len(notificaciones),
            "items": notificaciones,
        },
        "Notificaciones de cambios normativos (últimos 30 días y vacatio legis próxima).",
    )

    core.escribir_js_global(
        core.TABLON_FILE,
        "window.BOE_TABLON_CAMBIOS",
        {
            "generado": ahora.isoformat(),
            "total": len(entradas_tablon),
            "entradas": entradas_tablon[:500],
        },
        "Tablón cronológico de cambios normativos consolidados.",
    )

    print(
        f"Novedades y Tablón generados: {len(notificaciones)} notificaciones (30d) | "
        f"{min(len(entradas_tablon), 500)} entradas en tablón."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
