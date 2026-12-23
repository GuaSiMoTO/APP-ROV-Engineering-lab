# 7. Preguntas abiertas

Desde el incremento 12, las preguntas Q2 a Q9 están también en la aplicación («Preguntas», en la cabecera), redactadas para el técnico, para que las conteste cuando pueda. Las respuestas se descargan en Markdown desde allí. Cuando una respuesta cambie algo de esta tabla, se actualiza aquí y se marca la pregunta como resuelta en la aplicación.

| # | Pregunta | Por qué importa | Bloquea |
|---|---|---|---|
| Q1 | ~~¿Qué genera exactamente el script de OpenSCAD?~~ **Resuelta:** se lee el STEP de SolidWorks directamente; volúmenes y centroides salen del CAD y los materiales van en un fichero de reglas ([ADR 0004](../decisions/0004-importar-step-directamente.md)). | — | — |
| Q2 | Para el ROV con problema en popa, ¿qué datos existen hoy? ¿Lista de piezas, pesos, posiciones? ¿En qué formato? | Es el primer caso real y la fixture de regresión. | Cierre del inc. 0 |
| Q3 | ¿La popa se hunde estando sumergido o flotando en superficie? ¿Cuántos grados aproximadamente? ¿Lleva el lastre y la espuma actuales? | El incremento 5 ya calcula la flotación en superficie. Con el modelo provisional del 10inchRov da 0,8° de proa arriba y 4,9° de escora a estribor flotando, frente a 11,6° y 5,1° sumergido. Hay que compararlo con lo que se ve en el agua. | Validación del inc. 5 |
| Q4 | ¿Qué medios de ensayo hay? ¿Tanque o piscina, báscula, célula de carga, densímetro? ¿La IMU del ROV da pitch y roll legibles? | Define qué protocolos P1–P5 son viables. | Inc. 3 |
| Q5 | ¿Origen y ejes en SolidWorks? ¿Los ensamblajes comparten un origen consistente? En el 10inchRov: Z_sw = proa, Y_sw = arriba, X_sw = babor (deducido; **falta confirmar el lado de babor**). | Transformación CAD → ROV y entrada de posiciones. | Inc. 1 y 5 |
| Q6 | ¿Qué PC hará de servidor? ¿Está siempre encendido? ¿Hay un NAS para las copias? | Despliegue y copias de seguridad. | Inc. 1 |
| Q7 | Tolerancias objetivo por tipo de ROV: flotabilidad neta deseada, pitch y roll admisibles, BG mínimo. Mientras tanto, el solver usa +0,05 a +0,30 kg y ±1°, y se pueden cambiar por ROV. | Criterios del solver y de la validación. | Cierre del inc. 2 |
| Q8 | ¿Qué incrementos de lastre (plomos) y de espuma usáis en taller? ¿Dónde se pueden montar (coordenadas de cada punto)? ¿Qué piezas se pueden mover y cuánto (por ejemplo, la batería)? Mientras tanto: 50 g y 0,25 L, y puntos supuestos. | Entrada del solver. | Cierre del inc. 2 |
| Q9 | ¿A qué profundidad trabaja cada ROV? ¿Tenéis la curva de compresión de la espuma R-3318 (volumen o flotabilidad frente a profundidad, de Subsea Buoyancy Foam)? ¿Y la densidad real del PLA impreso? Mientras tanto, los materiales tienen valores de tablas y ninguna curva. | Cálculo a profundidad y componentes desde materiales. | Cierre del inc. 6 |
