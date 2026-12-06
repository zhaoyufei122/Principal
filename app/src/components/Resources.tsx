import { useEffect, useState } from "react";
import { api, errorText } from "../api";
import type { Resource } from "../types";
import { clock } from "../util";
import { ArmIcon, BoxIcon, CameraIcon, LaptopIcon, PlusIcon, RadarIcon, RefreshIcon, RobotIcon, ServerIcon } from "./icons";
import { Button, Field, inputCls, Modal, Select } from "./ui";

export const ICON: Record<string, (p: { className?: string }) => JSX.Element> = {
  local: LaptopIcon, server: ServerIcon, robot: RobotIcon, camera: CameraIcon, lidar: RadarIcon, arm: ArmIcon, other: BoxIcon,
};
const ATTACHED = new Set(["camera", "lidar", "arm"]); // added before robots had keepers: plugged into another device

export const ago = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 60 ? "刚刚" : s < 3600 ? `${Math.floor(s / 60)} 分钟前` : s < 86400 ? `${Math.floor(s / 3600)} 小时前` : clock(ts);
};
export const span = (ts: number) => {
  const m = Math.floor((Date.now() / 1000 - ts) / 60);
  return m < 60 ? `${m} 分钟` : `${Math.floor(m / 60)} 小时${m % 60 ? ` ${m % 60} 分` : ""}`;
};
export const gb = (mb: number) => `${(mb / 1024).toFixed(mb < 10240 ? 1 : 0)}G`;

/** Why ssh could not get in, in words. */
export function why(error: string | null | undefined): string {
  const e = error ?? "";
  if (/timed out/i.test(e)) return "连不上（超时：关机了，或不在这个网络里）";
  if (/No route to host|Network is unreachable/i.test(e)) return "网络不通";
  if (/Connection refused/i.test(e)) return "开着，但没开 SSH";
  if (/Permission denied/i.test(e)) return "进不去：密钥不对";
  if (/Could not resolve/i.test(e)) return "地址不对";
  if (/Host key verification failed|REMOTE HOST IDENTIFICATION/i.test(e)) return "它的身份变了（重装过系统？）";
  return e || "连不上";
}

/** One line of what it has right now: GPU load for training machines, else CPU and memory; cameras. */
export function factsLine(r: Resource): string {
  const f = r.status?.facts;
  if (!f) return r.status?.online === false ? `离线 · ${why(r.status.error)}` : "";
  const bits: string[] = [];
  if (f.gpus.length) bits.push(f.gpus.map((g) => `显卡 ${g.util}% · ${gb(g.mem_used)}/${gb(g.mem_total)}`).join("，"));
  else bits.push(`${f.cpus} 核 · 负载 ${f.load.toFixed(1)}`);
  bits.push(`内存余 ${gb(f.mem_free)}`);
  if (f.cameras.length || f.csi) bits.push(`摄像头 ${f.cameras.length + (f.csi ? 1 : 0)}`);
  return bits.join(" · ");
}

export function where(r: Resource, all: Resource[]): string {
  if (r.kind === "local") return "运行 Principal 的这台电脑";
  if (r.parent) return `接在${all.find((x) => x.id === r.parent)?.name ?? "另一台设备"}上`;
  return r.ssh ? `${r.ssh.user ? `${r.ssh.user}@` : ""}${r.ssh.host}${r.ssh.port && r.ssh.port !== 22 ? `:${r.ssh.port}` : ""}` : "";
}

