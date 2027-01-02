export type Profile = {
  name: string;
  model?: string;
  url?: string;
  auth?: boolean;
  effort?: string;
};
export type Keys = Record<string, { variable: string; source: string }>;
export type Settings = {
  profile: Profile;
  policy: string;
  modes: string[];
  agents: Record<string, string>;
  direct: string[];
  efforts: string[];
  credentials: Keys;
  canStoreKeys: boolean;
};
export type Diagnostics = {
  text: string;
  updates: string;
  models: Record<string, string>;
  versions: Record<string, string>;
  credentials: Keys;
};
type Result = Partial<Diagnostics & Settings> & { error?: string; catalog?: string[] };

export type ManagerAPI = {
  initial(): Promise<Settings>;
  perform(action: string, data: object): Promise<Result>;
  progress(): Promise<string>;
};

export function route(p: Profile, agents: Settings["agents"]) {
  if (p.name in agents) return "CLI";
  if (p.name === "Ollama") return p.model?.toLowerCase().includes("cloud") ? "Cloud" : "Local";
  if (p.name === "Compatible") {
    try {
      const host = new URL(p.url || "").hostname;
      return ["localhost", "127.0.0.1", "[::1]"].includes(host) ? "Local" : "Remote";
    } catch {
      return "Setup";
    }
  }
  return "Cloud";
}
