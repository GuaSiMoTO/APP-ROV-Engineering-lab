# 2. Modelo físico

Este documento define lo que implementa el paquete `rovlab.physics`. Cada fórmula debe tener al menos un test de referencia (ver [05-validacion](05-validacion.md)).

## 2.1 Convenciones

- Unidades SI: kg, m, m³, N, N·m, kg/m³, rad internamente y grados en la interfaz.
- Marco del ROV **dextrógiro**: **X hacia proa, Y hacia babor, Z hacia arriba**. El origen lo fija cada ROV; por defecto, un punto de referencia físico fácil de medir. Ver [ADR 0003](../decisions/0003-sistema-de-coordenadas.md).
- Los ángulos se muestran en términos náuticos y no con signos: "proa arriba 3,2°", "escora a estribor 1,1°".
- `g = 9.80665 m/s²` por defecto, configurable.

## 2.2 Balance vertical

Para cada componente *i* con cantidad *qᵢ*, masa *mᵢ* y volumen desplazado efectivo *Vᵢ*:

```
m = Σ qᵢ·mᵢ                     masa total (kg)
V = Σ qᵢ·Vᵢ                     volumen desplazado (m³)
B = ρ·g·V                       empuje (N)
W = m·g                         peso (N)
F_net = B − W = (ρ·V − m)·g     flotabilidad neta (N)
m_eq  = ρ·V − m                 flotabilidad neta en kg equivalentes
```

`m_eq` es la cifra que usa el taller: "+0,4 kg significa que flota con 400 g de sobra". Es la unidad principal en la interfaz y N es la secundaria.

**Masa aparente en agua.** Si se pesa un componente sumergido, la báscula marca una masa aparente `mᵢ_ap` y el volumen sale directamente:

```
Vᵢ = (mᵢ − mᵢ_ap) / ρ_medición
```

Es la forma **más fiable y más fácil** de obtener el volumen de piezas reales, sobre todo carcasas, conectores y espumas. La interfaz debe ofrecerla como método de entrada de primera clase.

## 2.3 Centros

```
CG = Σ qᵢ·mᵢ·r_Gᵢ / m
CB = Σ qᵢ·Vᵢ·r_Bᵢ / V
d  = CB − CG = (d_x, d_y, d_z)        vector CG→CB en el marco del ROV
BG = |d|
```

- `r_Gᵢ` es el centro de masa del componente y `r_Bᵢ` su centro de volumen. **Pueden ser distintos**: una carcasa estanca con baterías abajo tiene el CG bajo y el CB en el centro de la envolvente. Esta es una fuente de error habitual, así que el modelo permite indicar ambos. Si solo se da uno, se usa para los dos y se genera un aviso en los tipos donde importa (`watertight`, `foam`).
- Para varias unidades de un mismo componente en posiciones distintas, cada instancia tiene su posición. `quantity > 1` solo se usa para piezas que comparten posición o con un centro conjunto conocido.

## 2.4 Actitud de reposo sumergido

Hipótesis: ROV totalmente sumergido, rígido, sin superficies libres internas (aire atrapado que se mueve, líquidos) y sin fuerzas externas. En ese caso **CB es fijo en el marco del ROV** y no hace falta recalcular la geometría para cada actitud.

El ROV queda en equilibrio cuando `d` apunta hacia arriba en el mundo:

```
pitch (proa arriba +)       θ = atan2(d_x, d_z)
roll  (escora a estribor +) φ = atan2(d_y, d_z)
```

Estas expresiones son exactas cuando solo hay descentrado en un eje. Con descentrado en X e Y a la vez, el motor calcula la rotación exacta que alinea `d` con la vertical y extrae pitch y roll de ella.

**Caso motivador:** si la popa cae, el CB está **por delante** del CG (`d_x > 0` hace que la proa suba). Hay que retrasar el CB (espuma a popa) o adelantar el CG (lastre a proa o mover masa hacia proa). Con `d_z` conocido, el descentrado necesario para un pitch medido es `d_x = d_z · tan θ`.

## 2.5 Estabilidad

Con las mismas hipótesis, el momento restaurador frente a una inclinación α desde el equilibrio es:

```
M(α) = B · BG · sin α          (N·m)
K    = B · BG                  rigidez restauradora (N·m/rad)
```

