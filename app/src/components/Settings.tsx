import { useEffect, useState } from "react";
import { api, errorText } from "../api";
import { useStore } from "../store";
import type { Settings } from "../types";
import { Button, Field, inputCls, Modal } from "./ui";

const CLI_NAMES: [string, string][] = [
  ["claude", "Claude Code"], ["codex", "Codex（ChatGPT）"], ["agy", "Gemini（Antigravity CLI）"], ["kimi", "Kimi CLI"],
];

/** Settings, and the welcome on first run. Secrets are write-only: the page only learns whether they are set. */
export function SettingsModal({ onClose }: { onClose: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const clis = useStore((st) => st.clis);
  const [form, setForm] = useState({ feishu_app_id: "", feishu_app_secret: "", telegram_token: "", telegram_chat_id: "",
                                     deepseek_key: "", proxy: "", proxy_start_cmd: "", labs_root: "" });
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.settings().then((v) => {
      setS(v);
      setForm((f) => ({ ...f, feishu_app_id: v.feishu.app_id,
                        telegram_chat_id: v.telegram.admin_chat_id ? String(v.telegram.admin_chat_id) : "",
                        proxy: v.network.proxy, proxy_start_cmd: v.network.proxy_start_cmd, labs_root: v.labs_root }));
    }).catch((e) => setError(errorText(e)));
  }, []);

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  const save = async (extra: Record<string, unknown> = {}) => {
    setBusy(true); setError("");
    try {
      setS(await api.saveSettings({ ...form, ...extra }));
      setForm((f) => ({ ...f, feishu_app_secret: "", telegram_token: "", deepseek_key: "" }));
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
            {CLI_NAMES.map(([id, name]) => {
              const c = clis.find((x) => x.vendor === id);  // core's check of this CLI (core/health.py)
              const bad = !!c && c.installed && !c.ok;
              return (
                <div key={id} className="flex items-center gap-2 px-3 py-2 text-[12.5px]">
                  <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${bad ? "bg-human" : s?.clis[id] ? "bg-good" : "bg-line"}`} />
                  <span className="w-44 shrink-0">{name}</span>
                  <span className={`text-[11.5px] ${bad ? "text-human" : "text-muted"}`}>
                    {bad ? c.error || `更新后不再有这些参数：${c.missing.join(" ")}，用它的岗位可能出错`
                      : s?.clis[id] ? `已安装${c?.version ? ` · ${c.version}` : ""}` : "没装（装好并登录后重启 APP，安装方法见 README）"}
                  </span>
                </div>
              );
            })}
          </div>
        </section>

        <section className="space-y-2.5">
          <div className="flex items-baseline justify-between">
            <div className="text-[12px] font-medium text-ink2">飞书（可选：在手机上和秘书说话，国内不用代理）</div>
            {s?.feishu.secret_set && <button onClick={() => save({ feishu_off: true })} className="text-[11.5px] text-muted hover:text-critical">关掉飞书</button>}
          </div>
          <FeishuSteps />
          <Field label="App ID">
            <input className={inputCls} value={form.feishu_app_id} onChange={set("feishu_app_id")} placeholder="cli_…" autoComplete="off" />
          </Field>
          <Field label="App Secret">
            <input className={inputCls} type="password" value={form.feishu_app_secret} onChange={set("feishu_app_secret")}
                   placeholder={s?.feishu.secret_set ? "已设置（留空就不变）" : "和 App ID 在同一页"} autoComplete="off" />
          </Field>
          {s?.feishu.secret_set && (
            <div className="flex items-center gap-1.5 text-[11.5px] text-muted">
              <span className={`h-1.5 w-1.5 rounded-full ${s.feishu.bound ? "bg-good" : "bg-line"}`} />
              {s.feishu.bound
                ? <>已绑定你的飞书账号，机器人只听你的。<button onClick={() => save({ feishu_unbind: true })} className="hover:text-critical">解绑</button></>
                : "重启 APP 后，在飞书里给机器人发一句话，就会绑定你的账号。"}
            </div>
          )}
        </section>

        <section className="space-y-2.5">
          <div className="flex items-baseline justify-between">
            <div className="text-[12px] font-medium text-ink2">Telegram（可选：在手机上和秘书说话，国内要代理）</div>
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

/** How to make the Feishu bot, folded until asked for. */
function FeishuSteps() {
  return (
    <details className="group rounded-xl bg-sunken/60 px-3 py-2 text-[11.5px] leading-5 text-ink2 ring-1 ring-line">
      <summary className="cursor-pointer list-none text-muted hover:text-ink">
        <span className="inline-block transition-transform group-open:rotate-90">›</span> 怎么创建飞书机器人（约 5 分钟）
      </summary>
      <ol className="mt-1.5 list-decimal space-y-1 pl-4">
        <li>电脑上打开 <a href="https://open.feishu.cn/app" target="_blank" rel="noreferrer" className="text-accent hover:underline">飞书开放平台</a>（用手机飞书扫码登录），创建「企业自建应用」，名字随意（比如"秘书"）。</li>
        <li>「添加应用能力」里加上「机器人」。</li>
        <li>「权限管理」开通：<code>im:message</code>、<code>im:message.p2p_msg:readonly</code>、<code>im:resource</code>。</li>
        <li>「凭证与基础信息」里的 App ID 和 App Secret 填在下面，保存并重启 APP，等总部显示「飞书 已连接」。</li>
        <li>「事件与回调」→ 事件配置：订阅方式选「使用长连接接收事件」，保存；添加事件「接收消息 im.message.receive_v1」。回调配置：同样选长连接，添加「卡片回传交互 card.action.trigger」。保存时提示"未建立长连接"，就是上一步还没连上。</li>
        <li>「版本管理与发布」创建版本，可用范围选你自己，发布。</li>
        <li>手机飞书里搜这个机器人的名字，给它发一句话，就绑定好了。</li>
      </ol>
    </details>
  );
}
