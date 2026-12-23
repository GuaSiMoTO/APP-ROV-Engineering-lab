# 4. Arquitectura

Restricciones: 1 desarrollador, ≤ 5 usuarios, un PC Windows en la LAN, sin nube y sin plazo. Criterio: **las mínimas piezas móviles posibles**. Ver [ADR 0002](../decisions/0002-stack-y-despliegue.md).

## 4.1 Visión lógica

```
Navegador (LAN) ──HTTP──▶ Un proceso: uvicorn + FastAPI
                             ├─ /api/v1/*      API REST
                             ├─ /*             SPA React compilada (estáticos)
                             ├─ rovlab.domain  reglas: versionado, congelado, auditoría
                             ├─ rovlab.physics motor puro (NumPy/SciPy)
                             └─ SQLAlchemy ──▶ SQLite (WAL)  +  carpeta de adjuntos
```

No hay colas, workers, Redis, Docker ni servicios externos. Los cálculos se hacen en la propia petición: tardan milisegundos o, como mucho, unos cientos de milisegundos con Monte Carlo y el solver.

## 4.2 Stack

| Capa | Elección | Motivo |
|---|---|---|
| Python | 3.12+, gestionado con **uv** | Entornos reproducibles y rápidos en Windows. |
| API | FastAPI + Pydantic v2 | Validación, OpenAPI automático. |
| ORM / migraciones | SQLAlchemy 2 + Alembic | Permite migrar a Postgres sin reescribir. |
| BD | **SQLite** en modo WAL | Es un fichero sin servidor y se respalda copiándolo. Sobra para 5 usuarios. |
| Cálculo | NumPy, SciPy | Monte Carlo y optimización. |
| Excel | openpyxl | Importar y exportar. |
| Calidad | pytest, hypothesis, ruff, pyright | Tests de propiedades para la física, lint y tipos. |
| Frontend | React + TypeScript + Vite, gestionado con **npm** | pnpm no está instalado y npm basta para un único paquete. TypeScript fijado en 5.x: `openapi-typescript` necesita su API de JavaScript, que TypeScript 7 (nativo) ya no tiene. |
| UI | Mantine (componentes) + AG Grid Community (tabla editable) | Edición tipo hoja de cálculo. |
| Datos en frontend | TanStack Query + tipos generados desde OpenAPI (`openapi-typescript`) | Un único contrato: `rovlab openapi -o frontend/openapi.json` y `npm run gen-api`. |
| Gráficas | Plotly.js | Curva M(α), comparativas, dispersión de Monte Carlo. |
| Vistas del ROV | **SVG propio 2D (perfil, planta y alzado)** y visor 3D con Three.js | El 2D basta para equilibrar y siempre está. El 3D (incremento 7) se abre a petición y se descarga aparte. |
| Informes | HTML + CSS de impresión, "Guardar como PDF" desde el navegador | Evita dependencias nativas (WeasyPrint necesita GTK en Windows). |
| Autenticación | Cuentas locales, contraseña con argon2, cookie de sesión | Roles: `admin`, `editor`, `viewer`. |

Todo con licencias permisivas (MIT, BSD o Apache).

## 4.3 Estructura del repositorio

```
/
├─ backend/
│  ├─ pyproject.toml            (uv)
│  ├─ src/rovlab/
│  │  ├─ physics/               motor puro: sin FastAPI ni SQLAlchemy
│  │  │  ├─ model.py            dataclasses de entrada y salida
│  │  │  ├─ hydrostatics.py     balance, centros, actitud, estabilidad
│  │  │  ├─ uncertainty.py      Monte Carlo y sensibilidad
│  │  │  ├─ ballast_solver.py   lastre, espuma y recolocaciones (enumeración o SLSQP)
│  │  │  └─ identification.py   identificación inversa desde ensayos
│  │  ├─ domain/                versionado, congelado, hash, avisos de datos, comparador
│  │  ├─ db/                    modelos ORM, sesión, migraciones Alembic
│  │  ├─ api/                   routers FastAPI, esquemas, auth
│  │  ├─ importers/             CSV/Excel, OpenSCAD
│  │  └─ cli.py                 `rovlab calc config.csv`: usable sin web
│  └─ tests/  (unit/, physics_reference/, api/, fixtures/)
├─ frontend/
│  ├─ package.json            (npm)
│  └─ src/  (pages/, components/, api/ [generado], views2d/)
├─ scripts/                     backup, instalación del servicio, generación de tipos
└─ docs/
```

**Regla de dependencias:** `physics` no importa nada del proyecto; `domain` importa `physics`; `api` importa `domain` y `db`. Se comprueba con un test (por ejemplo, `import-linter`).

## 4.4 API (MVP)

