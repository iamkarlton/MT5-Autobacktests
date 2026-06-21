import type { ParamRow } from "../api";

type Props = {
  param: ParamRow;
  onChange: (value: unknown) => void;
};

export default function ParamValueEditor({ param, onChange }: Props) {
  const options = param.options ?? [];
  const sourceType =
    param.source_type ??
    (options.length > 0 || param.type === "enum"
      ? "enum"
      : param.type === "bool"
        ? "bool"
        : param.type === "string"
          ? "text"
          : "numeric");

  if (sourceType === "enum" && options.length > 0) {
    return (
      <select
        value={String(param.value ?? "")}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }

  if (sourceType === "enum" || param.type === "enum") {
    return (
      <span className="muted" title="Rechargez depuis .mq5 dans Gestion EA">
        Liste — recharger .mq5
      </span>
    );
  }

  if (sourceType === "bool" || param.type === "bool") {
    const v = String(param.value ?? "false").toLowerCase();
    return (
      <select value={v === "true" || v === "1" ? "true" : "false"} onChange={(e) => onChange(e.target.value === "true")}>
        <option value="true">true</option>
        <option value="false">false</option>
      </select>
    );
  }

  if (sourceType === "text" || param.type === "string") {
    return (
      <input
        type="text"
        value={String(param.value ?? "")}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }

  return (
    <input
      type="number"
      step="any"
      value={String(param.value ?? "")}
      onChange={(e) => {
        const raw = e.target.value;
        onChange(raw === "" ? "" : Number.isNaN(Number(raw)) ? raw : Number(raw));
      }}
    />
  );
}
