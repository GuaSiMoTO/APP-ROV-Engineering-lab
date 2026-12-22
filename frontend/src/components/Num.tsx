import { NumberInput } from "@mantine/core";
import { useEffect, useState } from "react";

import { parseTyped } from "../lib/units";

/**
 * Campo numérico que muestra en una unidad (mm, L…) y guarda en SI.
 *
 * Mientras se escribe se conserva el texto tal cual: Mantine entrega una cadena para
 * valores intermedios como «5,» o «0,0», y convertirla en el momento borraría la coma.
 */
export function Num(props: {
  value: number | null | undefined;
  factor: number;
  onChange: (si: number | null) => void;
  label?: string;
  w?: number;
  decimals?: number;
  min?: number;
  placeholder?: string;
  disabled?: boolean;
}) {
  const shown =
    props.value === null || props.value === undefined
      ? ""
      : Number((props.value * props.factor).toFixed(props.decimals ?? 3));
  const [text, setText] = useState<string | number>(shown);
  const [focused, setFocused] = useState(false);
  useEffect(() => {
    if (!focused) setText(shown);
  }, [shown, focused]);
  return (
    <NumberInput
      size="xs"
      label={props.label}
      w={props.w ?? 80}
      value={focused ? text : shown}
      decimalSeparator=","
      min={props.min}
      placeholder={props.placeholder}
      disabled={props.disabled}
      hideControls
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      onChange={(v) => {
        setText(v);
        const n = parseTyped(v);
        if (n === null) props.onChange(null);
        else if (Number.isFinite(n)) props.onChange(n / props.factor);
      }}
    />
  );
}
