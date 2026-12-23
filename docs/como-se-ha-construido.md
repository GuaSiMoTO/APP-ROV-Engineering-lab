# Cómo se ha construido ROV Engineering Lab, paso a paso y por qué

Este documento cuenta la historia del proyecto en orden: qué problema resuelve, qué decisiones se tomaron, qué se hizo en cada incremento y por qué se hizo así. Sirve para entender la herramienta entera sin tener que leer el código. El detalle técnico está en la [especificación](especificacion/), las decisiones en los [ADR](decisions/) y el recorrido para probarla en la [guía de prueba](guia-de-prueba.md).

Estado a 23/12/2026: incrementos 0 a 16 hechos, en la rama `incremento-1`.

---

## 1. De dónde partimos

**El problema.** Hay ROV ya construidos que, al meterlos en el agua, no quedan bien: el caso que lo motivó flota de más y se le cae la popa. Hoy se corrige probando: se añade plomo o espuma, se mete en el tanque, se mira y se repite. Es lento y no deja rastro de por qué se hizo cada cambio.

**La idea.** Si se conocen la masa, el volumen y la posición de cada pieza, la física dice de antemano cuánto flota el ROV, hacia dónde se inclina y qué hay que cambiar para corregirlo. La herramienta hace ese cálculo, dice cuánto fiarse de él y propone correcciones.

**Las condiciones, que marcan todo lo demás:**
- Lo usan como mucho 5 personas, de uso interno, en Windows y sin nube.
- Lo desarrolla una sola persona, que es de software. El que sabe de ROV es un técnico con el que ahora no se puede hablar.
- No hay plazo, pero sí la necesidad de que cada paso sirva por sí solo.
- Los datos salen del CAD: SolidWorks exporta un STEP y hoy se pasa por IA y OpenSCAD para sacar volúmenes y pesos.

Por eso se trabajó por **incrementos**: cada uno añade algo que ya se puede usar y se prueba antes de pasar al siguiente. Lo que depende del técnico se dejó apuntado como preguntas (Q2 a Q9) en lugar de inventarlo.

---

## 2. La física mínima para entenderlo

No hace falta más que esto para seguir el resto:

- **Flotabilidad neta.** Cada pieza empuja hacia arriba con el peso del agua que desplaza (ρ·V) y pesa su masa (m). La neta del ROV es la suma de `ρ·V − m`. Positiva, flota; negativa, se hunde. En un ROV se busca un poco positiva (por defecto, de 0,05 a 0,3 kg) para que suba solo si se queda sin energía.
- **CG y CB.** El peso actúa en el centro de gravedad (CG) y el empuje en el centro de carena (CB), el centro del volumen. Si no están en la misma vertical, el ROV gira hasta que lo estén.
- **Actitud.** Ese giro es el cabeceo (proa arriba o abajo) y la escora (a babor o a estribor). Se calcula con la diferencia entre CB y CG.
- **BG.** La distancia vertical entre CB y CG. Si el CB está por encima del CG, el ROV es estable y vuelve a su posición; cuanto más BG, más estable. Si está por debajo, vuelca.
- **Ejes.** Se usa siempre el mismo convenio: X hacia proa, Y hacia babor, Z hacia arriba ([ADR 0003](decisions/0003-sistema-de-coordenadas.md)). El STEP del 10inchRov venía en otros ejes y se transforma al importarlo.
- **Incertidumbre.** Muchas masas y volúmenes son estimados. En lugar de dar un número exacto que engaña, se repite el cálculo miles de veces variando cada dato dentro de su margen (Monte Carlo) y se da el resultado ± 2σ. Si la banda de la neta incluye el cero, el resultado es «no concluyente»: no se sabe si flota o se hunde.

---

## 3. Las decisiones de base y por qué

Antes de escribir código se revisó la especificación v1.1 que había y se rehízo como v1.2 (`docs/especificacion/`, apartados 01 a 07). Las decisiones importantes se escribieron como ADR, un documento corto por decisión con las alternativas y el motivo:

