```
FASE 1

boe-consolidado/
├── .github/workflows/sync.yml
├── scripts/
│   ├── main.py                  # Orquestador padre
│   ├── boe_core.py              # Parser XML, API client, Markdown e historial (tu motor mejorado)
│   ├── 01_sync_lote.py          # Detecta cambios en catálogo global y procesa máx. 50 normas
│   ├── 02_historial.py          # Red de seguridad para recuperar historiales pendientes (máx. 50)
│   ├── 03_novedades_tablon.py   # Genera novedades_30d.json y tablon_cambios.json
│   ├── 04_garbage_collector.py  # Purga normas con > 10 años derogadas
│   └── 05_remisiones.py         # Grafo de remisiones entre leyes y artículos
└── leyes/                       # Se genera automáticamente (catalogo_boe.json + subcarpetas BOE-...)


FASE 2

tu-repo/
├── index.html                   # Cascarón limpio con <base href="/"> y <script src="app.js" defer>
├── 404.html                     # Copia idéntica de index.html (captura /BOE-A-.../title2 en GitHub Pages)
├── styles.css                   # Estilos limpios (PC, tablet y móvil)
├── app.js                       # Router SPA, lector por bloques o deslizable, SEO y concordancias
├── .github/workflows/sync.yml   # Action horaria que dispara scripts/main.py
├── scripts/
│   ├── main.py
│   ├── boe_core.py
│   ├── 01_sync_lote.py
│   ├── 02_historial.py
│   ├── 03_novedades_tablon.py
│   ├── 04_garbage_collector.py
│   └── 05_remisiones.py
└── leyes/                       # Generado automáticamente por Python
    ├── catalogo_boe.js
    ├── novedades_30d.js
    ├── tablon_cambios.js
    ├── remisiones.js
    └── BOE-A-1889-4763/
        ├── indice.js
        ├── art-1.md
        └── ...


```
