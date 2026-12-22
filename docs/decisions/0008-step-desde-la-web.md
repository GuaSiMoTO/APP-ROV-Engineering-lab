# ADR 0008 — Importar el STEP desde la web, en un proceso aparte

- **Estado:** aceptada
- **Fecha:** 2026-12-22
- **Completa:** el [ADR 0004](0004-importar-step-directamente.md) (el STEP se lee directamente) y el apartado 4.6 de la arquitectura (procesos aislados).

## Contexto
Desde el incremento 0, el STEP se convierte con la línea de comandos: `rovlab reglas-step` crea la plantilla de reglas, se rellena en Excel y `rovlab importar-step` genera el CSV y el `.rovformas`, que después se importan en la web. El criterio del incremento 1 es que el experto introduzca un ROV completo **sin ayuda**, y la consola es justo lo que un técnico de ROV no usa. Además, con la consola no se ve qué regla encaja con cada pieza hasta que falla la importación.

Al medir el 10inchRov (95 MB):
- leer el STEP tarda unos **2,5 minutos**, y generar las envolventes, las formas y las mallas, unos **8 minutos** la primera vez (unos 3 con las envolventes ya en caché);
- OpenCascade (`cadquery-ocp`) **no suelta el GIL** de Python: dentro del proceso del servidor, la web dejaría de responder a todos los usuarios durante esos minutos;
- leer un STEP grande usa varios GB de memoria, y un fallo de OpenCascade puede tumbar el proceso.

## Decisión
- **Los STEP se suben a la web y se guardan por ROV** (tabla `step_model`, migración 0008). El fichero va por contenido a la carpeta de adjuntos, como las formas, y entra en las copias. Cada STEP guarda sus reglas (el mismo CSV que usa la CLI), los ejes, el origen y las opciones, y el resultado (CSV y `.rovformas`, también por contenido) con la huella de los ajustes con que se generó. Si los ajustes cambian, el resultado se marca como desfasado.
- **El trabajo pesado va en un proceso aparte**: `python -m rovlab.cad.step_worker peticion.json`. El servidor lo lanza desde un hilo, lee su progreso línea a línea (`@@rovlab {json}` en la salida estándar) y guarda el resultado al terminar. Solo corre **un trabajo a la vez**, en cola, por la memoria. Se puede cancelar (se mata el proceso). Los trabajos viven en memoria: si se reinicia el servidor, el que estuviera en marcha se pierde y hay que volver a lanzarlo desde la web.
- **La caché de OpenCascade va en `DATOS\cache\step`** (la de la CLI sigue en `%LOCALAPPDATA%`). No entra en las copias: se puede borrar y se regenera.
- **Las reglas se editan en una tabla**, y la previsualización se calcula en el propio servidor, sin OpenCascade, a partir de los componentes y las piezas leídos del STEP (guardados en la base de datos). Dice qué fila encaja con cada componente y pieza, qué falta y lo que saldría. Las envolventes que aún no están en caché se sustituyen por el volumen del material, marcado como provisional.
- **La CLI y la web comparten el mismo proceso** (`cad/step_import.py`), así que dan exactamente lo mismo. Las reglas se pueden descargar en CSV para la CLI y cargar desde un CSV de la CLI.
- **El resultado se aplica** a una configuración nueva o a un borrador del mismo ROV. En el borrador se reemplazan los componentes, con sus formas y mallas, y se conservan las cargas externas. Queda en la auditoría con la huella del STEP.

## Alternativas descartadas
- **Hilo dentro del servidor:** más sencillo, pero el GIL bloquearía la web durante minutos.
- **Cola de tareas (Celery, RQ) con un worker:** necesitaría Redis o similar como servicio en Windows. Para un trabajo cada varios días y cinco usuarios, un proceso hijo basta.
- **Leer el STEP en el navegador (OpenCascade.js):** pesa decenas de MB, no reutiliza el código validado del servidor y obligaría a subir después el resultado.

## Consecuencias
- El técnico puede ir del STEP de SolidWorks a una configuración con formas y 3D sin la consola, viendo en cada momento qué falta.
- Cada versión del STEP ocupa su tamaño en la carpeta de adjuntos y en las copias (95 MB el 10inchRov). Al borrar un STEP se borran sus ficheros, salvo los que sigan en uso.
- El servidor necesita el extra `cad` instalado para leer STEP. Sin él, el trabajo falla con un mensaje claro y el resto de la aplicación funciona igual.
- La validación con el ROV real sigue siendo la misma que con la CLI: el STEP del 10inchRov subido por la web da los mismos números que el CSV de referencia (+0,581 kg en agua dulce, 11,6° de proa arriba, 5,1° de escora).
