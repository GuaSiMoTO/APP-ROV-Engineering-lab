import { ActionIcon, Tooltip } from "@mantine/core";
import { IconBookmarkPlus, IconTrash } from "@tabler/icons-react";
import type {
  CellClassParams,
  ColDef,
  ColGroupDef,
  ICellRendererParams,
  RowClassParams,
  RowClickedEvent,
  ValueFormatterParams,
  ValueGetterParams,
  ValueSetterParams,
} from "ag-grid-community";
import { themeQuartz } from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import { useEffect, useMemo, useRef } from "react";

import type { Component, ComponentPatch, Contribution, Source, Vec3 } from "../api/client";
import { SOURCE_LABEL, SOURCE_ORDER, TYPE_HELP, TYPE_LABEL, TYPE_ORDER } from "../lib/labels";
import { notifyError } from "../lib/notify";
import { curveSummary } from "./CompressionModal";
import { fmt, ParseError, parseNumber, parseQuantity, toDisplay, type Quantity } from "../lib/units";

const gridTheme = themeQuartz.withParams({
  fontSize: 13,
  headerFontSize: 12,
  rowHeight: 30,
  headerHeight: 34,
  spacing: 5,
});

export interface ComponentGridProps {
  components: Component[];
  contributions: Map<number, Contribution>;
  editable: boolean;
  selectedId: number | null;
  onSelect: (id: number | null) => void;
  onPatch: (id: number, patch: ComponentPatch) => void;
  onDelete: (component: Component) => void;
  /** Abre el editor de la curva de compresión (también para verla en una congelada). */
  onCompression?: (component: Component) => void;
  /** Guarda el componente en el catálogo (no cambia la configuración). */
  onToCatalog?: (component: Component) => void;
}

type Row = Component;
type Col = ColDef<Row>;

function parseOrNotify(text: unknown, quantity: Quantity): number | null | undefined {
  // undefined = error (no cambiar); null = vacío
  const s = text === null || text === undefined ? "" : String(text).trim();
  if (s === "") return null;
  try {
    return parseQuantity(s, quantity);
  } catch (e) {
    notifyError(e instanceof ParseError ? e.message : e, "Valor no válido");
    return undefined;
  }
}

