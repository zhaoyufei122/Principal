# Principal

**One principal. Many agents.**

> A Linux desktop app where you are the one decision maker and a team of AI agents (Claude Code, Codex, Gemini, Kimi, DeepSeek) works for you: a secretary you can talk to from Telegram, and labs (project folders) each run by a PI agent with its own members. It uses the AI CLIs already logged in on your machine. MIT licensed. The interface and docs are in Chinese for now.

一个 Linux 桌面 APP：**你是唯一的决策者，一组 AI 替你干活。**

- **秘书**：一个一直在的 AI 会话。你在 Telegram 或 APP 里说的话原样交给它，它的回复原样发回。
- **实验室**：一个项目文件夹，由一位 PI（AI）负责，下面有执行、复核等岗位。岗位之间用 `lab` 命令协作，派任务、验收、上报都有记录。
- **员工栏**：本机已登录的 AI 工具和它们剩余的额度。
- **你随时介入**：直接对任何岗位下指示（最高优先级），随时叫停；危险操作先请示你。

它不需要另外的账号或服务器：用的是你电脑上已经登录好的 AI 工具，额度也是你自己的。APP 打开时一切运行，关掉就全停（交给后台运行的长任务除外）。

设计和原理：[docs/DESIGN.md](docs/DESIGN.md) · 给别人看的概览：[docs/Principal_设计概览.md](docs/Principal_设计概览.md) · 版本记录：[CHANGELOG.md](CHANGELOG.md)

---

## 安装

