export type UsageWindow = { label: string; used_pct: number; resets_at: number | null; detail?: string };

export type Account = {
  id: string;
  provider: string;
  name: string;
  kind: "cli" | "api";
  plan: string | null;
  status: "ok" | "stale" | "error";
  windows: UsageWindow[];
  balance: { amount: number; currency: string } | null;
  updated_at: number | null;
  note: string | null;
};

export type SessionInfo = {
  key: string;
  label?: string;
  provider: string;
  model: string;
  effort: string;
  session_id: string;
  state: "idle" | "working";
  busy: boolean;
};

export type Msg = {
  role: "user" | "assistant" | "error" | "cancelled";
  text: string;
  via?: string;
  label?: string | null;
  ts: number;
  turn_id?: string;
  duration_ms?: number;
};

export type Approval = {
  id: string;
  info: { session_key: string; label: string; command: string; cwd: string };
  ts: number;
};

export type CoreInfo = { port: number; token: string; attached: boolean } | { error: string };
