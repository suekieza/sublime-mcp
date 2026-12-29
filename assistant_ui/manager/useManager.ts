import { useEffect, useRef, useState } from "react";
import type { ManagerAPI, Profile, Settings } from "./bridge";

type ReportTab = "Diagnostics" | "Logs" | "Updates";

export function useManager(api: ManagerAPI, initial: Settings) {
  const [settings, setSettings] = useState(initial);
  const [models, setModels] = useState<Record<string, string>>({});
  const [versions, setVersions] = useState<Record<string, string>>({});
  const [local, setLocal] = useState(
    initial.profile.name === "Ollama" ? initial.profile.model || "" : "",
  );
  const [tab, setTab] = useState<ReportTab>("Diagnostics");
  const [output, setOutput] = useState({ Diagnostics: "", Logs: "", Updates: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [progress, setProgress] = useState("");
  const active = useRef(false);
  const runs = useRef(new Map<string, string[]>());

  function log(message: string) {
    const stamp = new Date().toLocaleTimeString();
    setOutput((old) => ({
      ...old,
      Logs: ("[" + stamp + "]  " + message + "\n\n" + old.Logs).slice(0, 48000),
    }));
  }

  async function run(action: string, data: object = {}, label = "Working") {
    if (active.current) return;
    active.current = true;
    setBusy(label);
    setError("");
    setProgress("");
    try {
      const result = await api.perform(action, data);
      if (result.error) {
        setError(result.error);
        log(result.error);
        return;
      }
      if (result.profile) setSettings((s) => ({ ...s, profile: result.profile! }));
      if (result.policy) setSettings((s) => ({ ...s, policy: result.policy! }));
      if (result.credentials) setSettings((s) => ({ ...s, credentials: result.credentials! }));
      if (result.versions) setVersions(result.versions);
      if (result.models) {
        const list = Object.keys(result.models);
        setModels(result.models);
        setLocal((tag) => (list.includes(tag) ? tag : list[0] || ""));
        setOutput((old) => ({
          ...old,
          Diagnostics: result.text || "",
          Updates: result.updates || old.Updates,
        }));
      }
      return result;
    } catch {
      const message = "The manager could not complete that operation. Reopen it and try again.";
      setError(message);
      log(message);
    } finally {
      setProgress("");
      setBusy("");
      active.current = false;
    }
  }
  async function inspect(updates = false, focus = true) {
    if (focus) setTab(updates ? "Updates" : "Diagnostics");
    const result = await run(
      updates ? "updates" : "diagnostics",
      {},
      updates ? "Checking updates" : "Refreshing diagnostics",
    );
    if (result) log(updates ? "Update check complete." : "Diagnostics refreshed.");
  }
  async function test(profile: Profile) {
    setTab("Logs");
    const label = [profile.name, profile.model, profile.effort, profile.url]
      .filter(Boolean)
      .join(" · ");
    const result = await run("test", { profile }, "Testing " + label);
    if (result?.text) {
      const history = [...(runs.current.get(label) || []), result.text].slice(-3);
      runs.current.set(label, history);
      log(label + "\n\n" + history.map((text, i) => "Run " + (i + 1) + "\n" + text).join("\n\n"));
    }
  }

  useEffect(() => {
    void inspect();
  }, []);
  useEffect(() => {
    if (!busy) return;
    let stopped = false;
    const timer = window.setInterval(async () => {
      try {
        const detail = await api.progress();
        if (!stopped) setProgress(detail);
      } catch {
        /* The active request handles connection errors. */
      }
    }, 350);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [busy]);
  return {
    settings,
    models,
    versions,
    local,
    setLocal,
    tab,
    setTab,
    output,
    busy,
    progress,
    error,
    setError,
    clear: () => setOutput((old) => ({ ...old, [tab]: "" })),
    log,
    run,
    inspect,
    test,
  };
}

export type ManagerState = ReturnType<typeof useManager>;
