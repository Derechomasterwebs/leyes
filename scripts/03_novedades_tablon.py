#!/usr/bin/env python3
"""
Paso 3: Generador de notificaciones de los últimos 30 días (novedades_30d.json)
y del tablón histórico de cambios normativos (tablon_cambios.json).
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core


def extraer_articulos_recientes_norma(id_boe: str, max_items: int = 25) -> list[dict]:
    """Lee indice.json de la norma para listar artículos con historial o derogados."""
    indice_path = core.LEYES_DIR / id_boe / "indice.json"
    if not indice_path.exists():
        return []
    try:
        data = json.loads(indice_path.read_text(encoding="utf-8"))
        arts = data.get("articulos", [])
        afectados = [
            {
                "id": a["id"],
                "titulo": a["titulo"],
                "archivo": a["archivo"],
                "derogado": bool(a.get("derogado")),
                "historial": bool(a.get("historial")),
            }
            for a in arts
            if a.get("historial") or a.get("derogado")
        ]
        return afectados[:max_items]
    except Exception:
        return []


def main() -> int:
    ahora = core.ahora_utc()
    hoy_str = ahora.strftime("%Y%m%d")
    hace_30d_str = (ahora - timedelta(days=30)).strftime("%Y%m%d")
    en_30d_str = (ahora + timedelta(days=30)).strftime("%Y%m%d")

    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Novedades/Tablón: catálogo vacío, nada que generar.")
        return 0

    notificaciones_30d: list[dict] = []
    entradas_tablon: list[dict] = []

    for id_boe, meta in catalogo.items():
        titulo = meta.get("titulo", id_boe)
        rango = meta.get("rango", "")
        ambito = meta.get("ambito", "")
        f_pub = meta.get("fechaPublicacion", "")
        f_act = meta.get("fechaActualizacionBoe", "")
        f_der = meta.get("fechaDerogacion", "")
        prox_vig = meta.get("proximaVigenciaBoe", "")
        estatus_der = meta.get("estatusDerogacion") == "S"
        vig_agotada = meta.get("vigenciaAgotada") == "S"

        # 1. Alertas de Vacatio Legis (entran en vigor en los próximos 30 días)
        if prox_vig and hoy_str <= prox_vig <= en_30d_str:
            notificaciones_30d.append({
                "tipo": "vacatio_legis",
                "etiqueta": "Próxima entrada en vigor",
                "fecha": core.fmt_fecha(prox_vig),
                "fechaOrden": prox_vig,
                "idBoe": id_boe,
                "titulo": titulo,
                "rango": rango,
                "ambito": ambito,
                "detalle": f"Entrada en vigor prevista para el {core.fmt_fecha(prox_vig)}.",
            })

        # 2. Derogaciones en los últimos 30 días
        if (estatus_der or vig_agotada) and f_der and hace_30d_str <= f_der <= hoy_str:
            notificaciones_30d.append({
                "tipo": "derogacion",
                "etiqueta": "Norma derogada",
                "fecha": core.fmt_fecha(f_der),
                "fechaOrden": f_der,
                "idBoe": id_boe,
                "titulo": titulo,
                "rango": rango,
                "ambito": ambito,
                "detalle": f"Derogada con efectos desde el {core.fmt_fecha(f_der)}.",
            })

        # 3. Nuevas disposiciones publicadas en los últimos 30 días
        es_nueva_30d = bool(f_pub and hace_30d_str <= f_pub <= hoy_str)
        if es_nueva_30d:
            notificaciones_30d.append({
                "tipo": "nueva_norma",
                "etiqueta": "Nueva disposición",
                "fecha": core.fmt_fecha(f_pub),
                "fechaOrden": f_pub,
                "idBoe": id_boe,
                "titulo": titulo,
                "rango": rango,
                "ambito": ambito,
                "totalArticulos": meta.get("totalArticulos", 0),
                "detalle": f"Publicada en el BOE el {core.fmt_fecha(f_pub)}.",
            })

        # 4. Modificaciones consolidadas en los últimos 30 días
        es_modificada_30d = bool(
            f_act and hace_30d_str <= f_act <= hoy_str and f_act != f_pub
        )
        if es_modificada_30d:
            arts_afectados = extraer_articulos_recientes_norma(id_boe, max_items=15)
            notificaciones_30d.append({
                "tipo": "modificacion",
                "etiqueta": "Texto consolidado actualizado",
                "fecha": core.fmt_fecha(f_act),
                "fechaOrden": f_act,
                "idBoe": id_boe,
                "titulo": titulo,
                "rango": rango,
                "ambito": ambito,
                "articulosConHistorial": meta.get("articulosConHistorial", 0),
                "articulosMuestra": arts_afectados,
                "detalle": f"Actualización consolidada el {core.fmt_fecha(f_act)}.",
            })

        # 5. Entradas para el Tablón general de cambios normativos (últimos 180 días)
        hace_180d_str = (ahora - timedelta(days=180)).strftime("%Y%m%d")
        fecha_evento = f_der if (estatus_der and f_der) else (f_act or f_pub)
        if fecha_evento and fecha_evento >= hace_180d_str:
            tipo_tablon = (
                "derogacion" if estatus_der
                else ("nueva" if f_act == f_pub else "reforma")
            )
            entradas_tablon.append({
                "fecha": core.fmt_fecha(fecha_evento),
                "fechaOrden": fecha_evento,
                "tipo": tipo_tablon,
                "idBoe": id_boe,
                "titulo": titulo,
                "rango": rango,
                "ambito": ambito,
                "totalArticulos": meta.get("totalArticulos", 0),
                "articulosConHistorial": meta.get("articulosConHistorial", 0),
                "proximaVigencia": core.fmt_fecha(prox_vig) if prox_vig else "",
            })

    notificaciones_30d.sort(key=lambda x: (x["fechaOrden"], x["idBoe"]), reverse=True)
    entradas_tablon.sort(key=lambda x: (x["fechaOrden"], x["idBoe"]), reverse=True)

    core.NOVEDADES_FILE.write_text(
        json.dumps(
            {
                "generado": ahora.isoformat(),
                "ventanaDias": 30,
                "totalNotificaciones": len(notificaciones_30d),
                "items": notificaciones_30d[:500],
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    core.TABLON_FILE.write_text(
        json.dumps(
            {
                "generado": ahora.isoformat(),
                "totalEntradas": len(entradas_tablon),
                "entradas": entradas_tablon[:1000],
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    print(
        f"Novedades y Tablón generados: {len(notificaciones_30d)} notificaciones (30d) | "
        f"{len(entradas_tablon)} entradas en tablón."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
