# 6. Roadmap

No hay plazos. Cada incremento cierra cuando cumple su criterio "Hecho cuando" y el experto lo ha probado con un ROV real. Cada incremento debe ser **usable por sí mismo**.

## Incremento 0 — Motor y CLI  ✅ implementado (14/12/2026; falta el cierre con datos reales)
- Esqueleto del repositorio (backend, docs) y scripts de calidad (`scripts/check.ps1`: ruff, pyright, pytest). El esqueleto del frontend se crea al empezar el incremento 1.
- `rovlab.physics`: balance, centros, actitud, estabilidad y avisos básicos.
- Plantilla CSV y comando `rovlab calc fichero.csv --rho 1000` que imprime los resultados.
- **Hecho cuando:** pasan todos los casos REF-01 a REF-10 y REF-13/14, y los tests de propiedades. Además, el experto ha ejecutado la CLI con los datos del **ROV con problema en popa** y el resultado tiene sentido o señala datos dudosos.

> Este incremento ya sirve para diagnosticar el caso motivador mientras se construye la web.

### Añadido al incremento 0: importación de STEP ✅ (15/12/2026)
- Adelantado desde el incremento 5 porque es como entran hoy los datos ([ADR 0004](../decisions/0004-importar-step-directamente.md)).
- `rovlab reglas-step` y `rovlab importar-step`: volúmenes y centroides exactos, reglas de material o masa, envolventes de carcasas estancas por voxelización y detección de componentes interiores.