/** A section heading with a button that checks its devices now. */
export function SectionHead({ title, note, ids }: { title: string; note: string; ids: string[] }) {
  const [checking, setChecking] = useState(false);
  const check = async () => {
    setChecking(true);
    try { await Promise.all(ids.map((id) => api.checkResources(id))); } catch { /* shown on the cards */ } finally { setChecking(false); }
  };
  return (
    <div className="flex items-baseline justify-between">
      <h2 className="text-[13px] font-semibold">{title} <span className="ml-1 font-normal text-muted">{note}</span></h2>
      {ids.length > 0 && (
        <button onClick={check} disabled={checking} title="现在检查它们在不在线"
                className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] text-muted hover:bg-sunken hover:text-ink disabled:opacity-60">
          <RefreshIcon className={`h-3 w-3 ${checking ? "animate-spin" : ""}`} /> {checking ? "检查中…" : "检查"}
        </button>
      )}
    </div>
  );
}

/** HQ: the servers (this computer, GPU servers) every lab shares: whether each is up, its load, who uses it, who waits. */
export function ResourcesSection({ resources }: { resources: Resource[] }) {
  const [open, setOpen] = useState<string | "new" | null>(null);
  const servers = resources.filter((r) => r.kind !== "robot");
  const shown = open && open !== "new" ? servers.find((r) => r.id === open) : null;
  return (
    <section className="mt-8">
      <SectionHead title="服务器" note="各实验室共用，开训练要排队" ids={servers.map((r) => r.id)} />
      <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-3">
        {servers.map((r) => <ResourceCard key={r.id} r={r} all={resources} onOpen={() => setOpen(r.id)} />)}
        <button onClick={() => setOpen("new")}
                className="flex min-h-[112px] flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line text-muted hover:border-accent/40 hover:text-ink">
          <PlusIcon />
          <span className="text-[12.5px]">添加服务器</span>
        </button>
      </div>
      {open === "new" && <ResourceForm all={resources} onClose={() => setOpen(null)} />}
      {shown && <ResourceModal r={shown} all={resources} onClose={() => setOpen(null)} />}
    </section>
  );
}

function ResourceCard({ r, all, onOpen }: { r: Resource; all: Resource[]; onOpen: () => void }) {
  const Icon = ICON[r.kind] ?? BoxIcon;
  const online = r.status?.online;
  const using = r.leases[0];
  return (
    <button onClick={onOpen}
            className="flex flex-col rounded-2xl border border-line bg-panel px-4 py-3 text-left shadow-card transition hover:border-accent/40">
      <div className="flex items-center gap-3">
        <div className="relative grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-sunken text-ink2">
          <Icon className="h-[18px] w-[18px]" />
          <span title={online ? "在线" : online === false ? "离线" : "还没检查"}
                className={`absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-panel ${online ? "bg-good" : online === false ? "bg-muted" : "bg-line"}`} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-[13.5px] font-semibold">{r.name}</span>
            {r.kind_label !== r.name && <span className="shrink-0 rounded bg-sunken px-1 text-[10px] text-ink2">{r.kind_label}</span>}
          </div>
          <div className="truncate text-[11px] text-muted">{where(r, all)}</div>
        </div>
      </div>
      <div className={`mt-2 truncate text-[11.5px] ${online === false ? "text-muted" : "text-ink2"}`}>
        {factsLine(r) || "还没检查"}
      </div>
      <div className="mt-1 truncate text-[11.5px]">
        {using
          ? <span className="text-accent">{using.who} 在用：{using.purpose} · {span(using.since)}{r.leases.length > 1 ? ` 等 ${r.leases.length} 个` : ""}</span>
          : <span className="text-muted">空闲</span>}
        {r.queue.length > 0 && <span className="ml-1.5 rounded-full bg-human-soft px-1.5 text-[10.5px] text-human">排队 {r.queue.length}</span>}
      </div>
    </button>
  );
}

