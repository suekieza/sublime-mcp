import { useState, useRef, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  Bot,
  Box,
  Check,
  CircleHelp,
  CodeXml,
  Download,
  EllipsisVertical,
  House,
  Info,
  Layers,
  LoaderCircle,
  Play,
  RefreshCw,
  Settings as Gear,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react";
import { route, type ManagerAPI, type Settings } from "./bridge";
import { Dialog, Feather, ModelInput, Select } from "./Controls";
import { useManager } from "./useManager";
import { Credentials } from "./Credentials";
import { ReportPanel } from "./ReportPanel";

const nav = [
  ["Overview", House],
  ["Models", Box],
  ["Providers", Layers],
  ["Agents", Bot],
  ["Diagnostics", Activity],
  ["Settings", Gear],
] as const;
const tabs = [
  ["Configure", SlidersHorizontal],
  ["Agents", Bot],
  ["Privacy", ShieldCheck],
  ["Install / Remove", Box],
] as const;
type Page = (typeof nav)[number][0];
type Panel = (typeof tabs)[number][0];
type Popup =
  | "Download Model"
  | "Privacy modes"
  | "About Assistant Manager"
  | "Confirm operation"
  | "Test Model";
const descriptions: Record<string, string> = {
  "Cloud allowed":
    "Send requests to your chosen provider. The assistant checks for common secrets first.",
  "Ask before sharing": "Review the outgoing context before each inference request.",
  "Local only":
    "Use installed local Ollama models. Cloud requests, downloads and npm changes are disabled.",
};
const defaults: Record<Page, Panel> = {
  Overview: "Configure",
  Models: "Configure",
  Providers: "Configure",
  Agents: "Agents",
  Diagnostics: "Configure",
  Settings: "Privacy",
};

function Manager({ api, initial }: { api: ManagerAPI; initial: Settings }) {
  const state = useManager(api, initial);
  const { settings, models, versions, local, setLocal, busy, progress, run, setTab, inspect, log } =
    state;
  const [page, setPage] = useState<Page>("Overview");
  const [panel, setPanel] = useState<Panel>("Configure");
  const [draft, setDraft] = useState(initial.profile);
  const [agent, setAgent] = useState(
    initial.profile.name in initial.agents ? initial.profile.name : Object.keys(initial.agents)[0],
  );
  const [policy, setPolicy] = useState(settings.policy);
  const [catalog, setCatalog] = useState<string[]>([]);
  const [modal, setModal] = useState<Popup>();
  const [operation, setOperation] = useState("");
  const [tag, setTag] = useState("");
  const [toast, setToast] = useState("");
  const toastTimer = useRef(0);
  const menu = useRef<HTMLDetailsElement>(null);
  const disabled = !!busy;
  const restricted = settings.policy === "Local only";
  const cli = draft.name in settings.agents;
  const ollama = draft.name === "Ollama";
  const compatible = draft.name === "Compatible";
  const destinations = [...settings.direct, ...Object.keys(settings.agents)];
  const dirty = (["name", "model", "effort", "url", "auth"] as const).some(
    (k) => (draft[k] || "") !== (settings.profile[k] || ""),
  );
  const where = route(draft, settings.agents);
  const tags = Object.keys(models);
  const selectedTab = page === "Diagnostics";
  const overview = page === "Overview" && panel === "Configure";
  const showProvider =
    panel === "Configure" && (page === "Providers" || dirty || !destinations.includes(draft.name));

  function notice(text: string) {
    log(text);
    setToast(text);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(""), 3500);
  }
  function navigate(name: Page) {
    setPage(name);
    setPanel(defaults[name]);
    if (name === "Diagnostics") setTab("Diagnostics");
    if (menu.current) menu.current.open = false;
  }
  function changePanel(name: Panel) {
    setPanel(name);
    if (page === "Models" || page === "Providers" || page === "Settings" || page === "Agents")
      setPage("Overview");
  }
  function showModal(name: Popup) {
    if (menu.current) menu.current.open = false;
    setModal(name);
  }
  function changeProvider(name: string) {
    setCatalog([]);
    setDraft(
      name === settings.profile.name
        ? settings.profile
        : { name, model: name === "Ollama" ? local : "" },
    );
    if (name in settings.agents) setAgent(name);
    setPage("Providers");
    setPanel("Configure");
  }
  function setModel(model: string) {
    setDraft({ ...draft, model });
    if (ollama && tags.includes(model)) setLocal(model);
    if (panel !== "Configure" || page === "Models") {
      setPanel("Configure");
      setPage("Providers");
    }
  }
  async function save() {
    const result = await run("save", { profile: draft }, "Saving provider");
    if (result?.profile) {
      setDraft(result.profile);
      notice("Provider saved. Close Manager to use it in a new chat.");
      navigate("Overview");
    }
  }
  async function discover() {
    if (ollama) {
      await inspect(false, false);
      return;
    }
    const result = await run("catalog", { profile: draft }, "Discovering models");
    if (result?.catalog) {
      setCatalog(result.catalog);
      notice(
        result.catalog.length
          ? "Open Model to choose from " + result.catalog.length + " models."
          : "No models found. Enter a model ID.",
      );
    }
  }
  async function applyPrivacy() {
    if (await run("privacy", { mode: policy }, "Saving privacy"))
      notice("Privacy updated for Sublime Text and Merge.");
  }
  async function execute(action: "download" | "maintain") {
    setModal(undefined);
    setTab("Logs");
    const data =
      action === "download"
        ? { model: tag.trim() }
        : { name: agent, operation: operation.toLowerCase() };
    const result = await run(
      action,
      { ...data, confirmed: true },
      action === "download" ? "Downloading " + tag : operation + " · " + agent,
    );
    if (result) {
      log(action === "download" ? "Downloaded " + tag : operation + " · " + agent + " finished.");
      await inspect(false, false);
    }
  }
  function testSelected() {
    if (ollama && where === "Local") void state.test(draft);
    else showModal("Test Model");
  }
  const networkHint = restricted ? "Disabled by Local only mode" : undefined;

  const localCard = (
    <section className="card">
      <h2>
        <Box />
        Model
      </h2>
      <div className="fields">
        <span>Local model</span>
        <Select
          label="Local model"
          options={tags}
          value={local}
          placeholder={tags.length ? undefined : "No models installed"}
          disabled={disabled || !tags.length}
          onChange={setLocal}
        />
        <button
          disabled={disabled || !local}
          onClick={() => void state.test({ name: "Ollama", model: local })}
        >
          <Play />
          Test local model
        </button>
      </div>
    </section>
  );

  const privacyCard = (
    <section className="card">
      <h2>
        <ShieldCheck />
        Privacy
      </h2>
      <div className="fields privacy">
        <span>Privacy mode</span>
        <Select
          label="Privacy mode"
          value={policy}
          options={settings.modes}
          disabled={disabled}
          onChange={setPolicy}
        />
        <button
          className="bare"
          aria-label="Privacy modes"
          onClick={() => showModal("Privacy modes")}
        >
          <Info />
        </button>
        <button onClick={() => void applyPrivacy()} disabled={disabled}>
          <ShieldCheck />
          Apply privacy
        </button>
      </div>
      {panel === "Privacy" && <p>{descriptions[policy]}</p>}
    </section>
  );

  const integrationCard = (
    <section className="card">
      <h2>
        <CodeXml />
        Integrations ({agent})
      </h2>
      <div className="integration">
        <Select
          label="Integration"
          options={Object.keys(settings.agents)}
          disabled={disabled}
          value={agent}
          onChange={setAgent}
        />
        {(
          [
            ["Install", Download],
            ["Update", RefreshCw],
            ["Uninstall", Trash2],
          ] as const
        ).map(([label, Icon]) => (
          <button
            key={label}
            title={networkHint}
            disabled={disabled || restricted}
            onClick={() => {
              setOperation(label);
              showModal("Confirm operation");
            }}
          >
            <Icon />
            {label}
          </button>
        ))}
      </div>
      {panel === "Install / Remove" && (
        <p>
          Global npm package · {settings.agents[agent]}
          <br />
          {versions[agent]}
        </p>
      )}
    </section>
  );

  const keysCard = <Credentials state={state} notice={notice} />;

  const providerCard = (
    <section className="card expanded">
      <h2>
        <Layers />
        Provider settings
      </h2>
      {compatible && (
        <>
          <label>
            Base URL
            <input
              placeholder="https://server.example/v1"
              value={draft.url || ""}
              onChange={(e) => setDraft({ ...draft, url: e.target.value })}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={!!draft.auth}
              onChange={(e) => setDraft({ ...draft, auth: e.target.checked })}
            />
            Use SUBLIME_ASSISTANT_API_KEY
          </label>
        </>
      )}
      {cli && draft.name !== "OpenCode" && (
        <div className="fields">
          <span>Effort</span>
          <Select
            label="Effort"
            onChange={(effort) => setDraft({ ...draft, effort })}
            value={draft.effort || ""}
            placeholder="CLI default"
            options={settings.efforts}
          />
        </div>
      )}
      <p>
        Choose the provider and model above. Saving changes the default for Text and Merge and
        starts a new chat when you return.
      </p>
      <div className="buttons">
        {!cli && (
          <button disabled={disabled || (restricted && !ollama)} onClick={() => void discover()}>
            <RefreshCw />
            Discover models
          </button>
        )}
        {dirty && (
          <button
            disabled={disabled}
            onClick={() => {
              setDraft(settings.profile);
              setCatalog([]);
              navigate("Overview");
            }}
          >
            Cancel
          </button>
        )}
        <button
          className="primary"
          onClick={() => void save()}
          disabled={disabled || !destinations.includes(draft.name)}
        >
          <Check />
          Save provider
        </button>
      </div>
    </section>
  );

  const agentCard = (
    <section className="card expanded">
      <h2>
        <Bot />
        Agents
      </h2>
      <p>Choose a command-line agent to configure its model and reasoning effort.</p>
      {Object.keys(settings.agents).map((name) => (
        <div className="list-row" key={name}>
          <strong>{name}</strong>
          <span>{versions[name] || "Checking…"}</span>
          <button disabled={disabled} onClick={() => changeProvider(name)}>
            Configure
          </button>
        </div>
      ))}
    </section>
  );

  let cards: ReactNode;
  if (panel === "Privacy")
    cards = (
      <>
        {privacyCard}
        {keysCard}
      </>
    );
  else if (panel === "Agents")
    cards = (
      <>
        {agentCard}
        {integrationCard}
      </>
    );
  else if (panel === "Install / Remove")
    cards = (
      <>
        {integrationCard}
        <section className="card expanded">
          <h2>
            <CircleHelp />
            Managing agents
          </h2>
          <p>
            Install, update and remove global npm packages here. For standalone installations use
            the original installer. Restart Sublime if your PATH changes.
          </p>
          {restricted && <p>{networkHint}</p>}
        </section>
      </>
    );
  else if (page === "Models")
    cards = (
      <>
        {localCard}
        <section className="card expanded">
          <h2>
            <Box />
            Installed models
          </h2>
          {tags.length === 0 && (
            <p>
              No local models detected. Start Ollama and refresh diagnostics, or download a model.
            </p>
          )}
          {tags.map((name) => (
            <div key={name} className="list-row">
              <strong>{name}</strong>
              <span>{models[name]}</span>
              <button
                disabled={disabled}
                onClick={() => {
                  setDraft({ name: "Ollama", model: name });
                  setLocal(name);
                  navigate("Providers");
                }}
              >
                Use model
              </button>
            </div>
          ))}
        </section>
      </>
    );
  else if (showProvider)
    cards = (
      <>
        {providerCard}
        {keysCard}
      </>
    );
  else
    cards = (
      <>
        {localCard}
        {privacyCard}
        {integrationCard}
        {keysCard}
      </>
    );

  return (
    <div className="shell">
      <aside>
        <nav aria-label="Main">
          {nav.map(([label, Icon]) => (
            <button
              key={label}
              aria-current={page === label ? "page" : undefined}
              onClick={() => navigate(label)}
            >
              <Icon />
              {label}
            </button>
          ))}
        </nav>
        <div
          className={"status" + (busy ? " busy" : "")}
          role="status"
          title={progress || busy || "Ready"}
        >
          {busy ? <LoaderCircle className="spinner" /> : <i />}
          <span>{progress || busy || "Ready"}</span>
        </div>
      </aside>
      <main>
        <header className="masthead">
          <Feather />
          <div>
            <h1>Assistant Manager</h1>
            <p>Manage local AI models, providers and agents</p>
          </div>
          <div className="head-actions">
            <button
              onClick={() => showModal("Download Model")}
              disabled={disabled || restricted}
              title={networkHint}
            >
              <Download />
              Download Model
            </button>
            <button
              onClick={testSelected}
              disabled={disabled || !destinations.includes(draft.name) || (restricted && !ollama)}
            >
              <Play />
              Test Model
            </button>
            <details
              ref={menu}
              onBlur={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget as Node))
                  e.currentTarget.open = false;
              }}
              onKeyDown={(e) => {
                if (e.key === "Escape") e.currentTarget.open = false;
              }}
            >
              <summary aria-label="More options" role="button">
                <EllipsisVertical />
              </summary>
              <div className="popup">
                <button onClick={() => navigate("Providers")}>Configure provider</button>
                <button onClick={() => showModal("Privacy modes")}>Privacy modes</button>
                <button onClick={() => showModal("About Assistant Manager")}>About</button>
              </div>
            </details>
          </div>
        </header>
        <div className={"dashboard" + (selectedTab ? " wide" : "")}>
          <ReportPanel state={state} />
          {!selectedTab && (
            <section className="panel setup">
              <div className="destination">
                <span>Provider</span>
                <Select
                  provider
                  label="Provider"
                  value={destinations.includes(draft.name) ? draft.name : ""}
                  placeholder={destinations.includes(draft.name) ? undefined : "Select"}
                  options={destinations}
                  disabled={disabled}
                  onChange={changeProvider}
                />
                <span>Model</span>
                <ModelInput
                  label="Model"
                  value={draft.model || ""}
                  options={ollama ? tags : catalog}
                  placeholder={
                    draft.name === "OpenCode"
                      ? "provider/model"
                      : cli
                        ? "CLI default"
                        : "Enter model ID"
                  }
                  disabled={disabled}
                  onChange={setModel}
                />
                <span className={"badge " + where.toLowerCase()}>
                  <i />
                  {where}
                </span>
              </div>
              <div className="tabs" role="tablist" aria-label="Configuration">
                {tabs.map(([name, Icon]) => (
                  <button
                    key={name}
                    role="tab"
                    aria-selected={panel === name}
                    onClick={() => changePanel(name)}
                  >
                    <Icon />
                    {name}
                  </button>
                ))}
              </div>
              <div
                key={page + panel}
                className={"cards" + (overview && !showProvider ? " overview" : "")}
              >
                {cards}
              </div>
            </section>
          )}
        </div>
        <footer>
          {busy && <span>{progress || busy + "…"}</span>}
          {!busy && dirty && (
            <button className="unsaved" onClick={() => navigate("Providers")}>
              Review unsaved provider
            </button>
          )}
          <button className="bare" onClick={() => showModal("About Assistant Manager")}>
            Assistant Manager <Info />
          </button>
        </footer>
      </main>
      {(state.error || toast) && (
        <div role="alert" className={"toast" + (state.error ? " error" : "")}>
          {state.error || toast}
          <button
            aria-label="Dismiss"
            className="bare"
            onClick={() => {
              state.setError("");
              setToast("");
            }}
          >
            <X />
          </button>
        </div>
      )}
      {modal && (
        <Dialog title={modal} close={() => setModal(undefined)}>
          {modal === "About Assistant Manager" && (
            <>
              <p>
                Manage the AI provider shared by Sublime Text and Sublime Merge. Diagnostics use
                local checks. Update checks contact the public npm registry.
              </p>
              <p>
                Close this window to return to the assistant. Logs are kept only for this session.
              </p>
            </>
          )}
          {modal === "Privacy modes" &&
            settings.modes.map((mode) => (
              <p key={mode}>
                <strong>{mode}</strong>
                <br />
                {descriptions[mode]}
              </p>
            ))}
          {modal === "Download Model" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void execute("download");
              }}
            >
              <label>
                Ollama model name and tag
                <input
                  required
                  autoFocus
                  placeholder="qwen3:4b"
                  value={tag}
                  onChange={(e) => setTag(e.target.value)}
                />
              </label>
              <p>
                This downloads the selected model through Ollama. Models can require several GB of
                disk space.
              </p>
              <button className="primary" disabled={!tag.trim() || disabled || restricted}>
                <Download />
                Download
              </button>
            </form>
          )}
          {modal === "Confirm operation" && (
            <>
              <p>
                {operation} <strong>{agent}</strong> globally with npm?
              </p>
              <code>{settings.agents[agent]}</code>
              <p>This affects other applications. Packages can run installation scripts.</p>
              <button className="primary" onClick={() => void execute("maintain")}>
                {operation} {agent}
              </button>
            </>
          )}
          {modal === "Test Model" && (
            <>
              <p>
                Send synthetic test prompts to{" "}
                <strong>
                  {draft.name} · {draft.model || "CLI default"}
                </strong>
                ? Your provider may charge for these requests. Your saved provider stays unchanged.
              </p>
              <button
                className="primary"
                onClick={() => {
                  setModal(undefined);
                  void state.test(draft);
                }}
              >
                <Play />
                Run test
              </button>
            </>
          )}
        </Dialog>
      )}
    </div>
  );
}

const root = createRoot(document.getElementById("root")!);
type HostWindow = Window & { pywebview?: { api: ManagerAPI } };
async function start() {
  const api = (window as HostWindow).pywebview?.api;
  if (!api) return;
  try {
    const initial = await api.initial();
    root.render(<Manager api={api} initial={initial} />);
  } catch {
    root.render(
      <p className="startup">
        Cannot load manager settings. Check your installation and privacy configuration.
      </p>,
    );
  }
}
if ((window as HostWindow).pywebview?.api) void start();
else {
  root.render(<p className="startup">Opening Assistant Manager…</p>);
  window.addEventListener("pywebviewready", () => void start(), { once: true });
}
