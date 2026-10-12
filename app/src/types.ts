export type UsageWindow = { label: string; used_pct: number; resets_at: number | null; detail?: string };

export type Account = {
  id: string;
  provider: string;
  name: string;
  kind: "cli" | "api";
  plan: string | null;
  status: "ok" | "stale" | "error";
  windows: UsageWindow[];
  balance: { amount: number; currency: string; label?: string; total?: number } | null;
  updated_at: number | null;
  note: string | null;
};

/** The role's always-on terminal (core/console.py). */
export type ConsoleInfo = {
  capable: boolean;  // its CLI can run as one (Claude, DeepSeek so far)
  enabled: boolean;  // kept open (secretary and PIs by default)
  state: "off" | "starting" | "ready" | "busy" | "held" | "failed" | "stopped";
  error: string | null;
};

export type SessionInfo = {
  key: string;
  label?: string;
  provider: string;
  model: string;
  effort: string;
  session_id: string;
  state: "idle" | "working" | "external"; // external: a turn Principal did not send
  by?: "terminal" | "auto" | null;        // external: you typed it in a terminal, or a scheduled task
  busy: boolean;
  console?: ConsoleInfo;
  past_sessions?: { id: string; ended: number }[];
  turn_started?: number | null;
};

export type Msg = {
  role: "user" | "assistant" | "error" | "cancelled" | "system" | "tool" | "thinking";
  text: string;
  via?: string;
  label?: string | null;
  ts: number;
  turn_id?: string;
  duration_ms?: number;
  detail?: { input?: string; output?: string; ok?: boolean }; // tool rows
  pending?: boolean;                                          // a live tool step still running
};

export type Approval = {
  id: string;
  info: { session_key: string; label: string; command: string; cwd: string; why?: string };
  ts: number;
};

export type CoreInfo = { port: number; token: string; attached: boolean } | { error: string };

export type ModelInfo = { id: string; name: string; efforts?: string[] };
export type ProviderInfo = { name: string; icon: string; models: ModelInfo[]; efforts: string[] };
export type Catalog = Record<string, ProviderInfo>;

export type RoleKind = "pi" | "worker" | "reviewer";
export type Role = {
  id: string;
  title: string;
  kind: RoleKind;
  duty: string;
  provider: string;
  model: string;
  effort: string;
  key: string;
  state: "idle" | "working" | "external";
  by?: "terminal" | "auto" | null;
  session_id: string;
  past_sessions: { id: string; ended: number }[];
};

export type Lab = { id: string; name: string; path: string; created: number; roles: Role[]; open_tasks: number };

export type LabRow = {
  ts: number;
  kind: "system" | "user" | "ask" | "reply" | "assign" | "task_done" | "tell" | "report" | "note";
  from?: string;
  to?: string;
  task?: number;
  ok?: boolean;
  text: string;
};

export type Task = {
  id: number;
  title: string;
  detail: string;
  owner: string;
  by_label: string;
  status: "todo" | "doing" | "done" | "failed" | "cancelled";
  created: number;
  finished?: number;
  result: string | null;
};
