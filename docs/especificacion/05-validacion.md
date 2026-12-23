# 5. Validación

## 5.1 Pruebas del motor físico

### Casos de referencia (resultados calculados a mano y revisados por el experto)

| ID | Escenario | Resultado esperado |
|---|---|---|
| REF-01 | m = 45 kg, V = 0,050 m³, ρ = 1025 | B = 502,59 N; W = 441,30 N; F_net = +61,29 N; m_eq = +6,25 kg |
| REF-02 | Flotabilidad negativa | F_net < 0 |
| REF-03 | Balance exactamente neutro | F_net = 0 ± 1e-9 |
| REF-04 | Dos masas iguales en ±X | CG en el punto medio |
| REF-05 | Carcasa estanca con CG desplazado de su CB | CB en el centro de la envolvente, CG desplazado |
| REF-06 | d = (0,01, 0, 0,05) m | pitch "proa arriba" = atan(0,2) = 11,31° |
| REF-07 | d = (0, 0,01, 0,05) m | escora a estribor = 11,31° |
| REF-08 | d_z ≤ 0 | Error crítico de inestabilidad |
| REF-09 | Masa aparente: m = 2 kg, m_ap = 0,5 kg, ρ = 1000 | V = 1,5 L |
| REF-10 | Pesada en 2 apoyos: 60 % del peso en x = 0,4 y 40 % en x = −0,2 | CG_x = 0,16 m |
| REF-11 | Inclinación: δm·δx conocidos, θ medido | d_z coincide con el valor analítico (implementada en `test_identification.py`) |
| REF-12 | Solver sobre un caso con solución analítica única | Encuentra esa solución dentro del incremento discreto |
| REF-13 | Componente `flooded` | Solo cuenta el volumen del material |
| REF-14 | Volumen introducido en mm³ en un campo de m³ | Aviso de unidad sospechosa |
| REF-15 | Caja de 0,6 × 0,3 × 0,2 m flotando con 80 mm de calado | Calado, área de flotación y GM = BM − BG exactos para la rejilla (`test_surface.py`) |
| REF-16 | La misma caja con el CG 10 mm a popa | Trimado proa arriba = atan(Δx / GM_L) |
| REF-17 | Caja con el CG alto (GM < 0 derecha) | Escora de equilibrio según la fórmula de costado recto, tan φ = √(−2·GM/BM) |
| REF-18 | Espuma de 2 L con curva (1000 m: 99 %, 3000 m: 96 %), a 2000 m en ρ = 1025 | Volumen 97,5 %; flotabilidad perdida = 1025 · 0,002 · 0,025 = 0,051 kg (`test_depth.py`) |
| REF-19 | TEOS-10: 35 PSU y 15 °C en superficie; 0 PSU y 20 °C | 1025,97 kg/m³ y 998,21 kg/m³ |

### Tests de propiedades (hypothesis)
- Trasladar todos los componentes un vector **t** desplaza CG y CB exactamente **t**, y no cambia `d`, pitch, roll ni `m_eq`.
- Duplicar `quantity` en todos los componentes no cambia CG, CB ni la actitud.
- Añadir un componente con `m = ρ·V` en la posición de CG y de CB no cambia `m_eq` ni `d`.
- Monte Carlo con σ = 0 devuelve exactamente el resultado determinista.
- Las soluciones del solver, al aplicarse, cumplen las restricciones declaradas.

### Regresión
Cada configuración real que se valide con un ensayo pasa a ser una *fixture* de regresión, con sus entradas y la salida esperada.

## 5.2 Pruebas de aplicación

- Tests de API (pytest + cliente HTTP) para el versionado:
  - una configuración `frozen` no se puede editar;
  - derivar una configuración no modifica la original;
  - un ensayo congela automáticamente la configuración;
  - el `content_hash` es estable.
