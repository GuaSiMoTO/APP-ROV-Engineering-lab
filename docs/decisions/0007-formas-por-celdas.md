# ADR 0007 — Formas por celdas para la flotación en superficie

- **Estado:** aceptada
- **Fecha:** 2026-12-22
- **Modifica:** el apartado 4.6 de la arquitectura (geometría con `trimesh` y recorte de mallas).

## Contexto
Para saber cómo flota el ROV en superficie hace falta su forma. El volumen sumergido y su centro dependen de por dónde corta el agua, y el área de flotación decide la estabilidad. El roadmap preveía recortar la malla del casco por el plano de flotación.

Al medir el 10inchRov:
- Su STEP triangulado tiene **3,1 millones de triángulos**, unos 110 MB, y casi todos son detalles de focos y propulsores que no influyen.
- La triangulación de OpenCascade no tenía en cuenta la orientación de las caras, así que el volumen calculado sobre la malla salía mal (por ejemplo, 24 L en lugar de 3,5 L).
- La carcasa estanca no es una malla cerrada sino una envolvente de voxels (ADR 0004).

## Decisión
- **La forma de cada componente se guarda como celdas.** Son cubos de 4 mm por defecto (`--celda-mm`), cada uno con la fracción de su volumen que ocupa la pieza. Se obtienen así:
  - **Material:** a partir de la malla cerrada y orientada, contando las vueltas (*winding number*) a lo largo de columnas verticales en una rejilla de la mitad de tamaño. Las columnas en las que la malla no cierra se descartan.
  - **Envolvente:** agrupando los voxels de la envolvente que ya se calculaba.
- Con 4 mm, el 10inchRov tiene **361 000 celdas** y el fichero ocupa **1 MB**. Los volúmenes coinciden con los de OpenCascade con un error de entre el 1 % y el 6 %. La envolvente de la carcasa da los mismos 8,025 L.
- **Las formas van en un fichero aparte (`.rovformas`)**, que genera `rovlab importar-step` junto al CSV. Se importa en la web por nombre de componente. Cada forma se guarda una vez, por contenido, en la carpeta de adjuntos, y entra en las mismas copias de seguridad.
- **La forma solo da la distribución del volumen.** Al calcular, se escala al volumen del componente y se centra en su CB. Así los datos del componente siguen mandando: totalmente sumergido, el resultado es exactamente el del motor hidrostático, y una corrección de volumen tras un ensayo se aplica también en superficie.
- **Cada celda se trata como una lámina** de espesor igual al de la celda, perpendicular a la vertical. Así el volumen sumergido es continuo, con derivadas analíticas. El equilibrio es el mínimo de la energía potencial, que se busca con Newton desde el ROV nivelado. El hessiano da la estabilidad (GM transversal y longitudinal). En una caja alineada con la rejilla, el resultado es exacto (prueba con solución analítica).
- Los componentes sin forma cuentan como **cubos del mismo volumen** centrados en su CB, y se avisa del porcentaje de volumen que representan.

## Consecuencias
- El cálculo tarda menos de 1 s y se hace bajo demanda, en su propia tarjeta. No frena el cálculo principal, que se repite con cada edición.
- La resolución está limitada por la celda. Las piezas más finas que la celda pierden detalle, pero la escala al volumen del componente lo compensa en el balance.
- Las piezas no rotan: si se mueve un componente, su forma se traslada con su CB, pero no gira.
- Para el 3D del incremento 7 se pensó en generar mallas aparte. Al final se dibujan las propias celdas: agrupadas en bloques de 8 mm, se dibujan las caras entre un bloque ocupado y uno vacío, con los vértices compartidos. El 10inchRov sale con 124 000 triángulos y 2,2 MB (0,7 MB comprimido), con aspecto de bloques pero fiel a la forma y sin volver a leer el STEP.
- **Incremento 9:** el `.rovformas` lleva además, por componente, la malla del CAD para el visor.
  - **Cómo se genera:** OpenCascade triangula con 1 mm de flecha y 0,5 rad. Luego se juntan los vértices a menos de 1 mm (`--malla-mm`), solo dentro de cada cara del CAD. Las normales se suavizan por cara, así que las superficies curvas salen lisas y las aristas vivas.
  - **Tamaño:** el 10inchRov sale con 340 000 triángulos y 10 MB sin comprimir. Con 0,2 rad salían 2,6 M.
  - **Uso:** se guarda aparte de las celdas (`mesh_sha256`), porque solo sirve para ver; las celdas siguen siendo lo único que entra en el cálculo. Se coloca igual que la forma: el centroide de la forma en el CB del componente.
- `trimesh` no hace falta.
