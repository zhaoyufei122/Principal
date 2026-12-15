/** `own: false`: a quota the account lends for other vendors' models (Antigravity's Claude/GPT), not its own. */
export type UsageWindow = { label: string; used_pct: number; resets_at: number | null; detail?: string; own?: boolean };

export type Account = {
  dispatch_block?: string | null;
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
  capable: boolean;  // its CLI can run as one (Claude, DeepSeek, Codex, Kimi, Gemini)
  enabled: boolean;  // kept open (secretary and PIs by default)
  state: "off" | "starting" | "ready" | "busy" | "held" | "failed" | "stopped";
  error: string | null;
};

export type PastSession = { id: string; ended: number; provider?: string; model?: string; effort?: string };

export type SessionInfo = {
  key: string;
  label?: string;
  provider: string;
  model: string;
  effort: string;
  session_id: string;
  state: "idle" | "working" | "external"; // external: a turn Principal did not send
  by?: string | null;  // external: "terminal" (you, in a terminal), "auto" (a scheduled task), "role:<key>" (another role calling its CLI directly)
  busy: boolean;
  console?: ConsoleInfo;
  past_sessions?: PastSession[];
  session_aliases?: Record<string, string>;
  created?: number;
  turn_started?: number | null;
};

export type Msg = {
  role: "user" | "assistant" | "error" | "cancelled" | "system" | "tool" | "thinking" | "changes" | "command" | "sent"; // sent: `lab send` to your phone
  command?: string;                                           // role "command": what was typed (its output is text)
  text: string;
  via?: string;
  label?: string | null;
  mid?: boolean;                                              // a user row typed into a running turn (插话): core says so
  queued?: boolean;                                           // a user row waiting for the running turn to end: core says so
  ts: number;
  turn_id?: string;
  duration_ms?: number;
  detail?: { input?: string; output?: string; ok?: boolean }; // tool rows
  pending?: boolean;                                          // a live tool step still running
  // role "changes": what the turn changed in the lab's files, measured by Principal (core/checkpoints.py)
  files?: { path: string; status: "A" | "M" | "D"; add: number | null; del: number | null }[];
  count?: number;
  lab?: string;
  before?: string;
  after?: string;
  concurrent?: string[];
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
  suspended?: boolean;
  title: string;
  kind: RoleKind;
  duty: string;
  provider: string;
  model: string;
  effort: string;
  key: string;
  state: "idle" | "working" | "external";
  by?: string | null;
  session_id: string;
  past_sessions: PastSession[];
};

export type Lab = {
  id: string; name: string; path: string; created: number; roles: Role[]; open_tasks: number;
  kind?: "lab" | "robot"; robot?: string | null; // a robot's keeper lives in a lab of kind "robot" (robot: its device)
  protected?: string[]; // read-only folders (raw data), relative to the lab folder or absolute
};

/** A long job started with `lab run` (core/runs.py). */
export type Run = {
  id: number;
  name: string;
  command: string;
  cwd: string;
  by: string;
  by_label: string;
  started: number;
  finished?: number;
  status: "running" | "done" | "failed" | "stopped" | "lost";
  exit_code?: number | null;
  pid: number;
};

export type LabRow = {
  ts: number;
  kind: "system" | "user" | "ask" | "reply" | "assign" | "task_done" | "tell" | "report" | "note" | "run" | "run_done" | "run_stop" | "accept" | "reject";
  from?: string;
  to?: string;
  task?: number;
  run?: number;
  ok?: boolean;
  via?: string;   // "terminal": you typed it in the role's terminal
  text: string;
};

