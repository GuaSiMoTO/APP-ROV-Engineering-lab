# Guía de prueba

Esta guía sirve para comprobar por ti mismo que la aplicación hace lo que dice. Hay dos formas de hacerlo:

1. **A mano**, en unos 20 minutos, con el CSV del 10inchRov que hay en el repositorio. Cada paso dice qué deberías ver.
2. **Automática**, con las pruebas que recorren lo mismo en Chrome y con las pruebas del motor.

Los números de esta guía salen del CSV provisional (`data/10inchRov/10inchRov_componentes_provisional.csv`). Lleva datos **supuestos**: las masas de la estructura son estimadas, y las espumas y la batería están pendientes de confirmar con el técnico. Sirven para ver que la aplicación es coherente, no para equilibrar el ROV real.

## 1. Preparar una carpeta de prueba

Usa una carpeta de datos aparte, así no tocas `rovlab-data`. Al terminar, la borras.

```powershell
cd frontend
npm install          # instala las librerías nuevas (visor 3D, pruebas)
npm run build        # compila la web en frontend\dist
cd ..\backend
.venv\Scripts\rovlab serve --datos ..\rovlab-prueba --puerto 8081
```

Abre <http://127.0.0.1:8081>. Para terminar, pulsa Ctrl+C en la consola y borra la carpeta `rovlab-prueba`.

## 2. Recorrido a mano