**需要**：
- Linux 桌面（在 Ubuntu 24.04 上开发）
- [uv](https://docs.astral.sh/uv/)（Python 环境工具）：`curl -LsSf https://astral.sh/uv/install.sh | sh`
- 至少一个 AI 命令行工具，装好并登录：

| 工具 | 担任什么 | 说明 |
|---|---|---|
| [Claude Code](https://docs.claude.com/en/docs/claude-code) | 任何岗位，支持常开终端 | 用 Claude 订阅或 API 登录 |
| [Codex CLI](https://github.com/openai/codex) | 任何岗位 | 用 ChatGPT 账号登录 |
| Antigravity CLI（`agy`） | 任何岗位 | Gemini 等模型 |
| [Kimi CLI](https://github.com/MoonshotAI/kimi-cli) | 任何岗位 | Kimi Code 订阅 |
| DeepSeek | 任何岗位 | 借 Claude Code 运行，在 APP 设置里填 API key |

然后：

```bash
git clone git@github.com:zhaoyufei122/Principal.git    # 或 https://github.com/zhaoyufei122/Principal.git
cd Principal
./install.sh
```

仓库目前是私有的：需要作者把你加为协作者，并且你的 git 能登录 GitHub（推荐用 SSH 地址克隆；用 HTTPS 的话先 `gh auth login`）。APP 检查更新时用的就是这份登录。

`install.sh` 不需要 sudo：建 Python 环境、装依赖、准备 Node 22（没有就下载到 `~/.local/opt`，只用来构建界面）、下载 Electron、构建界面、加到应用菜单。

国内网络：先 `export https_proxy=http://127.0.0.1:7890`（换成你的代理），Electron 下载慢可以加 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`。

## 第一次打开

从应用菜单打开 **Principal**，或者运行 `./principal.sh`。第一次会弹出设置，都是可选的，以后在左下角 ⚙ 里改：

- **Telegram**：想在手机上和秘书说话时填。找 @BotFather 新建一个 bot 拿 token，找 @userinfobot 拿你的 chat id。只有这个 chat id 的消息会被理会。
- **DeepSeek API key**：想让 DeepSeek 担任岗位时填。
- **代理**：连不上 Telegram 或各家 AI 时填，AI 工具也会走这个代理。

设置存在 `config.json`（只有你的用户能读，不进 git）。秘书说明里你本机特有的部分（工具、项目在哪）写在 `secretary/local.md`，参考 `secretary/local.example.md`，也不进 git。

## 用法

- **和秘书说话**：右栏的对话框，或 Telegram。输入 `/` 看能用的命令（比如 `/usage` 看额度）。
- **实验室**：总部点"新建实验室"，新建文件夹或导入已有项目。每个实验室有一位 PI，可以加执行和复核岗位，各自选厂商、模型、effort。
  - 点任何岗位，右栏就切到和它的对话；你在这里说的话是最高优先级，PI 也会知道。
  - "接续…"：让岗位接着你在终端里开过的 Claude Code / Codex 会话干。
  - 实验室的长期记忆在项目里的 `.lab/` 文件夹（决策记录、任务板、笔记、动态）。
- **常开终端**：Claude 或 DeepSeek 担任的秘书和 PI 默认常开一个真正的 Claude Code，右栏切到"终端"就能直接用，定时任务、后台监控、连接器、`/` 命令都照常。
- **后台运行**：训练、评测让岗位用 `lab run` 交给后台，APP 关了也继续跑，结束后结果自动交回。
- **检查点**：每一轮前后自动记录项目文件，对话里显示这一轮实际改了什么，可以撤销。
- **受保护的文件夹**：实验室页右上角，把原始数据设成只读，任何程序都删不掉、改不了。
- **验收**：派任务时可以带验收标准，做完先"待验收"，核对后通过或退回。

岗位之间的命令见 `bin/lab --help`。

## 安全

AI 岗位能在你的电脑上执行命令。Principal 做了几层防护，但请清楚它们的边界：

- 删除、`sudo`、`git push`、结束进程、启动训练这类命令会先请你确认（Telegram 和 APP 都能点），10 分钟没回应按拒绝处理。规则在 `core/hooks/guard_rules.json`。这只认得常见命令，挡不住 AI 自己写脚本去删。
- 所以重要的原始数据请设成**受保护的文件夹**（操作系统级只读）；代码改错了可以用**检查点**撤销。
- Codex 岗位在它自己的沙箱里运行。
- 后台只监听本机地址，带随机令牌。

## 更新

左下角会提示新版本，点"更新"就会拉取新版本、重装需要的依赖并重启。也可以手动：

```bash
git pull && ./install.sh --update
```

你的设置、对话记录、检查点都在 `config.json`、`data/` 和各项目的 `.lab/` 里，不在 git 里，更新不会动它们。

## 反馈

左下角的"反馈"会打开 GitHub 新建 Issue 的页面，自动带上版本、系统和最近的错误日志（不带任何对话内容，提交前你能看到全部）。也可以直接在 [Issues](../../issues) 里提。

## 开发

```bash
.venv/bin/python -m core.main --no-telegram   # 只跑后台，bot 保持安静
cd app && npm run build                       # 改了界面后重新构建
./principal.sh                                # 打开 APP
```

- 隔离测试：`LAB_SUPERVISOR_DATA=/tmp/p-data PRINCIPAL_CONFIG=/tmp/p-data/config.json`，不碰你的真实数据和配置。
- 截图检查界面：`PRINCIPAL_SCREENSHOT=/tmp/shot.png PRINCIPAL_THEME=dark ./principal.sh`
- 发新版本：改 `app/package.json` 的 version，在 `CHANGELOG.md` 写更新说明，提交后打 tag（`git tag v0.6.0 && git push --tags`）。APP 只认 tag，平时的提交不会推给别人。

### 打开 Chromium 沙箱（可选）

Ubuntu 24.04 限制了 Chromium 沙箱，所以 `principal.sh` 带着 `--no-sandbox`。APP 只加载自己的本地页面，风险不大；想打开的话用 AppArmor 单独放行（把路径换成你的安装目录）：

```bash
sudo tee /etc/apparmor.d/principal-electron > /dev/null <<'EOF'
abi <abi/4.0>,
include <tunables/global>
profile principal-electron <安装目录>/app/node_modules/electron/dist/electron flags=(unconfined) {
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
| `core/` | Python 后台：Telegram 中继、会话、常开终端、实验室、确认、额度 |
| `app/` | Electron + React 界面 |
| `bin/lab` | 给 AI 岗位用的命令行工具 |
| `secretary/` | 秘书的工作目录：`CLAUDE.base.md` 是共用说明，`local.md` 是你本机的部分 |
| `tools/` | 秘书默认会用的本机工具（GPU、磁盘） |
| `examples/` | 作者实验室用的工具示例（相机、训练进度、机械臂），默认不启用 |
| `docs/` | 设计文档 |
| `data/` | 运行数据，不进 git |

## 许可与商标

代码以 [MIT](LICENSE) 许可发布。界面里的 Claude、ChatGPT、Gemini、Kimi、DeepSeek 图标是各公司的商标，只用来标明是哪家的工具。
