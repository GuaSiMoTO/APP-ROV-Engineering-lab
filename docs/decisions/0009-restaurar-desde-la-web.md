# ADR 0009 — Restaurar una copia desde la web, con el servidor en marcha

- **Estado:** aceptada
- **Fecha:** 2026-12-23
- **Modifica:** [ADR 0005](0005-copias-y-migraciones-en-el-servidor.md), que solo permitía restaurar con `rovlab restaurar` y el servidor parado.

## Contexto
Con el ADR 0005, restaurar una copia exige parar el servicio, abrir una consola en el PC servidor, escribir la ruta de la copia y volver a arrancar. Lo mantiene una sola persona, que no siempre está delante de ese PC. Tampoco había forma de sacar los datos en un único fichero para guardarlos fuera o llevarlos a otro equipo: la base de datos y los adjuntos van en carpetas distintas.

## Decisión
- **Descargar.** Cualquier copia de la lista, como `.db`, y «Descargar todo» en un `.zip` con una copia de la base de datos hecha en ese momento (API `backup` de SQLite), los adjuntos que usa (por su huella, aunque solo estén ya en la carpeta de copias) y un `LEEME.txt` con cómo restaurarlo. Solo administradores.
- **Subir.** Un `.db` o el `.zip` se comprueban antes de aceptarlos: que sea SQLite, su integridad y que su esquema no sea de una versión más nueva. Queda en la carpeta de copias como `subida` (no se borra sola) y sus adjuntos pasan a `backups\attachments`, verificando cada huella. Del `.zip` solo se leen `rovlab.db` y `attachments/xx/<sha256>`: cualquier otra ruta se ignora.
- **Restaurar con el servidor en marcha.** El administrador confirma el nombre de la copia. Si hay un STEP procesándose, se rechaza. Si no:
  1. se activa el modo de mantenimiento: el resto de la API responde 503 con «Restaurando una copia…»;
  2. se cierran las conexiones de SQLAlchemy y se guarda el estado actual (`antes-de-restaurar`);
  3. se copia la copia encima de la base de datos en uso con la API `backup` de SQLite;
  4. se aplican las migraciones si la copia es de una versión anterior;
  5. se recuperan los adjuntos que falten desde `backups\attachments` y se dice cuántos siguen faltando.
- **La sesión del administrador se conserva** si su usuario existe en la copia, está activo y es administrador; si no, tiene que volver a entrar, y si la copia no tiene usuarios, empieza el alta del primer administrador.
- `rovlab restaurar` sigue igual para cuando el servidor no arranca.

## Alternativas descartadas
- **Parar y relanzar el proceso desde la web.** Depende de cómo esté instalado: servicio de WinSW, consola o pruebas. Volver a abrir el motor de la base de datos dentro del mismo proceso es más sencillo y funciona igual en todos los casos.
- **Esperar a que terminen las peticiones en curso.** Con cinco usuarios como mucho, el mantenimiento con 503 basta. Una petición que esté escribiendo justo en ese momento termina antes o después de la copia, porque SQLite la serializa.

## Consecuencias
- Restaurar lleva unos segundos y siempre se puede deshacer restaurando la copia `antes-de-restaurar`.
- Con el `.zip` se pueden llevar los datos a otro PC o guardarlos en un disco externo sin acceso a la carpeta del servidor.
- La caché de los STEP (`DATOS\cache`) no entra ni en las copias ni en el `.zip`: se regenera.
- Las pruebas de extremo a extremo arrancan su servidor con copias, para probar todo el recorrido.
