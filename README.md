# ROV Engineering Lab

Herramienta interna para **equilibrar y terminar de ajustar ROV**. Predice flotabilidad, centros (CG/CB), actitud de reposo y estabilidad a partir de los componentes reales; explica qué componentes provocan el trimado y, en próximos incrementos, propondrá correcciones y las contrastará con ensayos.

- Especificación y decisiones: [`docs/`](docs/README.md)
- Estado: **incremento 1 en curso**: motor hidrostático, CLI, importación de STEP y aplicación web (ver [roadmap](docs/especificacion/06-roadmap.md)).

## Puesta en marcha (Windows)

Requisitos: Python 3.12 o superior.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -e . --group dev
```

Para importar STEP (OpenCascade, NumPy y SciPy), instala además el extra `cad`:

```powershell
.venv\Scripts\python -m pip install -e ".[cad]" --group dev
```

> Con [uv](https://docs.astral.sh/uv/) instalado, basta con `uv sync --extra cad` dentro de `backend/`.

## Aplicación web

Requisitos adicionales: Node.js 20 o superior.

```powershell
# Compilar la interfaz (una vez, y después de cada cambio en frontend/)
cd frontend
npm install
npm run build

# Arrancar (sirve la API y la interfaz en http://localhost:8080)
cd ..\backend
.venv\Scripts\rovlab serve --datos ..\rovlab-data
```

- Datos (SQLite) en la carpeta `--datos`, o en `ROVLAB_DATA_DIR`. Para abrirla a la LAN: `--host 0.0.0.0`.
- **Primer arranque:** la página pide crear la cuenta de administrador. Él da de alta al resto desde el menú de usuario → «Usuarios», con rol *editor* (modifica datos) o *solo consulta*.
- Si se pierde el acceso, desde el servidor: `rovlab usuario contraseña --usuario admin --datos ..\rovlab-data` (pide la contraseña nueva). También `rovlab usuario crear …` y `rovlab usuario lista`.
- Junto al resultado se muestran las bandas ± 2σ (Monte Carlo) y qué dato conviene medir para reducir la incertidumbre. Si la banda de la flotabilidad incluye el cero, el resultado sale como «no concluyente».
- Flujo: **ROV → configuración → tabla de componentes**. Los valores admiten unidad («250 g», «1,2 L», «-72 mm») y el resultado se recalcula al momento.
- Importar y exportar en Excel (.xlsx) o CSV, con el mismo formato de columnas que la CLI y que `rovlab importar-step`. Hay historial de cambios por configuración, y las configuraciones se pueden congelar y derivar.
- **Solver** (botón «Solver» de una configuración):
  - Se indican los puntos donde se puede montar lastre o espuma (posición, máximo e incremento) y las piezas que se pueden mover. Se guardan por ROV.
  - Se fija el objetivo: flotabilidad, cabeceo, escora y BG mínimo.
  - Propone las mejores alternativas. Cada una se convierte con un clic en un escenario en borrador, sin tocar la configuración original.
- **Ensayos** (botón «Registrar ensayo» de una configuración, que la congela):
  - Se añaden las mediciones con formularios guiados: P1 pesada en aire o en apoyos, P2 pesada sumergida, P3 actitud en reposo y P4 inclinación con masa conocida.
  - Se ve el modelo frente a lo medido, qué diferencias son significativas y qué datos de los componentes las explican mejor. Con «Crear versión corregida» se aplican en un borrador nuevo.
  - En la página del ROV aparece «Modelo validado» cuando dos configuraciones distintas quedan dentro de tolerancia.
- **Informes** (botón «Informe» de una configuración, de un ensayo o del comparador): guardan una copia de todas sus entradas y resultados, se imprimen o se guardan en PDF desde el navegador, y «Comprobar que se reproduce» los recalcula con el motor actual. Generar uno congela las configuraciones que usa. Los ensayos admiten fotos, vídeos y documentos, que entran en las copias de seguridad.
- **Profundidad** (barra del agua): calcula con las espumas comprimidas según su curva de compresión (columna «Compresión» de la tabla, clic para editarla). Cada ROV puede tener su profundidad de trabajo, que se elige con un botón. El botón «TEOS-10» calcula la densidad del agua a partir de salinidad y temperatura.
- **Biblioteca** (enlace de la cabecera): materiales con su densidad y curva, y catálogo de componentes comunes a todos los ROV. Un componente se guarda en el catálogo con el icono de su fila. En un borrador, «Añadir desde la biblioteca» lo añade desde el catálogo, desde un material y un volumen, o copiándolo de otra configuración.
- **Vista 3D** (tarjeta de la configuración, botón «Ver en 3D»):
  - el ROV con la malla del CAD de sus componentes (con un `.rovformas` generado desde el incremento 9; con uno anterior, en bloques de celdas, y sin `.rovformas`, como cubos de su volumen);
  - CG y CB, con las flechas del empuje y del peso y el par que hace girar al ROV;
  - posturas nivelado, sumergido en reposo y flotando, con la transición animada; flotando, la parte sumergida del casco se ve teñida de azul;
  - colores por tipo, por efecto (flota o pesa) y mapas de calor de cuánto cabecea o escora cada pieza al ROV, con su leyenda;
  - al pulsar una pieza se selecciona en la tabla;
  - «Mover piezas»: se arrastra un componente con unas flechas o se escribe cuánto se mueve, y el ROV se inclina al momento con su trimado, escora y BG nuevos; se guarda como escenario;
  - «Nivelar con esta pieza»: calcula cuánto mover un componente para dejar el ROV a 0° (con un límite en mm) y qué pieza hay que mover menos;
  - el botón «.glb» descarga el modelo para otros visores.
- **Solver en 3D:** el botón «Ver en 3D» de cada propuesta anima el ROV de cómo está a cómo queda con el lastre o la espuma.
- **Medir en taller** (configuración): el plan de medidas, que dice qué pesar primero y cuánto baja la incertidumbre con cada pesada; una pantalla para teclear las pesadas desde el móvil o una tablet junto a la báscula, con la vista previa del resultado y el volumen por pesada sumergida, que se guarda como versión nueva con los datos «medido»; y una hoja para imprimir con el plan, las comprobaciones del ROV entero y las preguntas abiertas.
- **Preguntas para el técnico** (cabecera): las dudas pendientes (Q2 a Q9 de la especificación, y las que se añadan), para que el técnico las conteste cuando pueda, con autor y fecha; se descargan en Markdown.
- **Modelos CAD (STEP)** (página del ROV): subir el STEP de SolidWorks, completar las reglas con la previsualización al momento, generar los componentes, las formas y la malla del CAD en segundo plano, y aplicarlos a una configuración. Sin consola.
- **Flotando en superficie** (tarjeta de la configuración): con las formas importadas del `.rovformas`, calcula el trimado y la escora flotando, lo que sobresale del agua, el GM transversal y longitudinal y qué componentes quedan fuera, con las siluetas y la línea de agua. Sale también en el informe de configuración.
- **Historial del ROV:** en la página del ROV, la línea temporal de configuraciones, ensayos, informes y cambios.
- **Comparar:** en la página del ROV se marcan de 2 a 4 configuraciones (o se usa «Comparar con la de origen» en un escenario). Se ven las cifras clave con su diferencia y los componentes que cambian.
- **Comparar ROV** (botón en la lista de ROV): todos los ROV lado a lado con su neta ± 2σ, cabeceo, escora, BG, masa estimada y ensayos, un estado («Corregir», «Medir», «Listo» o «Sin datos») y lo que le falta a cada uno con un enlace a donde se arregla, de más trabajo a menos. Por defecto usa la última configuración modificada de cada ROV; se puede elegir otra.
- Desarrollo de la interfaz con recarga en caliente: `rovlab serve` en un terminal y `npm run dev` en `frontend/` (http://localhost:5173, que reenvía `/api` al 8080).
- Si cambia la API: `rovlab openapi -o ..\frontend\openapi.json` y `npm run gen-api` regeneran los tipos de TypeScript.

## Copias de seguridad y actualizaciones

- `rovlab serve` hace **una copia diaria** en `DATOS\backups`: se guardan las 30 últimas y una por mes. Con `--copia-externa \\NAS\carpeta` (o `ROVLAB_BACKUP_MIRROR`) se duplica cada copia en otra unidad. El administrador las ve en el menú de usuario → «Usuarios y copias».
- Copia manual, también con el servidor en marcha: `rovlab copia --datos ..\rovlab-data`. Para listarlas: `rovlab copia --lista`.
- **Desde la web** (menú de usuario → «Usuarios y copias», solo administradores): descargar cualquier copia, «Descargar todo (.zip)» con la base de datos y los adjuntos (para guardarla fuera o llevarla a otro PC), «Subir una copia» (.db o .zip) y «Restaurar» con el servidor en marcha. Antes de restaurar se guarda el estado actual, así que siempre se puede deshacer; mientras dura, unos segundos, el resto de usuarios ven «en mantenimiento» ([ADR 0009](docs/decisions/0009-restaurar-desde-la-web.md)).
- **Restaurar desde la consola**, con el servidor parado (por ejemplo, si no arranca): `rovlab restaurar ..\rovlab-data\backups\rovlab_AAAAMMDD-HHMMSS_diaria.db --datos ..\rovlab-data --si`. Antes de restaurar se guarda una copia del estado actual. Los adjuntos de los ensayos se copian en `backups\attachments` (y en el espejo); al restaurar se recuperan los que falten.
- Las **migraciones del esquema** (Alembic) se aplican solas al arrancar, después de una copia `antes-de-migrar`. `rovlab migraciones estado` muestra la versión del esquema; si cambias los modelos, `rovlab migraciones nueva "descripción"` genera la migración, que debes revisar.

## Servicio de Windows (PC servidor)

1. Descarga `WinSW-x64.exe` (versión 2.12) de https://github.com/winsw/winsw/releases y déjalo en `scripts\servicio\`.
2. En PowerShell como administrador:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\servicio\instalar-servicio.ps1 -Datos D:\rovlab-data -AbrirFirewall
   ```
   El script admite `-Puerto 8080` y `-CopiaExterna \\NAS\copias\rovlab`. Con `-SoloGenerar` solo escribe la configuración, para revisarla.