```
GET/POST        /api/v1/rovs
GET/PATCH       /api/v1/rovs/{id}
GET/POST        /api/v1/rovs/{id}/configurations
GET/PATCH       /api/v1/configurations/{id}
POST            /api/v1/configurations/{id}/derive          → escenario (draft hijo)
POST            /api/v1/configurations/{id}/freeze
GET/POST/PATCH/DELETE /api/v1/configurations/{id}/components[/{cid}]
GET             /api/v1/configurations/{id}/result?environment=…&mc=true
GET             /api/v1/configurations/compare?ids=…&ids=…  (de 2 a 4; la primera es la referencia)
GET/PUT         /api/v1/rovs/{id}/solver-settings           puntos de montaje, movibles y objetivo del ROV
POST            /api/v1/configurations/{id}/ballast-solve   → N alternativas (no guarda nada)
POST            /api/v1/configurations/{id}/scenarios       → escenario (draft hijo) con los cambios de una alternativa
                                                              (origin: solver | 3d, para la nota y el historial)
POST/GET        /api/v1/configurations/{id}/import  |  /export?format=xlsx|csv
GET             /api/v1/rovs/{id}/test-sessions             ensayos del ROV y si el modelo está validado (5.4)
POST            /api/v1/configurations/{id}/test-sessions   → ensayo (congela la configuración)
GET/PATCH/DELETE /api/v1/test-sessions/{id}
POST/PATCH/DELETE /api/v1/test-sessions/{id}/measurements[/{mid}]   P1–P4 (unión por `kind`)
GET             /api/v1/test-sessions/{id}/analysis?tol_net_kg&tol_pitch_deg   modelo frente a medido y correcciones (2.8)
POST            /api/v1/test-sessions/{id}/corrected-configuration   → borrador hijo con las correcciones elegidas
POST            /api/v1/test-sessions/{id}/attachments      foto, vídeo o documento (multipart, hasta 500 MB)
GET             /api/v1/attachments/{id}/file  ;  PATCH/DELETE /api/v1/attachments/{id}
POST            /api/v1/configurations/{id}/reports | /test-sessions/{id}/reports | /reports/comparison   → informe (congela)
GET             /api/v1/rovs/{id}/reports ;  GET /api/v1/reports/{id} ;  POST /api/v1/reports/{id}/verify
GET             /api/v1/reports/{id}/files/{sha256} ;  DELETE /api/v1/reports/{id}?confirm=true (admin)
GET             /api/v1/rovs/{id}/timeline                  línea temporal (auditoría agrupada)
GET/POST        /api/v1/materials · PUT/DELETE /materials/{id}   materiales (densidad, tipo, curva)
GET             /api/v1/catalog · PUT/DELETE /catalog/{id}        catálogo de componentes
POST            /api/v1/catalog/from-component              guardar en el catálogo un componente
POST            /api/v1/configurations/{id}/components/from-catalog | from-material | copy
                                                            añadir desde el catálogo, un material u otra configuración
GET             /api/v1/configurations/{id}/model.glb       el ROV en glTF binario (Y arriba, m): un nodo por componente con su id; ?download=true
GET             /api/v1/water-density                       densidad TEOS-10 (salinidad, temperatura, profundidad)
POST/DELETE     /api/v1/configurations/{id}/shapes          importar el .rovformas (multipart) o quitar las formas (borrador)
GET             /api/v1/configurations/{id}/surface         flotación en superficie (calado, trimado, escora, GM, siluetas)
GET/POST        /api/v1/rovs/{id}/step-models               STEP del ROV: lista y subida (multipart, hasta 1 GB; se lee en segundo plano)
GET/DELETE      /api/v1/step-models/{id}                    componentes y piezas leídos, reglas, ejes, resultado y trabajo en curso
PUT             /api/v1/step-models/{id}/settings           guardar reglas (filas), ejes, origen y opciones
POST            /api/v1/step-models/{id}/preview            qué regla encaja con cada componente y pieza, y lo que saldría (sin OpenCascade)
GET/POST        /api/v1/step-models/{id}/rules-template | missing-rules   filas de la plantilla o de lo que falta
POST            /api/v1/step-rules/parse                    CSV de reglas de la CLI → filas
POST            /api/v1/step-models/{id}/analyze | generate leer el STEP o generar el CSV y las formas (trabajo en segundo plano)
GET/DELETE      /api/v1/step-models/{id}/job                estado del trabajo (progreso, registro) o cancelarlo
GET             /api/v1/step-models/{id}/rules.csv | result.csv | result.rovformas
POST            /api/v1/step-models/{id}/apply              → configuración nueva o borrador con los componentes, formas y mallas
GET             /api/v1/configurations/{id}/measurement-plan   qué medir y en qué orden, con la incertidumbre que queda tras cada paso
POST            /api/v1/configurations/{id}/workshop/preview   resultado e incertidumbre con las medidas tecleadas (no guarda nada)
POST            /api/v1/configurations/{id}/workshop           → versión nueva (borrador derivado) con esas medidas como «medido»
GET/POST        /api/v1/questions ;  PATCH/DELETE /questions/{id}   preguntas para el técnico (crear, cambiar y borrar: editor)
POST            /api/v1/questions/{id}/answers              responder (cualquier usuario con sesión)
GET             /api/v1/questions.md                        todas, con sus respuestas, en Markdown
GET             /api/v1/rovs/overview?environment_id|rho&depth_m&pick=…   comparar ROV: balance, incertidumbre, objetivo, ensayos,
                                                            preguntas abiertas, estado y qué falta de cada ROV (pick: configuraciones elegidas)
GET/POST        /api/v1/environments
POST            /api/v1/auth/login | logout ;  GET /api/v1/me
GET/POST        /api/v1/admin/backups                       copias: estado y lista, o una copia manual ahora (admin)
GET             /api/v1/admin/backups/export.zip            todos los datos: base de datos (copia hecha ahora), adjuntos y LEEME
GET             /api/v1/admin/backups/{name}/download       una copia de la lista (.db)
POST            /api/v1/admin/backups/upload                subir un .db o un .zip (multipart): se comprueba y queda como «subida»
POST            /api/v1/admin/backups/{name}/restore        restaurar con el servidor en marcha ({"confirm": name}; 503 al resto mientras dura)
```

