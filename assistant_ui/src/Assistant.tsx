import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import Markdown from "react-markdown";
import {
  BookOpen,
  ChevronDown,
  File,
  History,
  List,
  MoreVertical,
  PanelRight,
  Paperclip,
  Plus,
  SendHorizontal,
  Settings,
  Square,
  User,
  X,
} from "lucide-react";
import { actions, Logo, Modal, Picker } from "./components";
import { EditReview } from "./EditReview";
import type { Bridge, EditorState } from "./bridge";

const modes = [
  ["Read", "Read-only"],
  ["Mode", "Edit"],
  ["Plan", "Plan"],
  ["Agent", "Agent"],
];
const templates = [
  "Explain how this code works.",
  "Review this code for potential bugs.",
  "Refactor this code to ",
];

function App({ api }: { api: Bridge }) {
  const [state, setState] = useState<EditorState>();
  const [draft, setDraft] = useState("");
  // Only the Windows host sends docking state.
  const [docked, setDocked] = useState<boolean>();
  const [modal, setModal] = useState("");
  const [compact, setCompact] = useState(false);
  const [enter, setEnter] = useState(false);
  const [error, setError] = useState("");
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const outbound = useRef(Promise.resolve());
  useEffect(() => {
    let epoch = -1;
    async function read() {
      for (;;) {
        const next = await api.receive();
        if (!next) continue;
        if ("docked" in next) {
          setDocked(next.docked);
          continue;
        }
        if (next.epoch !== epoch) {
          epoch = next.epoch;
          setDraft(next.text);
          setModal("");
        }
        setState(next);
      }
    }
    read().catch(() => setError("Connection lost. Reopen Text Assistant from Sublime."));
  }, [api]);
  useEffect(() => {
    const el = log.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [state?.messages.length, state?.history, state?.busy, state?.review?.index, state?.number]);
  useEffect(() => {
    if ((!state?.review || state.review.canFollowUp) && !state?.picker) input.current?.focus();
  }, [state?.epoch, state?.history, state?.title, state?.review?.canFollowUp]);
  if (!state) return <div className="empty">{error || "Connecting to Sublime Text…"}</div>;
  const s = state,
    menu = s.picker;
  const locked = !!(s.busy || s.review || menu || s.choosing);
  const changingTarget = !!(s.busy || menu || s.choosing || s.review?.applying);
  const canSend = (!locked || s.review?.canFollowUp) && !s.plan && !!draft.trim();
  function run(action: string, text = draft) {
    const event = { action, text, epoch: s.epoch, revision: s.revision };
    outbound.current = outbound.current
      .then(() => api.send(event))
      .catch(() => setError("Could not reach Sublime Text."));
  }
  function type(text: string) {
    setDraft(text);
    run("Draft", text);
  }
  const route = s.route.startsWith("Local")
    ? "Local"
    : s.route.includes("CLI")
      ? "CLI"
      : s.route.startsWith("Remote")
        ? "Remote"
        : "Setup";
  const submit = () => {
    if (canSend) run("Send");
  };
  const showPicker = menu && menu.field !== "Manager" && menu.field !== "Provider";
  const isEndpoint = menu?.field === "Endpoint";
  const model = menu?.name;
  return (
    <div className={"workspace live" + (compact ? " compact" : "")}>
      <main>
        <header className="top">
          <Logo />
          <h1>Text Assistant</h1>
          <button
            className="new"
            aria-label="New Chat"
            disabled={locked}
            onClick={() => run("New")}
          >
            <Plus />
            <span>New Chat</span>
          </button>
          <button
            className="icon"
            aria-label="Settings"
            title="Settings"
            onClick={() => setModal("Settings")}
          >
            <Settings />
          </button>
          <button
            className="icon"
            aria-label="More options"
            title="More options"
            onClick={() => setModal("More options")}
          >
            <MoreVertical />
          </button>
        </header>
        <fieldset disabled={locked} className="models">
          <Picker
            label="Provider"
            value={s.provider}
            options={Array.from(new Set([s.provider, ...s.providers]))}
            select={(name) => run(name)}
          />
          <div className="picker">
            <span>Model</span>
            <button
              className="model"
              aria-label="Model"
              title={s.model}
              onClick={() => run("Model")}
            >
              <span>{s.model}</span>
              <ChevronDown />
            </button>
          </div>
          <span className={"badge " + (route === "Local" ? "" : "external")} title={s.route}>
            {route}
          </span>
        </fieldset>
        <nav>
          <button aria-pressed={!s.history} disabled={locked} onClick={() => run("Chat")}>
            Chat
          </button>
          <button aria-pressed={s.history} disabled={locked} onClick={() => run("History")}>
            History
          </button>
          {docked !== undefined && (
            <button
              className="dock"
              title={docked ? "Float window" : "Dock beside Sublime"}
              onClick={() => run("ToggleDock")}
            >
              <PanelRight />
              {docked ? "Float" : "Dock"}
            </button>
          )}
        </nav>
        {s.history ? (
          <div className="history">
            <h2>
              <History />
              Conversations
            </h2>
            <button onClick={() => run("Chat")}>Current · Chat {s.number}</button>
            {s.chats.map((label, i) => (
              <button key={i} onClick={() => run("Resume" + i)}>
                {label}
              </button>
            ))}
            {s.messages.some(([role]) => role === "You") && (
              <button onClick={() => run("Rewind")}>Rewind last turn</button>
            )}
            {s.local !== null && (
              <button onClick={() => run("LocalHistory")}>
                {s.local ? "Disable local history" : "Save history locally"}
              </button>
            )}
          </div>
        ) : (
          <>
            {s.title && (
              <div className="context">
                <div className="chip">
                  <File />
                  <span title={s.title}>{s.title}</span>
                  <button
                    className="icon"
                    aria-label="Detach"
                    disabled={locked}
                    onClick={() => run("Detach")}
                  >
                    <X />
                  </button>
                </div>
              </div>
            )}
            {!!s.review?.otherTargets?.length && (
              <div className="review-targets" aria-label="Other reviews">
                {s.review.otherTargets.map((target, i) => (
                  <button
                    key={i}
                    title={target.title}
                    disabled={changingTarget}
                    onClick={() => run("Target" + i)}
                  >
                    <span>{target.title}</span>
                    <small className={target.pending ? "pending" : ""}>
                      {target.pending ? "Pending" : target.approved + " approved"}
                    </small>
                  </button>
                ))}
              </div>
            )}
            <div className="transcript" ref={log} role="log" aria-label="Conversation">
              {!s.messages.length && (
                <div className="empty">
                  <Logo />
                  <h2>How can I help?</h2>
                  <p>
                    {s.title
                      ? "Ask about your code, or select text in Sublime and press Ctrl+Alt+Space to attach it."
                      : "Use the paperclip to attach the active file or selection."}
                  </p>
                  <p className="route">{s.route}</p>
                </div>
              )}
              {s.messages.map(([role, text], i) => (
                <article key={i}>
                  <div className={(role === "You" ? "user" : "assistant") + " message"}>
                    {role === "You" ? <User /> : <Logo />}
                    <div>
                      {role === "Assistant" ? (
                        <Markdown skipHtml disallowedElements={["a", "img"]} unwrapDisallowed>
                          {text}
                        </Markdown>
                      ) : (
                        <div className={role === "Error" ? "failure" : "plain"}>{text}</div>
                      )}
                    </div>
                  </div>
                </article>
              ))}
              {s.review && !s.busy && <EditReview review={s.review} run={run} />}
              {s.busy && (
                <div className="assistant message">
                  <Logo />
                  {s.progress}
                </div>
              )}
              {s.plan && (
                <div className="decisions">
                  <button className="approve" onClick={() => run("ApprovePlan")}>
                    Approve plan
                  </button>
                  <button onClick={() => run("ModifyPlan")}>Modify</button>
                  <button onClick={() => run("CancelPlan")}>Cancel</button>
                </div>
              )}
            </div>
            {(error || s.notice || menu?.field === "Manager") && (
              <div className="notice" role="status">
                {error || s.notice || "Finish configuration in Assistant Manager."}
              </div>
            )}
            <footer>
              <div className="actions">
                {actions.map(([label, Icon]) => (
                  <button
                    key={label}
                    title={
                      label === "Refactor" && s.mode !== "Mode"
                        ? "Choose Edit mode first"
                        : label + " selection or entire file"
                    }
                    disabled={
                      locked || !s.title || s.plan || (label === "Refactor" && s.mode !== "Mode")
                    }
                    onClick={() => run(label)}
                  >
                    <Icon />
                    {label}
                  </button>
                ))}
              </div>
              <div className="mode">
                {modes.map(([key, label]) => (
                  <label key={key}>
                    <input
                      type="radio"
                      name="mode"
                      disabled={locked || s.plan}
                      checked={s.mode === key}
                      onChange={() => run(key)}
                    />
                    {label}
                  </label>
                ))}
                {s.mode === "Mode" && (
                  <select
                    aria-label="Edit scope"
                    disabled={locked}
                    value={s.review?.scope ?? s.scope}
                    onChange={(e) => run(e.target.value)}
                  >
                    {s.scopes.map((scope) => (
                      <option key={scope}>{scope}</option>
                    ))}
                  </select>
                )}
              </div>
              <div className="composer">
                <textarea
                  ref={input}
                  aria-label="Message"
                  spellCheck={true}
                  disabled={!!menu}
                  placeholder={
                    s.review?.canFollowUp && s.title
                      ? `Describe a change to ${s.title}…`
                      : s.mode === "Mode"
                        ? "Describe a change to review…"
                        : "Ask anything…"
                  }
                  value={menu ? "" : draft}
                  onChange={(e) => type(e.target.value)}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.nativeEvent.isComposing &&
                      (e.ctrlKey || e.metaKey || (enter && !e.shiftKey))
                    ) {
                      e.preventDefault();
                      submit();
                    }
                  }}
                />
                <div className="tools">
                  <button
                    className="icon"
                    title="Attach current Sublime file or selection"
                    aria-label="Attach"
                    disabled={changingTarget}
                    onClick={() => run("Attach")}
                  >
                    <Paperclip />
                  </button>
                  <button
                    className="icon"
                    title="Prompt templates"
                    aria-label="Prompt templates"
                    onClick={() => setModal("Prompt templates")}
                  >
                    <List />
                  </button>
                  <small>{enter ? "Enter" : "Ctrl+Enter"} to send</small>
                  <button
                    className="send"
                    aria-label={s.busy ? "Stop" : "Send"}
                    disabled={!s.busy && !canSend}
                    onClick={() => (s.busy ? run("Stop") : submit())}
                  >
                    {s.busy ? <Square /> : <SendHorizontal />}
                  </button>
                </div>
              </div>
            </footer>
          </>
        )}
        {showPicker && (
          <Modal key={menu.field} title={model + " · " + menu.field} close={() => run("Cancel")}>
            <p>{menu.hint.replace("Ctrl+Enter", "Enter")}</p>
            <input
              className="model-id"
              autoFocus
              aria-label={menu.field}
              list="models"
              value={draft}
              disabled={s.choosing}
              onChange={(e) => type(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") run("Use");
              }}
            />
            <datalist id="models">
              {menu.models.map((name) => (
                <option key={name} value={name} />
              ))}
            </datalist>
            {menu.models.length > 0 && (
              <select
                aria-label="Discovered models"
                value=""
                onChange={(e) => type(e.target.value)}
              >
                <option value="" disabled>
                  Choose a discovered model
                </option>
                {menu.models.map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            )}
            {isEndpoint ? (
              <button onClick={() => run("Auth")}>
                Use environment API key · {menu.auth ? "Yes" : "No"}
              </button>
            ) : ["Codex", "Claude Code", "Pi"].includes(model!) ? (
              <>
                <button onClick={() => run("Default")}>Use CLI default</button>
                <button onClick={() => run("Effort")}>Effort · {menu.effort}</button>
              </>
            ) : (
              model !== "OpenCode" && (
                <button onClick={() => run("Discover")}>Discover models</button>
              )
            )}
            {model === "Compatible" && !isEndpoint && (
              <button onClick={() => run("Endpoint")}>Endpoint</button>
            )}
            <small>Changing destination saves the default and starts a new chat.</small>
            <button className="approve" disabled={s.choosing} onClick={() => run("Use")}>
              {isEndpoint ? "Next" : "Use model"}
            </button>
          </Modal>
        )}
        {modal && (
          <Modal title={modal} close={() => setModal("")}>
            {modal === "Settings" && (
              <>
                <label>
                  <input type="checkbox" checked={compact} onChange={() => setCompact(!compact)} />
                  Compact spacing
                </label>
                <label>
                  <input type="checkbox" checked={enter} onChange={() => setEnter(!enter)} />
                  Enter to send · Shift+Enter for a new line
                </label>
                <p>{s.route}</p>
                <button
                  disabled={locked}
                  onClick={() => {
                    setModal("");
                    run("Manager");
                  }}
                >
                  Open Assistant Manager
                </button>
                <button
                  className="help-link"
                  title="Open README.md on GitHub"
                  onClick={() => {
                    setModal("");
                    run("Help");
                  }}
                >
                  <BookOpen /> Help
                </button>
              </>
            )}
            {modal === "More options" && (
              <>
                <button
                  disabled={
                    locked || s.history || !s.messages.some(([role]) => role === "Assistant")
                  }
                  onClick={() => {
                    setModal("");
                    run("Copy");
                  }}
                >
                  Copy latest reply
                </button>
                {docked !== undefined && (
                  <button
                    onClick={() => {
                      setModal("");
                      run("ToggleDock");
                    }}
                  >
                    {docked ? "Float window" : "Dock beside Sublime"}
                  </button>
                )}
              </>
            )}
            {modal === "Prompt templates" &&
              templates.map((text) => (
                <button
                  key={text}
                  onClick={() => {
                    type(draft + (draft ? "\n" : "") + text);
                    setModal("");
                    input.current?.focus();
                  }}
                >
                  {text}
                </button>
              ))}
          </Modal>
        )}
      </main>
    </div>
  );
}

function start() {
  const api = window.pywebview?.api;
  if (api) createRoot(document.getElementById("root")!).render(<App api={api} />);
}
if (window.pywebview?.api) start();
else {
  document.getElementById("root")!.textContent =
    "Open Text Assistant from Sublime Text with Ctrl+Alt+Space.";
  window.addEventListener("pywebviewready", start, { once: true });
}
