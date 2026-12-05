#!/usr/bin/env python3
"""
Paso 1: Sincronizador por lotes (máx. 50 normas por ejecución) de legislación
consolidada del BOE agrupada por Título (titleN.md). Lee la cola priorizada
de 00_radar_catalogo.py y persiste los descartes en leyes/descartadas_boe.js.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

LOTE_MAXIMO = 50
ANOS_RETENCION_DEROGADAS = 5
DESCARTADAS_FILE = core.LEYES_DIR / "descartadas_boe.js"
COLA_FILE = core.LEYES_DIR / "cola_descarga.js"


def hace_mas_de_n_anos(fecha_str: str, ref_dt: datetime, anos: int = ANOS_RETENCION_DEROGADAS) -> bool:
    limpia = "".join(ch for ch in (fecha_str or "") if ch.isdigit())
    if len(limpia) < 8:
        return False
    try:
        dt_fecha = datetime.strptime(limpia[:8], "%Y%m%d").replace(tzinfo=ref_dt.tzinfo)
    except ValueError:
        return False
    return (ref_dt - dt_fecha).days > int(anos * 365.25)


def completar_fechas_desde_metadatos(meta: dict) -> bool:
    """Consulta /id/{id}/metadatos para obtener estatus_derogacion, fecha_derogacion y fecha_vigencia."""
    md = core.descargar_metadatos_json(meta["idBoe"])
    if not md:
        return False
    if md.get("estatus_derogacion"):
        meta["estatusDerogacion"] = str(md["estatus_derogacion"]).strip()
    if md.get("fecha_derogacion"):
        meta["fechaDerogacion"] = str(md["fecha_derogacion"]).strip()
    if md.get("estatus_anulacion"):
        meta["estatusAnulacion"] = str(md["estatus_anulacion"]).strip()
    if md.get("fecha_anulacion"):
        meta["fechaAnulacion"] = str(md["fecha_anulacion"]).strip()
    if md.get("fecha_vigencia") and not meta.get("fechaVigencia"):
        meta["fechaVigencia"] = str(md["fecha_vigencia"]).strip()
    return True


def es_derogada_o_anulada_sin_fecha(meta: dict) -> bool:
    es_baja = (
        meta.get("estatusDerogacion") == "S"
        or meta.get("estatusAnulacion") == "S"
        or meta.get("vigenciaAgotada") == "S"
    )
    f_baja = meta.get("fechaDerogacion") or meta.get("fechaAnulacion") or ""
    return es_baja and not f_baja


def es_excluida_por_derogacion_antigua(meta: dict, ref_dt: datetime) -> bool:
    for campo in ("fechaDerogacion", "fechaAnulacion"):
        f_fin = meta.get(campo, "")
        if f_fin and hace_mas_de_n_anos(f_fin, ref_dt, ANOS_RETENCION_DEROGADAS):
            return True
    return False


def procesar_norma(meta_remota: dict, prev_local: dict | None, fecha_hoy: str, hoy_aaaammdd: str) -> dict | None:
    id_boe = meta_remota["idBoe"]
    carpeta_norma = core.LEYES_DIR / id_boe
    carpeta_norma.mkdir(parents=True, exist_ok=True)

    xml_str = core.descargar_texto_xml(id_boe)
    articulos, proxima_vigencia = core.parsear_norma_xml_completa(xml_str, hoy_aaaammdd)

    if not articulos:
        registro = dict(meta_remota)
        registro.update({
            "actualizadoLocal": fecha_hoy,
            "totalArticulos": 0,
            "sinArticulado": True,
            "historialCompleto": True,
            "remisionesPendientes": False,
            "seoPendiente": False,
            "busquedaIndexada": True,
            "metadatosAuditados": bool(meta_remota.get("metadatosAuditados")),
        })
        return registro

    previos_md = core.leer_articulos_norma_md(carpeta_norma)

    slugs_actuales = {a["slug"] for a in articulos}
    articulos_completos = list(articulos)

    for slug_ant, cont_ant in sorted(previos_md.items()):
        if slug_ant in slugs_actuales:
            continue
        vigente = cont_ant.split(core.MARCADOR_HISTORIAL, 1)[0].strip()
        primera_linea = vigente.splitlines()[0].strip() if vigente else f"# {slug_ant}"
        nuevo_md = (
            vigente
            if core.PATRON_DEROGADO.search(vigente)
            else f"{primera_linea}\n\n(Derogado / suprimido del texto consolidado BOE)"
        )
        articulos_completos.append({
            "slug": slug_ant,
            "titulo": primera_linea.lstrip("#").strip(),
            "markdown": nuevo_md,
            "historial_md": [],
            "libro": "",
            "tituloNorma": "",
            "capitulo": "",
            "seccion": "",
            "notaMod": "Suprimido del texto consolidado BOE",
            "derogado": True,
            "proximaVigencia": "",
        })

    bloques = core.agrupar_articulos_por_titulo(articulos_completos)
    indice_articulos: list[dict] = []
    modificados = 0
    con_historial = 0
    detalles_cambios: list[dict] = []
    archivos_title_validos: set[str] = set()

    for bloque in bloques:
        nombre_title_md = f"{bloque['slug']}.md"
        archivos_title_validos.add(nombre_title_md)
        entradas_bloque: list[tuple[str, str]] = []

        for art in bloque["articulos"]:
            slug = art["slug"]
            final_art_md, cambio, tiene_hist = core.construir_contenido_articulo_md(
                contenido_previo_art=previos_md.get(slug, ""),
                nuevo_md=art["markdown"],
                entradas_hist_xml=art["historial_md"],
                fecha_hoy=fecha_hoy,
                nota_mod=art["notaMod"],
            )
            entradas_bloque.append((slug, final_art_md))

            if cambio:
                modificados += 1
                if len(detalles_cambios) < 25:
                    detalles_cambios.append({
                        "slug": slug,
                        "titulo": art["titulo"],
                        "nota": art["notaMod"],
                        "derogado": art["derogado"],
                    })
            if tiene_hist:
                con_historial += 1

            indice_articulos.append({
                "id": slug,
                "titulo": art["titulo"],
                "bloque": bloque["slug"],
                "archivo": f"leyes/{id_boe}/{nombre_title_md}",
                "historial": tiene_hist,
                "libro": art["libro"],
                "tituloNorma": art["tituloNorma"],
                "capitulo": art["capitulo"],
                "seccion": art["seccion"],
                "derogado": art["derogado"],
                "proximaVigencia": art.get("proximaVigencia", ""),
            })

        core.guardar_bloque_title_md(carpeta_norma / nombre_title_md, entradas_bloque)

    for ruta_md_existente in carpeta_norma.glob("*.md"):
        if ruta_md_existente.name not in archivos_title_validos:
            ruta_md_existente.unlink(missing_ok=True)

    indice_norma = {
        "idBoe": id_boe,
        "titulo": meta_remota["titulo"],
        "rango": meta_remota["rango"],
        "ambito": meta_remota["ambito"],
        "fechaDisposicion": meta_remota["fechaDisposicion"],
        "fechaPublicacion": meta_remota["fechaPublicacion"],
        "fechaVigencia": meta_remota.get("fechaVigencia", ""),
        "fechaActualizacionBoe": meta_remota["fechaActualizacionBoe"],
        "estatusDerogacion": meta_remota["estatusDerogacion"],
        "fechaDerogacion": meta_remota["fechaDerogacion"],
        "estatusAnulacion": meta_remota.get("estatusAnulacion", ""),
        "fechaAnulacion": meta_remota.get("fechaAnulacion", ""),
        "vigenciaAgotada": meta_remota["vigenciaAgotada"],
        "urlEli": meta_remota["urlEli"],
        "actualizadoLocal": fecha_hoy,
        "proximaVigenciaBoe": proxima_vigencia,
        "totalBloques": len(bloques),
        "articulos": indice_articulos,
    }
    core.escribir_js_global(
        carpeta_norma / "indice.js",
        f'window.BOE_INDICES["{id_boe}"]',
        indice_norma,
        f"Índice de artículos de {id_boe} agrupados por Título.",
    )

    registro = dict(meta_remota)
    registro.update({
        "indiceScript": f"leyes/{id_boe}/indice.js",
        "actualizadoLocal": fecha_hoy,
        "esNuevaAlta": prev_local is None,
        "totalArticulos": len(indice_articulos),
        "totalBloques": len(bloques),
        "articulosConHistorial": con_historial,
        "modificadosUltimaPasada": modificados,
        "ultimosCambios": detalles_cambios,
        "proximaVigenciaBoe": proxima_vigencia,
        "historialCompleto": True,
        "remisionesPendientes": True,
        "seoPendiente": True,
        "busquedaIndexada": False,
        "metadatosAuditados": bool(meta_remota.get("metadatosAuditados")),
    })
    return registro


def main() -> int:
    parser = argparse.ArgumentParser(description="Sincronizador por lotes de legislación BOE")
    parser.add_argument("--limite", type=int, default=LOTE_MAXIMO)
    args = parser.parse_args()

    ahora = core.ahora_utc()
    fecha_hoy = ahora.strftime("%Y-%m-%d")
    hoy_aaaammdd = ahora.strftime("%Y%m%d")

    cola = core.leer_js_global(COLA_FILE, None)
    if not isinstance(cola, dict) or not isinstance(cola.get("pendientes"), list):
        print("[ERROR] No se encontró leyes/cola_descarga.js. Ejecuta 00_radar_catalogo.py primero.")
        return 1

    pendientes: list[dict] = cola["pendientes"]
    excluidas_derog = int(cola.get("excluidasDerogadas", 0))
    excluidas_rango = int(cola.get("excluidasRango", 0))

    catalogo_local = core.cargar_catalogo()
    descartadas = core.leer_js_global(DESCARTADAS_FILE, {})
    if not isinstance(descartadas, dict):
        descartadas = {}

    if not pendientes:
        core.guardar_catalogo(
            catalogo_local,
            {
                "pendientesRestantes": 0,
                "excluidasDerogadas": excluidas_derog,
                "excluidasRango": excluidas_rango,
            },
        )
        print("Todo al día. 0 normas descargadas.")
        return 0

    procesadas = 0
    descartadas_metadatos = 0
    idx_cola = 0

    while procesadas < args.limite and idx_cola < len(pendientes):
        meta = pendientes[idx_cola]
        idx_cola += 1
        id_boe = meta["idBoe"]

        agotada_flag = (
            meta.get("vigenciaAgotada") == "S"
            or meta.get("estatusDerogacion") == "S"
            or meta.get("estatusAnulacion") == "S"
        )
        if (agotada_flag and not meta.get("fechaDerogacion") and not meta.get("fechaAnulacion")) or not meta.get("fechaVigencia"):
            if completar_fechas_desde_metadatos(meta):
                meta["metadatosAuditados"] = True

        if es_excluida_por_derogacion_antigua(meta, ahora) or es_derogada_o_anulada_sin_fecha(meta):
            descartadas_metadatos += 1
            excluidas_derog += 1
            f_baja = meta.get("fechaDerogacion") or meta.get("fechaAnulacion") or "sin fecha informada"
            descartadas[id_boe] = {
                "fechaAct": meta.get("fechaActualizacionBoe", ""),
                "motivo": f_baja,
            }
            print(f"[DESCARTADA -> lista negra] {id_boe} — Derogada/anulada ({core.fmt_fecha(f_baja)}).")
            continue

        print(f"[{procesadas + 1}/{args.limite}] ({meta.get('ambito') or 'N/D'} · {meta.get('rango') or 'Norma'}) {id_boe} — {meta['titulo'][:70]}...")
        try:
            reg = procesar_norma(meta, catalogo_local.get(id_boe), fecha_hoy, hoy_aaaammdd)
            if reg:
                catalogo_local[id_boe] = reg
                descartadas.pop(id_boe, None)
                procesadas += 1
                print(
                    f"   -> OK: {reg['totalArticulos']} arts en {reg.get('totalBloques', 1)} bloque(s) | "
                    f"{reg.get('modificadosUltimaPasada', 0)} cambios"
                )
        except Exception as exc:
            print(f"   -> [ERROR] {id_boe}: {exc}")

        time.sleep(0.35)

    # Persistimos la lista negra de descartes para no volver a consultarlas
    if descartadas_metadatos > 0:
        core.escribir_js_global(
            DESCARTADAS_FILE,
            "window.BOE_DESCARTADAS",
            descartadas,
            "Caché persistente de normas derogadas/anuladas descartadas para evitar re-consultas.",
        )

    restantes = max(0, len(pendientes) - idx_cola)
    core.guardar_catalogo(
        catalogo_local,
        {
            "pendientesRestantes": restantes,
            "excluidasDerogadas": excluidas_derog,
            "excluidasRango": excluidas_rango,
            "ultimaEjecucionLote": procesadas,
        },
    )
    print(
        f"Lote completado: {procesadas} normas descargadas | "
        f"{descartadas_metadatos} enviadas a lista negra | "
        f"Pendientes restantes: {restantes}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
