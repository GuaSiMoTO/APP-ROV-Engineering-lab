# ROV Engineering Lab — Documentación

Especificación **v1.2** (14/12/2026). Sustituye a la v1.1 (`data/ROV_Engineering_Lab_Especificacion_v1_1.docx`), que se conserva como referencia histórica.

## Qué cambia respecto a la v1.1

| Tema | v1.1 | v1.2 |
|---|---|---|
| Primer incremento | Simulación CFD (OpenFOAM) | **Equilibrado hidrostático** (MVP) |
| Propósito | Plataforma de ingeniería completa | Herramienta interna para **equilibrar y terminar de ajustar ROV ya construidos** |
| Equipo | No definido | 1 desarrollador de software + experto en diseño/montaje de ROV |
| Infraestructura | Linux + Docker + Postgres + MinIO + Celery/Redis | **Un PC Windows en la LAN**, un solo proceso, SQLite |
| Usuarios | RBAC empresarial | ≤ 5 usuarios, cuentas locales |
| Estabilidad | Recalcular geometría por actitud | Fórmulas cerradas para ROV sumergido; geometría solo en casos especiales |
| Coordenadas | X proa, Y estribor, Z arriba (**levógiro: error**) | X proa, Y babor, Z arriba (dextrógiro), ángulos en lenguaje náutico |
| Ensayos | Validación posterior | **Identificación inversa**: los ensayos localizan el error (masa/volumen, proa/popa) |
| Lastre | "Optimizador" genérico | **Solver de lastre/espuma** con posiciones de montaje permitidas |
| CFD / FEM | ALTA | Aplazado; se reabre con condiciones explícitas (ver roadmap) |

## Índice

### Especificación
1. [Producto](especificacion/01-producto.md): problema, usuarios, alcance y lo que no es.
2. [Modelo físico](especificacion/02-modelo-fisico.md): hidrostática, trimado, estabilidad, solver de lastre, identificación inversa e incertidumbre.
3. [Datos](especificacion/03-datos.md): entidades, tipos de desplazamiento, versionado e importación.
4. [Arquitectura](especificacion/04-arquitectura.md): stack, estructura del repo y despliegue en Windows.
5. [Validación](especificacion/05-validacion.md): pruebas de software y protocolos de ensayo.
6. [Roadmap](especificacion/06-roadmap.md): incrementos y criterios de cierre.
7. [Preguntas abiertas](especificacion/07-preguntas-abiertas.md)

### Decisiones (ADR)
- [0001 — Hidrostática primero, CFD aplazado](decisions/0001-hidrostatica-primero.md)
- [0002 — Stack y despliegue en un PC Windows](decisions/0002-stack-y-despliegue.md)
- [0003 — Sistema de coordenadas](decisions/0003-sistema-de-coordenadas.md)
- [0004 — Leer el STEP directamente (sin IA ni OpenSCAD)](decisions/0004-importar-step-directamente.md)
- [0005 — Copias de seguridad y migraciones dentro del propio servidor](decisions/0005-copias-y-migraciones-en-el-servidor.md)
- [0006 — Informes autocontenidos que se recalculan para comprobarlos](decisions/0006-informes-autocontenidos.md)
- [0007 — Formas por celdas para la flotación en superficie](decisions/0007-formas-por-celdas.md)
- [0008 — Importar el STEP desde la web, en un proceso aparte](decisions/0008-step-desde-la-web.md)
- [0009 — Restaurar una copia desde la web, con el servidor en marcha](decisions/0009-restaurar-desde-la-web.md)