| # | Qué hacer | Qué deberías ver |
|---|---|---|
| 1 | Primera vez: rellena usuario y contraseña y pulsa «Crear administrador y entrar». | La lista de ROV, vacía. |
| 2 | «Nuevo ROV», con código `10inchRov` y un nombre, y luego «Crear». | Entras en su configuración «Base», en borrador y sin componentes. |
| 3 | «Importar» y elige el CSV provisional. | Una vista previa con 25 componentes y avisos. Pulsa «Importar». |
| 4 | Arriba, en «Agua», elige **Agua dulce (20 °C)**. | Flotabilidad neta **+0,581 kg** (flota), masa **16,516 kg** y volumen **17,128 L**. Actitud: **proa arriba 11,6°** (la popa cae, que es el problema que se buscaba) y **escora a estribor 5,1°**. BG de **16,8 mm**. |
| 5 | Cambia el agua a **Agua de mar**. | La neta pasa a **+1,040 kg**: el agua salada empuja más. La actitud y el BG no cambian, porque no dependen de la densidad. |
| 6 | Vuelve al agua dulce. Haz doble clic en la masa de `POD_PMMA_Assem` (3,407), escribe `3907 g` y pulsa Intro. | La celda queda en 3,907 y la neta baja exactamente **0,5 kg**, a +0,081 kg. La aplicación entiende las unidades al escribir. |
| 7 | Pulsa una burbuja en las vistas 2D (perfil, planta o alzado). | Se selecciona la misma fila en la tabla. |
| 8 | En «Vista 3D», pulsa «Ver en 3D». | El ROV en 3D, con cubos del volumen de cada componente porque aún no hay formas (con el STEP, apartado 3, se ve el CAD). Flecha azul: el empuje en el CB; roja: el peso en el CG. Abajo, el par que hace girar al ROV. Prueba «Sumergido en reposo» (gira despacio hasta 11,6° de proa, hasta que las flechas quedan alineadas) y «Flota / pesa» (azul empuja, rojo pesa). «Cabeceo» es el mapa de calor: el POD, en azul intenso, levanta la proa y la batería, en rojo, la baja (arriba a la derecha, el máximo: 3,82 N·m por pieza). Al pulsar una pieza se selecciona en la tabla. |
| 9 | Tarjeta «Qué medir para reducir la incertidumbre». | Las bandas ±2σ y qué componentes conviene pesar primero (los marcados «Estimado» en naranja). |
| 10 | «Crear versión a partir de esta», con el nombre `Prueba lastre`. | Una configuración nueva en borrador. Quita la marca de «instalado» de una luz y pulsa «Comparar con la de origen»: verás la diferencia en cada cifra. |
| 11 | «Solver» → «Añadir punto», en x = 380, y = 0, z = −100 mm, y luego «Buscar alternativas». | Propuestas de lastre con el resultado que dejaría cada una. «Ver en 3D» la anima: el ROV inclinado como está, aparece el cubo de plomo y se endereza. «Crear escenario» la convierte en una configuración nueva. |
| 12 | Vuelve a «Base» → «Informe» → «Generar». | Avisa de que congelará la configuración. Se abre el informe imprimible. Pulsa «Comprobar que se reproduce»: «da exactamente los mismos números». |
| 13 | «Registrar ensayo» → «Crear ensayo» → «Añadir medición» → «Pesada en aire» con 16,9 kg. | «Modelo frente a medido»: el modelo da 17,016 kg ± 1,236 kg y la medida 16,900 kg. «El modelo coincide con el ensayo dentro de la incertidumbre». |
| 14 | «Biblioteca». | Los ocho materiales iniciales (PLA, R-3318, aluminio, etc.). Desde la tabla, el icono del marcador guarda un componente en el catálogo. |
| 15 | En la página del ROV. | El historial con todo lo que has hecho, quién lo hizo y cuándo. |
| 16 | Vuelve a «Base» → «Medir en taller». | El plan de medidas: **3 pesadas**, en este orden: `DelanteraMedia`, `Trasera_V3` y `POD_PMMA_Assem`. Ahora la neta es +0,081 ± 2,462 kg; «midiendo los 3 datos del plan quedaría en ± 0,221 kg y ± 10,0°». Cada tarjeta dice qué parte de la incertidumbre explica. |
| 17 | Escribe `4326` en la masa de `DelanteraMedia`. | La tarjeta se pone verde y la vista previa compara antes y después: la neta no cambia (4326 g es lo que ya tenía), pero su ± baja de 2,462 a 1,735 kg y la masa estimada, del 64 % al 39 %. Recarga la página: lo tecleado sigue ahí (se guarda en el navegador). Prueba también a escribir `4,326`: avisa de que la masa pasa de 4326 g a 4 g, «¿está bien tecleado?». |
| 18 | «Guardar como versión nueva» → «Crear versión». | Una configuración nueva en borrador, derivada de «Base», con `DelanteraMedia` como «Medido» y en sus notas cuándo, quién y con qué báscula. |
| 19 | En «Medir en taller», «Hoja para imprimir» → «Imprimir». | Dos hojas A4: el plan con huecos para apuntar, el ROV entero con lo esperado (17,016 kg en aire, −0,081 kg sumergido) y las preguntas para el técnico con líneas para contestar. |
| 20 | Arriba, «Preguntas» (con el número de abiertas). | Las 8 preguntas para el técnico (Q2 a Q9). Contesta una: pasa a «Respondida», con tu nombre y la fecha. Con «Descargar (Markdown)» salen todas con sus respuestas. Un usuario de solo consulta también puede responder. |
| 21 | En «Base», «Vista 3D» → «Mover piezas». Elige `Bateria _Simu` en la tabla y escribe 25 en «Mover X proa» y 10 en «Mover Y babor». | Una esfera naranja con flechas en el CG de la batería (no tiene forma: va dentro del POD). La comparación: proa arriba de +14,2° a **+0,7°**, escora de +5,6° a **+0,1°**, BG de 15,7 a 15,2 mm y «Nivelado». Arrastra la flecha roja: el CG y las flechas de fuerza se mueven a la vez y, al soltar, el ROV se inclina. «Guardar como escenario» crea un borrador con la nota «Movido (+25, +10, +0) mm en el visor 3D.» en la batería. |
| 22 | Vuelve a «Base» (el escenario ya tiene la batería movida), «Vista 3D» → «Mover piezas» → «¿Con qué pieza hay que mover menos?». Elige `Bateria _Simu` y pulsa «Nivelar con esta pieza». | La lista empieza por el POD y la batería. Al nivelar: «Movida (+26,2, +10,2, 0,0) mm desde su sitio: 0,0° de proa y 0,0° de escora», «Nivelado» y el ROV en la misma vertical («no gira»). Pon 10 en «Como mucho [mm]» y vuelve a pulsar: «Con ±10 mm no llega» y cuánto haría falta. |
| 23 | Menú de usuario → «Usuarios y copias» → «Descargar todo (.zip)». Después crea un ROV cualquiera, vuelve y pulsa «Subir una copia» con ese .zip. | Un .zip con `rovlab.db`, la carpeta `attachments` y `LEEME.txt`. Al subirlo: «Copia subida y comprobada… Es de esta versión de la aplicación». |
| 24 | «Restaurar esta copia», marca «Entiendo que…» y «Restaurar». | «Copia restaurada» y dónde quedó el estado anterior («Antes de restaurar»). Al volver a cargar sigues dentro, el ROV que creaste ya no está y en la lista aparece la copia «Antes de restaurar»: restaurándola vuelve el ROV. |
| 25 | En la lista de ROV, crea otro ROV sin componentes y pulsa «Comparar ROV». | El 10inchRov primero, en «Corregir», con lo que le falta: flota de más o de menos según la configuración, la popa o la proa caída, la escora, «no concluyente», la masa estimada y los ensayos, cada cosa con su enlace. El ROV nuevo, en «Sin datos». En la configuración del 10inchRov elige «Base»: +0,081 kg y «Popa caída 14,2°». |