| ADR | Decisión | Por qué |
|---|---|---|
| [0001](decisions/0001-hidrostatica-primero.md) | Hidrostática primero, CFD aplazado | El problema es de equilibrio en reposo. La hidrostática lo resuelve con fórmulas exactas y comprobables; el CFD es caro, necesita Linux y alguien que valide los resultados. |
| [0002](decisions/0002-stack-y-despliegue.md) | Python + FastAPI + SQLite en el servidor, React en la web, en un PC Windows | Python tiene NumPy y SciPy para la física y librerías para leer STEP. SQLite es un fichero: no hay que instalar ni mantener una base de datos para 5 personas. La web evita instalar nada en los demás puestos. |
| [0003](decisions/0003-sistema-de-coordenadas.md) | Ejes FLU (X proa, Y babor, Z arriba) | Un solo convenio evita errores de signo, el fallo más fácil y más peligroso en este tipo de cálculo. |
| [0004](decisions/0004-importar-step-directamente.md) | Leer el STEP directamente, sin IA ni OpenSCAD | El volumen y el centroide salen exactos de la geometría. Pasar por IA puede equivocarse sin avisar y no se puede repetir igual. |
| [0005](decisions/0005-copias-y-migraciones-en-el-servidor.md) | Copias de seguridad y migraciones dentro del propio servidor | Sin informático que lo vigile, el servidor tiene que cuidarse solo: copia diaria y, antes de cambiar el esquema, otra copia. |
| [0006](decisions/0006-informes-autocontenidos.md) | Informes que guardan sus entradas y se pueden recalcular | Un informe tiene que poder demostrarse meses después: se recalcula con el motor actual y se comprueba que da lo mismo. |
| [0007](decisions/0007-formas-por-celdas.md) | Formas por celdas para la flotación en superficie | La malla del 10inchRov tiene 3,1 millones de triángulos. Con celdas de 4 mm el cálculo es rápido y exacto en los casos de prueba. |
| [0008](decisions/0008-step-desde-la-web.md) | Importar el STEP desde la web, en un proceso aparte | Un STEP de 95 MB tarda y consume memoria: en un proceso aparte no bloquea al resto ni lo tumba si falla. |
| [0009](decisions/0009-restaurar-desde-la-web.md) | Restaurar una copia desde la web, con el servidor en marcha | Para que el administrador no tenga que tocar la consola del servidor; con copia previa y modo de mantenimiento mientras dura. |

---

## 4. Paso a paso: los incrementos

### Incremento 0 — El motor y la línea de comandos
**Qué:** el núcleo de cálculo (`backend/src/rovlab/physics`): balance, centros, actitud, estabilidad y avisos. Un comando, `rovlab calc fichero.csv --rho 1000`, que lee un CSV de componentes e imprime el resultado. Después se añadió la importación del STEP (`rovlab importar-step`), con volúmenes y centroides exactos, reglas de material o masa (PLA al 100 %, espuma R-3318 de 288 kg/m³, batería de 2,5 kg, motores de 470 g) y la envolvente de las carcasas estancas, porque el aire de dentro también empuja.
**Por qué primero:** si los números no son correctos, nada de lo demás sirve. El motor se comprobó con casos de referencia de resultado conocido (REF-01 a REF-17) antes de tener ninguna pantalla. Con solo esto ya se podía diagnosticar el ROV con problema en popa.
**Lo que salió con el 10inchRov:** flota +0,581 kg de más, popa caída 11,6° y escora 5,1°, con datos todavía provisionales.

### Incremento 1 — La web mínima para equilibrar
**Qué:** el servidor (`rovlab serve`) y la web. ROV → configuraciones → una tabla editable de componentes donde se escribe «250 g» o «1,2 L». Panel de resultados en vivo, vistas 2D (perfil, planta y alzado), importar y exportar CSV y Excel, historial de cambios, congelar una configuración y crear versiones a partir de ella. Cuentas locales con roles (administrador, editor y solo consulta). Monte Carlo con la etiqueta «no concluyente» y «qué medir primero». Migraciones con Alembic y copias diarias.
**Por qué:** es lo mínimo para que el técnico meta un ROV y vea el resultado sin la consola. Las cuentas y el historial están desde el principio porque saber quién cambió qué es la base para fiarse de los datos. La incertidumbre se adelantó porque, con datos estimados, un número sin margen engaña.

### Incremento 2 — Escenarios y solver
**Qué:** derivar escenarios («¿y si muevo la batería?»), comparar de 2 a 4 configuraciones y un **solver** que, con los puntos de montaje y las piezas que se pueden mover, propone cuánto plomo o espuma poner y dónde, verificando cada propuesta con el motor.
**Por qué:** el objetivo final es decir qué cambiar, no solo qué pasa. Con el 10inchRov y puntos de montaje supuestos propone 150 g abajo a proa y 250 g abajo a babor, que lo dejan en +0,217 kg, 1,0° y 0,9°. Los puntos son inventados: los tiene que confirmar el técnico (Q7 y Q8).

