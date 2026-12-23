# 3. Datos

Los identificadores de código y de base de datos van en inglés y la interfaz en español.

## 3.1 Entidades (MVP)

```
Rov 1───* Configuration 1───* Component
              │  └─ parent_id → Configuration (escenarios derivados)
              ├───* ExternalLoad
              └───* TestSession ───* Measurement
Environment (preajustes de agua)       User, AuditEvent, Attachment
Material, CatalogItem (biblioteca común a todos los ROV)
Rov 1───* StepModel (STEP subido desde la web, con sus reglas y su resultado)
Question 1───* QuestionAnswer (preguntas para el técnico; rov_id opcional)
```

| Entidad | Campos clave |
|---|---|
| `Rov` | `id`, `code`, `name`, `type`, `notes`, `frame_origin_description` (dónde está el origen físico), `working_depth_m?` (profundidad de trabajo, §2.12), `solver_settings` |
| `Configuration` | `id`, `rov_id`, `name`, `parent_id` (de qué deriva), `status` (`draft` \| `frozen`), `content_hash`, `created_by/at`, `frozen_at`, `notes` |
| `Component` | Ver 3.2 |
| `ExternalLoad` | `configuration_id`, `name`, `force_z_n`, `point_xyz_m`, `source` |
| `Environment` | `name`, `water_density_kg_m3`, `temperature_c?`, `salinity?`, `gravity_m_s2`, `source` |
| `TestSession` | `configuration_id` (**congelada**), `name`, `performed_at`, `operator`, `location`, agua del ensayo (`water_density_kg_m3`, σ, `water_temperature_c`), `notes`, `content_hash` de la configuración al ensayarla |
| `Measurement` | `session_id`, `sort_order`, `kind` (`air_weight`, `supports`, `submerged`, `attitude`, `inclining`; ver 2.8), `data` (JSON con las lecturas y sus σ, distinto por `kind`), `instrument`, `notes`. Los adjuntos van en el ensayo (`Attachment`) |
| `Attachment` | `test_session_id`, `sha256`, `filename`, `mime`, `size_bytes`, `caption`, `uploaded_by/at`. El fichero se guarda una vez por contenido en `DATOS\attachments\<sha256[:2]>\<sha256>` |
| `Report` | `rov_id`, `kind` (`configuration`, `test_session`, `comparison`), `title`, `notes`, `configuration_id?`, `test_session_id?`, `engine_version`, `content` (JSON con entradas y resultados), `content_sha256`, `attachment_sha256s`, `created_by/at` |
| `Component.shape_sha256` | Forma para la flotación en superficie (§2.11): fichero por contenido en `DATOS\attachments`. Se copia al derivar y se conserva por nombre al reimportar el CSV |
| `Component.mesh_sha256` | Malla del CAD para el visor 3D (incremento 9, migración 0007), del mismo `.rovformas` y guardada igual. Solo se usa para ver: no entra en ningún cálculo. Un `.rovformas` sin mallas la quita |
| `Component.compression` | Curva de compresión `[[profundidad m, fracción], …]` (§2.12); se copia al derivar, al copiar desde otro ROV y desde el catálogo |
| `Material` | `name`, `density_kg_m3`, `displacement_type`, `density_source`, `compression?`, `notes`. La migración 0006 crea ocho con valores de tablas (PLA, espuma R-3318 a 288 kg/m³, aluminio, acero inoxidable, latón, plomo, PMMA y POM) |
| `CatalogItem` | Componente reutilizable sin posición: masa, volumen, tipo, fuentes, σ, `cb_offset_m?` (CB respecto al CG), `compression?`, `shape_sha256?`, `mesh_sha256?`, `notes`, `created_by/at`. Al añadirlo a un ROV se indica el CG, y la posición queda como estimada |
| `StepModel` | `rov_id`, `filename`, `sha256` y `size_bytes` del STEP (guardado por contenido en `DATOS\attachments`), `uploaded_by/at`, `cad_model?` (componentes y piezas leídos, JSON), `rules_text` (el CSV de reglas de la CLI), `axes`, `origin_mm`, `options`, y el resultado: `result_csv_sha256?`, `result_shapes_sha256?`, `result_inputs_sha256?` (huella de los ajustes con que se generó), `result_summary?`, `result_at?`. Migración 0008 ([ADR 0008](../decisions/0008-step-desde-la-web.md)) |
| `Question` | `code` (Q2, Q3…), `rov_id?` (vacío: general), `text`, `why` (por qué importa), `hint` (dónde se aplica en la aplicación), `status` (`open` \| `answered` \| `resolved`), `sort_order`, `created_by/at`, `updated_at`. La migración 0009 crea las preguntas Q2 a Q9 del apartado 7 |
| `QuestionAnswer` | `question_id`, `text`, `answered_by`, `answered_at`. Las respuestas no se editan: se añaden. Al responder, una pregunta abierta pasa a `answered` |
| `AuditEvent` | `who`, `when`, `entity`, `entity_id`, `configuration_id?`, `rov_id?` (para la línea temporal), `action`, `diff` |

