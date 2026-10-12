import { useEffect, useState } from "react";
import { api, errorText } from "../api";
import type { Settings } from "../types";
import { Button, Field, inputCls, Modal } from "./ui";

const CLI_NAMES: [string, string][] = [
  ["claude", "Claude Code"], ["codex", "Codex（ChatGPT）"], ["agy", "Gemini（Antigravity CLI）"], ["kimi", "Kimi CLI"],
];

/** Settings, and the welcome on first run. Secrets are write-only: the page only learns whether they are set. */
export function SettingsModal({ onClose }: { onClose: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [form, setForm] = useState({ telegram_token: "", telegram_chat_id: "", deepseek_key: "", proxy: "", proxy_start_cmd: "", labs_root: "" });
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.settings().then((v) => {
      setS(v);
      setForm((f) => ({ ...f, telegram_chat_id: v.telegram.admin_chat_id ? String(v.telegram.admin_chat_id) : "",
                        proxy: v.network.proxy, proxy_start_cmd: v.network.proxy_start_cmd, labs_root: v.labs_root }));
    }).catch((e) => setError(errorText(e)));
  }, []);

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  const save = async (extra: Record<string, unknown> = {}) => {
    setBusy(true); setError("");
    try {
      setS(await api.saveSettings({ ...form, ...extra }));
      setForm((f) => ({ ...f, telegram_token: "", deepseek_key: "" }));
      setSaved(true);
    } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };

  const first = s?.first_run;
  return (
    <Modal title={first ? "欢迎使用 Principal" : "设置"} onClose={onClose}
           footer={saved
             ? <><span className="mr-auto text-[12px] text-ink2">已保存。重启 APP 后生效。</span>
                 <Button onClick={onClose}>稍后</Button>
                 <Button kind="primary" onClick={() => window.principal.relaunch()}>现在重启</Button></>
             : <><Button onClick={() => (first ? save() : onClose())}>{first ? "先跳过" : "取消"}</Button>
                 <Button kind="primary" disabled={busy || !s} onClick={() => save()}>{busy ? "保存中…" : "保存"}</Button></>}>
      <div className="max-h-[62vh] space-y-5 overflow-y-auto pr-1">
        {first && (
          <p className="text-[12.5px] leading-5 text-ink2">
            Principal 不需要另外的账号：它用的是你电脑上已经登录好的 AI 工具，额度也是你自己的。下面这些都可以以后再填。
          </p>
        )}
        <section>
          <div className="mb-1.5 text-[12px] font-medium text-ink2">本机的 AI 工具</div>
          <div className="divide-y divide-line rounded-xl ring-1 ring-line">
            {CLI_NAMES.map(([id, name]) => (
              <div key={id} className="flex items-center gap-2 px-3 py-2 text-[12.5px]">
                <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${s?.clis[id] ? "bg-good" : "bg-line"}`} />
                <span className="w-44 shrink-0">{name}</span>
                <span className="text-[11.5px] text-muted">{s?.clis[id] ? "已安装" : "没装（装好并登录后重启 APP，安装方法见 README）"}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-2.5">
          <div className="flex items-baseline justify-between">
            <div className="text-[12px] font-medium text-ink2">Telegram（可选：在手机上和秘书说话）</div>
            {s?.telegram.token_set && <button onClick={() => save({ telegram_off: true })} className="text-[11.5px] text-muted hover:text-critical">关掉 Telegram</button>}
          </div>
          <Field label="Bot token" hint="在 Telegram 里找 @BotFather，发 /newbot 新建一个 bot，把它给的 token 贴在这里。">
            <input className={inputCls} type="password" value={form.telegram_token} onChange={set("telegram_token")}
                   placeholder={s?.telegram.token_set ? "已设置（留空就不变）" : "123456789:AAE…"} autoComplete="off" />
          </Field>
          <Field label="你的 chat id" hint="只有这个 id 发的消息会被理会。在 Telegram 里问 @userinfobot 就能看到。">
            <input className={inputCls} value={form.telegram_chat_id} onChange={set("telegram_chat_id")} placeholder="一串数字" />
          </Field>
        </section>

        <section>
          <Field label="DeepSeek API key（可选：让 DeepSeek 也能担任岗位）"
                 hint="在 platform.deepseek.com 创建。只存在本机的 data/ 里，不会上传。需要本机装有 Claude Code。">
            <input className={inputCls} type="password" value={form.deepseek_key} onChange={set("deepseek_key")}
                   placeholder={s?.deepseek.key_set ? "已设置（留空就不变）" : "sk-…"} autoComplete="off" />
          </Field>
        </section>

        <section className="space-y-2.5">
          <div className="text-[12px] font-medium text-ink2">网络（可选）</div>
          <Field label="代理" hint="连不上 Telegram 或各家 AI 时填，比如 http://127.0.0.1:7890。AI 工具也会走这个代理。">
            <input className={inputCls} value={form.proxy} onChange={set("proxy")} placeholder="不用代理就留空" />
          </Field>
          <Field label="代理没开时运行的命令" hint="比如 clashon -s。不需要就留空。">
            <input className={inputCls} value={form.proxy_start_cmd} onChange={set("proxy_start_cmd")} />
          </Field>
        </section>

        <section>
          <Field label="新建实验室默认放在">
            <input className={inputCls} value={form.labs_root} onChange={set("labs_root")} placeholder="~/Desktop" />
          </Field>
        </section>
        {error && <div className="text-[12px] text-critical">{error}</div>}
      </div>
    </Modal>
  );
}