### Incremento 3 — Ensayos e identificación inversa
**Qué:** registrar ensayos reales (pesada en aire, sumergida, actitud e inclinación con una masa conocida), compararlos con el modelo y, si no cuadran, un **diagnóstico** que dice qué dato es el más probable culpable y crea una versión corregida. Un ROV queda «validado» con dos configuraciones dentro de tolerancia.
**Por qué:** el modelo solo vale si coincide con la realidad. Es el camino de vuelta: de lo que se mide en el tanque a qué dato estaba mal. Con el 10inchRov aún no localiza nada, y con razón: la incertidumbre es mayor que cualquier discrepancia. Primero hay que pesar.

### Incremento 4 — Informes e historial
**Qué:** informes de configuración, de ensayo y de comparación, imprimibles en PDF, que guardan sus entradas y se pueden recalcular («Comprobar que se reproduce»). Fotos y vídeos de los ensayos. Una línea temporal de cada ROV.
**Por qué:** para justificar una decisión meses después y para que nadie dude de si los números han cambiado por debajo.

### Incremento 5 — Geometría
**Qué:** la forma de cada pieza sacada del STEP (celdas de 4 mm) y la **flotación en superficie**: calado, cabeceo y escora con el ROV flotando, y qué partes quedan fuera del agua.
**Por qué:** sumergido basta con el volumen total, pero en superficie importa qué parte está mojada, y eso depende de la forma.

### Incremento 6 — Biblioteca y profundidad
**Qué:** una biblioteca común de materiales y componentes para no repetir datos entre ROV. Curvas de compresión (la espuma pierde volumen con la presión) y cálculo a profundidad. Densidad del agua con TEOS-10 según temperatura y salinidad.
**Por qué:** hay varios tipos de ROV que comparten piezas, y un ROV equilibrado en superficie puede no estarlo a 100 m. Falta la curva real de la espuma y la profundidad de trabajo (Q9).

### Incremento 7 — Visor 3D
**Qué:** el ROV en 3D con cada pieza, el CG, el CB, posturas (nivelado, sumergido en reposo y flotando) y colores por tipo o por efecto. Al pulsar una pieza se selecciona en la tabla. Descarga en `.glb`.
**Por qué:** las vistas 2D bastan para calcular, pero en 3D se entiende de un vistazo por qué se inclina.

### Incremento 8 — Pruebas de extremo a extremo y guía de prueba
**Qué:** pruebas con Playwright que usan la web en Chrome como una persona, sobre una base de datos vacía. Y la guía de prueba manual con los valores que deben salir en cada paso.
**Por qué:** con una sola persona desarrollando, sin estas pruebas cada cambio podría romper algo anterior sin que nadie se diera cuenta.

### Incremento 9 — El 3D como el CAD y las fuerzas
**Qué:** la malla real del CAD en lugar de bloques, y flechas de empuje y peso con su valor, más el par que hace girar al ROV.
**Por qué:** el visor tenía que parecerse al CAD que conoce el técnico, y las flechas explican la física sin fórmulas.

### Incremento 10 — Mapa de calor y animaciones
**Qué:** cada pieza coloreada según cuánto contribuye al cabeceo o a la escora, la línea de flotación en las piezas y animaciones al cambiar de postura o al ver una propuesta del solver.
**Por qué:** responde a la pregunta «¿qué pieza tiene la culpa?» con el color, y la animación muestra qué hace cada corrección.

### Incremento 11 — STEP desde la web
**Qué:** subir el STEP desde el navegador, ajustar las reglas de material y crear la configuración, todo en un proceso aparte con su progreso.
**Por qué:** antes había que usar la consola del servidor; ahora el técnico lo hace solo.

### Incremento 12 — Kit para la sesión con el técnico
**Qué:** un **plan de medidas** que ordena qué pesar primero según cuánto reduce la incertidumbre, una página «Medir en taller» para el móvil o la tablet, una hoja para imprimir y las **preguntas para el técnico** (Q2 a Q9) con sus respuestas dentro de la aplicación.
**Por qué:** como no se puede hablar con el técnico ahora, se preparó todo para que la primera sesión sea lo más productiva posible: llegar sabiendo qué medir y qué preguntar.

### Incremento 13 — Mover piezas en el 3D
**Qué:** arrastrar una pieza en el visor con flechas en los ejes del ROV y ver al momento cómo cambian el CG, la actitud y el BG. Se guarda como escenario.
**Por qué:** es la forma más natural de probar «¿y si la pongo aquí?». El cálculo se hace en el navegador con las mismas fórmulas que el motor y se comprobó que da lo mismo.

