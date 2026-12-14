# ADR 0003 — Sistema de coordenadas

- **Estado:** propuesta (pendiente de confirmar con el experto)
- **Fecha:** 2026-12-14

## Contexto
La v1.1 proponía X proa, Y estribor, Z arriba. Ese sistema es **levógiro**: proa × estribor apunta hacia abajo. Usarlo con productos vectoriales (momentos) invierte los signos sin que se note. Los estándares navales usan X proa, Y estribor, Z **abajo** (FRD, SNAME). Los de robótica usan X proa, Y **babor**, Z arriba (FLU, ROS REP-103). SolidWorks usa Y arriba por defecto.

## Decisión
- Marco interno del ROV: **FLU**, es decir, X proa, Y babor y Z arriba. Es dextrógiro y "Z arriba" resulta intuitivo para quien trabaja con CAD.
- La interfaz nunca muestra ángulos con signo: usa "proa arriba/abajo" y "escora a babor/estribor".
- Cada ROV documenta su origen físico (un punto medible) y, cuando haya importación CAD, su transformación CAD → ROV.

## Consecuencias
- Hay que convertir los datos de SolidWorks (Y arriba) mediante la transformación por ROV.
- Los tests REF-06 y REF-07 fijan la convención de signos.
