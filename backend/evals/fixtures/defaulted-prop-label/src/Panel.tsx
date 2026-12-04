import { Spinner } from "./Spinner";

export function Panel({
  children,
  heading,
  label = "Loading",
}: {
  children: React.ReactNode;
  heading?: string;
  label?: string;
}) {
  return (
    <output aria-label={label}>
      {heading ? <h2>{heading}</h2> : null}
      <div className="panel__body">{children}</div>
    </output>
  );
}

export function LoadingPanel() {
  return (
    <Panel>
      <Spinner size="xl" />
    </Panel>
  );
}
