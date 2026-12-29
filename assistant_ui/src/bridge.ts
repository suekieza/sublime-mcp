export type Proposal = {
  diff: string;
  summary: string;
  index: number;
  total: number;
  approved: number;
  applying: boolean;
  canFollowUp: boolean;
  scope: string;
  otherTargets: { title: string; approved: number; pending: boolean }[];
};
export type EditorState = {
  revision: number;
  epoch: number;
  text: string;
  provider: string;
  model: string;
  route: string;
  providers: string[];
  title: string;
  mode: string;
  scope: string;
  scopes: string[];
  plan: boolean;
  messages: [string, string][];
  busy: boolean;
  progress: string;
  notice: string;
  choosing: boolean;
  picker: null | {
    field: string;
    hint: string;
    name: string;
    models: string[];
    effort: string;
    auth: boolean;
  };
  history: boolean;
  chats: string[];
  number: number;
  local: boolean | null;
  review: Proposal | null;
};
type EventData = Pick<EditorState, "revision" | "epoch" | "text"> & { action: string };
export type Bridge = {
  receive(): Promise<EditorState | { docked: boolean } | null>;
  send(event: EventData): Promise<void>;
};
declare global {
  interface Window {
    pywebview?: { api: Bridge };
  }
}
