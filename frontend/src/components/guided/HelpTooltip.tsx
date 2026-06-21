import { GLOSSARY } from "../../copy/glossary";

type Props = {
  term: keyof typeof GLOSSARY | string;
  label?: string;
};

export default function HelpTooltip({ term, label }: Props) {
  const text = GLOSSARY[term] ?? term;
  return (
    <span className="help-tooltip" title={text}>
      {label ?? "?"}
    </span>
  );
}
