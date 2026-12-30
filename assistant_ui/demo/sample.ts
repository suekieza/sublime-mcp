// Each demo conversation owns its own copy of the sample. Nothing reaches disk.
export const providers = {
  Ollama: ["qwen3:4b", "llama3.2:3b", "gemma3:4b"],
  Codex: ["CLI default"],
  OpenAI: ["gpt-4.1", "gpt-4.1-mini"],
};

export const before = [
  "def apply_edit(file_path, new_content):",
  "    with open(file_path, 'w') as f:",
  "        f.write(new_content)",
];
export const after = [
  "def apply_edit(file_path: str, new_content: str) -> None:",
  "    try:",
  "        Path(file_path).write_text(new_content, encoding='utf-8')",
  "    except OSError as exc:",
  "        raise OSError(f'Cannot write {file_path}: {exc}') from exc",
];

export const prefix = `from pathlib import Path
import json


class MCPClient:
    """Send requests to the local editor bridge."""

    def __init__(self, transport):
        self.transport = transport

    def request(self, method, params):
        payload = {
            "method": method,
            "params": params,
        }
        data = json.dumps(payload)
        reply = self.transport.send(data)
        return json.loads(reply)

    def read_buffer(self, view_id):
        result = self.request(
            "editor_read",
            {"view_id": view_id},
        )
        return result["text"]


# File operations
`
  .split("\n")
  .slice(0, -1);

export type Decision = "pending" | "approved" | "skipped" | "applied";
export type Message = { role: "user" | "assistant"; text: string; decision?: Decision };
export type Chat = {
  id: number;
  messages: Message[];
  draft: string;
  attached: boolean;
  edit: boolean;
};
export const newChat = (id: number): Chat => ({
  id,
  messages: [],
  draft: "",
  attached: true,
  edit: false,
});
export const example = (): Chat => ({
  ...newChat(1),
  edit: true,
  messages: [
    {
      role: "user",
      text: "Refactor this function to use pathlib, add type hints, and improve the error message.",
    },
    {
      role: "assistant",
      text: "Here’s a refactor of \`apply_edit\` that uses \`pathlib\`, adds type hints, and includes the file path in write errors.",
      decision: "pending",
    },
  ],
});
export const applied = (chat: Chat) => chat.messages.some((m) => m.decision === "applied");
export const pending = (chat: Chat) =>
  chat.messages.some((m) => m.decision === "pending" || m.decision === "approved");

export function reply(chat: Chat, action: string): Message {
  const say = (text: string): Message => ({ role: "assistant", text });
  if (!chat.attached)
    return say(
      "Attach the sample **client.py** selection using the paperclip to try the demo actions.",
    );
  if (action === "Explain")
    return say(
      applied(chat)
        ? "The function writes UTF-8 text with \`Path.write_text\`. If the write fails, it adds the path to the error and preserves the original exception."
        : "The function opens the file in write mode, replacing its contents. The \`with\` block closes the file even if the write fails.",
    );
  if (action === "Review")
    return say(
      applied(chat)
        ? "The new version specifies UTF-8 and preserves the original error. **One risk remains** — a failed write can leave a partial file."
        : "Two improvements stand out.\n\n- Specify UTF-8 to keep output consistent across machines.\n- Add type hints so callers know the function expects strings.",
    );
  if (action === "Refactor" || chat.edit) {
    if (applied(chat))
      return say(
        "The sample refactor is already applied. Start a new chat to try the original file again.",
      );
    if (pending(chat))
      return say("Apply or skip the open proposal before requesting another change.");
    return {
      ...say(
        "Here’s the sample refactor with explicit UTF-8 encoding and a more descriptive error.",
      ),
      decision: "pending",
    };
  }
  return say(
    "This offline preview uses sample responses. Try **Explain**, **Review** or **Refactor** to explore the selected code.",
  );
}