Si un número no coincide, apúntalo con una captura: es justo lo que hay que revisar.

## 3. Con el STEP (opcional)

Para la flotación en superficie y el 3D con las formas reales hace falta el STEP y el extra `cad` del backend.

**Desde la web (lo normal):**

| Paso | Qué haces | Qué deberías ver |
|---|---|---|
| 1 | En la página del ROV, «Modelos CAD (STEP)» → «Subir STEP» y elige `10inchRov.STEP`. | La barra de subida y, después, la página del STEP «leyendo el STEP…». Tarda unos 2,5 minutos y puedes salir mientras. |
| 2 | Cuando termina. | «26 componentes · ensamblaje «10inchRov»», los ejes y la tabla de reglas vacía. En «Lo que saldría», todos «sin regla». |
| 3 | «Cargar CSV de reglas» con `data/10inchRov/10inchRov_reglas_provisional.csv`, y los ejes X proa = +Z, Y babor = +X, Z arriba = +Y. | «Listo para generar». Cada componente dice qué fila le encaja (un clic la marca en la tabla), y el POD se despliega con sus 13 piezas. El volumen sale con *: las envolventes aún no están calculadas. |
| 4 | «Añadir las que faltan». | «No hay componentes ni piezas sin regla». Prueba a borrar la fila de `Bateria _Simu`: la batería pasa a «sin regla», y al volver a pulsar se añade su fila al final. |
| 5 | «Generar componentes y formas». | La barra de progreso con lo que va haciendo. Unos 8 minutos la primera vez. Al terminar: 25 componentes (+1 excluido), 16,516 kg, 17,129 L, 24 formas y unos 277 000 triángulos, «al día». |
| 6 | «Crear configuración». | Una configuración nueva con +0,581 kg en agua dulce, 11,6° de proa arriba y 5,1° de escora, igual que el CSV provisional, ya con las formas: «Flotando en superficie» y la vista 3D con la malla del CAD funcionan sin importar nada más. |

**Desde la línea de comandos**, con el mismo resultado:

```powershell
cd backend
.venv\Scripts\rovlab importar-step C:\ruta\10inchRov.STEP --reglas ..\data\10inchRov\10inchRov_reglas_provisional.csv --ejes z,x,y -o ..\rovlab-prueba\10inchRov.csv
```

Además del CSV, genera `10inchRov.rovformas`. Importa el CSV en una configuración nueva y, después, en la tarjeta «Flotando en superficie», pulsa «Importar formas (.rovformas)».

- **Flotando en superficie:** calado, trimado, escora y lo poco que asoma del agua (en el 10inchRov, la cubierta).
- **Vista 3D:** con la malla real del CAD (lisa, como en SolidWorks), las flechas del empuje y del peso, y la postura «Flotando», con el plano del agua y la parte sumergida del casco teñida de azul (la línea de flotación). Nivelado, abajo a la izquierda, dice qué par hace girar al ROV, por ejemplo «levanta la proa 0,56 N·m». Es la popa caída explicada con fuerzas.

## 4. Pruebas automáticas

```powershell
# Motor, API y web (unos 2 minutos): lint, tipos y unas 300 pruebas
powershell -ExecutionPolicy Bypass -File scripts\check.ps1

# Recorrido en Chrome, como los pasos 1 a 25 (unos 4 minutos más). -Ver abre el informe al terminar
powershell -ExecutionPolicy Bypass -File scripts\e2e.ps1
```

- **Las pruebas del motor** (`backend/tests/unit`) comparan con soluciones conocidas a mano, los casos REF-01 a REF-19 de [05-validacion](especificacion/05-validacion.md). Por ejemplo: una caja que flota da el calado y la altura metacéntrica de los libros, y mover una masa conocida da la inclinación que predice la fórmula.
- **Las pruebas de extremo a extremo** (`frontend/e2e`) arrancan su propio servidor en el puerto 8097 con datos vacíos en una carpeta temporal. No tocan `rovlab-data` ni tu servidor del 8080. Usan el Chrome instalado. Si algo falla, dejan una captura y una traza en `frontend/test-results`.
