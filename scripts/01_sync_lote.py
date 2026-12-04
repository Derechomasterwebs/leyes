#!/usr/bin/env python3
"""
Paso 1: Sincronizador por lotes (máx. 50 normas por ejecución) de legislación
consolidada del BOE agrupada por Título (titleN.md), excluyendo Órdenes/Circulares
y normas derogadas o anuladas hace más de 5 años (o sin fecha de baja informada).
"""

from __future__ import annotations

import argparse
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

LOTE_MAXIMO = 50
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


def prioridad_ambito(meta: dict) -> int:
    amb = (meta.get("ambito") or "").lower()
    if "auton" in amb:
        return 2
    if "estatal" in amb or "europ" in amb:
        return 0
    return 1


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
    parser.add_argument("--solo-comprobar", action="store_true")
    args = parser.parse_args()

    ahora = core.ahora_utc()
    fecha_hoy = ahora.strftime("%Y-%m-%d")
    hoy_aaaammdd = ahora.strftime("%Y%m%d")

    print("Consultando catálogo global de legislación consolidada en API BOE...")
    lista_raw = core.obtener_catalogo_remoto_boe()
    if not lista_raw:
        print("[ERROR] No se recibieron datos del catálogo BOE.")
        return 1

    catalogo_local = core.cargar_catalogo()
    pendientes: list[dict] = []
    excluidas_derog = 0
    excluidas_rango = 0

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

    pend_autonomicas = sum(1 for m in pendientes if prioridad_ambito(m) == 2)
    print(
        f"Catálogo BOE: {len(lista_raw)} totales | "
        f"{excluidas_rango} excluidas por rango | "
        f"{excluidas_derog} excluidas (>{ANOS_RETENCION_DEROGADAS} años derogadas) | "
        f"{len(pendientes)} pendientes ({len(pendientes) - pend_autonomicas} estatales/otros, {pend_autonomicas} autonómicas)."
    )

    if args.solo_comprobar:
        return 0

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
            print(f"[DESCARTADA] {id_boe} — Derogada/anulada ({core.fmt_fecha(f_baja)}).")
            continue

        print(f"[{procesadas + 1}/{args.limite}] ({meta.get('ambito') or 'N/D'} · {meta.get('rango') or 'Norma'}) {id_boe} — {meta['titulo'][:70]}...")
        try:
            reg = procesar_norma(meta, catalogo_local.get(id_boe), fecha_hoy, hoy_aaaammdd)
            if reg:
                catalogo_local[id_boe] = reg
                procesadas += 1
                print(
                    f"   -> OK: {reg['totalArticulos']} arts en {reg.get('totalBloques', 1)} bloque(s) | "
                    f"{reg.get('modificadosUltimaPasada', 0)} cambios"
                )
        except Exception as exc:
            print(f"   -> [ERROR] {id_boe}: {exc}")

        time.sleep(0.35)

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
        f"{descartadas_metadatos} descartadas tras verificar fecha de derogación | "
        f"Pendientes restantes: {restantes}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