- Es estable si `d_z > 0` (CB por encima de CG). Si `d_z ≤ 0`, se lanza un **error crítico**.
- `BG_min` es un criterio que fija el experto por tipo de ROV (por ejemplo, en mm). La herramienta muestra BG, K y la curva M(α) entre 0 y 90°.

**Cuándo NO valen estas fórmulas** (el motor emite un aviso y el resultado se marca "fuera de hipótesis"):
- ROV en superficie o parcialmente sumergido. Para eso está la flotación en superficie (§2.11), que necesita la forma de los componentes.
- Aire atrapado o volúmenes parcialmente inundados con superficie libre.
- Espumas o elementos compresibles a profundidad sin curva de compresión (§2.12): se avisa y se usa su volumen en superficie.
- Tether con tensión significativa o fuerzas externas declaradas.

## 2.6 Cargas externas

Se modelan como fuerzas puntuales con punto de aplicación: tether, peso colgado en un ensayo, cabo de sujeción, etc. Entran en el balance vertical y en el equilibrio de momentos. En el MVP solo se admiten fuerzas verticales.

## 2.7 Solver de lastre y espuma

**Entrada:**
- La configuración actual.
- Una lista de **puntos de montaje candidatos**, cada uno con su tipo (lastre o espuma), posición, cantidad máxima e incremento discreto (por ejemplo, plomos de 50 g o bloques de espuma de 0,25 L).
- Los materiales: densidad del plomo (11 340 kg/m³ por defecto) y densidad aparente de la espuma.
- Opcionalmente, **componentes movibles** con su rango permitido (por ejemplo, la batería ±80 mm en X).

**Objetivo (lo fija el usuario):**
- `m_eq` en un rango (por ejemplo, +0,2 a +0,5 kg).
- |pitch| ≤ tolerancia y |roll| ≤ tolerancia.
- `d_z ≥ BG_min`.
- Minimizar la masa añadida, el número de cambios o la combinación de ambos.

**Método:** optimización continua con restricciones (SciPy SLSQP), redondeo a los incrementos discretos y una nueva verificación de la solución redondeada. Si hay pocas opciones discretas, se enumeran todas. Devuelve las **N mejores alternativas**, ordenadas y con su resultado completo, para convertirlas en escenarios. Nunca modifica la configuración de origen.

**Cómo está implementado** (`physics/ballast_solver.py`):
- **Palancas:** cada punto de montaje es una variable (kg de lastre o m³ de espuma, en múltiplos de su incremento); cada pieza movible aporta una variable por eje con rango. Una propuesta toca como mucho `max_levers` palancas (3 por defecto).
- **Evaluación rápida:** Σm, ΣV, Σm·r y ΣV·r son lineales en las variables, así que miles de combinaciones se evalúan a la vez con NumPy. Una prueba comprueba que coincide con `compute()`.
- **Búsqueda:**
  - Si las combinaciones con hasta `max_levers` palancas no pasan de 300 000, se prueban todas, lo que da el óptimo discreto exacto.
  - Si pasan, para cada subconjunto de palancas se resuelve el problema continuo con SLSQP (restricciones de flotabilidad, |dx| ≤ tan(tol)·√(dy²+dz²), |dy| ≤ tan(tol)·dz y dz ≥ BG_min) y se prueban los valores discretos vecinos.
- **Alternativas:** se guarda la mejor de cada conjunto de palancas, para que las propuestas sean distintas y no variaciones de la misma. Las que cumplen van primero, ordenadas por el criterio:
  - «masa»: la menor masa añadida;
  - «cambios»: el menor número de palancas tocadas;
  - «combinado»: cada cambio cuenta como 0,5 kg.

  Si ninguna cumple, se devuelven las menos incumplidoras, con lo que falla («cabeceo +1,03° (tolerancia ±1°)»).
- **Verificación:** cada propuesta se aplica a una copia de la configuración y se recalcula con `compute()`. Lo que se muestra es ese resultado.
- **Valores por defecto:**
  - densidades: plomo 11 340 kg/m³ y espuma 288 kg/m³ (R-3318), editables por punto;
  - incrementos: 50 g de plomo y 0,25 L de espuma;
  - objetivo: flotabilidad entre +0,05 y +0,30 kg, ±1° de cabeceo y de escora.

  Todo es provisional hasta Q7 y Q8.

**Limitaciones:**
- El solver busca el mínimo de masa o de cambios. No busca el margen: una propuesta puede quedar justo en la tolerancia. Si se quiere margen, basta con pedir una tolerancia más estrecha.
- No tiene en cuenta la incertidumbre. Conviene mirar la banda ± 2σ del escenario creado.