Cada resultado incluye `value`, `unit`, `sigma`, `warnings[]`, `engine_version` y `input_hash`.

## 4.5 Despliegue (Windows, LAN)

- **Un PC Windows siempre encendido** actúa de servidor. Puede ser un PC de oficina; no requiere potencia.
- La aplicación se instala como **servicio de Windows** con WinSW, que ejecuta `rovlab serve --host 0.0.0.0 --puerto 8080 --datos D:\rovlab-data`. Lo instala `scripts\servicio\instalar-servicio.ps1`; el servicio se reinicia solo si falla y deja el registro en `D:\rovlab-data\logs`.
- **Regla del firewall de Windows** para el puerto 8080, limitada al perfil de red privada o dominio.
- **Carpeta de datos** fuera del código: `D:\rovlab-data\` (contiene `rovlab.db`, `attachments/`, `backups/` y `cache/`, con la caché de los STEP, que no entra en las copias y se puede borrar).
- **Copia de seguridad diaria hecha por el propio servidor** ([ADR 0005](../decisions/0005-copias-y-migraciones-en-el-servidor.md)). Usa la API `backup` de SQLite (segura con la base de datos en uso) y comprueba la integridad de cada copia. Retención de 30 días más una copia mensual, y duplicado en otra unidad o NAS con `--copia-externa`. Los adjuntos no cambian nunca (se guardan por contenido): cada copia copia a `backups\attachments` y al espejo los que falten, y `rovlab restaurar` recupera los que falten en los datos. Desde la web se puede descargar todo en un .zip, subir una copia y restaurarla sin parar el servidor ([ADR 0009](../decisions/0009-restaurar-desde-la-web.md)).
- **Actualización:** `git pull` y luego `scripts\servicio\actualizar.ps1`, que para el servicio, reinstala el backend, compila el frontend y vuelve a arrancar. Las migraciones de Alembic se aplican solas al arrancar, después de una copia `antes-de-migrar`.
- Prueba de restauración documentada y ejecutada al menos una vez antes de usar la herramienta en producción. Se hizo un simulacro el 21/12/2026 sobre una copia de los datos de desarrollo: se borraron todos los ROV, se restauró la copia diaria con `rovlab restaurar` y el 10inchRov volvió con el mismo resultado. Queda repetirlo en el PC servidor definitivo.

## 4.6 Evolución prevista

- **Geometría (incremento 5, hecho):** el STEP se lee con `cadquery-ocp` (OpenCascade, wheels para Windows) y las formas se guardan por celdas, sin `trimesh` ([ADR 0007](../decisions/0007-formas-por-celdas.md)).
- **3D (incrementos 7 y 9, hecho):** Three.js con React Three Fiber 9 y drei. El servidor genera un glTF binario (`cad/mesh.py`, `cad/gltf.py`, sin dependencias nuevas). Usa la malla del CAD de cada componente si se importó con las formas; si no, las celdas en bloques de 8 mm, y si no hay formas, un cubo por componente. Lo descarga el visor, que va en un paquete aparte: three.js solo se descarga al abrirlo. El visor dibuja además el empuje en el CB y el peso en el CG, con el par que resulta.
- **STEP desde la web (incremento 11, hecho):** la lectura del STEP y la generación de los componentes y las formas van en un proceso aparte (`python -m rovlab.cad.step_worker`), que el servidor lanza desde un hilo y del que lee el progreso. Hay un solo trabajo a la vez, en cola y en memoria, sin Redis ni Celery ([ADR 0008](../decisions/0008-step-desde-la-web.md)).
- **CFD/FEM (si se reabre):** requieren Linux, así que se ejecutarían en WSL2 o en una máquina Linux como worker separado. Podrían seguir el mismo esquema de proceso aparte que el STEP; con trabajos de horas haría falta una cola persistente.
- **Más usuarios o concurrencia:** se cambia SQLite por PostgreSQL usando el mismo ORM y una migración de datos.
