import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import Markdown from "react-markdown";
import {
  BookOpen,
  File,
  History,
  List,
  MoreVertical,
  Paperclip,
  Plus,
  SendHorizontal,
  Settings,
  Square,
  User,
  X,
} from "lucide-react";
import {
  applied,
  example,
  newChat,
  pending,
  providers,
  reply,
  type Chat,
  type Decision,
} from "./sample";
import { Review, Sample } from "./SampleReview";

import { actions, Logo, Modal, Picker } from "../src/components";

function App() {
  const [chats, setChats] = useState([example()]);
  const [current, setCurrent] = useState(1);
  const [history, setHistory] = useState(false);
  const [modal, setModal] = useState("");
  const [provider, setProvider] = useState<keyof typeof providers>("Ollama");
  const [model, setModel] = useState(providers.Ollama[0]);
  const [busy, setBusy] = useState(false);
  const [compact, setCompact] = useState(false);
  const [enter, setEnter] = useState(false);
  const [showSample, setShowSample] = useState(true);
  const timer = useRef<number | undefined>(undefined);
  const input = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const chat = chats.find((c) => c.id === current)!;
  const changed = applied(chat);
  const patch = (values: Partial<Chat>) =>
    setChats((list) => list.map((c) => (c.id === current ? { ...c, ...values } : c)));

  function open(id: number) {
    setCurrent(id);
    setHistory(false);
    setModal("");
    requestAnimationFrame(() => input.current?.focus());
  }
  function start(sample = false) {
    const id = chats.length + 1;
    setChats([{ ...(sample ? example() : newChat(id)), id }, ...chats]);
    open(id);
  }
  function stop() {
    window.clearTimeout(timer.current);
    setBusy(false);
  }
  function send(action = "") {
    const prompt = action ? action + " the selected function." : chat.draft.trim();
    if (!prompt || busy) return;
    const intent =
      action ||
      actions.find(([label]) => prompt.toLowerCase().startsWith(label.toLowerCase() + " "))?.[0] ||
      "";
    const messages = [...chat.messages, { role: "user" as const, text: prompt }];
    patch({ messages, draft: action ? chat.draft : "", edit: chat.edit || action === "Refactor" });
    setBusy(true);
    timer.current = window.setTimeout(() => {
      patch({ messages: [...messages, reply(chat, intent)] });
      setBusy(false);
    }, 750);
  }
  function decide(index: number, decision: Decision) {
    patch({ messages: chat.messages.map((m, i) => (i === index ? { ...m, decision } : m)) });
  }
  useEffect(() => {
    const log = transcript.current;
    if (log) log.scrollTop = chat.id === 1 && chat.messages.length === 2 ? 0 : log.scrollHeight;
  }, [current, chat.messages.length, history, busy]);

  const attachedLabel = changed ? "29–33" : "29–31";
  const attachment = (
    <button
      className="icon"
      aria-label={chat.attached ? "Detach sample selection" : "Attach sample selection"}
      title={chat.attached ? "Detach sample selection" : "Attach sample selection"}
      disabled={busy || pending(chat)}
      onClick={() => patch({ attached: !chat.attached, edit: false })}
    >
      <Paperclip />
    </button>
  );

  return (
    <div className={"workspace" + (compact ? " compact" : "")}>
      {showSample && <Sample changed={changed} attached={chat.attached} />}
      <main>
        <header className="top">
          <Logo />
          <h1>Sublime MCP Assistant</h1>
          <button className="new" disabled={busy} onClick={() => start()} aria-label="New Chat">
            <Plus />
            <span>New Chat</span>
          </button>
          <button className="icon" aria-label="Settings" onClick={() => setModal("Settings")}>
            <Settings />
          </button>
          <button
            className="icon"
            aria-label="More options"
            onClick={() => setModal("Preview options")}
          >
            <MoreVertical />
          </button>
        </header>
        <div className="models">
          <Picker
            label="Provider"
            value={provider}
            options={Object.keys(providers)}
            select={(name) => {
              const key = name as keyof typeof providers;
              setProvider(key);
              setModel(providers[key][0]);
            }}
          />
          <Picker label="Model" value={model} options={providers[provider]} select={setModel} />
          <span className="badge" title="Simulated replies only. No provider is contacted.">
            Demo
          </span>
        </div>
        <nav>
          <button aria-pressed={!history} onClick={() => setHistory(false)}>
            Chat
          </button>
          <button aria-pressed={history} disabled={busy} onClick={() => setHistory(true)}>
            History
          </button>
        </nav>
        {history ? (
          <div className="history">
            <h2>
              <History /> Conversations
            </h2>
            {chats.map((c) => (
              <button key={c.id} onClick={() => open(c.id)}>
                <strong>{c.messages[0]?.text || c.draft || "New chat"}</strong>
                <small>
                  Chat {c.id} · {c.messages.length} messages{c.draft && " · Draft"}
                  {pending(c) && " · Edit to review"}
                </small>
              </button>
            ))}
          </div>
        ) : (
          <>
            {chat.attached && (
              <div className="context">
                <div className="chip">
                  <File />
                  client.py<span>Lines {attachedLabel} (selected)</span>
                  <button
                    className="icon"
                    aria-label="Remove selection"
                    disabled={busy}
                    onClick={() =>
                      pending(chat)
                        ? setModal("Detach selection?")
                        : patch({ attached: false, edit: false })
                    }
                  >
                    <X />
                  </button>
                </div>
              </div>
            )}
            <div className="transcript" ref={transcript} role="log" aria-label="Conversation">
              {!chat.messages.length && (
                <div className="empty">
                  <Logo />
                  <h2>How can I help?</h2>
                  <p>Ask about the sample code or try a quick action below.</p>
                </div>
              )}
              {chat.messages.map((m, i) => (
                <article key={i}>
                  <div className={m.role + " message"}>
                    {m.role === "user" ? <User /> : <Logo />}
                    <div>{m.role === "user" ? m.text : <Markdown skipHtml>{m.text}</Markdown>}</div>
                  </div>
                  {m.decision && (
                    <fieldset disabled={busy}>
                      <Review
                        editing={chat.edit}
                        decision={m.decision}
                        onDecision={(d) => decide(i, d)}
                      />
                    </fieldset>
                  )}
                </article>
              ))}
              {busy && (
                <div className="assistant message">
                  <Logo />
                  Preparing sample reply…
                </div>
              )}
            </div>
            <footer>
              <div className="actions">
                {actions.map(([label, Icon]) => (
                  <button
                    key={label}
                    disabled={
                      busy || !chat.attached || (label === "Refactor" && (pending(chat) || changed))
                    }
                    onClick={() => send(label)}
                  >
                    <Icon />
                    {label}
                  </button>
                ))}
              </div>
              <div className="mode">
                <span>Mode</span>
                <label>
                  <input
                    type="radio"
                    name="mode"
                    checked={!chat.edit}
                    onChange={() => patch({ edit: false })}
                  />
                  Read-only<span className="long"> (ask, explain, review)</span>
                </label>
                <label>
                  <input
                    type="radio"
                    name="mode"
                    checked={chat.edit}
                    onChange={() => patch({ edit: true })}
                  />
                  Edit<span className="long"> (with approval)</span>
                </label>
              </div>
              <div className="composer">
                <textarea
                  ref={input}
                  aria-label="Message"
                  spellCheck={true}
                  placeholder="Ask anything, or describe a change…"
                  value={chat.draft}
                  onChange={(e) => patch({ draft: e.target.value })}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.nativeEvent.isComposing &&
                      (e.ctrlKey || e.metaKey || (enter && !e.shiftKey))
                    ) {
                      e.preventDefault();
                      send();
                    }
                  }}
                />
                <div className="tools">
                  {attachment}
                  <button
                    className="icon"
                    aria-label="Prompt templates"
                    onClick={() => setModal("Prompt templates")}
                  >
                    <List />
                  </button>
                  <small>{enter ? "Enter" : "Ctrl+Enter"} to send</small>
                  <button
                    className="send"
                    aria-label={busy ? "Stop" : "Send"}
                    disabled={!busy && !chat.draft.trim()}
                    onClick={() => (busy ? stop() : send())}
                  >
                    {busy ? <Square /> : <SendHorizontal />}
                  </button>
                </div>
              </div>
            </footer>
          </>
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
                <label>
                  <input
                    type="checkbox"
                    checked={showSample}
                    onChange={() => setShowSample(!showSample)}
                  />
                  Show sample file in wide windows
                </label>
                <a
                  className="help-link"
                  href="https://github.com/suekieza/sublime-mcp/blob/main/README.md"
                  title="Open README.md on GitHub"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <BookOpen /> Help
                </a>
              </>
            )}
            {modal === "Preview options" && (
              <>
                <p>
                  Offline preview. Provider choices and replies are simulated. Each chat has its own
                  sample file. Closing this window clears the session.
                </p>
                <button disabled={busy} onClick={() => start(true)}>
                  Open fresh example
                </button>
              </>
            )}
            {modal === "Detach selection?" && (
              <>
                <p>
                  Removing the selection will discard the pending edit and switch to read-only mode.
                </p>
                <button
                  onClick={() => {
                    patch({
                      attached: false,
                      edit: false,
                      messages: chat.messages.map((m) =>
                        m.decision ? { ...m, decision: "skipped" } : m,
                      ),
                    });
                    setModal("");
                  }}
                >
                  Discard edit and detach
                </button>
              </>
            )}
            {modal === "Prompt templates" &&
              [
                "Explain how this function works.",
                "Review this code for potential bugs.",
                "Refactor this function to use pathlib.",
              ].map((text) => (
                <button
                  key={text}
                  onClick={() => {
                    patch({ draft: chat.draft + (chat.draft ? "\n" : "") + text });
                    open(current);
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

createRoot(document.getElementById("root")!).render(<App />);