## 2.8 Identificación inversa a partir de ensayos

El objetivo es localizar el error del modelo con mediciones baratas:

| Ensayo | Mide | Fórmula |
|---|---|---|
| Pesada en aire | m real | lectura directa |
| Pesada en 2–3 apoyos (en aire) | CG_x, CG_y reales | `CG_x = Σ Fₖ·xₖ / Σ Fₖ` |
| Pesada sumergida (célula de carga, con sumidero conocido si flota) | V real | `V = (m − m_ap) / ρ` |
| Actitud sumergida en reposo (IMU del propio ROV o inclinómetro) | d_x/d_z, d_y/d_z | `tan θ = d_x/d_z`, `tan φ = d_y/d_z` |
| Inclinación con masa conocida δm desplazada δx | BG (d_z) | `B·d_z·sin θ = δm·g·δx·cos θ`, de donde `d_z ≈ δm·g·δx / (B·tan θ)` |

Combinando los ensayos se obtienen m, V, CG_x, CG_y, d_x, d_y, d_z medidos y, por tanto, **CB medido**. La herramienta muestra la tabla **modelo frente a medido** de cada magnitud, con su incertidumbre, y señala qué discrepancias son significativas: "el volumen es correcto, pero el CB real está 12 mm más a proa de lo que dice el modelo, así que revisa los volúmenes de la parte trasera".

Las mediciones con sumidero o cabo de sujeción se corrigen restando la contribución de ese elemento (masa y volumen conocidos).

### Implementación (incremento 3, `physics/identification.py`)

**Observaciones.** Cada medición se convierte en una o varias observaciones con su σ:

| Medición | Observación | σ |
|---|---|---|
| P1 en aire | masa | la de la báscula |
| P1 en apoyos | masa = ΣFₖ; CG_x, CG_y = ΣFₖ·xₖ / ΣFₖ | propagada de las básculas y de las posiciones de los apoyos |
| P2 sumergida | flotabilidad neta = m_sumidero − ρ·V_sumidero − lectura | célula y sumidero en cuadratura |
| P1 + P2 | volumen = (m + flotabilidad neta) / ρ (solo se muestra; no entra en el ajuste, porque repetiría datos) | propagada |
| P3 actitud | cabeceo y escora, media de las lecturas | σ² = σ_instrumento² + s²/n |
| P4 inclinación | pendiente de tan θ frente a δx por mínimos cuadrados; BG = −δm / (M·pendiente) | de la recta |

Los pesos añadidos para el ensayo (P3, P4) forman parte del estado que se compara: el modelo predice la actitud *con* ellos.