- Importadores: ficheros de ejemplo (correctos, con unidades raras o incompletos) y su vista previa de avisos.
- Comparar ROV (`test_fleet.py`): con el 10inchRov provisional sale «Corregir» con +0,581 kg, 11,6° de proa arriba y 5,1° de escora, y lo que falta en orden (flota de más, cabeceo, escora, no concluyente, masa estimada, sin ensayos y preguntas); un ROV nivelado con datos medidos queda en «Medir» solo por los ensayos; con el objetivo del solver del ROV cambia el estado.
- Copias desde la web (`test_backups_web.py`): el .zip de «Descargar todo» se sube y se restaura con el servidor en marcha, quita lo creado después, recupera un adjunto perdido y se deshace con la copia «Antes de restaurar»; se rechazan ficheros que no son copias, un .zip sin base de datos y una copia de una versión más nueva; una copia de una versión anterior se migra al restaurarla; solo un administrador restaura y, mientras tanto, la API responde 503.
- Visor 3D (`test_mesh.py`): la malla de una caja es cerrada, mira hacia fuera (volumen con signo igual al de la caja), tiene la superficie exacta y cumple V − A + C = 2; las cavidades siguen huecas; el `.glb` es válido y cada forma queda centrada en el CB de su componente.
- Frontend: tests de componentes críticos (conversión de unidades en celdas) y del cálculo en el navegador para mover piezas en el 3D (`lib/statics.test.ts`), que debe dar la misma neta y la misma actitud que el motor con el 10inchRov, también con la batería desplazada, y que «Nivelar con esta pieza» deja el ROV a 0° (comprobado además con el motor: la batería del 10inchRov en (+22,3, +9,8) mm lo deja a −0,02° y −0,02°).
- De extremo a extremo (Playwright, `frontend/e2e`): el recorrido principal en Chrome sobre datos vacíos, con comprobaciones de valores (la neta del 10inchRov provisional, y −0,5 kg exactos al añadir 500 g a un componente) y sin errores en la consola. Incluye el plan de medidas y el modo taller (una pesada, la vista previa y la versión nueva con el dato medido), la hoja para imprimir, las preguntas para el técnico, mover una pieza en el 3D y guardarlo como escenario (con el CG nuevo y la nota del movimiento), nivelar con la batería y el aviso de que no llega con un límite corto, descargar todos los datos en un .zip, subirlo y restaurarlo con el servidor en marcha, comparar ROV (estado, qué falta y elegir la configuración) y la importación de un STEP desde la web con el STEP sintético de las pruebas del backend, que se genera al vuelo con OpenCascade. Hay además una [guía de prueba](../guia-de-prueba.md) para hacerlo a mano.

## 5.3 Protocolos de ensayo (acordar con el experto)

Cada protocolo es un formulario guiado en la sección Ensayos.

**P1 — Pesada en aire (masa y CG horizontal).** Se pesa el ROV completo en la configuración exacta del ensayo. Después se pesa sobre 2 o 3 apoyos (básculas) en posiciones conocidas. Se registran la báscula, su calibración y la σ.

**P2 — Pesada sumergida (volumen).** El ROV cuelga de una célula de carga, totalmente sumergido y sin aire atrapado (hay que sacudirlo e inspeccionarlo). Si flota, se usa un sumidero de masa y volumen conocidos. Se registra ρ medida (densímetro o hidrómetro) y la temperatura.

**P3 — Actitud sumergida en reposo.** Con el ROV sumergido y lo más neutro posible (se añaden pesos conocidos en posiciones conocidas y se registran como cargas), se leen pitch y roll con la **IMU del propio ROV** o con un inclinómetro, y se toman fotos y vídeo. El ensayo se repite 3 veces.

**P4 — Inclinación con masa conocida (BG).** Se desplaza una masa δm una distancia δx conocida y se mide el cambio de pitch. Se repite en ambos sentidos.

**P5 — Iteración de ajuste.** Cada cambio físico (lastre, espuma, recolocación) se registra como una **nueva configuración derivada** junto con su ensayo. Así queda el historial completo de qué se cambió y qué efecto tuvo.

## 5.4 Criterio de "modelo validado" para un ROV

Las tolerancias las fija el experto, por ejemplo: |Δm_eq| < 0,2 kg y |Δpitch| < 1° (son los valores por defecto de la página de ensayo, que se pueden cambiar). El modelo se considera validado si se cumplen en al menos dos ensayos con configuraciones distintas (por ejemplo, antes y después de un cambio de lastre). A partir de ahí, la herramienta puede predecir cambios con confianza, y esa confianza se indica en la interfaz.
