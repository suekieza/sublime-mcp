import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowDown, ArrowUp, Check, ChevronLeft, ChevronRight, CircleAlert,
  CircleCheck, Copy, FilePenLine, FolderGit2, GitBranch, GitCommitHorizontal,
  GitMerge, RefreshCw, Settings, WandSparkles,
} from "lucide-react";
import { Logo, Modal } from "../src/components";

type Group = { count: number; files: [string, string][] };
type Tab = "branch" | "draft" | "conflicts";
type Conflict = {
  path: string;
  code: string;
  note?: string;
  count?: number;
  hunks?: { line: number; ours: string; theirs: string; truncated: boolean }[];
};
type Sync = { target: string; selected?: boolean; reason?: string; ahead?: number; behind?: number };
type Snapshot = {
  repo: string;
  branch: string;
  oid: string;
  operation: string;
  sync: Sync;
  groups: Record<string, Group>;
  provider: string;
  revision: number;
  draft: boolean;
  inspect: string | null;
  commits?: string[];
  conflict?: Conflict;
};
type Preview = { page: number; pages: number; diff: string; revision: number };
type Result = Partial<Snapshot & Preview> & { text?: string; error?: string };
type API = {
  perform(action: string, data?: object): Promise<Result>;
  progress(): Promise<string>;
};
type Direction = "incoming" | "outgoing";
const codes: Record<string, string> = {
  A: "Added", M: "Modified", D: "Deleted", R: "Renamed", T: "Type changed", C: "Copied",
  "?": "New", UU: "Both modified", AA: "Both added", DD: "Both deleted",
  AU: "Added by us", UA: "Added by them", DU: "Deleted by us", UD: "Deleted by them",
};

function diagnosis({ operation, groups, sync }: Snapshot) {
  const { ahead, behind, selected, reason } = sync;
  if (groups.Conflicts.count)
    return ["danger", operation ? operation + " paused" : "Unresolved conflicts",
      "Resolve the files below in Merge, then stage each resolution."];
  if (operation)
    return ["warning", operation + " in progress", "Review the current step in Merge before continuing."];
  if (reason) return ["warning", "Comparison unavailable", reason];
  if (ahead && behind)
    return ["danger", "Branches have diverged",
      "Both sides have unique commits. Review each side below. A fast-forward isn't possible."];
  if (behind) return ["warning", "Behind by " + behind, selected
    ? "Review the commits unique to the selected branch."
    : "Review incoming commits before pulling in Merge."];
  if (ahead) return ["warning", "Ahead by " + ahead, selected
    ? "The current branch contains all commits from the selection."
    : "Review outgoing commits before pushing in Merge."];
  return ["good", selected ? "Same commit" : "In sync", ""];
}

function Branch({ state, direction, inspect, current, locked }: {
  state: Snapshot;
  direction: Direction | null;
  inspect: (name: Direction) => void;
  current: () => void;
  locked: boolean;
}) {
  const [severity, title, hint] = diagnosis(state);
  const { sync, groups, commits } = state;
  const files = Object.entries(groups).filter(([, group]) => group.count);
  return <>
    <section className={"diagnosis " + severity}>
      <h2>{severity === "good" ? <CircleCheck /> : <CircleAlert />}{title}</h2>
      {hint && <p>{hint}</p>}
      {sync.target && <p className="target">{sync.selected ? "Compared with" : "Upstream"} <strong>{sync.target}</strong></p>}
      {state.inspect && <button onClick={current} disabled={locked}>Use current upstream</button>}
    </section>
    {!sync.reason && <div className="directions">
      {(["incoming", "outgoing"] as const).map((name) => {
        const incoming = name === "incoming";
        const count = incoming ? sync.behind : sync.ahead;
        return <button key={name} disabled={!count || locked} aria-pressed={direction === name}
          onClick={() => inspect(name)}>
          {incoming ? <ArrowDown /> : <ArrowUp />}
          {count} {sync.selected ? incoming ? "on selected" : "on current" : name}
        </button>;
      })}
    </div>}
    {direction && commits && <section className="commits">
      <small>Most recent commits · up to 30</small>
      {commits.map((line) => <p key={line}><GitCommitHorizontal />{line}</p>)}
    </section>}
    <section className="files">
      <h2>Working tree</h2>
      {!files.length && <p className="clean"><Check /> No local changes</p>}
      {files.map(([name, group]) => <details key={name} open={name === "Conflicts" || group.count <= 8}>
        <summary className={name === "Conflicts" ? "danger" : ""}>{name} <b>{group.count}</b></summary>
        {group.files.map(([code, path]) => <div className="file" key={path}>
          <span>{codes[code] || code}</span><code>{path}</code>
        </div>)}
        {group.count > group.files.length && <small>Showing the first 100. See all files in Merge.</small>}
      </details>)}
    </section>
  </>;
}