Los **resultados no se almacenan como fuente de verdad**: se recalculan al momento, porque son baratos. Cuando un informe los usa, guarda una copia completa de las entradas y de los resultados, con `engine_version` y su huella ([ADR 0006](../decisions/0006-informes-autocontenidos.md)). Así se puede comprobar en cualquier momento que el motor da lo mismo.

## 3.2 Componente

| Grupo | Campos |
|---|---|
| Identidad | `name`, `category` (estructura, flotación, lastre, propulsión, electrónica, cámara, sensor, cable, herramienta, otro), `group` (subconjunto: chasis, skid, payload…), `installed` (bool, para quitarlo sin borrarlo) |
| Cantidad | `quantity` |
| Masa | `mass_kg`, `mass_source`, `mass_sigma_kg?` |
| Volumen | `displacement_type`, `volume_m3` **o** `apparent_mass_in_water_kg` + `measurement_density`, `volume_source`, `volume_sigma_m3?` |
| Posición | `cg_xyz_m`, `cb_xyz_m?` (si falta, toma el valor de `cg`), `position_source`, `position_sigma_m?` |
| Profundidad | `compression?` (curva de compresión, §2.12) |
| Notas | `notes`, `attachments` |

**Fuentes** (`*_source`): `measured`, `solidworks`, `openscad`, `manufacturer`, `estimated`. Este campo es obligatorio: no se puede guardar una masa sin fuente.

## 3.3 Tipos de desplazamiento

| `displacement_type` | Volumen que cuenta | Notas |
|---|---|---|
| `solid` | Volumen de material | Si no se indica, se calcula `m/ρ_material` con un aviso. |
| `watertight` | Volumen exterior de la envolvente cerrada | La masa incluye todo su contenido. El CB está en el centro de la envolvente. |
| `flooded` | Solo el material estructural | La cavidad inundada no cuenta. |
| `foam` | Volumen exterior | Densidad aparente. Con curva de compresión, pierde volumen a profundidad (§2.12); sin ella, se avisa. |
| `ballast` | Volumen de material (plomo, acero…) | Lo usa el solver. |
| `cable` | Longitud × sección | Tramo considerado dentro del sistema. |
| `trapped_air` | Volumen de aire | Siempre con **aviso**: puede variar y desplazarse. |

## 3.4 Versionado

- `draft`: editable libremente; cada cambio genera un `AuditEvent`.
- `frozen`: inmutable. Se congela **automáticamente** al asociarla a un `TestSession` o a un informe, y también manualmente.
- Para cambiar una configuración congelada, se usa "Nueva configuración a partir de esta". La nueva queda en `draft` con `parent_id` apuntando a la original.
- Un **escenario** es simplemente una configuración `draft` derivada. El comparador calcula las diferencias componente a componente y en los resultados.
- `content_hash` es el SHA-256 del contenido canónico (componentes ordenados y cargas), y sirve para detectar duplicados y garantizar la reproducibilidad.

## 3.5 Entrada de datos

Por orden de implementación:

1. **Tabla editable** tipo hoja de cálculo con conversión de unidades en la celda (`250 g`, `1,2 L`, `340 mm`).
2. **Importar y exportar CSV/Excel** con plantilla descargable. Es el puente con las hojas actuales y con los scripts de OpenSCAD.
3. **STEP de SolidWorks** (✅ implementado, [ADR 0004](../decisions/0004-importar-step-directamente.md)): `rovlab reglas-step` genera la plantilla de reglas y `rovlab importar-step` lee el ensamblaje (volumen y centroide exactos por pieza), aplica las reglas (tipo, densidad o masa, volumen `geometria` o `envolvente`), cambia los ejes al marco del ROV y escribe el CSV de componentes. Sustituye al paso IA → OpenSCAD. Junto al CSV escribe el fichero de **formas** `.rovformas` ([ADR 0007](../decisions/0007-formas-por-celdas.md)): un zip con `manifest.json` y, por componente con volumen, sus celdas (de la envolvente o del material de las piezas que usa el CSV, en el marco del ROV) y, desde el incremento 9, la malla del CAD de todas sus piezas para el visor 3D (`mallas/NNNN.malla`; opcional, `--sin-mallas` para omitirla). Se importa en la web, en la tarjeta «Flotando en superficie» de un borrador; `rovlab calc --formas` lo usa en la línea de comandos.
4. **SolidWorks "Propiedades físicas"**: devuelve masa, volumen y CG de cada pieza en coordenadas del ensamblaje. Sirve como comprobación o para piezas sueltas.

Toda importación muestra una **vista previa con avisos** (unidades sospechosas, posiciones a cero, volúmenes ausentes) antes de aplicarse.

## 3.6 Avisos de calidad de datos

- Masa o volumen sin fuente, o con fuente `estimated` por encima del X % del total.
- `watertight` o `foam` sin `cb_xyz` propio.
- Todas las posiciones a cero, o posiciones fuera de la caja envolvente del ROV.
- Valores sospechosos de unidad: un volumen > 1 m³ en una pieza o una masa < 1 g, por ejemplo, que probablemente sean mm³ o kg mal introducidos.
- `trapped_air` presente.
- Componentes duplicados (mismo nombre y posición).