3. Para actualizar: `git pull` y después `scripts\servicio\actualizar.ps1`, también como administrador. Para quitar el servicio: `desinstalar-servicio.ps1`, que no toca los datos.

## Uso de la CLI

```powershell
cd backend
# 1. Crear una plantilla (Excel o CSV)
.venv\Scripts\rovlab plantilla mi_rov.xlsx

# 2. Rellenarla y calcular (densidad del agua obligatoria: --agua dulce|mar o --rho 1003,5)
.venv\Scripts\rovlab calc mi_rov.xlsx --agua dulce --bg-min 30

# Ejemplo ficticio con la popa caída
.venv\Scripts\rovlab calc examples\rov_ficticio_popa.csv --agua dulce

# Salida JSON
.venv\Scripts\rovlab calc mi_rov.csv --rho 1025 --json
```

## Importar un STEP de SolidWorks

**Desde la web (incremento 11):** en la página del ROV, tarjeta «Modelos CAD (STEP)», pulsa «Subir STEP». El servidor lo lee en segundo plano (unos 2,5 minutos con el 10inchRov). Después:

1. Elige los ejes: qué eje del CAD es X proa, Y babor y Z arriba.
2. Completa las reglas en la tabla, o carga un CSV de reglas de la CLI. «Añadir las que faltan» crea una fila por cada componente o pieza sin regla, y «Lo que saldría» muestra al momento qué fila encaja con cada uno y qué falta.
3. Pulsa «Generar componentes y formas» (unos 8 minutos la primera vez).
4. Aplica el resultado a una configuración nueva o a un borrador. Entran los componentes, las formas y la malla del CAD.

