# rovlab (backend)

Motor hidrostático, importadores y CLI de ROV Engineering Lab. Las instrucciones de instalación y uso están en el [README principal](../README.md).

- `src/rovlab/physics/`: motor físico puro (sin dependencias del resto del proyecto).
- `src/rovlab/domain/`: reglas de dominio (avisos de calidad de datos).
- `src/rovlab/importers/`: CSV/Excel y plantilla.
- `src/rovlab/cli.py`: comando `rovlab`.
- `tests/physics_reference/`: casos de referencia REF-xx de `docs/especificacion/05-validacion.md`.
- `examples/`: configuraciones ficticias para probar.
