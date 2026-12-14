# ADR 0001 — Hidrostática primero, CFD aplazado

- **Estado:** aceptada
- **Fecha:** 2026-12-14

## Contexto
La especificación v1.1 situaba la simulación CFD con OpenFOAM como primera prioridad. Sin embargo:
- el problema real es de equilibrado (flotabilidad y trimado en popa) de ROV ya construidos, y eso es hidrostática;
- el desarrollo lo hace una sola persona con perfil de software, sin especialista en CFD;
- la infraestructura es Windows y sin nube, mientras que OpenFOAM requiere Linux o WSL2.

## Decisión
Empezar por un motor hidrostático y una herramienta de equilibrado (incrementos 0–4). CFD y FEM quedan aplazados hasta que se cumplan las condiciones del [roadmap](../especificacion/06-roadmap.md#aplazado-cfd--fem--dinámica).

## Consecuencias
- Se aporta valor en semanas y sobre el problema real.
- La base de datos (configuraciones, fuentes, versionado) se valida con un caso simple.
- No hay pipeline CFD. Si llega a necesitarse, se diseñará como un worker separado en Linux.