Hace falta el extra `cad` instalado en el servidor ([ADR 0008](docs/decisions/0008-step-desde-la-web.md)).

**Desde la línea de comandos**, con el mismo resultado:

```powershell
# 1. Plantilla de reglas: una fila por componente y por pieza de cada subconjunto
.venv\Scripts\rovlab reglas-step modelo.STEP mis_reglas.csv

# 2. Rellenar tipo, densidad o masa y modo de volumen; después importar.
#    --ejes: qué eje del CAD es X proa, Y babor, Z arriba (SolidWorks con Z a proa e Y arriba: z,x,y)
.venv\Scripts\rovlab importar-step modelo.STEP --reglas mis_reglas.csv --ejes z,x,y -o componentes.csv

# 3. Calcular (con --formas, también flotando en superficie; con --profundidad, a esa profundidad)
.venv\Scripts\rovlab calc componentes.csv --agua dulce --formas componentes.rovformas
.venv\Scripts\rovlab calc componentes.csv --rho 1027,3 --profundidad 300

# Densidad del agua con TEOS-10 (salinidad práctica y temperatura)
.venv\Scripts\rovlab agua --salinidad 38 --temperatura 20
```

La primera lectura de un STEP grande tarda unos 2 minutos. Después se usa una caché en `%LOCALAPPDATA%\rovlab\cache`. En las carcasas estancas usa `volumen = envolvente`: empujan por todo el volumen que encierran, no solo por el de su material ([ADR 0004](docs/decisions/0004-importar-step-directamente.md)). Hay un ejemplo real de reglas en [`data/10inchRov/`](data/10inchRov/).