### Incremento 14 — Nivelar con una pieza
**Qué:** elegir una pieza y que la herramienta calcule exactamente cuánto moverla para dejar el ROV a 0° de cabeceo y escora, con un límite de recorrido, y una lista de las piezas que nivelan con menos movimiento.
**Por qué:** mover a mano es tanteo; aquí hay una fórmula exacta. Con el 10inchRov sale mover la batería unos 22 mm a proa y 10 mm a babor.

### Incremento 15 — Copias de seguridad desde la web
**Qué:** descargar copias, descargar todo en un .zip (base de datos y adjuntos), subir una copia y restaurarla con el servidor en marcha, con una copia previa y un modo de mantenimiento.
**Por qué:** para que el administrador pueda recuperar datos sin acceder al PC servidor, y para poder llevarse los datos a otro equipo.

### Incremento 16 — Comparar ROV
**Qué:** todos los ROV lado a lado con su neta, actitud, BG, masa estimada y ensayos, un estado («Corregir», «Medir», «Listo» o «Sin datos») y lo que le falta a cada uno con un enlace a donde se arregla.
**Por qué:** con varios ROV, sirve para decidir qué hacer en la próxima sesión de taller.

---

## 5. Cómo se asegura que funciona

- **Casos de referencia del motor:** situaciones con solución conocida a mano (REF-01 a REF-17) y pruebas de propiedades, que comprueban reglas que se tienen que cumplir con cualquier dato.
- **Pruebas del servidor:** más de 300, con pytest, de la física, las importaciones y la API.
- **Pruebas de la web:** vitest para los cálculos que se hacen en el navegador, comprobados contra el motor.
- **Pruebas de extremo a extremo:** 19 recorridos con Playwright en Chrome, desde crear el administrador hasta restaurar una copia.
- **Calidad del código:** ruff y pyright en el servidor, TypeScript estricto en la web. Los tipos de la web se generan desde la API, así que si cambia el servidor, la web no compila hasta adaptarla.
- Todo se lanza con `scripts\check.ps1` y `scripts\e2e.ps1`.

**Límite importante:** todo está probado con el 10inchRov y datos provisionales. Ninguna prueba sustituye a pesar el ROV real y meterlo en el tanque.

---

## 6. Dónde está cada cosa

```
backend/src/rovlab/
  physics/     el motor: hidrostática, incertidumbre, solver, identificación, superficie, profundidad, agua
  cad/         lectura del STEP, celdas, mallas y glTF
  importers/   CSV, Excel, reglas del STEP y ficheros de formas
  domain/      comparación de configuraciones y calidad de los datos
  db/          tablas de la base de datos, migraciones, copias y adjuntos
  api/         los endpoints de la web (uno por área: ensayos, informes, solver, flota…)
  cli.py       los comandos rovlab (calc, serve, importar-step, copia, restaurar, usuario…)
frontend/src/
  pages/       una página por pantalla (ROV, configuración, solver, ensayos, comparar…)
  components/  piezas de pantalla (tabla, vistas 2D, visor 3D, copias…)
  lib/         cálculos en el navegador (statics.ts) y utilidades
  api/         el cliente de la API y los tipos generados
frontend/e2e/  pruebas de extremo a extremo
docs/          especificación, ADR, guía de prueba y este documento
scripts/       comprobaciones, pruebas e2e y el servicio de Windows
```

---

## 7. Lo que falta y de qué depende

Ya no quedan incrementos planificados. Lo pendiente no es programar, sino cerrar con datos reales:

- **Con el técnico:** hacer las pesadas del plan de medidas, responder Q2 a Q9 (puntos de montaje, tolerancias, profundidad de trabajo, curva de la espuma…), registrar un ensayo real y comprobar el ROV flotando en el tanque.
- **El PC servidor (Q6):** decidir cuál es, instalar el servicio de Windows (los scripts están en `scripts\servicio\`) y hacer allí un simulacro de restauración.
- **Aplazado:** CFD y dinámica, solo si aparece una pregunta que la hidrostática no responda ([ADR 0001](decisions/0001-hidrostatica-primero.md)).

Orden recomendado: recorrer la [guía de prueba](guia-de-prueba.md) para conocer la herramienta, preparar la sesión con el técnico con el kit del incremento 12 y, con los datos reales, repetir el cálculo del 10inchRov y comprobarlo en el tanque.