export type Task = {
  id: number;
  title: string;
  detail: string;
  owner: string;
  owner_title?: string;
  interrupted?: "copy" | "restart";
  by: string;
  by_label: string;
  status: "todo" | "doing" | "review" | "done" | "failed" | "cancelled" | "paused" | "transferred" | "archived";
  revision?: string;
  activity?: string;
  dispatch_block?: string;
  stale_since?: number;
  review_due?: boolean;
  possible_successor?: number;
  similar_receipt?: number;
  unverified?: boolean;
  receipt_checked?: number;
  receipt_peer?: number;
  receipt_note?: string;
  reminded?: number;
  paused?: number;
  pause_reason?: string;
  archived?: number;
  archive_reason?: string;
  transferred?: number;
  transfer_reason?: string;
  transferred_to?: number;
  transferred_from?: number;
  handoff?: string;
  original_by_label?: string;
  handed_over?: number;
  created: number;
  finished?: number;
  result: string | null;
  criteria?: string | null;    // what the result must satisfy (lab assign --check)
  waiting?: string;            // what an open task waits for, from core's own state
  accepted_by?: string;
  verdict?: string | null;     // the last acceptance note or rejection reason
  rejected?: number;
};

/** A slash command the chat box offers (core/commands.py). */
export type Command = { name: string; desc: string; kind: "principal" | "cli" | "terminal" };

/** Chat apps the secretary is reachable on (core/relay.py), by name: telegram, feishu. */
export type Channels = Record<string, { label: string; connected: boolean }>;

/** What the settings page may know (core/settings.py): never the secrets themselves. */
export type Settings = {
  first_run: boolean;
  telegram: { token_set: boolean; admin_chat_id: number };
  feishu: { app_id: string; secret_set: boolean; bound: boolean };
  deepseek: { key_set: boolean };
  network: { proxy: string; proxy_start_cmd: string };
  labs_root: string;
  clis: Record<string, boolean>;
};

/** A newer release on GitHub (core/update.py). */
export type UpdateInfo = {
  current: string; latest: string; newer: boolean; notes: string; repo: string | null; error: string | null; tag?: string;
};
export type About = { version: string; repo: string | null; system: string; clis: Record<string, string>; warnings: string[] };

/** The company's equipment (core/resources.py): shared by every lab. */
export type ResourceFacts = {
  hostname: string; os: string; arch: string; uptime: number; load: number; cpus: number;
  mem_total: number; mem_free: number; disk_total: number; disk_free: number;
  gpus: { name: string; mem_used: number; mem_total: number; util: number }[];
  cameras: { dev: string; name: string }[]; csi: boolean; serial: string[]; tools: string[];
};
export type Lease = { id?: string; res: string; holder: string; who: string; lab: string | null; purpose: string; heavy: boolean; since: number };
export type Resource = {
  id: string; name: string; kind: string; kind_label: string; note?: string; parent?: string | null; exclusive: boolean;
  ssh?: { host: string; user: string; port: number; key: string } | null;
  status?: { online: boolean; checked: number; error: string | null; facts: ResourceFacts | null } | null;
  leases: Lease[]; queue: Lease[]; photo_ready: boolean; photo?: string;
  agent?: string | null; // a robot's keeper: the id of its lab
};

/** A role's running turn, in one format whatever its CLI (core/live.py): steps shaped like history rows. */
export type Phase = "thinking" | "working" | "searching" | "delegating";
export type Turn = {
  turn_id: string;
  started: number;
  steps: Msg[];
  activity: string | null;   // one line: what it is doing right now
  phase: Phase | null;
  external: boolean;         // a turn Principal did not send (you in its terminal, a scheduled task): only the line is live
  done?: boolean;            // it ended; its steps stay on screen until the history that replaces them is loaded
};

/** One vendor's command-line tool, as core found it (core/health.py): `missing` are options Principal passes that
 *  its help no longer lists. */
/** Whether read-only roles run under the system sandbox on this machine (core/sandbox.py). */
export type Sandbox = { ok: boolean; version: string; error: string };

export type Cli = { vendor: string; name: string; installed: boolean; version: string; missing: string[]; error: string; ok: boolean };

/** Something that waits for you besides approvals (core/attention.py). */
export type Attention = {
  id: string;
  kind: "question" | "failed";
  key: string;               // the role it concerns
  who: string;               // "量化回测 · PI"
  lab: string | null;
  text: string;
  options?: string[];        // question: what the role offers to pick from
  task?: number;             // failed: a task interrupted by a restart or copied mid-turn
  cut?: boolean;             // failed: work was interrupted, the turn itself did not fail
  ts: number;
};

/** A part of a conversation (core/sessions.py page()). */
export type Page = { rows: Msg[]; more: boolean };