**Parámetros.** Por cada componente instalado: masa total, volumen total y desplazamiento en x, y, z (mueve a la vez su CG y su CB). Su σ a priori es la de Monte Carlo ([2.9](#29-incertidumbre-y-sensibilidad)): la propia del dato o la de la fuente. Los componentes con σ nula (medidos con precisión) apenas se mueven.

**Ajuste.** Se busca la corrección más probable (máximo a posteriori, gaussiano): minimizar Σ(residuo/σ)² de las observaciones más Σ(corrección/σ_previa)² de los parámetros. Se trabaja con u = corrección/σ_previa. El jacobiano se calcula por diferencias finitas sobre el modelo vectorizado y se itera Gauss-Newton en forma dual, u = Jᵀ(JJᵀ + I)⁻¹(r + Ju), que es barata porque hay pocas observaciones y muchos parámetros. La varianza a posteriori de cada parámetro es 1 − diag(Jᵀ(JJᵀ + I)⁻¹J), en unidades de la previa: indica cuánto ha enseñado el ensayo sobre ese dato.

**Qué se muestra.**
- Por observación: medido ± σ, modelo ± σ (lineal, con la σ de los parámetros), diferencia, z = diferencia / σ combinada (significativa si |z| > 2) y lo que predice el modelo con las correcciones.
- Las correcciones, ordenadas por |corrección/σ_previa| (las de menos de 0,1σ no se muestran). Por defecto se aplican las de 1σ o más. Si la corrección de masa es grande, se resume como «+0,4 kg centrados en x ≈ −40 mm».
- Si ninguna diferencia es significativa pero se sale de la tolerancia, el diagnóstico lo dice: con esa incertidumbre del modelo no se puede localizar el error, y hay que medir primero los componentes que más pesan en ella.

**Limitaciones.**
- El ajuste reparte la corrección entre los parámetros que la explican igual de bien (por ejemplo, dos piezas próximas). Es una pista de qué revisar, no una medición de cada pieza.
- P4 usa la masa del modelo (más la masa del ensayo y los pesos añadidos) para pasar de la pendiente a BG, aunque haya P1. El error es pequeño (BG es proporcional a 1/M) y el ajuste compara BG con el modelo de forma coherente, porque predice la misma pendiente.
- CG_z no se mide directamente. Solo P4 lo separa del CB.
- Supone linealidad cerca del modelo; con discrepancias muy grandes conviene corregir a mano lo evidente y repetir.

## 2.9 Incertidumbre y sensibilidad

- Cada masa, volumen y posición puede llevar una σ. Si no se indica, se usa una **σ por defecto según la fuente**: medido con báscula < CAD < fabricante < estimado. Las tablas por defecto son configurables.
- **Propagación:** Monte Carlo con NumPy (N = 10 000 por defecto, unos milisegundos). Se presentan `m_eq`, CG, CB, pitch, roll y BG como valor ± 2σ.
- **Sensibilidad:** se ordenan los componentes por su contribución a la varianza de `m_eq` y del pitch. La herramienta indica "lo que más reduce la incertidumbre es medir X".
- Si la banda de ±2σ de `m_eq` incluye el cero, el resultado se etiqueta como "no concluyente" y no como positivo o negativo.

**Implementación (motor 0.2.0, `physics/uncertainty.py`).** σ por defecto, por unidad de componente:

| Fuente | Masa (relativa) | Volumen (relativa) | Posición |
|---|---|---|---|
| Medido | 0,5 % | 2 % | 5 mm |
| CAD / SolidWorks | 3 % | 1 % | 2 mm |
| OpenSCAD | 3 % | 2 % | 5 mm |
| Fabricante | 5 % | 5 % | 10 mm |
| Estimado | 20 % | 20 % | 20 mm |

Las σ de masa tienen un mínimo de 1 g, y sin fuente de posición se usan 10 mm. Las σ que trae cada componente sustituyen a las de la tabla.

Hipótesis:
- Los componentes son independientes entre sí. Las unidades de un mismo componente (cantidad > 1) varían juntas.
- Un error de posición mueve a la vez el CG y el CB del componente.
- ρ, g y las cargas externas se toman como exactas.
- La semilla es fija, de modo que el mismo cálculo da siempre las mismas bandas.

La sensibilidad se obtiene por regresión lineal de cada resultado sobre las perturbaciones muestreadas: la parte de la varianza que explica cada variable es (β·σ)².

**Pendiente:** revisar la tabla con el técnico. En el 10inchRov provisional, las masas de PLA, marcadas como estimadas, dan ± 2,4 kg de flotabilidad, así que pesar DelanteraMedia y Trasera_V3 es lo primero.

## 2.10 Densidad del agua

ρ se elige entre preajustes editables (agua dulce de tanque o agua de mar) o se indica medida. Desde el incremento 6 también se calcula con **TEOS-10** (`physics/water.py`, librería oficial GSW-Python), a partir de lo que se mide:

- salinidad práctica del conductímetro (PSU; 0 en agua dulce), temperatura in situ y profundidad;
- con la latitud y la longitud se pasa a salinidad absoluta y a presión; sin ellas se supone una posición atlántica (cambia centésimas de kg/m³);
- el resultado indica el método y la versión de GSW. Por ejemplo, 35 PSU y 15 °C en superficie dan 1025,97 kg/m³, y 20 °C en agua dulce, 998,21 kg/m³.

Está en la web (botón «TEOS-10» junto al agua) y en `rovlab agua --salinidad 35 --temperatura 15`.

## 2.11 Flotación en superficie

Implementada en el incremento 5 (`physics/surface.py`, [ADR 0007](../decisions/0007-formas-por-celdas.md)). Calcula cómo queda el ROV flotando cuando tiene flotabilidad positiva: calado, trimado, escora y estabilidad.

**Forma.** Cada componente tiene, si se ha importado, una forma: celdas con el volumen que representan, en el marco del ROV. Al calcular:
- la forma se escala al volumen del componente (`cantidad × V`) y se traslada a su CB, de modo que totalmente sumergido da exactamente el resultado de §2.2–2.4;
- los componentes sin forma cuentan como un cubo del mismo volumen centrado en su CB, y se avisa de qué parte del volumen representan;
- una celda de lado `h` se trata como una lámina de espesor `h` perpendicular a la vertical: su fracción sumergida pasa linealmente de 1 a 0 cuando su centro cruza la superficie (`f = clamp(½ − s/h, 0, 1)`, con `s` la altura del centro sobre el agua). Así el volumen sumergido y sus momentos son continuos y tienen derivadas analíticas.

**Equilibrio.** Con `n = (sen θ, cos θ sen φ, cos θ cos φ)` la vertical en el marco del ROV (θ proa arriba y φ escora a estribor, la misma convención que en §2.4) y `c` la altura de la superficie en ese marco, la altura de un punto `x` sobre el agua es `z = n·x − c`. El equilibrio es el mínimo de la energía potencial:

```
E(c, θ, φ) = W·z_G − ρ·g·∫_sumergido z dV − Σ F_k·z_k
```

- `∂E/∂c = 0` es el balance vertical, `ρ·g·V_sumergido = W − ΣF_k`.
- `∂E/∂θ = ∂E/∂φ = 0` alinea en vertical el centro del volumen sumergido con el CG, contando las cargas externas.
- El hessiano incluye el área de flotación (`∂²E/∂c² = ρ·g·A_f`) y la rigidez en cabeceo y escora con el desplazamiento constante (complemento de Schur). De ella salen `GM = K / (ρ·g·V_sumergido)`, transversal y longitudinal.

Se resuelve con Newton amortiguado desde el ROV nivelado, como si se soltara derecho en el agua. Si esa posición es inestable (GM < 0), se empuja en la dirección en que cae y se sigue hasta la posición estable más cercana. Se avisa de ello y de los ángulos de más de 30°.

**Resultados.** Trimado y escora flotando, volumen fuera del agua (total y por componente), punto más alto sobre el agua y más bajo, área de flotación, GM transversal y longitudinal, estabilidad y siluetas de perfil y desde popa con la línea de agua. Si la flotabilidad neta no es positiva, el ROV no flota y no hay posición en superficie.

**Hipótesis.** Agua quieta, sin olas ni viento. Cuerpo rígido sin superficies libres internas: el agua de los volúmenes inundados que quedan fuera se ha escurrido, porque solo cuenta su material. Las piezas no giran al moverlas, solo se trasladan con su CB. La precisión la limita la celda (4 mm por defecto).

## 2.12 Cálculo a profundidad

Implementado en el incremento 6 (`physics/depth.py`). Las espumas sintácticas (y, en menor medida, las carcasas) pierden volumen con la presión, y con él flotabilidad.

- Cada componente puede tener una **curva de compresión**: puntos (profundidad en m, volumen a esa profundidad / volumen en superficie). Si no empieza en 0 m, se supone (0 m, 100 %). Entre puntos se interpola linealmente.
- Más allá del último punto se extrapola con la pendiente del último tramo y se avisa (`compression_extrapolated`): el fabricante no ha dado datos a esa profundidad.
- La compresión se supone uniforme: cambia el volumen y no se mueve el centro de volumen. La σ del volumen se escala igual que el volumen; la incertidumbre de la propia curva no se modela.
- A una profundidad `z`, el motor calcula con `V_i(z) = V_i · r_i(z)` y el resto igual (§2.2 a 2.5). Se informa del volumen perdido (`at_depth`) y de las espumas sin curva (`foam_without_curve`).
- Se puede calcular a profundidad el resultado, el Monte Carlo, el comparador, el solver de lastre (que equilibra con las espumas comprimidas) y el informe de configuración, que guarda la profundidad. La flotación en superficie (§2.11) se calcula siempre sin compresión.
- La curva se guarda en el componente, en el material (para los componentes que se creen con él) y en el catálogo, y en el CSV va en la columna `compresion` («1000:0,99; 3000:0,96»).
- Cada ROV puede tener su **profundidad de trabajo**, que la web propone con un botón.

Para el agua a profundidad, la densidad in situ de TEOS-10 (§2.10) ya incluye la compresión del agua.

## 2.13 Fuera de alcance del motor en esta versión

Dinámica, propulsores, arrastre (CFD), estructura (FEM), olas, compresión no uniforme y dependencia de la compresión con la temperatura o el tiempo (fluencia de la espuma).