export function ComponentGrid(props: ComponentGridProps) {
  const gridRef = useRef<AgGridReact<Row>>(null);
  const { onPatch, onDelete, onCompression, onToCatalog, contributions, editable } = props;

  const columnDefs = useMemo<(Col | ColGroupDef<Row>)[]>(() => {
    const patch = (p: ValueSetterParams<Row>, body: ComponentPatch): boolean => {
      if (p.data) onPatch(p.data.id, body);
      return false; // el valor llega con la respuesta del servidor
    };

    const quantityCol = (
      headerName: string,
      quantity: Quantity,
      decimals: number,
      get: (c: Row) => number | null | undefined,
      set: (c: Row, si: number | null) => ComponentPatch | string,
      extra: Partial<Col> = {},
    ): Col => ({
      headerName,
      cellDataType: false,
      type: "rightAligned",
      width: 92,
      valueGetter: (p: ValueGetterParams<Row>) => {
        const v = p.data ? get(p.data) : null;
        return v === null || v === undefined ? null : toDisplay(v, quantity);
      },
      valueFormatter: (p: ValueFormatterParams<Row>) =>
        p.value === null || p.value === undefined ? "" : fmt(p.value as number, decimals),
      valueSetter: (p: ValueSetterParams<Row>) => {
        if (!p.data) return false;
        const si = parseOrNotify(p.newValue, quantity);
        if (si === undefined) return false;
        const body = set(p.data, si);
        if (typeof body === "string") {
          notifyError(body, "Valor no válido");
          return false;
        }
        return patch(p, body);
      },
      cellClass: "num",
      ...extra,
    });

    const sourceCol = (
      headerName: string,
      key: "mass_source" | "volume_source" | "position_source",
      nullable: boolean,
    ): Col => ({
      headerName,
      width: 104,
      cellDataType: false,
      cellEditor: "agSelectCellEditor",
      cellEditorParams: { values: nullable ? ["", ...SOURCE_ORDER] : SOURCE_ORDER },
      valueGetter: (p) => p.data?.[key] ?? "",
      valueFormatter: (p) => (p.value ? SOURCE_LABEL[p.value as Source] : ""),
      valueSetter: (p) => patch(p, { [key]: p.newValue === "" ? null : p.newValue }),
      cellClassRules: { "cell-estimated": (p: CellClassParams<Row>) => p.value === "estimated" },
    });

    const axis = (point: "cg_m" | "cb_m", i: 0 | 1 | 2, label: string): Col =>
      quantityCol(
        label,
        "length",
        1,
        (c) => (point === "cg_m" ? c.cg_m[i] : c.cb_m?.[i]),
        (c, si) => {
          if (point === "cg_m") {
            if (si === null) return "La posición del CG no puede quedar vacía";
            const v = [...c.cg_m] as Vec3;
            v[i] = si;
            return { cg_m: v };
          }
          if (si === null) return { cb_m: null }; // vaciar → CB = CG
          const v = [...(c.cb_m ?? c.cg_m)] as Vec3;
          v[i] = si;
          return { cb_m: v };
        },
        {
          width: 78,
          ...(point === "cb_m"
            ? {
                headerTooltip: "Vacío = igual que el CG. Borra la celda para volver a ello.",
                valueFormatter: (p: ValueFormatterParams<Row>) =>
                  p.value === null || p.value === undefined ? "= CG" : fmt(p.value as number, 1),
                cellClassRules: { "cell-readonly": (p: CellClassParams<Row>) => p.value === null },
              }
            : {}),
        },
      );

    const sigma = (
      label: string,
      quantity: Quantity,
      decimals: number,
      key: "mass_sigma_kg" | "volume_sigma_m3" | "position_sigma_m",
    ): Col =>
      quantityCol(label, quantity, decimals, (c) => c[key], (_c, si) => ({ [key]: si }), {
        width: 78,
        hide: true,
      });

    const contribution = (
      headerName: string,
      get: (c: Contribution) => number,
      decimals: number,
      tooltip: string,
    ): Col => ({
      headerName,
      headerTooltip: tooltip,
      editable: false,
      width: 98,
      type: "rightAligned",
      cellDataType: false,
      valueGetter: (p) => {
        const c = p.data ? contributions.get(p.data.id) : undefined;
        return c ? get(c) : null;
      },
      valueFormatter: (p) => (p.value === null ? "" : fmt(p.value as number, decimals, { sign: true })),
      cellClass: "num cell-readonly",
      cellClassRules: {
        "cell-positive": (p: CellClassParams<Row>) => (p.value as number) > 0,
        "cell-negative": (p: CellClassParams<Row>) => (p.value as number) < 0,
      },
    });

    return [
      {
        headerName: "",
        field: "installed",
        cellDataType: "boolean",
        width: 44,
        headerTooltip: "Instalado (desmárcalo para quitarlo del cálculo sin borrarlo)",
        pinned: "left",
        valueSetter: (p) => patch(p, { installed: Boolean(p.newValue) }),
      },
      {
        headerName: "Componente",
        field: "name",
        cellDataType: "text",
        width: 210,
        pinned: "left",
        valueSetter: (p) =>
          String(p.newValue ?? "").trim() ? patch(p, { name: String(p.newValue).trim() }) : false,
      },
      {
        headerName: "Grupo",
        field: "group",
        cellDataType: "text",
        width: 110,
        valueSetter: (p) => patch(p, { group: String(p.newValue ?? "") }),
      },
      {
        headerName: "Tipo",
        field: "displacement_type",
        width: 108,
        cellDataType: false,
        cellEditor: "agSelectCellEditor",
        cellEditorParams: { values: TYPE_ORDER },
        valueFormatter: (p) => TYPE_LABEL[p.value as keyof typeof TYPE_LABEL] ?? String(p.value),
        tooltipValueGetter: (p) => TYPE_HELP[p.value as keyof typeof TYPE_HELP],
        valueSetter: (p) => patch(p, { displacement_type: p.newValue }),
      },
      {
        headerName: "Cant.",
        field: "quantity",
        width: 64,
        type: "rightAligned",
        cellDataType: false,
        valueSetter: (p) => {
          try {
            const n = parseNumber(String(p.newValue ?? ""));
            if (!Number.isInteger(n) || n < 1) throw new ParseError("La cantidad es un entero ≥ 1");
            return patch(p, { quantity: n });
          } catch (e) {
            notifyError(e instanceof Error ? e.message : e, "Valor no válido");
            return false;
          }
        },
      },
      {
        headerName: "Masa",
        children: [
          quantityCol("kg", "mass", 3, (c) => c.mass_kg, (_c, si) =>
            si === null ? "La masa no puede quedar vacía" : { mass_kg: si },
          ),
          sourceCol("Fuente", "mass_source", false),
          sigma("σ kg", "mass", 3, "mass_sigma_kg"),
        ],
      },
      {
        headerName: "Volumen",
        children: [
          quantityCol("L", "volume", 3, (c) => c.volume_m3, (_c, si) =>
            si === null ? "El volumen no puede quedar vacío (pon 0)" : { volume_m3: si },
          ),
          sourceCol("Fuente", "volume_source", false),
          sigma("σ L", "volume", 3, "volume_sigma_m3"),
        ],
      },
      {
        headerName: "CG [mm]",
        children: [axis("cg_m", 0, "x"), axis("cg_m", 1, "y"), axis("cg_m", 2, "z")],
      },
      {
        headerName: "CB [mm]",
        children: [axis("cb_m", 0, "x"), axis("cb_m", 1, "y"), axis("cb_m", 2, "z")],
      },
      {
        headerName: "Posición",
        children: [
          sourceCol("Fuente", "position_source", true),
          sigma("σ mm", "length", 1, "position_sigma_m"),
        ],
      },
      {
        headerName: "Efecto (nivelado)",
        children: [
          contribution(
            "Flot. kg",
            (c) => c.net_buoyancy_kg,
            3,
            "Flotabilidad neta del componente: ρ·V − m (positiva = empuja hacia arriba)",
          ),
          contribution(
            "Cabeceo N·m",
            (c) => c.pitch_moment_nm,
            3,
            "Momento respecto al CG con el ROV nivelado: + levanta la proa",
          ),
          contribution(
            "Escora N·m",
            (c) => c.heel_moment_nm,
            3,
            "Momento respecto al CG con el ROV nivelado: + escora a estribor",
          ),
        ],
      },
      {
        headerName: "Compresión",
        colId: "compression",
        editable: false,
        width: 150,
        headerTooltip:
          "Volumen frente a profundidad (espumas). Clic para ver o editar la curva.",
        valueGetter: (p) => (p.data?.compression?.length ? curveSummary(p.data.compression) : ""),
        onCellClicked: (p) => {
          if (p.data && onCompression) onCompression(p.data);
        },
        valueFormatter: (p) =>
          p.value ? String(p.value) : p.data?.displacement_type === "foam" ? "sin curva…" : "—",
        cellClassRules: {
          "cell-link": (p: CellClassParams<Row>) =>
            p.data?.displacement_type === "foam" || !!p.data?.compression?.length,
          "cell-estimated": (p: CellClassParams<Row>) =>
            p.data?.displacement_type === "foam" && !p.data?.compression?.length,
        },
      },
      {
        headerName: "Notas",
        field: "notes",
        cellDataType: "text",
        width: 260,
        tooltipField: "notes",
        valueSetter: (p) => patch(p, { notes: String(p.newValue ?? "") }),
      },
      {
        headerName: "",
        colId: "actions",
        width: editable && onToCatalog ? 70 : 46,
        editable: false,
        sortable: false,
        pinned: "right",
        hide: !editable && !onToCatalog,
        cellRenderer: (p: ICellRendererParams<Row>) =>
          p.data ? (
            <span style={{ display: "inline-flex", gap: 2 }}>
              {onToCatalog && (
                <Tooltip label="Guardar en el catálogo">
                  <ActionIcon
                    variant="subtle"
                    size="sm"
                    mt={3}
                    aria-label="Guardar en el catálogo"
                    onClick={(e) => {
                      e.stopPropagation();
                      if (p.data) onToCatalog(p.data);
                    }}
                  >
                    <IconBookmarkPlus size={15} />
                  </ActionIcon>
                </Tooltip>
              )}
              {editable && (
                <Tooltip label="Borrar componente">
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    size="sm"
                    mt={3}
                    aria-label="Borrar componente"
                    onClick={(e) => {
                      e.stopPropagation();
                      if (p.data) onDelete(p.data);
                    }}
                  >
                    <IconTrash size={15} />
                  </ActionIcon>
                </Tooltip>
              )}
            </span>
          ) : null,
      },
    ];
  }, [onPatch, onDelete, onCompression, onToCatalog, contributions, editable]);

  const defaultColDef = useMemo<Col>(
    () => ({
      editable,
      sortable: true,
      resizable: true,
      suppressMovable: false,
      singleClickEdit: false,
    }),
    [editable],
  );

  // Selección sincronizada con las vistas 2D
  useEffect(() => {
    const api = gridRef.current?.api;
    if (!api) return;
    if (props.selectedId === null) {
      api.deselectAll();
      return;
    }
    const node = api.getRowNode(String(props.selectedId));
    if (node && !node.isSelected()) {
      node.setSelected(true, true);
      api.ensureNodeVisible(node, "middle");
    }
  }, [props.selectedId]);

  return (
    <div style={{ height: 430, width: "100%" }}>
      <AgGridReact<Row>
        ref={gridRef}
        theme={gridTheme}
        rowData={props.components}
        columnDefs={columnDefs}
        defaultColDef={defaultColDef}
        getRowId={(p) => String(p.data.id)}
        rowSelection={{ mode: "singleRow", checkboxes: false, enableClickSelection: true }}
        onRowClicked={(e: RowClickedEvent<Row>) => props.onSelect(e.data?.id ?? null)}
        getRowClass={(p: RowClassParams<Row>) => (p.data?.installed === false ? "row-uninstalled" : "")}
        stopEditingWhenCellsLoseFocus
        tooltipShowDelay={400}
        overlayNoRowsTemplate="Sin componentes: añade uno o importa un CSV."
        enterNavigatesVertically
        enterNavigatesVerticallyAfterEdit
        undoRedoCellEditing={false}
      />
    </div>
  );
}
