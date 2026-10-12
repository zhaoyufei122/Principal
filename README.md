# Principal

**One principal. Many agents.** 一个 Linux 桌面 APP：你是决策者，一组 AI 替你干活。

- **秘书**：一个持续的 agent 会话。你在 Telegram 或 APP 里说的话原样交给它，它的回复原样发回。
- **员工栏**：本机已登录的 AI 工具和 API，以及剩余额度（Claude、ChatGPT、Kimi、DeepSeek、Gemini）。
- **实验室**（v0.2）：一个项目文件夹，由一位 PI 负责，下面有若干岗位。

APP 打开时秘书和 Telegram bot 在线，关闭后 bot 不应答。完整设计见 [docs/DESIGN.md](docs/DESIGN.md)，品牌见 [docs/BRAND.md](docs/BRAND.md)。

## 打开

从应用菜单打开 **Principal**，或者：

```bash
./principal.sh
```

## 配置

```bash
cp config.example.json config.json
```

| 字段 | 说明 |
|---|---|
| `telegram.bot_token`、`telegram.admin_chat_id` | bot 和你的 chat_id。只认这一个 chat_id |
| `network.proxy` | 外网代理（国内需要）。`network.proxy_start_cmd` 在代理没开时自动运行 |
| `secretary` | 秘书第一次创建时的厂商、模型、effort；之后在 APP 里改 |
| `api_accounts` | API 类账号，比如 DeepSeek 的 key 文件路径 |

`config.json` 含密钥，已在 `.gitignore` 中，不要提交。

## 实验室

在总部点"新建实验室"：新建一个文件夹，或者导入已有项目（比如 `smolvla_realsense`）。每个实验室有一位 PI，可以加复核（只读）和执行岗位，由 Claude 或 Codex 担任，模型和 effort 随时可换。

- 点任何岗位，右栏就切到它的对话。你在这里说的话是**最高优先级指示**，PI 也会收到通知。
- "接续…"：让岗位接着你在终端里开过的 Claude Code / Codex 会话干，原来的上下文都在。
- 岗位之间用 `lab` 命令沟通（`bin/lab --help`），每次往来都在"动态"里，派出去的任务在"任务"里。
- 实验室的长期记忆在项目里的 `.lab/` 文件夹（决策记录、任务板、笔记、动态）。
- **后台运行**：训练、评测用 `lab run "<命令>" --name <名字>` 交给后台，APP 关了也继续跑，结束后结果交回给启动它的岗位。实验室页的"后台运行"标签能看日志、能停止。
- **检查点**：每一轮前后自动记录项目文件，对话里显示这一轮实际改了哪些文件，可以撤销。记录在 `data/checkpoints/`，不在项目里建 `.git`。
- **受保护的文件夹**：实验室页右上角，把原始数据设成只读，任何程序都删不掉、改不了。
- **验收**：`lab assign <成员> "<任务>" --check "<标准>"`，做完先"待验收"，核对后 `lab accept` / `lab reject`；你也能在任务板上直接点。

## 常开终端

秘书和各 PI（由 Claude 或 DeepSeek 担任时）默认常开一个真正的 Claude Code，右栏切到"终端"就能直接操作：`/` 命令、定时任务、后台监控、连接器都照常可用。Telegram、APP 和其他岗位发来的消息会打进这个终端，回复照常交回。其他岗位可以在"⋯"菜单或终端标签里单独打开，也可以关掉。

- 你自己在别的终端里开着同一个会话时，这里不会再开第二个，那边关掉后自动接上。
- 在 APP 里换模型或 effort，终端会在空闲时用新参数重启（会话不变）。
- 原理见 `docs/DESIGN.md` 第 3.3 节。

## 危险操作

秘书和实验室里的 Claude 岗位执行删除、`sudo`、`git push`、结束进程、启动训练这类命令前，会在 Telegram 和 APP 里同时请你确认（Codex 岗位靠沙箱限制）。规则在 `core/hooks/guard_rules.json`。

## 开发

```bash
# 后台（Python 3.12，独立环境）
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -r core/requirements.txt

# 前端（需要 Node 22，装在 ~/.local/opt，不影响系统的 Node 18）
export PATH=$HOME/.local/opt/node-v22.23.3-linux-x64/bin:$PATH
cd app && npm install && node node_modules/electron/install.js && npm run build
```

- 只跑后台（不开窗口）：`.venv/bin/python -m core.main`；`--no-telegram` 让 bot 保持安静。
- 截图检查界面：`PRINCIPAL_SCREENSHOT=/tmp/shot.png PRINCIPAL_THEME=dark ./principal.sh`

## 打开 Chromium 沙箱（建议）

Ubuntu 24.04 限制了沙箱，所以 `principal.sh` 暂时带 `--no-sandbox`。APP 只加载自己的本地页面，风险不大，但最好打开。用 AppArmor 给 Electron 单独放行，重装依赖后依然有效：

```bash
sudo tee /etc/apparmor.d/principal-electron > /dev/null <<'EOF'
abi <abi/4.0>,
include <tunables/global>
profile principal-electron /home/yufei/Desktop/Lab_Supervisor/app/node_modules/electron/dist/electron flags=(unconfined) {
  userns,
  include if exists <local/principal-electron>
}
EOF
sudo apparmor_parser -r /etc/apparmor.d/principal-electron
```

然后去掉 `principal.sh` 里的 `--no-sandbox`。

## 目录

| 路径 | 内容 |
|---|---|
| `core/` | Python 后台：Telegram 中继、会话、确认、额度、本机接口 |
| `app/` | Electron + React 前端 |
| `bin/lab` | 给 agent 用的命令行工具 |
| `secretary/` | 秘书的工作目录，`CLAUDE.md` 是它的说明 |
| `tools/` | 本机工具：GPU、训练进度、相机 |
| `assets/brand/` | Logo |
| `data/` | 运行数据（不提交） |
