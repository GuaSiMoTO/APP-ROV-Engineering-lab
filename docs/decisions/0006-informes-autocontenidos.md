# ADR 0006 — Informes autocontenidos que se recalculan para comprobarlos

- **Estado:** aceptada
- **Fecha:** 2026-12-22
- **Modifica:** el `ResultSnapshot` del apartado 3.1 de los datos.

## Contexto
El incremento 4 se cierra cuando un informe generado meses después da exactamente los mismos números. Las opciones eran:

1. **Guardar solo referencias** (configuración congelada, agua, versión del motor) y recalcular al abrir el informe. Ocupa poco, pero el informe cambia si cambia el motor y se pierde si se borra lo que referencia.
2. **Guardar el resultado como un PDF o un HTML.** Se ve siempre igual, pero no se puede comprobar: es una imagen de unos números, no algo que se pueda volver a calcular.
3. **Guardar las entradas completas y los resultados** en un documento estructurado (JSON). Para comprobarlo, se recalculan los resultados desde esas mismas entradas.

## Decisión
La opción 3.

- El informe (`report.content`) guarda una copia de todo lo que usa el cálculo:
  - la configuración con todos sus componentes y cargas, en el mismo formato que la API;
  - el agua, el BG mínimo, y el número de muestras y la semilla del Monte Carlo;
  - en un ensayo, también las mediciones, las tolerancias y los metadatos de los adjuntos.
- Guarda además los resultados que dio el motor, y la página del informe se dibuja solo con ese documento.
- El documento se guarda junto con su SHA-256. «Comprobar» hace dos cosas:
  - recalcula con el motor actual a partir de las entradas guardadas y compara valor a valor, con una tolerancia relativa de 1e-9 para el ruido de coma flotante;
  - comprueba que la huella coincide, lo que detecta cualquier cambio hecho a mano en el contenido guardado. No es una firma: quien pueda editar la base de datos puede cambiar el contenido y la huella a la vez.
- Para recalcular se usa el mismo camino que la aplicación, de las filas al motor. Así, un cambio en el motor o en la conversión de datos se nota como diferencia.
- Generar un informe congela las configuraciones que usa (principio «lo usado no se modifica»). Aun así, el informe no depende de ellas: si se borran, se conserva igual.
- Los ficheros adjuntos (fotos del ensayo) se guardan aparte, por contenido. No se borran mientras los use un informe.
- El PDF se obtiene desde el navegador con «Imprimir» y una hoja de estilos de impresión. Así no hacen falta dependencias nativas (ADR 0002).

## Consecuencias
- Un informe ocupa decenas de KB: con 25 componentes, unos 35 KB el de configuración y unos 65 KB una comparación de dos. Para el volumen previsto es despreciable.
- Si una versión nueva del motor cambia un resultado, «Comprobar» lo dice: muestra qué valores cambian y con qué versión se generó el informe. El informe guardado no cambia.
- Si cambia el formato de los esquemas de la API, habrá que mantener la lectura de los informes antiguos. Es la misma regla que ya existe para las mediciones guardadas.
- Solo el administrador puede borrar un informe, y debe confirmarlo.
