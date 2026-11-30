# Especificación de Diseño: Pronóstico de Lluvias y Mapa Interactivo de Trujillo (Hoy, 1d, 3d, 5d, 7d)

**Fecha:** 2026-11-30  
**Ubicación del proyecto:** `c:\Users\jhacc\wether`  
**Zona objetivo:** Trujillo, La Libertad, Perú (`-8.1116, -79.0288`, zona horaria `America/Lima` / `UTC-5`) y su corredor de quebradas/cuenca cercana.

---

## 1. Objetivo y alcance

Mejorar el pipeline actual ([weathernext_pipeline.py](file:///c:/Users/jhacc/wether/weathernext_pipeline.py)) y reemplazar el dashboard compilado externo + mapa vacío por una aplicación unificada dentro de `c:\Users\jhacc\wether` que entregue:

1. **Pronóstico de lluvias en milímetros (`mm`) y ventanas horarias probables** (en hora local de Trujillo) para:
   - **Hoy** (horas restantes del día calendario actual, con detalle por franja: tarde y **noche de hoy**).
   - **Mañana (1 día)** (próximo día calendario / ventana de 24 h).
   - **3 días** (0–72 h).
   - **5 días** (0–120 h).
   - **7 días** (0–168 h).
2. **Actualización continua el mismo día y comparativa histórica**: cada ejecución guarda un historial compacto (`forecast_history.json`) para comparar lo que se pronosticaba ayer (o en la corrida previa) para el día de hoy frente a la última actualización de hoy.
3. **Mapa interactivo de la zona de Trujillo** centrado en la ciudad y las quebradas/cuencas de riesgo hídrico (Trujillo Centro, Huanchaco, Víctor Larco, Moche/Salaverry, El Porvenir / Quebrada San Ildefonso, La Esperanza / Quebrada León, Laredo, Simbal y Virú), con capas de lluvia por horizonte/hora, relieve topográfico, satélite y radar en vivo.
4. **Instalable como aplicación en celular Android (PWA + modo autónomo)**: el frontend (`web/`) será una **Progressive Web App (PWA)** móvil-primero con `manifest.webmanifest`, Service Worker (`sw.js`), íconos y diseño táctil adaptable. Si se abre desde un hosting HTTPS estático (ej. GitHub Pages / Cloudflare / Vercel) o desde el servidor local, podrá instalarse en Android. Además, si el backend Python (`server.py`) no está disponible desde el celular, la app podrá consultar **Open-Meteo directamente desde el navegador** (CORS habilitado) y guardar su propio historial diario en `localStorage` para mantener la comparativa *ayer vs. hoy* y el pronóstico de **hoy / esta noche** sin depender de tener la PC encendida.
5. **Resiliencia sin bloqueos ni GPU**: funciona en Windows con Python estándar + librerías instaladas (`requests`, `pandas`, `ee`, `ecmwf-opendata`, `xarray`, `cfgrib`), degradando con gracia si Google Earth Engine o `eccodes` no están disponibles. *(No se incluye módulo de inferencia local de `NVIDIA/earth2studio` dado que el equipo no dispone de GPU NVIDIA).*

---

## 2. Arquitectura y estructura de archivos

```text
c:\Users\jhacc\wether\
├── weathernext_pipeline.py      # Orquestador CLI (compatible con --project, --lat, --lon, --hours, --out)
├── server.py                    # Servidor HTTP local (stdlib) + endpoint POST /api/refresh
├── forecast.json                # Salida unificada para la UI (retrocompatible con series/alerts)
├── forecast_history.json        # Instantáneas compactas de corridas previas para comparar "ayer vs hoy"
├── verificar_acceso.py          # Script existente de verificación GEE
├── sources/
│   ├── __init__.py
│   ├── open_meteo.py            # Cliente multi-modelo (ECMWF IFS, AIFS, GFS, ICON) + Ensemble + grilla Trujillo
│   ├── ecmwf_ifs.py             # Cliente ecmwf-opendata a 7 días con corrección de precipitación acumulada
│   └── gee_sources.py           # WeatherNext 3 (168h opcional), IMERG V07 y GOES-19 (con corrección de escala K)
├── analytics/
│   ├── __init__.py
│   ├── rain_summary.py          # Agregación de mm (media/P50/P90), ventanas horarias y consenso multi-modelo
│   └── history.py               # Registro de corridas y cálculo de delta (ayer/previo vs. hoy)
├── web/
│   ├── index.html               # Dashboard unificado + mapa Leaflet + meta tags PWA móvil
│   ├── styles.css               # Diseño oscuro/técnico limpio y responsivo (mobile-first para Android)
│   ├── app.js                   # Lógica de pestañas, gráficos, mapa, refresco vía server.py o directo Open-Meteo + historial localStorage
│   ├── manifest.webmanifest     # Manifiesto PWA para instalación en Android ("Agregar a pantalla de inicio")
│   ├── sw.js                    # Service Worker (caché de app shell + network-first para datos)
│   └── icons/                   # Íconos PWA (192x192 y 512x512)
└── tests/
    ├── test_rain_summary.py     # Tests de horizontes Hoy/1d/3d/5d/7d, ventanas horarias y consenso
    ├── test_ecmwf_and_gee.py    # Tests de diferencial tp de ECMWF y normalización Kelvin de GOES-19
    ├── test_history.py          # Tests de comparación ayer-para-hoy vs actualización de hoy
    └── test_pipeline_schema.py  # Validación de esquema de forecast.json ante fallos parciales de fuentes
```

---

## 3. Flujo de datos y fuentes meteorológicas

### 3.1. Fuente primaria multi-modelo y ensemble (`sources/open_meteo.py`)
Para garantizar datos horarios reales de **0 a 168 horas** sin depender de aprobaciones ni claves API:
- **Consulta multi-modelo por hora** (en el punto principal de Trujillo) usando los modelos disponibles en Open-Meteo:
  - `ecmwf_ifs025` (modelo físico de alta precisión ECMWF IFS)
  - `ecmwf_aifs025` (modelo IA de ECMWF)
  - `gfs_seamless` (NOAA GFS)
  - `icon_seamless` (DWD ICON)
- **Consulta ensemble por hora** (`ecmwf_ifs025_ensemble` o respaldo `gfs_seamless` ensemble): calcula `precipP10`, `precipP50`, `precipP90`, `precipMean` y `precipProb` (% de miembros con precipitación `>= 0.1 mm/h`).
- **Consulta espacial en lote (mini-grilla de Trujillo y cuencas)** para los 9 puntos clave de monitoreo (horizonte 168 h):
  1. Trujillo Centro (`-8.1116, -79.0288`)
  2. Huanchaco (`-8.0815, -79.1190`)
  3. Víctor Larco (`-8.1380, -79.0480`)
  4. Moche / Salaverry (`-8.1720, -79.0090`)
  5. El Porvenir / Qda. San Ildefonso (`-8.0740, -78.9850`)
  6. La Esperanza / Qda. León (`-8.0650, -79.0450`)
  7. Laredo (`-8.0890, -78.9600`)
  8. Simbal / Cuenca Alta Moche (`-7.9750, -78.8150`)
  9. Virú (`-8.4170, -78.7520`)

### 3.2. ECMWF Open Data (`sources/ecmwf_ifs.py`)
- Extiende la ventana por defecto hasta 168 h (pasos de 3 h hasta 144 h y 6 h hasta 168 h, según disponibilidad del endpoint abierto de ECMWF).
- **Corrección de `tp`**: en los archivos GRIB de ECMWF Open Data, `tp` representa precipitación **acumulada desde `step=0`**. Se calculará el incremento entre pasos consecutivos `max(0, (tp[i] - tp[i-1]) * 1000)` dividido entre el intervalo de horas `delta_h` para obtener una tasa comparable en `mm/h`.
- Si falta `eccodes` o falla la descarga, retorna vacío y registra el motivo en `sourcesStatus`.

### 3.3. Google Earth Engine opcional (`sources/gee_sources.py`)
- Solo se ejecuta si `--project` es provisto y `ee.Initialize` logra autenticar sin interacción bloqueante (o con credenciales ya guardadas).
- **WeatherNext 3**: si el proyecto tiene acceso aprobado, consulta hasta `--hours` (por defecto `168`).
- **IMERG V07**: últimas 6 horas de lluvia satelital observada en `mm/h` para nowcasting de hoy/esta noche.
- **GOES-19 (`NOAA/GOES/19/MCMIPF`, `CMI_C13`)**: corrige la escala de temperatura de brillo cuando el valor devuelto supera `500` (en `forecast.json` previo se observaron valores ~`2955`–`3223`, correspondientes a enteros sin factor de escala `~0.1` o `0.05` / offset de catálogo); se aplicará la metadata de escala o normalización validada a Kelvin (`~180–330 K`) antes de evaluar el umbral convectivo.

---

## 4. Analítica de lluvias: Hoy, Mañana (1d), 3d, 5d, 7d e historial (`analytics/`)

### 4.1. Conversión horaria y agrupación local (`America/Lima`, UTC-5)
Todas las series se normalizan a timestamps ISO con offset `-05:00` para que los cortes de día y franjas ("tarde", "noche de hoy", "mañana") reflejen la hora local de Trujillo.

### 4.2. Cálculo por horizonte (`horizons`)
Para cada horizonte (`today`, `1d`, `3d`, `5d`, `7d`):
- **`today` (Hoy)**: desde la hora actual local hasta las `23:59` de hoy, con sub-bloques explícitos para **resto del día** y **esta noche (`18:00–23:59`)**.
- **`1d` (Mañana)**: día calendario siguiente completo (`00:00–23:59` de mañana) y también acumulado de las próximas 24 h.
- **`3d` / `5d` / `7d`**: ventanas acumuladas de 72 h, 120 h y 168 h desde la hora actual.

Cada horizonte calcula:
- `totalMmMean`: suma de `precipMean` en la ventana (mm).
- `totalMmP50`: suma de `precipP50` (mm).
- `totalMmP90`: suma de `precipP90` (escenario alto, mm).
- `maxProb`: probabilidad horaria máxima de lluvia (%).
- `rainHoursCount`: cantidad de horas con señal de lluvia (`precipProb >= 25` o `precipP90 >= 0.2`).
- `windows`: lista de **ventanas horarias posibles** (bloques continuos donde `precipProb >= 25` o `precipP90 >= 0.2`, permitiendo huecos de 1 h), cada una con `start`, `end`, `label` (ej. `"Hoy 20:00–23:00"`), `mmMean`, `mmP90` y `maxProb`.
- `modelTotals`: mm acumulados por cada modelo individual (`ecmwfIfs`, `ecmwfAifs`, `gfs`, `icon`, `weathernext3`) y `consensus` (`alto`, `medio`, `bajo` según desviación entre modelos).

### 4.3. Comparativa intradía y contra ayer (`analytics/history.py`)
En cada corrida se guarda en `forecast_history.json` (reteniendo últimos 14 días, máximo ~200 KB) el resumen pronosticado por fecha objetivo (`YYYY-MM-DD`).
Al generar `forecast.json`, se incluye `todayComparison`:
- `yesterdayForToday`: pronóstico que se había registrado ayer (si existe) para la fecha de hoy (`mmMean`, `maxProb`, `windowsSummary`).
- `previousRunForToday`: pronóstico de la corrida anterior del mismo día (si existe), permitiendo ver si la lluvia prevista para **esta noche** aumentó, disminuyó o desapareció en la última actualización.
- `trend`: `"aumento" | "disminucion" | "sin_cambios" | "sin_historial"`.

---

## 5. Mapa de Trujillo y Dashboard Web (`web/` y `server.py`)

### 5.1. Servidor local (`server.py`) y Modo PWA / Android
- **Servidor local (`server.py`)**: implementado con `http.server` de la librería estándar de Python (`--host 0.0.0.0 --port 8080` configurable para acceso en red local o `localhost`). Sirve archivos estáticos desde `web/` y `forecast.json` desde la raíz, y expone `POST /api/refresh` para re-ejecutar el pipeline Python y devolver el JSON actualizado (con bloqueo simple contra corridas simultáneas).
- **Instalación y operación autónoma en Android (PWA)**:
  - Incluye `manifest.webmanifest`, íconos (`192x192` y `512x512`) y Service Worker (`sw.js`) con caché de interfaz y soporte offline de la última lectura.
  - En Android Chrome, la instalación nativa como app ("Instalar aplicación") requiere servirse vía **HTTPS** (p. ej. desplegando la carpeta `web/` en GitHub Pages, Vercel, Netlify o Cloudflare Pages, o usando un túnel HTTPS al `server.py`). En `http://` de red local puede abrirse y agregarse como acceso directo, y con HTTPS se instala como app standalone completa.
  - **Modo cliente autónomo**: al pulsar "Actualizar ahora" o en la carga automática, si `POST /api/refresh` o `forecast.json` no responden (por ejemplo, abriendo la PWA desde el celular sin la PC encendida), `app.js` consulta directamente la API pública de **Open-Meteo** (multi-modelo + ensemble + los 9 puntos de Trujillo) y persiste la comparativa diaria en `localStorage` del navegador.
  - Diseño táctil optimizado para pantallas móviles: pestañas desplazables, mapa con altura adaptable y tarjetas apiladas sin desbordamiento horizontal.

### 5.2. Interfaz del Dashboard (`web/index.html`, `web/app.js`, `web/styles.css`)
1. **Cabecera de estado**: última actualización en hora de Trujillo, fuentes activas (`ECMWF IFS`, `ECMWF AIFS`, `GFS`, `ICON`, y `WeatherNext 3`/`IMERG`/`GOES-19` si aplican), botón **"Actualizar ahora"** y selector de auto-refresco (ej. desactivado / cada 1 h / cada 3 h).
2. **Bloque destacado "Hoy y esta noche"**:
   - Resumen inmediato de lluvia prevista hoy y específicamente en la franja nocturna (`18:00–23:59`), horas posibles y mm estimados.
   - Tarjeta de **evolución vs. ayer / corrida anterior** (cuando exista historial) y señal de nowcasting satelital (`GOES-19` + `IMERG`).
3. **Selector de horizonte (`Hoy` | `Mañana (1d)` | `3 días` | `5 días` | `7 días`)**:
   - Actualiza las tarjetas de **mm esperados (media y P90)**, **horas posibles de lluvia**, consenso entre modelos y tabla de ventanas horarias probables.
4. **Mapa interactivo de la zona de Trujillo (Leaflet)**:
   - Centrado en Trujillo + quebradas y cuenca cercana.
   - Capas base: Satélite, Topográfico/Relieve y Oscuro.
   - Marcadores por zona (Trujillo Centro, Huanchaco, Víctor Larco, Moche, El Porvenir/San Ildefonso, La Esperanza/León, Laredo, Simbal, Virú) coloreados y escalados según los `mm` y probabilidad del horizonte elegido, más popup con detalle horario de esa zona.
   - Capa activable de **radar de lluvia en vivo** (RainViewer API pública sin key) y control de reproducción hora por hora.
5. **Gráficos y alertas**:
   - Gráfico horario interactivo (mm/h, banda de incertidumbre P10–P90, probabilidad % y comparativa entre modelos).
   - Panel de alertas de lluvia, viento y **vigilancia en cuenca alta / quebradas** (alerta especial si Simbal, San Ildefonso o León superan umbral de lluvia aunque en Trujillo centro sea menor).

---

## 6. Manejo de errores y pruebas

- **Errores y degradación**:
  - Cada fuente tiene timeout explícito (ej. 15–20 s por petición HTTP) y reintentos breves con backoff.
  - Si falla una fuente (por ejemplo GEE sin credenciales o `ecmwf-opendata` sin `eccodes`), se registra en `sourcesStatus` y el sistema continúa con las fuentes disponibles.
  - Si falla todo acceso de red durante un refresco, `forecast.json` existente no se sobrescribe con vacío y la API devuelve error descriptivo a la UI.
- **Pruebas automatizadas (`tests/`)**:
  - `test_rain_summary.py`: verifica cortes exactos en `America/Lima` para `today` (incluyendo noche), `1d`, `3d`, `5d`, `7d`, suma de mm y detección de ventanas horarias continuas.
  - `test_ecmwf_and_gee.py`: verifica la diferenciación de `tp` acumulado en ECMWF y la normalización Kelvin de valores escalados de GOES-19.
  - `test_history.py`: verifica guardado en `forecast_history.json` y cálculo correcto de comparación entre la corrida de ayer para hoy y la actualización de hoy.
  - `test_pipeline_schema.py`: verifica que el JSON generado cumpla el contrato completo aun cuando una o varias fuentes fallen.