function Conflicts({ state, locked, select }: {
  state: Snapshot;
  locked: boolean;
  select: (path: string) => void;
}) {
  const { operation, conflict } = state;
  const { files, count } = state.groups.Conflicts;
  if (!count) return <section className="diagnosis good">
    <h2><CircleCheck />No unresolved conflicts</h2>
    <p>{operation ? operation + " is still in progress. Review the staged changes in Merge before continuing."
      : "Git reports no unmerged files in this checkout."}</p>
  </section>;
  const rebasing = operation.startsWith("Rebase");
  return <section className="conflicts">
    <h2><CircleAlert className="danger" />{count} unresolved {count === 1 ? "file" : "files"}</h2>
    <small>{operation && operation + " in progress. "}Resolve and stage each file in Merge to clear it here.</small>
    <div className="conflict-list" aria-label="Unresolved files">
      {files.map(([code, path]) => <button key={path} disabled={locked} aria-pressed={path === conflict?.path}
        onClick={() => select(path)}>
        <code>{path}</code><span>{codes[code] || code}</span>
      </button>)}
    </div>
    {conflict && <div className="review" key={conflict.path}>
      <strong>{conflict.path}</strong>
      {conflict.note && <p>{conflict.note}</p>}
      {conflict.hunks?.map(({ line, ours, theirs, truncated }, index) => <section key={line}>
        <h3>Conflict {index + 1} of {conflict.count} · Line {line}</h3>
        <div className="side">
          <small>{rebasing ? "Ours · Rebase target" : "Ours · HEAD"}</small>
          <pre tabIndex={0}>{ours || "(empty)"}</pre>
        </div>
        <div className="side incoming">
          <small>{rebasing ? "Theirs · Replayed commit" : "Theirs · Incoming"}</small>
          <pre tabIndex={0}>{theirs || "(empty)"}</pre>
        </div>
        {truncated && <small>Preview shortened. Review the full conflict in Merge.</small>}
      </section>)}
      {(conflict.count || 0) > 20 && <small>Showing the first 20 conflicts. Review the rest in Merge.</small>}
    </div>}
  </section>;
}