/** A device up close: what it has, who uses it and who waits, what was done on it; edit, check, take back. */
export function ResourceModal({ r, all, onClose, onEdit }: { r: Resource; all: Resource[]; onClose: () => void; onEdit?: () => void }) {
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState<{ ts: number; who: string; what: string; detail: string }[]>([]);
  const [checking, setChecking] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { api.resourceHistory(r.id).then(setHistory).catch(() => {}); }, [r.id, r.leases.length]);
  if (editing) return <ResourceForm all={all} edit={r} onClose={() => setEditing(false)} />;
  const f = r.status?.facts;
  const check = async () => {
    setChecking(true);
    try { await api.checkResources(r.id); } finally { setChecking(false); }
  };
  const remove = async () => {
    if (!confirm(r.kind === "robot" ? `删除机器人「${r.name}」？它的负责人也一起移除（开发目录和记录留在硬盘上）。`
      : `删除「${r.name}」？各实验室就不能再用它了。`)) return;
    try { await api.removeResource(r.id); onClose(); } catch (e) { setErr(errorText(e)); }
  };
  const row = (k: string, v: React.ReactNode) => v ? <div className="flex gap-3"><span className="w-16 shrink-0 text-muted">{k}</span><span className="min-w-0 break-words">{v}</span></div> : null;
  return (
    <Modal title={r.name} onClose={onClose}
           footer={<>
             {r.kind !== "local" && <button onClick={remove} className="mr-auto text-[12px] text-muted hover:text-critical">删除</button>}
             <Button onClick={() => (onEdit ? onEdit() : setEditing(true))}>修改</Button>
             <Button onClick={check} disabled={checking}>{checking ? "检查中…" : "检查"}</Button>
             <Button kind="primary" onClick={onClose}>好</Button>
           </>}>
      <div className="space-y-4 text-[12.5px] leading-5">
        <div className="flex items-center gap-2">
          <span className={`h-2 w-2 rounded-full ${r.status?.online ? "bg-good" : r.status?.online === false ? "bg-muted" : "bg-line"}`} />
          <span>{r.status?.online ? "在线" : r.status?.online === false ? "离线" : "还没检查"}</span>
          {r.status && <span className="text-muted">· {ago(r.status.checked)}检查</span>}
          <span className="text-muted">· {r.kind_label}{r.kind === "robot" ? "" : r.exclusive ? " · 独占" : " · 共用"}</span>
        </div>
        {r.status?.online === false && <div className="rounded-lg bg-sunken px-3 py-2 text-[12px] text-ink2">{why(r.status.error)}<div className="mt-0.5 text-[11px] text-muted">{r.status.error}</div></div>}
        <div className="space-y-1">
          {row("连接", where(r, all))}
          {row("说明", r.note)}
          {f && row("系统", `${f.os || "?"} · ${f.arch} · ${f.hostname}`)}
          {f && row("处理器", `${f.cpus} 核 · 负载 ${f.load.toFixed(2)}`)}
          {f && row("内存", `可用 ${gb(f.mem_free)} / ${gb(f.mem_total)}`)}
          {f && row("磁盘", `可用 ${f.disk_free}G / ${f.disk_total}G`)}
          {f && f.gpus.length > 0 && row("显卡", f.gpus.map((g) => `${g.name}：${g.util}% · 显存 ${gb(g.mem_used)}/${gb(g.mem_total)}`).join("\n"))}
          {f && row("摄像头", [...f.cameras.map((c) => `${c.name}（${c.dev}）`), ...(f.csi ? ["排线摄像头"] : [])].join("、") || "没有")}
          {f && f.serial.length > 0 && row("串口", f.serial.join("、"))}
          {f && row("能拍照", r.photo_ready ? "能" : "不能（没有摄像头或拍照工具）")}
        </div>
        <div>
          <div className="mb-1.5 font-medium text-ink2">谁在用</div>
          {r.leases.length === 0 && r.queue.length === 0 && <div className="text-muted">没人在用。</div>}
          <div className="space-y-1.5">
            {r.leases.map((l, i) => (
              <div key={l.id ?? i} className="flex items-center gap-2 rounded-lg bg-sunken/70 px-3 py-1.5">
                <span className="min-w-0 flex-1 truncate">{l.who}：{l.purpose}{l.heavy ? "（重活）" : ""} · {span(l.since)}</span>
                <button onClick={() => l.id && api.releaseResource(r.id, l.id).catch(() => {})} title="收回这一条：它会被告知不要再用"
                        className="shrink-0 text-[11.5px] text-muted hover:text-critical">收回</button>
              </div>
            ))}
            {r.queue.map((q, i) => (
              <div key={`q${i}`} className="rounded-lg px-3 py-1 text-ink2 ring-1 ring-line">排队 {i + 1}：{q.who} · {q.purpose}</div>
            ))}
          </div>
        </div>
        {history.length > 0 && (
          <div>
            <div className="mb-1.5 font-medium text-ink2">用过</div>
            <div className="max-h-40 space-y-1 overflow-y-auto text-[11.5px] text-ink2">
              {[...history].reverse().map((h, i) => (
                <div key={i} className="truncate" title={h.detail}><span className="text-muted">{clock(h.ts)}</span> {h.who} {h.what}：{h.detail}</div>
              ))}
            </div>
          </div>
        )}
        {err && <div className="text-[12px] text-critical">{err}</div>}
      </div>
    </Modal>
  );
}

