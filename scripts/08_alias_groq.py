#!/usr/bin/env python3
"""
Paso 8 (opcional y autónomo): Enriquecedor diario de alias/abreviaciones
jurídicas mediante Groq API (con búsqueda web integrada).
- Se autocontrola para ejecutarse como máximo 1 vez cada 24 horas.
- Procesa normas relevantes (relevancia >= 3) en lotes de 25.
- Guarda `0` cuando una ley no tiene siglas conocidas para no reconsultarla.
- Ante cualquier error de API/cuota, no marca el lote fallido y aplaza a mañana.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boe_core as core

ALIAS_IA_FILE = core.LEYES_DIR / "alias_ia.js"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
HORAS_ENTRE_EJECUCIONES = 24
TAMANO_LOTE_DEFECTO = 25
MAX_LOTES_POR_DIA = 20  # 20 x 25 = máx. 500 normas al día


def normalizar_alias(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", str(texto or "")) if not unicodedata.combining(c)
    )
    limpio = re.sub(r"\s+", " ", sin_tildes.strip().lower())
    return limpio


def cargar_estado_alias_ia() -> dict:
    data = core.leer_js_global(ALIAS_IA_FILE, None)
    if not isinstance(data, dict):
        return {"ultimaEjecucionUtc": "", "modelo": DEFAULT_MODEL, "normas": {}}
    if not isinstance(data.get("normas"), dict):
        data["normas"] = {}
    return data


def guardar_estado_alias_ia(estado: dict) -> None:
    core.escribir_js_global(
        ALIAS_IA_FILE,
        "window.BOE_ALIAS_IA",
        estado,
        "Diccionario incremental de siglas/alias jurídicos (0 = sin sigla consolidada).",
    )


def han_pasado_24h(ultima_iso: str, ahora: datetime) -> bool:
    if not ultima_iso:
        return True
    try:
        dt_prev = datetime.fromisoformat(ultima_iso.replace("Z", "+00:00"))
        if dt_prev.tzinfo is None:
            dt_prev = dt_prev.replace(tzinfo=timezone.utc)
        return (ahora - dt_prev).total_seconds() >= HORAS_ENTRE_EJECUCIONES * 3600
    except ValueError:
        return True


def extraer_json_desde_texto(texto: str) -> dict | None:
    if not texto:
        return None
    limpio = texto.strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio, flags=re.IGNORECASE)
    limpio = re.sub(r"\s*```$", "", limpio)

    try:
        obj = json.loads(limpio)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass

    inicio = limpio.find("{")
    fin = limpio.rfind("}")
    if inicio != -1 and fin > inicio:
        try:
            obj = json.loads(limpio[inicio : fin + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def consultar_lote_groq(api_key: str, modelo: str, lote: list[tuple[str, str]]) -> dict:
    """
    Envía un lote de (idBoe, titulo) a Groq y devuelve un dict {idBoe: list[str] | 0}.
    Lanza excepción si la API falla o devuelve una respuesta inválida.
    """
    lista_entrada = [{"id": id_boe, "titulo": titulo} for id_boe, titulo in lote]

    system_prompt = (
        "Eres un jurista español experto en legislación del BOE. "
        "Para cada norma de la lista, busca y devuelve SOLO las abreviaciones o siglas "
        "realmente usadas en la práctica jurídica española (ej. 'LGT', 'LAU', 'LPH', 'LSC', "
        "'TRLGSS', 'LPRL', 'LOREG', 'LECrim'). "
        "REGLAS ESTRICTAS:\n"
        "1. NO inventes siglas juntando iniciales si esa sigla no se usa habitualmente en España.\n"
        "2. Si una norma no tiene abreviación o sigla consolidada en la práctica, devuelve exactamente 0.\n"
        "3. Máximo 3 alias por norma, en minúsculas y sin el número de ley (eso ya lo extraemos aparte).\n"
        "4. Responde ÚNICAMENTE con un objeto JSON válido donde cada clave sea el 'id' BOE y el valor sea "
        "una lista de strings (ej. [\"lau\"]) o el número 0. Sin explicaciones adicionales."
    )

    payload: dict = {
        "model": modelo,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(lista_entrada, ensure_ascii=False)},
        ],
    }

    # Activa búsqueda web integrada en los modelos gpt-oss de Groq
    if "gpt-oss" in modelo.lower():
        payload["tools"] = [{"type": "browser_search"}]

    req = urllib.request.Request(
        GROQ_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "CodigoJuridicoBOE/1.0",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=90) as resp:
        raw_body = resp.read().decode("utf-8")

    data = json.loads(raw_body)
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("Respuesta de Groq sin 'choices'.")

    content = (choices[0].get("message") or {}).get("content") or ""
    parsed = extraer_json_desde_texto(content)
    if parsed is None:
        raise RuntimeError(f"Groq no devolvió JSON parseable: {content[:180]}")

    return parsed


def sanear_valor_alias(valor: object) -> list[str] | int:
    if valor == 0 or valor is None or valor == [] or valor == "":
        return 0
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, list):
        return 0

    limpios: list[str] = []
    vistos: set[str] = set()
    for item in valor:
        if not isinstance(item, str):
            continue
        norm = normalizar_alias(item)
        # Filtramos basura, siglas demasiado largas o simples números/años
        if 2 <= len(norm) <= 28 and not re.fullmatch(r"\d+(?:/\d+)?", norm) and norm not in vistos:
            vistos.add(norm)
            limpios.append(norm)
        if len(limpios) >= 3:
            break

    return limpios if limpios else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Enriquecedor diario de alias jurídicos vía Groq")
    parser.add_argument("--tamano-lote", type=int, default=TAMANO_LOTE_DEFECTO)
    parser.add_argument("--max-lotes", type=int, default=MAX_LOTES_POR_DIA)
    parser.add_argument("--forzar", action="store_true", help="Ignora el bloqueo de 24 horas")
    args = parser.parse_args()

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        print("Alias Groq: GROQ_API_KEY no configurada. Saltando sin errores.")
        return 0

    ahora = core.ahora_utc()
    estado = cargar_estado_alias_ia()

    if not args.forzar and not han_pasado_24h(estado.get("ultimaEjecucionUtc", ""), ahora):
        print(f"Alias Groq: ya ejecutado en las últimas 24h ({estado.get('ultimaEjecucionUtc')}). Mañana sigo.")
        return 0

    catalogo = core.cargar_catalogo()
    if not catalogo:
        print("Alias Groq: catálogo vacío.")
        return 0

    ya_consultadas = estado["normas"]
    pendientes: list[tuple[str, str]] = []

    for id_boe, meta in sorted(catalogo.items()):
        if meta.get("sinArticulado"):
            continue
        # Solo consultamos normas relevantes (evitamos leyes modificativas y decretos menores)
        if int(meta.get("relevancia", 2)) < 3:
            continue
        if id_boe in ya_consultadas:
            continue
        pendientes.append((id_boe, str(meta.get("titulo") or id_boe)))

    if not pendientes:
        estado["ultimaEjecucionUtc"] = ahora.isoformat()
        guardar_estado_alias_ia(estado)
        print("Alias Groq: todas las normas relevantes ya están revisadas (0 pendientes).")
        return 0

    print(
        f"Alias Groq: {len(pendientes)} normas relevantes pendientes | "
        f"modelo={DEFAULT_MODEL} | lotes de {args.tamano_lote} (máx. {args.max_lotes} lotes hoy)."
    )

    lotes_ok = 0
    normas_actualizadas = 0
    con_siglas = 0
    sin_siglas = 0
    detenido_por_error = False

    for num_lote in range(args.max_lotes):
        ini = num_lote * args.tamano_lote
        lote = pendientes[ini : ini + args.tamano_lote]
        if not lote:
            break

        try:
            respuesta = consultar_lote_groq(api_key, DEFAULT_MODEL, lote)
        except urllib.error.HTTPError as exc:
            cuerpo_err = ""
            try:
                cuerpo_err = exc.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            print(f"[AVISO] Lote {num_lote + 1} detenido por HTTP {exc.code}: {cuerpo_err}. Mañana sigo.")
            detenido_por_error = True
            break
        except Exception as exc:
            print(f"[AVISO] Lote {num_lote + 1} detenido por error de API/modelo ({exc}). Mañana sigo.")
            detenido_por_error = True
            break

        # Solo marcamos las IDs que realmente vinieron en la respuesta JSON
        for id_boe, _ in lote:
            if id_boe not in respuesta:
                continue
            val = sanear_valor_alias(respuesta[id_boe])
            ya_consultadas[id_boe] = val
            normas_actualizadas += 1
            if val == 0:
                sin_siglas += 1
            else:
                con_siglas += 1

        lotes_ok += 1
        estado["modelo"] = DEFAULT_MODEL
        # Guardado incremental tras cada lote para no perder progreso si falla el siguiente
        guardar_estado_alias_ia(estado)
        print(f"   -> Lote {num_lote + 1} OK ({len(lote)} normas procesadas).")
        time.sleep(2.0)

    # Registramos la fecha de ejecución de hoy para no reintentar cada 20 min si hubo cuota agotada o ya avanzamos hoy
    if lotes_ok > 0 or detenido_por_error:
        estado["ultimaEjecucionUtc"] = ahora.isoformat()
        guardar_estado_alias_ia(estado)

    print(
        f"Alias Groq finalizado: {lotes_ok} lote(s) OK | {normas_actualizadas} normas registradas "
        f"({con_siglas} con alias, {sin_siglas} marcadas como 0)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