function Merge({ api }: { api: API }) {
  const [state, setState] = useState<Snapshot>();
  const [tab, setTab] = useState<Tab>("branch");
  const draft = tab === "draft";
  const conflicts = tab === "conflicts";
  const [direction, setDirection] = useState<Direction | null>(null);
  const [preview, setPreview] = useState<Preview>();
  const [message, setMessage] = useState("");
  const [source, setSource] = useState<number>();
  const [copied, setCopied] = useState(false);
  const [replace, setReplace] = useState(false);
  const [error, setError] = useState("");
  const [task, setTask] = useState("");
  const [progress, setProgress] = useState("");
  const editor = useRef<HTMLTextAreaElement>(null);
  const running = useRef<"refresh" | "action" | null>(null);
  const request = useRef(0);
  const locked = !!task;
  const stale = state && preview && preview.revision !== state.revision;
  const canDraft = state && state.groups.Staged.count > 0 && !state.groups.Conflicts.count;

  async function run(action: string, data = {}, background = false) {
    if (running.current === "action" || (background && running.current)) return;
    const id = ++request.current;
    running.current = background ? "refresh" : "action";
    if (!background) {
      setTask(action);
      setError("");
    }
    try {
      const result = await api.perform(action, data);
      if (id !== request.current) return;
      if (result.error) throw new Error(result.error);
      if (result.groups) {
        if (!state && result.draft) setTab("draft");
        setState(result as Snapshot);
        if (!result.commits) setDirection(null);
        else setDirection(action as Direction);
      }
      if (action === "manager") setPreview(undefined);
      if (action === "preview") setPreview(result as Preview);
      if (action === "page") setPreview((old) => old && { ...old, ...result });
      if (action === "generate") {
        setMessage(result.text || "");
        setSource(preview?.revision);
        setCopied(false);
        requestAnimationFrame(() => editor.current?.focus());
      }
    } catch (e) {
      if (id === request.current)
        setError(e instanceof Error ? e.message : "Could not reach Merge Assistant.");
    } finally {
      if (id === request.current) {
        running.current = null;
        setTask("");
        setProgress("");
      }
    }
  }

  function refreshView(background = false) {
    const action = conflicts ? "conflicts" : !draft && direction ? direction : "status";
    void run(action, conflicts ? { path: state?.conflict?.path } : {}, background);
  }

  useEffect(() => { void run("status"); }, []);
  useEffect(() => {
    if (!state) return;
    const refresh = () => refreshView(true);
    const timer = setInterval(() => { if (!document.hidden) refresh(); }, 3500);
    const key = (event: KeyboardEvent) => {
      if (event.key === "F5") {
        event.preventDefault();
        refresh();
      }
    };
    window.addEventListener("focus", refresh);
    window.addEventListener("keydown", key);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("keydown", key);
    };
  }, [!!state, tab, direction, state?.conflict?.path]);
  useEffect(() => {
    if (draft && canDraft && !preview) void run("preview");
  }, [draft, canDraft, preview]);
  useEffect(() => {
    if (task !== "generate") return;
    const timer = setInterval(() => void api.progress().then(setProgress).catch(() => {}), 400);
    return () => clearInterval(timer);
  }, [task]);

  async function copy() {
    setError("");
    try {
      await navigator.clipboard.writeText(message);
      setCopied(true);
    } catch {
      editor.current?.select();
      if (document.execCommand("copy")) setCopied(true);
      else setError("Message selected. Use Copy, then paste in Merge.");
    }
  }
  const generate = () => {
    setReplace(false);
    void run("generate", { revision: preview?.revision });
  };
  const mac = navigator.platform.includes("Mac");
  if (!state) return <div className="startup">{error || "Reading branch status…"}
    {error && <button onClick={() => run("status")}>Retry</button>}</div>;
  const count = state.groups.Staged.count;
  return <div className="workspace">
    <main>
      <header className="top">
        <Logo /><h1>Merge Assistant</h1>
        <button className="icon" title="Refresh (F5)" aria-label="Refresh" disabled={locked}
          onClick={() => refreshView()}><RefreshCw /></button>
        <button className="icon" title="Assistant Manager" aria-label="Assistant Manager"
          disabled={locked} onClick={() => run("manager")}><Settings /></button>
      </header>
      <div className="location">
        <small title={state.repo}><FolderGit2 />{state.repo.split(/[\\/]/).pop()}</small>
        <strong><GitBranch />{state.branch} <code>{state.oid}</code></strong>
      </div>
      <nav aria-label="Merge tools">
        <button aria-pressed={tab === "branch"} disabled={locked} onClick={() => setTab("branch")}><GitBranch />Branch</button>
        <button aria-pressed={draft} disabled={locked} onClick={() => setTab("draft")}><FilePenLine />Commit draft <b>{count}</b></button>
        <button aria-pressed={conflicts} disabled={locked} onClick={() => {
          setTab("conflicts");
          void run("conflicts", { path: state.conflict?.path });
        }}><GitMerge />Merge conflicts {!!state.groups.Conflicts.count && <b className="danger">{state.groups.Conflicts.count}</b>}</button>
      </nav>
      {error && <p role="alert" className="danger">{error}</p>}
      <div className="scroll" key={tab}>
        {conflicts ? <Conflicts state={state} locked={locked}
          select={(path) => void run("conflicts", { path })} /> :
          !draft ? <Branch state={state} direction={direction} locked={locked}
          inspect={(name) => void run(name === direction ? "status" : name)}
          current={() => void run("current")} /> : <>
          <div className="draft-head"><h2>Staged changes</h2><small>{count} {count === 1 ? "file" : "files"}</small></div>
          {!canDraft ? <p>{state.groups.Conflicts.count
            ? "Resolve conflicts in Merge before generating a draft."
            : "Stage files or hunks in Sublime Merge to preview them here."}</p>
            : stale ? <div className="warning">Staged changes or branch updated.
              <button disabled={locked} onClick={() => run("preview")}>Review latest diff</button></div>
            : preview && <>
              <div key={preview.page} className="diff" tabIndex={0} aria-label="Staged diff">
                {preview.diff.split("\n").map((line, i) =>
                  <div key={i} className={line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" :
                    line.startsWith("@@") || line.startsWith("diff --git") ? "hunk" : ""}>{line || " "}</div>)}
              </div>
              {preview.pages > 1 && <div className="pages">
                <button aria-label="Previous page" disabled={locked || !preview.page}
                  onClick={() => run("page", { page: preview.page - 1 })}><ChevronLeft /></button>
                {preview.page + 1} / {preview.pages}
                <button aria-label="Next page" disabled={locked || preview.page + 1 === preview.pages}
                  onClick={() => run("page", { page: preview.page + 1 })}><ChevronRight /></button>
              </div>}
              <div className="generate">
                <small>Sends {preview.pages > 1 ? "all " + preview.pages + " pages" : "this diff"} to <strong>{state.provider}</strong></small>
                <button disabled={locked} className={message ? "" : "apply"}
                  onClick={() => message ? setReplace(true) : generate()}><WandSparkles />Generate draft</button>
              </div>
            </>}
          {canDraft && !preview && !locked && <button onClick={() => run("preview")}>Review staged diff</button>}
          <h2><label htmlFor="message">Commit message</label></h2>
          {source !== undefined && source !== state.revision &&
            <p className="warning">This message was drafted for an earlier snapshot.</p>}
          <div className="composer">
            <textarea id="message" ref={editor} spellCheck value={message} readOnly={task === "generate"}
              onChange={(e) => { setMessage(e.target.value); setCopied(false); }}
              placeholder="Write a summary and optional body…" />
          </div>
        </>}
      </div>
      <footer aria-live="polite" className={draft || conflicts ? "handoff" : ""}>
        <small>{task === "generate" ? progress || "Writing draft…" : task === "manager" ? "Assistant Manager is open" :
          task ? "Reading repository…" : draft ? "In Merge, press " + (mac ? "⌘9" : "Ctrl+9") + " and paste." :
          conflicts ? "Local preview · Saved files only" : "Local refs · Fetch in Merge for remote updates"}</small>
        {conflicts && <button disabled={locked} onClick={() => run("open_merge")}>Open in Merge</button>}
        {draft && <button disabled={!message.trim() || locked} className="apply" onClick={copy}>
          {copied ? <><Check />Copied</> : <><Copy />Copy message</>}
        </button>}
      </footer>
      {replace && <Modal title="Replace your message?" close={() => setReplace(false)}>
        <p>The next draft will replace the text in this editor.</p>
        <div className="decisions"><button onClick={() => setReplace(false)}>Keep editing</button>
          <button className="apply" onClick={generate}>Replace</button></div>
      </Modal>}
    </main>
  </div>;
}

const root = createRoot(document.getElementById("root")!);
const host = window as Window & { pywebview?: { api: API } };
function start() {
  if (host.pywebview?.api) root.render(<Merge api={host.pywebview.api} />);
}
if (host.pywebview?.api) start();
else window.addEventListener("pywebviewready", start, { once: true });