/** The SSH keys on this computer, for the connection fields; the first one preselected for a new device. */
export function useKeys(preselect: (k: string) => void) {
  const [keys, setKeys] = useState<string[]>([]);
  useEffect(() => {
    api.resources().then((r) => { setKeys(r.keys); if (r.keys.length) preselect(r.keys[0]); }).catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return keys;
}

/** Address, port and key of a device reached over SSH. */
export function SshFields({ host, setHost, port, setPort, keyPath, setKey, keys }: {
  host: string; setHost: (v: string) => void; port: string; setPort: (v: string) => void;
  keyPath: string; setKey: (v: string) => void; keys: string[];
}) {
  return (
    <>
      <div className="flex gap-2">
        <div className="flex-1"><Field label="地址"><input className={inputCls} value={host} onChange={(e) => setHost(e.target.value)} placeholder="pi@192.168.1.20" /></Field></div>
        <div className="w-20"><Field label="端口"><input className={inputCls} value={port} onChange={(e) => setPort(e.target.value)} /></Field></div>
      </div>
      <Field label="密钥" hint="用你电脑上已有的 SSH 密钥登录，不用密码。">
        <Select value={keyPath} onChange={setKey} className="w-full" buttonClass={`${inputCls} text-left`}
                options={[...keys.map((k) => ({ value: k, label: k })), { value: "", label: "让 ssh 自己找（~/.ssh/config）" }]} />
      </Field>
    </>
  );
}

/** Add a server, or change one: how to reach it (ssh with a key). Devices added before robots had keepers
 *  (a camera plugged into another device) keep their own kind and connection here. */
function ResourceForm({ all, edit, onClose }: { all: Resource[]; edit?: Resource; onClose: () => void }) {
  const kind = edit?.kind ?? "server";
  const [name, setName] = useState(edit?.name ?? "");
  const [how, setHow] = useState<"ssh" | "parent">(edit?.parent ? "parent" : ATTACHED.has(edit?.kind ?? "") && !edit?.ssh ? "parent" : "ssh");
  const [host, setHost] = useState(edit?.ssh ? `${edit.ssh.user ? `${edit.ssh.user}@` : ""}${edit.ssh.host}` : "");
  const [port, setPort] = useState(String(edit?.ssh?.port ?? 22));
  const [key, setKey] = useState(edit?.ssh?.key ?? "");
  const keys = useKeys((k) => { if (!edit) setKey((cur) => cur || k); });
  const [parent, setParent] = useState(edit?.parent ?? "");
  const [exclusive, setExclusive] = useState<boolean>(edit?.exclusive ?? false);
  const attached = ATTACHED.has(kind);
  const [note, setNote] = useState(edit?.note ?? "");
  const [photo, setPhoto] = useState(edit?.photo ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [result, setResult] = useState<Resource | null>(null);
  const hosts = all.filter((r) => r.id !== edit?.id && (r.kind === "local" || r.ssh));
  const save = async () => {
    setBusy(true); setErr(""); setResult(null);
    try {
      const saved = await api.saveResource({
        id: edit?.id, name, kind, note, exclusive, photo: photo || undefined,
        ssh: kind === "local" || how === "parent" ? null : { host, port: Number(port) || 22, key },
        parent: how === "parent" ? parent : null,
      });
      const after = (await api.checkResources(saved.id)).resources.find((r) => r.id === saved.id) ?? null;
      setResult(after);
      if (after?.status?.online) setTimeout(onClose, 1200);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Modal title={edit ? `修改：${edit.name}` : "添加服务器"} onClose={onClose}
           footer={<><Button onClick={onClose}>{result ? "关闭" : "取消"}</Button>
                     <Button kind="primary" onClick={save} disabled={busy || !name.trim()}>{busy ? "连接中…" : result ? "再试一次" : "保存并连接"}</Button></>}>
      <div className="space-y-3">
        <p className="text-[12px] leading-5 text-muted">
          添加后它就是公司的财产，各实验室都能用。训练这种重活同一时间只给一个实验室，其他的排队。机器人请在「机器人」里添加：它会有自己的负责人。
        </p>
        <Field label="名字" hint="大家叫它的名字，比如「A100 服务器」「实验室台式机」。">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="A100 服务器" autoFocus />
        </Field>
        {kind !== "local" && (
          <>
            {attached && (
              <div className="flex gap-1.5 text-[12px]">
                {(["ssh", "parent"] as const).map((h) => (
                  <button key={h} onClick={() => setHow(h)} disabled={h === "parent" && !hosts.length}
                          className={`rounded-lg px-2.5 py-1 ring-1 disabled:opacity-40 ${how === h ? "bg-accent-soft text-accent ring-accent/40" : "text-ink2 ring-line hover:bg-sunken"}`}>
                    {h === "ssh" ? "用 SSH 连" : "插在另一台设备上"}
                  </button>
                ))}
              </div>
            )}
            {how === "ssh" ? (
              <SshFields host={host} setHost={setHost} port={port} setPort={setPort} keyPath={key} setKey={setKey} keys={keys} />
            ) : (
              <Field label="插在哪台设备上" hint="它的命令（比如拍照）在那台设备上执行。">
                <Select value={parent} onChange={setParent} className="w-full" buttonClass={`${inputCls} text-left`}
                        options={[{ value: "", label: "选一台…" }, ...hosts.map((h) => ({ value: h.id, label: h.name }))]} />
              </Field>
            )}
          </>
        )}
        <label className="flex items-center gap-2 text-[12.5px] text-ink2">
          <input type="checkbox" checked={exclusive} onChange={(e) => setExclusive(e.target.checked)} className="accent-[rgb(var(--accent))]" />
          独占：同一时间只给一个实验室用，轻活也排队
        </label>
        <Field label="说明（可选）"><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} placeholder="比如：学校机房，4 张 A100" /></Field>
        {(kind === "camera" || kind === "local") && (
          <Field label="拍照命令（可选）" hint="不填就自动选：检测到摄像头后用 rpicam-still、fswebcam 或 ffmpeg。{out} 是照片存放的位置。">
            <input className={inputCls} value={photo} onChange={(e) => setPhoto(e.target.value)} placeholder="fswebcam -d /dev/video0 -r 1280x720 --no-banner {out}" />
          </Field>
        )}
        {result && (
          <div className={`rounded-lg px-3 py-2 text-[12px] ${result.status?.online ? "bg-good/10 text-good" : "bg-sunken text-ink2"}`}>
            {result.status?.online ? `连上了：${factsLine(result)}` : `保存了，但${why(result.status?.error)}`}
          </div>
        )}
        {err && <div className="text-[12px] text-critical">{err}</div>}
      </div>
    </Modal>
  );
}
