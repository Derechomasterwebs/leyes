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





```