Junto al CSV se escribe `componentes.rovformas`, con la forma de cada componente en celdas de 4 mm (`--celda-mm`; `--sin-formas` para no generarlo) y su malla del CAD para el visor 3D (`--malla-mm`, 1 por defecto; `--sin-mallas` para omitirla). Sirve para la flotación en superficie y para el 3D: impórtalo en la web, en la tarjeta «Flotando en superficie» de un borrador, después de importar el CSV ([ADR 0007](docs/decisions/0007-formas-por-celdas.md)).

Convenciones del CSV:
- Ejes **X proa, Y babor, Z arriba** ([ADR 0003](docs/decisions/0003-sistema-de-coordenadas.md)).
- Unidad entre corchetes en la cabecera: `masa [g]`, `volumen [L]`, `cg_x [mm]`.
- Decimales con coma o con punto.
- Fuente obligatoria para masa y volumen: `medido`, `cad`, `solidworks`, `openscad`, `fabricante` o `estimado`.
- Columna opcional `compresion`, con la curva de compresión: profundidad en m y fracción del volumen en superficie, por ejemplo `1000:0,99; 3000:0,96`.

## Comprobaciones de calidad

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
# con -E2E, también el recorrido en Chrome (o solo ese: scripts\e2e.ps1)
powershell -ExecutionPolicy Bypass -File scripts\check.ps1 -E2E
```

Para entender cómo se ha construido y por qué, lee [Cómo se ha construido](docs/como-se-ha-construido.md). Para comprobarlo a mano, paso a paso y con los valores esperados, consulta la [guía de prueba](docs/guia-de-prueba.md). Las pruebas de extremo a extremo (`frontend/e2e`, Playwright) usan el Chrome instalado y arrancan su propio servidor en el puerto 8097 con datos vacíos en una carpeta temporal.

Ejecuta ruff (lint y formato), pyright (tipos, estricto en `physics`), pytest y, si está instalado `frontend/node_modules`, la comprobación de tipos y las pruebas del frontend. En el backend, pytest cubre los casos de referencia REF-xx, las pruebas de propiedades, los importadores CSV y STEP, la CLI, la API y la regla de dependencias. Las pruebas de integración con STEP se omiten si no está instalado el extra `cad`.
