# ADR 0002 — Stack y despliegue en un PC Windows

- **Estado:** aceptada
- **Fecha:** 2026-12-14

## Contexto
Un desarrollador, ≤ 5 usuarios en la LAN, Windows, sin nube y cálculos de milisegundos. La v1.1 proponía Docker, PostgreSQL, MinIO, Celery, Redis y varios workers.

## Opciones consideradas
1. **Stack de la v1.1** (contenedores y servicios separados): demasiada operación para una persona, y Docker en Windows añade fricción.
2. **App de escritorio** (por ejemplo, PyInstaller): sin servidor, pero cada usuario tendría sus propios datos y no habría historial compartido.
3. **Un proceso web en un PC de la LAN** con FastAPI, SQLite y la SPA React servida como estáticos.

## Decisión
La opción 3, instalada como servicio de Windows, con SQLite en modo WAL, adjuntos en una carpeta por hash y copia de seguridad diaria programada. El stack concreto está en [04-arquitectura](../especificacion/04-arquitectura.md).

## Consecuencias
- Hay un solo proceso que vigilar, la copia de seguridad es copiar ficheros y no hacen falta permisos de Docker.
- SQLAlchemy y Alembic mantienen abierta la migración a PostgreSQL.
- Si en el futuro hay cargas pesadas (CFD), habrá que añadir un worker y una cola.
