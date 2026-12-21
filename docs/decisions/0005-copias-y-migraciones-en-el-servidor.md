# ADR 0005 — Copias de seguridad y migraciones dentro del propio servidor

- **Estado:** aceptada
- **Fecha:** 2026-12-21
- **Modifica:** el apartado 4.5 de la arquitectura (copias con el Programador de tareas y `alembic upgrade head` a mano).

## Contexto
La arquitectura preveía:
- una tarea programada de Windows para la copia diaria;
- un paso manual `alembic upgrade head` en cada actualización.

Son dos piezas más que hay que configurar y vigilar en un PC que mantiene una sola persona. Si la tarea se desconfigura o se olvida la migración, el fallo no se ve hasta que hace falta la copia o la aplicación no arranca.

## Decisión
- **Copia diaria dentro de `rovlab serve`.** Al arrancar y luego cada hora, el servidor comprueba si la última copia diaria tiene más de 24 h y, si es así, hace una nueva. Usa la API `backup` de SQLite (coherente con la base de datos en uso) y comprueba la integridad de cada copia. Retención: 30 diarias más una por mes durante 24 meses. Opcionalmente se duplica cada copia en otra carpeta (`--copia-externa`, una unidad distinta o un NAS); si esa carpeta falla, se registra el error y la copia local sigue valiendo.
- **Migraciones automáticas al arrancar.** Las migraciones de Alembic van dentro del paquete (`rovlab/db/migrations`). Si la base de datos tiene datos y le faltan migraciones, primero se hace una copia `antes-de-migrar`. La migración inicial es idempotente y adopta las bases de datos creadas antes con `create_all`.
- **Un solo servidor por carpeta de datos.** Un fichero de bloqueo (`rovlab.lock`) impide arrancar dos servidores sobre los mismos datos y restaurar con el servidor en marcha.
- **Restauración con `rovlab restaurar FICHERO --si`.** Comprueba la integridad de la copia y que no sea de una versión más nueva de la aplicación, y antes guarda el estado actual (`antes-de-restaurar`).

## Consecuencias
- Si el servidor está parado no se hacen copias, pero tampoco puede cambiar ningún dato.
- La actualización se reduce a `git pull` y `scripts\servicio\actualizar.ps1`.
- El administrador ve las copias en la web (menú de usuario → «Usuarios y copias») y recibe un aviso si la última copia diaria tiene más de dos días.
- La copia en otro equipo o NAS sigue dependiendo de que exista uno (pregunta Q6).
