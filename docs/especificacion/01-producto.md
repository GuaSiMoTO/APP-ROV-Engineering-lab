# 1. Producto

## 1.1 Visión

Una herramienta interna que, a partir de los componentes reales de un ROV (masa, volumen, posición), **predice cómo flota y se orienta**, **explica por qué** no está equilibrado, **propone cómo corregirlo** (lastre, espuma, recolocaciones) y **contrasta la predicción con ensayos** en agua, con trazabilidad de cada dato.

## 1.2 Problema

- Los ROV se diseñan en SolidWorks y las masas y volúmenes de muchas piezas se obtienen con scripts de OpenSCAD. No hay BOM, PDM ni ERP: la información de equilibrado está dispersa.
- El equilibrado final se hace por prueba y error en el agua.
- Caso motivador: un ROV nuevo con un **problema de flotabilidad en la parte de popa**. Es un problema de trimado longitudinal: la posición de CG frente a CB en el eje X.
- Hay varios tipos de ROV, así que la herramienta debe ser genérica y no estar ajustada a un solo modelo.

## 1.3 Usuarios

| Perfil | Uso |
|---|---|
| Experto en diseño y montaje de ROV (usuario principal) | Introduce componentes, ejecuta escenarios, registra ensayos y decide los cambios. |
| Técnicos de montaje y pruebas | Registran pesadas, ensayos y cambios físicos realizados. |
| Desarrollador (1 persona) | Construye y mantiene la herramienta. |

Como máximo 5 usuarios simultáneos, todos en la red interna.

## 1.4 Preguntas que la herramienta debe responder

1. ¿El ROV flota, se hunde o es neutro? ¿Por cuántos kg equivalentes?
2. ¿Qué actitud adopta sumergido en reposo (proa arriba o abajo, escora)? ¿Por qué?
3. ¿Es estable? ¿Cuánto momento restaurador tiene (BG)?
4. ¿Qué pasa si muevo, añado o quito esta pieza? (escenarios)
5. ¿Cuánto lastre o espuma pongo y **dónde** para conseguir el objetivo? (solver)
6. El ensayo no coincide con el modelo: ¿el error está en la masa o en el volumen? ¿En proa o en popa? (identificación inversa)
7. ¿Qué dato es el más incierto y conviene medir primero? (sensibilidad)
8. ¿Qué configuración exacta se probó, qué se cambió y con qué resultado? (historial)

## 1.5 Principios (se mantienen de la v1.1)

- **SI internamente** y unidades visibles siempre. La interfaz acepta mm, g o L y los convierte de forma explícita.
- **Procedencia obligatoria** de cada masa y volumen: medido, CAD, OpenSCAD, fabricante o estimado.
- **Incertidumbre visible**: ningún resultado se muestra sin su ±.
- **Lo usado no se modifica**: una configuración referenciada por un ensayo o informe queda congelada. Para cambiarla se crea otra.
- **Motor físico puro**: un paquete Python sin dependencias de web ni de base de datos, testeable de forma aislada.
- **Explicable**: cada resultado muestra fórmula, entradas y avisos.
- **Propuestas, no órdenes**: el solver sugiere y la persona decide.

## 1.6 Lo que no es

- No es CAD ni sustituye a SolidWorks.
- No hace CFD ni FEM en esta versión (ver [ADR 0001](../decisions/0001-hidrostatica-primero.md)).
- No es un inventario ni un ERP.
- No es un simulador dinámico ni de control (6 DOF, propulsores) en esta versión.
- No usa IA para producir valores físicos.

## 1.7 Indicadores de éxito

| Indicador | Cómo se mide |
|---|---|
| Error de predicción | Diferencia entre la flotabilidad neta y el pitch/roll predichos y los medidos en el ensayo. Debe bajar con cada iteración. |
| Iteraciones en el agua | Número de pruebas de tanque hasta dejar un ROV equilibrado, comparado con el proceso actual. |
| Tiempo de diagnóstico | Desde "el ROV cabecea" hasta saber la causa y tener una propuesta de corrección. |
| Completitud de datos | % de la masa total con fuente "medido". |
| Reproducibilidad | 100 % de los resultados registrados se pueden regenerar. |