## Incremento 1 — MVP web de equilibrado  🚧 en curso (21/12/2026)
- ✅ Esqueleto del frontend (React + TypeScript + Vite con **npm**) y API FastAPI con SQLite (`rovlab serve`).
- ✅ ROV → configuraciones → tabla editable de componentes (AG Grid) con unidades en la celda («250 g», «1,2 L») y fuentes.
- ✅ Preajustes de entorno (ρ) y densidad a medida; BG mínimo.
- ✅ Panel de resultados en vivo: `m_eq`, F_net, CG, CB, BG, pitch y roll de reposo, K, avisos y «qué mueve el trimado».
- ✅ Vistas 2D en SVG (perfil, planta y alzado desde popa), niveladas o en actitud de reposo, sincronizadas con la tabla.
- ✅ Importar y exportar CSV con vista previa y avisos; cargas externas.
- ✅ Auditoría de cambios (historial por configuración); congelar y «crear versión a partir de esta» (adelantado del incremento 2).
- ✅ Login con cuentas locales (argon2, cookie de sesión de 30 días) y roles admin / editor / solo consulta. El primer arranque crea el administrador; la auditoría registra el usuario real; `rovlab usuario` recupera el acceso desde el servidor.
- ✅ Incertidumbre con Monte Carlo (10 000 muestras, ± 2σ), la etiqueta «no concluyente» y la sensibilidad «qué medir primero» (adelantada del incremento 3).
- ✅ Excel (.xlsx) además de CSV: plantilla, importación con vista previa (CSV o Excel según el contenido) y exportación con números de verdad. También en la CLI (`rovlab calc fichero.xlsx`).
- ✅ Migraciones con Alembic, aplicadas al arrancar después de una copia de seguridad (adoptan las bases de datos anteriores sin perder datos).
- ✅ Copias de seguridad diarias hechas por el propio servidor, con retención, duplicado opcional en NAS, `rovlab copia` y `rovlab restaurar` ([ADR 0005](../decisions/0005-copias-y-migraciones-en-el-servidor.md)). Simulacro de restauración hecho con una copia de los datos.
- 🔧 Servicio de Windows: scripts listos (`scripts\servicio\`). Falta instalarlo en el PC servidor, que está pendiente de decidir (Q6).
- **Hecho cuando:** el experto introduce un ROV completo sin ayuda y obtiene el mismo resultado que con la CLI. La copia de seguridad se ha restaurado con éxito al menos una vez.

## Incremento 2 — Escenarios y solver  🚧 implementado (21/12/2026; falta el cierre con el experto)
- ✅ Derivar escenario y editarlo (ya estaba desde el incremento 1).
- ✅ Comparador de 2 a 4 configuraciones: cifras clave con la diferencia respecto a la primera y tabla de componentes (igual, cambia, nuevo, falta) con los campos que cambian. Se abre marcando configuraciones en la página del ROV o con «Comparar con la de origen».
- ✅ Solver de lastre, espuma y recolocaciones ([2.7](02-modelo-fisico.md#27-solver-de-lastre-y-espuma)): puntos de montaje y piezas movibles guardados por ROV, objetivo y criterio de preferencia, las N mejores propuestas verificadas con el motor y el botón «Crear escenario» (configuración derivada en borrador, con las piezas nuevas como «estimado» y la auditoría de lo aplicado).
- Prueba con el 10inchRov provisional (popa caída 11,6° y escora 5,1°): con cuatro puntos de montaje supuestos, la mejor propuesta es 150 g de plomo abajo a proa y 250 g abajo a babor, que lo deja en +0,217 kg, 1,0° y 0,9°. Los puntos son inventados: hacen falta los reales (Q8).
- **Hecho cuando:** sobre el ROV del caso motivador, el solver propone una corrección que el experto considera montable. Pendiente de Q7 y Q8.

## Incremento 3 — Ensayos e identificación inversa  🚧 implementado (21/12/2026; falta un ensayo real)
- ✅ Ensayos por configuración («Registrar ensayo»), que la congelan automáticamente; agua del ensayo (ρ y temperatura), operador y lugar.
- ✅ Formularios guiados P1 (pesada en aire y en 2–6 apoyos), P2 (sumergida, con sumidero), P3 (actitud, con varias lecturas y los pesos añadidos para el ensayo) y P4 (inclinación con masa conocida). P5 es «Crear versión corregida» o «Crear versión a partir de esta» más un ensayo nuevo sobre ella.
- ✅ Tabla modelo frente a medido con la σ de cada lado, la diferencia en σ y la marca de significativa (> 2σ); volumen derivado de P1 y P2.
- ✅ Diagnóstico ([2.8](02-modelo-fisico.md#28-identificación-inversa-a-partir-de-ensayos)): las correcciones más probables de masa, volumen y posición de cada componente, y una «versión corregida» en borrador con las que se marquen.
- ✅ Validación del modelo según [5.4](05-validacion.md#54-criterio-de-modelo-validado-para-un-rov): dentro o fuera de tolerancia por ensayo y «Modelo validado» en la página del ROV con dos configuraciones distintas dentro de tolerancia.
- No hecho: el CB no se muestra como una cifra «medida» aparte (queda dentro del ajuste, porque sin P4 no se puede separar de CG_z); adjuntar fotos y vídeo (pasa al incremento 4, con los informes).
- Con el 10inchRov provisional el diagnóstico dice, con razón, que no se puede localizar nada: la incertidumbre del modelo (cabeceo ± 70° a 2σ) es mayor que cualquier discrepancia. Primero hay que medir las masas reales.
- **Hecho cuando:** tras un ensayo real, la herramienta localiza la discrepancia y la corrección aplicada lleva el ROV a la tolerancia (criterio de [5.4](05-validacion.md)).

## Incremento 4 — Informes e historial  🚧 implementado (22/12/2026; falta comprobarlo con el paso del tiempo)
- ✅ Informes de configuración, de ensayo y de comparación, con el botón «Informe» de cada página. Incluyen las entradas (componentes con fuentes y σ), las hipótesis, los avisos, la versión del motor y las huellas. Generar uno congela las configuraciones que usa.
- ✅ El informe guarda sus entradas y sus resultados ([ADR 0006](../decisions/0006-informes-autocontenidos.md)). «Comprobar que se reproduce» lo recalcula con el motor actual y dice si salen los mismos números, si el contenido guardado está intacto y qué ha pasado desde entonces con las configuraciones de origen.
- ✅ Imprimir o guardar en PDF desde el navegador, con hoja de estilos para A4.
- ✅ Fotos, vídeos y documentos de los ensayos (pasado desde el incremento 3). Se guardan por contenido en `DATOS\attachments`, entran en las copias diarias y en el espejo, y `rovlab restaurar` recupera los que falten. Los informes de ensayo los muestran aunque después se borren del ensayo.
- ✅ Línea temporal del ROV, sacada de la auditoría: configuraciones, versiones, escenarios, congelados, ensayos, mediciones, informes y ediciones. Las ediciones seguidas se agrupan.
- **Hecho cuando:** un informe generado meses después reproduce exactamente los mismos números.

## Incremento 5 — Geometría  ✅ implementado (22/12/2026; falta contrastarlo con el ROV real flotando)
- ~~Importar STEP, volumen y centroide, transformación CAD → ROV~~ (adelantado al incremento 0).
- ✅ **Formas de los componentes:** `rovlab importar-step` genera el `.rovformas` junto al CSV, con celdas de 4 mm del material o de la envolvente, y corrige la orientación de las caras al triangular. Se importan en la web y se guardan por contenido, dentro de las copias ([ADR 0007](../decisions/0007-formas-por-celdas.md)).
- ✅ **Flotación en superficie (§2.11):** equilibrio en calado, cabeceo y escora como mínimo de la energía potencial; GM transversal y longitudinal; partes fuera del agua; siluetas con la línea de agua. Está en la tarjeta «Flotando en superficie», en el informe de configuración (y su comprobación) y en `rovlab calc --formas`.
- En lugar de recortar la malla se usan celdas: la malla del 10inchRov tiene 3,1 millones de triángulos. El resultado es exacto en cajas con solución analítica (REF-15 a REF-17).
- Pendiente: comparar con el ROV flotando en el tanque (trimado y escora en superficie) cuando el técnico pueda (Q3).

## Incremento 6 — Biblioteca y profundidad  ✅ implementado (22/12/2026; faltan la curva real de la espuma y la profundidad de trabajo de cada ROV, Q9)
- ✅ **Biblioteca** (página «Biblioteca»), común a todos los ROV:
  - materiales con densidad, tipo y curva; se crean ocho de tablas (PLA, R-3318, aluminio, acero inoxidable, latón, plomo, PMMA y POM);
  - catálogo de componentes, que se llena desde la tabla de cualquier configuración (con su curva, su forma y el CB respecto al CG);
  - en un borrador, «Añadir desde la biblioteca»: desde el catálogo (con el CG nuevo), desde un material y un volumen (masa = ρ·V) o copiando componentes de otra configuración, de este u otro ROV.
- ✅ **Curvas de compresión** por componente (columna «Compresión» de la tabla, CSV y Excel con la columna `compresion`) y **cálculo a profundidad** (§2.12): resultado, Monte Carlo, comparador, solver e informe, con aviso de extrapolación y de espumas sin curva. Profundidad de trabajo por ROV.
- ✅ **Densidad del agua con TEOS-10** (§2.10): en la web y en `rovlab agua`.
- Los informes guardados antes de un cambio de esquema siguen comprobándose idénticos: los campos nuevos sin valor no cuentan como diferencia.

## Incremento 7 — Visor 3D  ✅ implementado (22/12/2026)
- ✅ Tarjeta «Vista 3D» en la configuración (se abre con «Ver en 3D»; three.js se descarga solo entonces):
  - el ROV con la forma de cada componente, sacada de las celdas del STEP (bloques de 8 mm) y colocada en su CB, como en la flotación en superficie; los componentes sin forma salen como cubos semitransparentes de su volumen;
  - CG, CB y la línea que los une, y los ejes del ROV;
  - posturas: nivelado, sumergido en reposo (la actitud del motor) y flotando (con la superficie del agua);
  - colores por tipo o por efecto (azul empuja, rojo pesa);
  - al pulsar una pieza se selecciona en la tabla y en las vistas 2D, y al revés.
- ✅ Descarga del modelo en `.glb` (glTF 2.0) para abrirlo en otro visor, con el id y los datos de cada componente en `extras`.
- Sin dependencias nuevas en el servidor: la malla y el glTF se generan con NumPy ([ADR 0007](../decisions/0007-formas-por-celdas.md)).

## Incremento 8 — Pruebas de extremo a extremo y guía de prueba  ✅ implementado (22/12/2026)
- ✅ Pruebas con Playwright (`frontend/e2e`) que recorren la web en Chrome como una persona, sobre una base de datos vacía en una carpeta temporal y con su propio servidor en el puerto 8097. Recorren el alta del administrador, el ROV, la importación del CSV del 10inchRov, la edición de una masa (comprueban que la neta baja lo que debe), versiones y comparador, el solver, el informe reproducible, el ensayo con su análisis, la biblioteca y el visor 3D (posturas, selección y descarga del `.glb`). Comprueban también que no haya errores en la consola. Se lanzan con `scripts\e2e.ps1` o `check.ps1 -E2E`, y tardan alrededor de 1 minuto.
- ✅ [Guía de prueba](../guia-de-prueba.md): recorrido a mano de unos 20 minutos, con los valores que se deben ver en cada paso.
- Hallazgo al montarlas: con WebGL por software (necesario para el 3D sin tarjeta gráfica), Chrome dibuja toda la página con la CPU y satura el equipo. Por eso esa opción solo se activa en la prueba del visor 3D. No afecta al uso normal.

## Incremento 9 — El 3D como el CAD y las fuerzas  ✅ implementado (22/12/2026)
- ✅ Malla real del CAD en el visor 3D, en lugar de los bloques de celdas:
  - `rovlab importar-step` la guarda en el `.rovformas` (`--malla-mm`, `--sin-mallas`);
  - la web la recibe al importar las formas, y se conserva al derivar, al reimportar el CSV y en el catálogo (`mesh_sha256`, migración 0007);
  - el visor la dibuja lisa, con aristas vivas y normales en el `.glb`.
- ✅ Flechas de fuerza (casilla «Fuerzas»):
  - el empuje sale del CB y el peso del CG, en la vertical real de cada postura, con su valor en N y en kg;
  - flotando, el empuje es el de la parte sumergida, que es igual al peso;
  - nivelado, se muestra el par que hace girar al ROV (cabeceo y escora en N·m).
- Lo pendiente de la opción A pasa al incremento 10.

## Incremento 10 — Mapa de calor y animaciones  ✅ implementado (22/12/2026)
Solo en la web, sin cambios en el servidor ni en la base de datos.
- ✅ Mapa de calor por pieza (colores «Cabeceo» y «Escora» del visor):
  - cada pieza se colorea con su momento respecto al CG (`pitch_moment_nm` y `heel_moment_nm` del resultado, lo mismo que «Qué mueve el trimado»);
  - azul levanta la proa o escora a estribor, rojo lo contrario, con una escala de raíz para que los efectos pequeños se distingan;
  - leyenda con el máximo por pieza, también en «Flota / pesa».
- ✅ Línea de flotación: flotando, cada pieza se dibuja dos veces con planos de corte en la superficie, y la parte sumergida se tiñe de azul.
- ✅ Animaciones: al cambiar de postura, el ROV gira (interpolación esférica del cuaternión), sube o baja hasta la superficie, y el CG, el CB, su unión y las flechas se deslizan a su sitio nuevo; las flechas siguen siempre la vertical del mundo.
- ✅ «Ver en 3D» en cada propuesta del solver: el ROV como está, sumergido en reposo; aparecen el plomo o la espuma, se deslizan las piezas que se mueven, se desplazan el CG y el CB, y se endereza a la actitud que deja la propuesta. El casco se ve translúcido para ver lo que se añade; «Ahora», «Con la propuesta» y «Reproducir».
- ✅ Pruebas de extremo a extremo del mapa de calor y de la animación del solver.

## Incremento 11 — STEP desde la web  ✅ implementado (22/12/2026)
Para que el técnico vaya del STEP de SolidWorks a una configuración sin la consola ([ADR 0008](../decisions/0008-step-desde-la-web.md)).
- ✅ Tarjeta «Modelos CAD (STEP)» en la página del ROV: subir el STEP (con el progreso de la subida) y ver en qué punto está cada uno. Un STEP nuevo hereda las reglas, los ejes y el origen del anterior del mismo ROV, y si es el mismo fichero no se vuelve a leer.
- ✅ Página del STEP:
  - **ejes y origen** con desplegables («X proa = +Z del CAD»);
  - **tabla de reglas** editable con el orden que importa (subir, bajar, borrar), comentarios, «Añadir las que faltan», «Plantilla del STEP», cargar un CSV de reglas de la CLI y descargar las guardadas; la columna «Encaja con» dice qué usa cada fila;
  - **«Lo que saldría»**, al momento: cada componente con la fila que le encaja (un clic la selecciona en la tabla), su tipo, masa, fuente, volumen, CG y lo que le falta; los subconjuntos se despliegan con sus piezas; totales y flotabilidad neta orientativa en agua dulce; las envolventes aún sin calcular se marcan como provisionales;
  - **generar** en segundo plano, con progreso, registro y cancelación, y opciones (celda, malla, vóxel, holgura, sin formas o sin mallas);
  - **resultado**: componentes, masa, volumen, formas y triángulos, avisos, si está al día con las reglas, descargas del CSV y del `.rovformas`, y «Crear configuración» o «Reemplazar» en un borrador (conserva las cargas externas).
- ✅ Servidor: tabla `step_model` (migración 0008), proceso aparte `rovlab.cad.step_worker`, gestor de trabajos `api/step_jobs.py`, proceso compartido con la CLI (`cad/step_import.py`), reglas como filas (`rules_rows_from_text`, `rules_text_from_rows`, `missing_rule_rows`) y previsualización sin OpenCascade. En el historial del ROV aparecen las subidas, las generaciones y las importaciones.
- ✅ Prueba con el STEP real del 10inchRov subido por la web: lectura en 2,5 minutos y generación en 8 (con la caché vacía). Con las reglas provisionales da exactamente los números de referencia: +0,581 kg en agua dulce, 16,516 kg, 17,128 L, 11,6° de proa arriba, 5,1° de escora y 16,8 mm de BG, con 24 formas y 277 000 triángulos.
- ✅ Pruebas: unitarias de las filas y de la previsualización, de la API sin OpenCascade, de integración con el proceso de verdad (subir, leer, generar, aplicar, heredar las reglas, STEP roto) y de extremo a extremo en Chrome con el STEP sintético.
- **Hecho cuando:** el técnico importa un STEP nuevo él solo, desde la web, hasta tener la configuración con formas.

## Incremento 12 — Kit para la sesión con el técnico  ✅ implementado (22/12/2026)
Para aprovechar al máximo la sesión con el técnico y que pueda adelantar trabajo sin coincidir. Hoy el 63 % de la masa del 10inchRov es estimada, y eso es lo que más estropea el resultado.
- ✅ **Plan de medidas** (`physics/measurement_plan.py`): los datos aún sin medir ordenados por la parte de la varianza que explican (Monte Carlo). Para cada paso se recalcula el Monte Carlo como si ese dato y los anteriores ya estuvieran medidos, así que la incertidumbre que queda es la de verdad, no una aproximación lineal. Se omiten los datos ya medidos y los que medir no mejora (el volumen del CAD es más preciso que medirlo por inmersión). En el 10inchRov: **pesando 3 piezas** (DelanteraMedia, Trasera_V3 y el POD) la banda ±2σ de la neta baja de ±2,35 a ±0,22 kg, y la del cabeceo, de ±58° a ±10°.
- ✅ **Medir en taller** (`/configurations/{id}/medir`): una tarjeta por componente con lo que hay que medir, cuánto explica y cuánto queda después; huecos grandes para el móvil o una tablet; masa en g con la precisión de la báscula como σ; volumen directo o por pesada sumergida (aire y sumergido, con la densidad del agua del cubo; negativa si flota); posición del CG; «Medir otro componente». Lo tecleado se guarda en el navegador. La vista previa compara antes y después (neta, cabeceo, escora, masa, BG y masa estimada, con ±2σ) y avisa de los cambios de más del 30 %, que suelen ser una pesada mal tecleada. «Guardar como versión nueva» crea un borrador derivado con los datos como «medido», su σ y una nota con la fecha, quién y cómo se midió. Queda en el historial.
- ✅ **Hoja para imprimir** (`/configurations/{id}/hoja`): cómo pesar y cómo medir el volumen, el plan con huecos para apuntar, las comprobaciones del ROV entero con lo esperado (peso en aire, sumergido y actitud) y las preguntas abiertas con líneas para contestar. Dos hojas A4.
- ✅ **Preguntas para el técnico** (`/preguntas`, tablas `question` y `question_answer`, migración 0009 con Q2 a Q9): responder (también con el rol de solo consulta), completar, marcar como resuelta, añadir preguntas generales o de un ROV, y descargar en Markdown. En la cabecera, el número de preguntas abiertas.
- ✅ La cabecera de la aplicación se adapta al móvil.
- ✅ Pruebas: unitarias del plan (orden, omisiones y que el último paso coincide con medirlo todo), de la API (plan, vista previa sin guardar, avisos, versión derivada con el CB que conserva su separación, errores, preguntas y permisos), de las funciones del taller en la web (vitest) y de extremo a extremo (pesada, recarga, versión, hoja y preguntas).
- **Hecho cuando:** el técnico pesa las piezas del plan y contesta las preguntas, y la flotabilidad del 10inchRov deja de ser «no concluyente».

## Incremento 13 — Mover piezas en el 3D  ✅ implementado (23/12/2026)
Para probar ideas de trimado antes de pedirle nada al solver: qué pasa si la batería va 2 cm más a proa.
- ✅ **«Mover piezas»** en la vista 3D: al seleccionar un componente instalado salen unas flechas (roja a proa, verde a babor y azul arriba) en el centro de su pieza o, si no tiene forma, en su CG con una esfera naranja. Al arrastrarlas, el CG, el CB, las flechas de fuerza, el par y el mapa de calor cambian al momento; al soltar, el ROV gira hasta su nuevo equilibrio. Paso de 1, 5 o 10 mm. Con el ROV inclinado, las flechas siguen los ejes del ROV.
- ✅ **Panel de movimientos**: el desplazamiento de la pieza en mm (para escribirlo o afinar lo arrastrado), «A su sitio», la lista de piezas movidas y la comparación antes y después (proa arriba, escora, BG, CG y rigidez), con el aviso de «Nivelado» por debajo de 1° o de vuelco si el CB queda por debajo del CG. La neta no cambia: solo se mueven el CG y el CB. «Flotando» se desactiva mientras haya piezas movidas, porque necesita las formas y lo calcula el servidor.
- ✅ **Cálculo en el navegador** (`lib/statics.ts`): las mismas fórmulas que `hydrostatics.compute` (masas, volúmenes de `contributions` a la profundidad elegida, cargas externas y actitud), comprobadas con vitest contra el motor.
- ✅ **«Guardar como escenario»** (editor o administrador): crea un borrador derivado con los movimientos, como los del solver. El campo nuevo `origin: "3d"` de `POST /configurations/{id}/scenarios` deja en cada componente la nota «Movido (+25, +10, +0) mm en el visor 3D.» y en el historial «Escenario … creado moviendo piezas en el 3D». Al salir sin guardar se descartan los movimientos.
- ✅ Pruebas: vitest del cálculo, de la API (escenario con `origin` y su nota) y de extremo a extremo (mover la batería con los campos, ver que cambia la actitud, guardar el escenario y comprobar el CG nuevo y la nota).
- **Hecho cuando:** el técnico encuentra a mano una colocación que nivela el ROV y la guarda como escenario para montarla.

## Incremento 14 — Nivelar con una pieza  ✅ implementado (23/12/2026)
En «Mover piezas», que la aplicación diga cuánto mover un componente para dejar el ROV a 0°, en lugar de buscarlo a mano.
- ✅ **Cálculo exacto** (`levelWith` en `lib/statics.ts`): al mover la pieza k una distancia s, el offset del CG al punto de aplicación del empuje cambia exactamente s·(ρ·g·V_k/U − m_k/M), así que se resuelve sin iterar: dx = 0 deja la proa a 0° y dy = 0, la escora. Parte de lo que ya esté movido y no toca la Z. Avisa si la pieza no sirve (pesa lo mismo que el agua que desplaza, en proporción al conjunto) o si no hay equilibrio estable.
- ✅ **«Nivelar con esta pieza»**: cabeceo y escora, solo cabeceo o solo escora, con un límite «Como mucho [mm]» por eje desde su sitio. Si no llega, la deja en el límite y dice cuánto haría falta y cómo queda. El resultado se ve en la comparación y en el 3D, y se guarda como escenario como cualquier movimiento.
- ✅ **«¿Con qué pieza hay que mover menos?»** (`levelRanking`): las seis piezas que nivelan con menos recorrido, en naranja las que pasan del límite; un clic la elige. En el 10inchRov: el POD (−13, −6) mm y la batería (+22, +10) mm.
- ✅ Comprobado con el motor del servidor: con la batería en (+22,3, +9,8) mm el 10inchRov queda a −0,02° y −0,02° (y en (+26,2, +10,2) mm con el POD a 3907 g).
- ✅ Pruebas: vitest (nivelado exacto, solo cabeceo, límite, pieza neutra, orden de la lista) y de extremo a extremo (lista, nivelar y límite).
- **Hecho cuando:** el técnico confirma que una colocación propuesta así cabe en el ROV y lo nivela al montarla.

## Incremento 15 — Copias de seguridad desde la web  ✅ implementado (23/12/2026)
Para no depender de la consola del PC servidor ni de pararlo ([ADR 0009](../decisions/0009-restaurar-desde-la-web.md)).
- ✅ **Descargar**: cada copia de la lista (.db) y «Descargar todo (.zip)», con una copia de la base de datos hecha en ese momento, los adjuntos que usa y un LEEME con cómo restaurarla. Con los datos de prueba del 10inchRov (52 adjuntos, 115 MB) sale un .zip de 52 MB en unos 2,5 s.
- ✅ **Subir una copia** (.db o .zip): se comprueba (SQLite, integridad y esquema no más nuevo) y queda en la lista como «Subida», con sus adjuntos en las copias. Avisa si es de una versión anterior y de los adjuntos que le falten.
- ✅ **Restaurar** con el servidor en marcha: confirmación, copia «Antes de restaurar» para deshacerlo, modo de mantenimiento (503 al resto de la API), migraciones si la copia es antigua y recuperación de adjuntos. Si el administrador está en la copia, sigue con su sesión. Se rechaza si hay un STEP procesándose.
- ✅ La sección de copias pasa a `components/BackupsSection.tsx`, en la misma página «Usuarios y copias».
- ✅ Pruebas: de la API (ida y vuelta con el .zip, recuperar un adjunto perdido, deshacer, ficheros no válidos, copia de una versión más nueva, copia antigua que se migra y obliga a entrar de nuevo, permisos y 503) y de extremo a extremo (descargar todo, subir, restaurar y descargar una copia). El servidor de las pruebas e2e arranca ahora con copias.
- **Hecho cuando:** se hace el simulacro de restauración en el PC servidor definitivo desde la web (pendiente de Q6).

## Incremento 16 — Comparar ROV  ✅ implementado (23/12/2026)
Para ver de un vistazo qué ROV necesita más trabajo y qué le falta.
- ✅ **Página «Comparar ROV»** (`/comparar-rov`, botón en la lista de ROV): una fila por ROV con la neta ± 2σ (y «no concluyente»), proa arriba y escora ± 2σ, BG, masa estimada, ensayos y lo que falta, con un enlace a donde se arregla (solver, medir en taller, la configuración para registrar un ensayo, preguntas o importar). En rojo lo que se sale del objetivo.
- ✅ **Configuración de cada ROV**: por defecto, la última modificada que tiene componentes; se puede elegir otra, que se recuerda en el navegador.
- ✅ **Estado** (`api/fleet.py`): «Corregir» si volcaría o no cumple el objetivo de flotabilidad, cabeceo, escora o BG (el del solver del ROV o, si no tiene, el de por defecto); «Medir» si cumple pero la flotabilidad no es concluyente, más del 10 % de la masa es estimada o el modelo no está validado con ensayos; «Listo» si cumple y está respaldado; «Sin datos» sin componentes. Se ordena de más trabajo a menos, con un peso por lo que falta. Monte Carlo de 2000 muestras por ROV.
- ✅ Pruebas: de la API (el 10inchRov provisional con lo que le falta en orden, un ROV nivelado al que solo le faltan ensayos, uno vacío, elegir la configuración, el objetivo del solver, agua obligatoria y sesión) y de extremo a extremo (orden, estado, qué falta, elegir «Base» y que se recuerde).
- **Hecho cuando:** con varios ROV dados de alta, la página sirve para decidir qué hacer en la próxima sesión de taller.

## Aplazado: CFD / FEM / dinámica
Se reabre solo si se cumplen **todas** estas condiciones:
1. Hay una pregunta de ingeniería concreta que la hidrostática no responde (por ejemplo, el arrastre a una velocidad dada para dimensionar propulsores).
2. Alguien con criterio para validar CFD revisará los resultados.
3. Hay una máquina Linux o WSL2 con recursos suficientes.

El primer paso sería validar el pipeline con un benchmark público con datos experimentales (por ejemplo, una esfera o DARPA SUBOFF) antes de aplicarlo a un ROV.
