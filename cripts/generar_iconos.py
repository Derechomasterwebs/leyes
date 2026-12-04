#!/usr/bin/env python3
"""
Genera todos los iconos PWA (Android, iOS, Windows Store MSIX) y favicon.ico
a partir de la imagen colocada en temp/, y limpia temp/ al terminar.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE_DIR / "temp"
ICONS_DIR = BASE_DIR / "icons"

EXTENSIONES_VALIDAS = {".png", ".jpg", ".jpeg", ".webp"}


def buscar_imagen_origen() -> Path | None:
    if not TEMP_DIR.exists():
        return None
    for f in sorted(TEMP_DIR.iterdir()):
        if f.is_file() and f.suffix.lower() in EXTENSIONES_VALIDAS:
            return f
    return None


def preparar_cuadrado(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    w, h = rgba.size
    lado = min(w, h)
    left = (w - lado) // 2
    top = (h - lado) // 2
    return rgba.crop((left, top, left + lado, top + lado))


def guardar_png(base_sq: Image.Image, destino: Path, ancho: int, alto: int) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    if ancho == alto:
        resized = base_sq.resize((ancho, alto), Image.Resampling.LANCZOS)
        resized.save(destino, format="PNG", optimize=True)
    else:
        # Para Wide310x150Logo centramos el isotipo sobre lienzo transparente/fondo
        lienzo = Image.new("RGBA", (ancho, alto), (15, 23, 42, 255))
        tam_icon = int(alto * 0.72)
        icono = base_sq.resize((tam_icon, tam_icon), Image.Resampling.LANCZOS)
        lienzo.paste(icono, ((ancho - tam_icon) // 2, (alto - tam_icon) // 2), icono)
        lienzo.save(destino, format="PNG", optimize=True)


def main() -> int:
    origen = buscar_imagen_origen()
    if not origen:
        print("No se encontró ninguna imagen en temp/. Nada que generar.")
        return 0

    print(f"Generando iconos y favicon desde {origen.name}...")
    with Image.open(origen) as raw:
        cuadrada = preparar_cuadrado(raw)

        # 1. Android / PWA estándar
        guardar_png(cuadrada, ICONS_DIR / "android" / "launchericon-192x192.png", 192, 192)
        guardar_png(cuadrada, ICONS_DIR / "android" / "launchericon-512x512.png", 512, 512)

        # 2. iOS / Apple Touch Icon
        guardar_png(cuadrada, ICONS_DIR / "ios" / "180.png", 180, 180)
        guardar_png(cuadrada, ICONS_DIR / "ios" / "1024.png", 1024, 1024)

        # 3. Windows Store MSIX
        guardar_png(cuadrada, ICONS_DIR / "windows" / "StoreLogo.scale-100.png", 50, 50)
        guardar_png(cuadrada, ICONS_DIR / "windows" / "Square44x44Logo.scale-100.png", 44, 44)
        guardar_png(cuadrada, ICONS_DIR / "windows" / "Square44x44Logo.targetsize-256.png", 256, 256)
        guardar_png(cuadrada, ICONS_DIR / "windows" / "Square150x150Logo.scale-100.png", 150, 150)
        guardar_png(cuadrada, ICONS_DIR / "windows" / "Wide310x150Logo.scale-100.png", 310, 150)

        # 4. Favicon multi-resolución en la raíz (16, 32, 48)
        cuadrada.save(
            BASE_DIR / "favicon.ico",
            format="ICO",
            sizes=[(16, 16), (32, 32), (48, 48)],
        )

    # Limpiamos temp/ para dejar el repositorio impecable
    shutil.rmtree(TEMP_DIR, ignore_errors=True)
    print("Iconos generados en icons/, favicon.ico creado y carpeta temp/ eliminada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
