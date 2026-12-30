import { CircleCheck, FileText, RefreshCw, Terminal, Trash2 } from "lucide-react";
import type { ManagerState } from "./useManager";

const reports = [
  ["Diagnostics", Terminal],
  ["Logs", FileText],
  ["Updates", RefreshCw],
] as const;

export function ReportPanel({ state }: { state: ManagerState }) {
  const { busy, progress, tab, setTab, inspect } = state;
  const disabled = !!busy;
  const restricted = state.settings.policy === "Local only";
  const networkHint = restricted ? "Disabled by Local only mode" : undefined;
  return (
    <section className="panel monitor">
      <div className="tabs" role="tablist" aria-label="Reports">
        {reports.map(([name, Icon]) => (
          <button role="tab" aria-selected={tab === name} key={name} onClick={() => setTab(name)}>
            <Icon />
            {name}
          </button>
        ))}
      </div>
      <pre key={tab} tabIndex={0} role="tabpanel" aria-label={tab}>
        {state.output[tab] ||
          (busy
            ? progress || busy + "…"
            : tab === "Logs"
              ? "No activity yet."
              : tab === "Updates"
                ? "Check updates to compare installed agents with npm."
                : "Refresh diagnostics to inspect this installation.")}
      </pre>
      <div className="report-actions">
        <button className="primary" disabled={disabled} onClick={() => void inspect()}>
          <RefreshCw />
          Refresh Diagnostics
        </button>
        <button
          title={networkHint}
          disabled={disabled || restricted}
          onClick={() => void inspect(true)}
        >
          <CircleCheck />
          Check Updates
        </button>
        <button onClick={state.clear}>
          <Trash2 />
          Clear
        </button>
      </div>
    </section>
  );
}
