#!/usr/bin/env python3
"""
Paso 1: Sincronizador por lotes (máx. 50 normas por ejecución) de legislación
consolidada del BOE (Leyes, Leyes Orgánicas, Decretos, Reales Decretos y
Reglamentos estatales y autonómicos), excluyendo Órdenes/Circulares/Resoluciones
y normas derogadas hace más de 5 años.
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

# Prefijos de rango normativo de bajo nivel que se excluyen del catálogo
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
        "vigenciaAgotada": str(item.get("vigencia_agotada") or ""),
        "urlEli": str(item.get("url_eli") or ""),
    }


def es_excluida_por_derogacion_antigua(meta: dict, ref_dt: datetime) -> bool:
    f_der = meta.get("fechaDerogacion", "")
    if f_der and hace_mas_de_n_anos(f_der, ref_dt, ANOS_RETENCION_DEROGADAS):
        return True
    if meta.get("estatusDerogacion") == "S" or meta.get("vigenciaAgotada") == "S":
        f_act = meta.get("fechaActualizacionBoe", "")
        if f_act and hace_mas_de_n_anos(f_act, ref_dt, ANOS_RETENCION_DEROGADAS):
            return True
    return False


def prioridad_ambito(meta: dict) -> int:
    """0 = Estatal/Europeo (máxima prioridad), 1 = Otros, 2 = Autonómico (después)."""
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
        })
        return registro

    articulos_previos = core.leer_articulos_norma_md(carpeta_norma)
    indice_previo = core.leer_js_global(carpeta_norma / "indice.js", {})
    archivos_previos = {
        art["id"]: Path(art.get("archivo", "")).stem
        for art in indice_previo.get("articulos", [])
        if isinstance(art, dict) and art.get("id") and art.get("archivo")
    } if isinstance(indice_previo, dict) else {}

    indice_articulos: list[dict] = []
    articulos_por_bloque: dict[str, list[tuple[str, str]]] = {}
    modificados = 0
    con_historial = 0
    detalles_cambios: list[dict] = []

    for bloque in core.agrupar_articulos_por_titulo(articulos):
        entradas_bloque: list[tuple[str, str]] = []
        for art in bloque["articulos"]:
            slug = art["slug"]
            contenido, cambio, tiene_hist = core.construir_contenido_articulo_md(
                articulos_previos.get(slug, ""),
                art["markdown"],
                art["historial_md"],
                fecha_hoy,
                art["notaMod"],
            )
            entradas_bloque.append((slug, contenido))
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
                "archivo": f"leyes/{id_boe}/{bloque['slug']}.md",
                "historial": tiene_hist,
                "libro": art["libro"],
                "tituloNorma": art["tituloNorma"],
                "capitulo": art["capitulo"],
                "seccion": art["seccion"],
                "derogado": art["derogado"],
            })
        articulos_por_bloque[bloque["slug"]] = entradas_bloque

    slugs_actuales = {art["slug"] for art in articulos}
    indice_previo_por_slug = {
        art["id"]: art
        for art in indice_previo.get("articulos", [])
        if isinstance(art, dict) and art.get("id")
    } if isinstance(indice_previo, dict) else {}
    for slug, contenido in sorted(articulos_previos.items()):
        if slug in slugs_actuales:
            continue

        vigente = contenido.split(core.MARCADOR_HISTORIAL, 1)[0].strip()
        primera_linea = vigente.splitlines()[0].strip() if vigente else f"# {slug}"
        if not core.PATRON_DEROGADO.search(vigente):
            nuevo_md = f"{primera_linea}\n\n(Derogado / suprimido del texto consolidado BOE)"
            contenido, cambio, tiene_hist = core.construir_contenido_articulo_md(
                contenido, nuevo_md, [], fecha_hoy, "Suprimido del texto consolidado BOE"
            )
            if cambio:
                modificados += 1
        else:
            tiene_hist = core.MARCADOR_HISTORIAL in contenido

        art_previo = indice_previo_por_slug.get(slug, {})
        bloque_previo = archivos_previos.get(slug, "")
        if bloque_previo not in articulos_por_bloque:
            bloque_previo = "title1"
        articulos_por_bloque.setdefault(bloque_previo, []).append((slug, contenido))
        indice_articulos.append({
            "id": slug,
            "titulo": primera_linea.lstrip("#").strip(),
            "archivo": f"leyes/{id_boe}/{bloque_previo}.md",
            "historial": tiene_hist,
            "libro": art_previo.get("libro", ""),
            "tituloNorma": art_previo.get("tituloNorma", ""),
            "capitulo": art_previo.get("capitulo", ""),
            "seccion": art_previo.get("seccion", ""),
            "derogado": True,
        })

    for slug_bloque, entradas_bloque in articulos_por_bloque.items():
        core.guardar_bloque_title_md(carpeta_norma / f"{slug_bloque}.md", entradas_bloque)

    indice_norma = {
        "idBoe": id_boe,
        "titulo": meta_remota["titulo"],
        "rango": meta_remota["rango"],
        "ambito": meta_remota["ambito"],
        "fechaDisposicion": meta_remota["fechaDisposicion"],
        "fechaPublicacion": meta_remota["fechaPublicacion"],
        "fechaActualizacionBoe": meta_remota["fechaActualizacionBoe"],
        "estatusDerogacion": meta_remota["estatusDerogacion"],
        "fechaDerogacion": meta_remota["fechaDerogacion"],
        "vigenciaAgotada": meta_remota["vigenciaAgotada"],
        "urlEli": meta_remota["urlEli"],
        "actualizadoLocal": fecha_hoy,
        "proximaVigenciaBoe": proxima_vigencia,
        "articulos": indice_articulos,
    }
    core.escribir_js_global(
        carpeta_norma / "indice.js",
        f'window.BOE_INDICES["{id_boe}"]',
        indice_norma,
        f"Índice de artículos de {id_boe}.",
    )

    registro = dict(meta_remota)
    registro.update({
        "indiceScript": f"leyes/{id_boe}/indice.js",
        "actualizadoLocal": fecha_hoy,
        "esNuevaAlta": prev_local is None,
        "totalArticulos": len(indice_articulos),
        "articulosConHistorial": con_historial,
        "modificadosUltimaPasada": modificados,
        "ultimosCambios": detalles_cambios,
        "proximaVigenciaBoe": proxima_vigencia,
        "historialCompleto": True,
        "remisionesPendientes": True,
        "seoPendiente": True,
        "busquedaIndexada": False,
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

        prev["estatusDerogacion"] = meta["estatusDerogacion"]
        prev["fechaDerogacion"] = meta["fechaDerogacion"]
        prev["vigenciaAgotada"] = meta["vigenciaAgotada"]

        vence_vacatio = bool(prev.get("proximaVigenciaBoe") and prev["proximaVigenciaBoe"] <= hoy_aaaammdd)
        cambio_boe = prev.get("fechaActualizacionBoe") != meta["fechaActualizacionBoe"]
        falta_indice = not prev.get("sinArticulado") and not (core.LEYES_DIR / id_boe / "indice.js").exists()

        if cambio_boe or vence_vacatio or falta_indice:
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
        f"{excluidas_rango} excluidas por rango (Órdenes/Circulares/Resoluciones) | "
        f"{excluidas_derog} excluidas (>{ANOS_RETENCION_DEROGADAS} años derogadas) | "
        f"{len(pendientes)} pendientes ({len(pendientes) - pend_autonomicas} estatales/otros, {pend_autonomicas} autonómicas)."
    )

    if args.solo_comprobar:
        return 0

    lote = pendientes[: args.limite]
    if not lote:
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
    for idx, meta in enumerate(lote, start=1):
        id_boe = meta["idBoe"]
        print(f"[{idx}/{len(lote)}] ({meta.get('ambito') or 'N/D'} · {meta.get('rango') or 'Norma'}) {id_boe} — {meta['titulo'][:70]}...")
        try:
            reg = procesar_norma(meta, catalogo_local.get(id_boe), fecha_hoy, hoy_aaaammdd)
            if reg:
                catalogo_local[id_boe] = reg
                procesadas += 1
                print(
                    f"   -> OK: {reg['totalArticulos']} arts | "
                    f"{reg.get('modificadosUltimaPasada', 0)} cambios | "
                    f"próx. vigencia: {reg.get('proximaVigenciaBoe') or 'ninguna'}"
                )
        except Exception as exc:
            print(f"   -> [ERROR] {id_boe}: {exc}")

        if idx < len(lote):
            time.sleep(0.35)

    restantes = max(0, len(pendientes) - len(lote))
    core.guardar_catalogo(
        catalogo_local,
        {
            "pendientesRestantes": restantes,
            "excluidasDerogadas": excluidas_derog,
            "excluidasRango": excluidas_rango,
            "ultimaEjecucionLote": procesadas,
        },
    )
    print(f"Lote completado: {procesadas}/{len(lote)} normas | Pendientes restantes: {restantes}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
