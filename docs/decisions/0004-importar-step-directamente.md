# ADR 0004 — Leer el STEP directamente en lugar de pasar por IA y OpenSCAD

- **Estado:** aceptada
- **Fecha:** 2026-12-15

## Contexto
El técnico exporta un STEP desde SolidWorks y lo convierte a OpenSCAD con ayuda de IA, indicando el material, para obtener volumen y peso de cada pieza. Problemas:
- La reconstrucción con IA aproxima la geometría y puede perder posiciones; además no es reproducible.
- El volumen que sale de la geometría de cada pieza es el **volumen de material**. En una carcasa estanca lo que empuja es el **volumen encerrado** por su superficie exterior. En el 10inchRov, la carcasa `POD_PMMA_Assem` tiene 2,58 L de material y unos 8,0 L de envolvente: unos 5,4 kg de empuje de diferencia.
- Las piezas situadas dentro de una carcasa (batería, electrónica) no deben sumar volumen.

## Decisión
- Leer el STEP con OpenCascade (`cadquery-ocp`, extra opcional `cad`): volumen y centroide exactos de cada pieza en coordenadas del ensamblaje.
- Dar el significado físico mediante un **fichero de reglas** por patrón de nombre: tipo, densidad o masa real, y volumen `geometria` o `envolvente`.
- Calcular las envolventes por **voxelización con cierre de holguras**. La unión booleana exacta no sirve porque el CAD real tiene holguras (juntas, bridas) que conectan el interior con el exterior. El error es del orden de +½ voxel × área (≈ +0,15 L en la carcasa con voxel de 1 mm).
- Detectar automáticamente los componentes cuyo centroide cae dentro de una envolvente y anular su volumen.
- Guardar en caché el resultado (clave: SHA-256 del STEP), porque leer un STEP de 95 MB tarda unos 2 minutos.

Comandos: `rovlab reglas-step` (plantilla de reglas) y `rovlab importar-step` (genera el CSV de componentes).

## Consecuencias
- Adelanta al incremento 0/1 parte del incremento 5 (geometría).
- El STEP de SolidWorks no lleva materiales: las densidades y masas reales van en las reglas, que se pueden reutilizar entre ROV con las mismas piezas (base de la futura biblioteca de componentes).
- Las masas calculadas con densidad se marcan como `estimado`. Las piezas impresas en 3D o compuestas conviene pesarlas.
