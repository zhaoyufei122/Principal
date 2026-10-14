<p align="center">
  <img src="assets/brand/principal-128.png" width="88" alt="Principal">
</p>

<h1 align="center">Principal</h1>

<p align="center">
  <b>One principal. Many agents.</b><br>
  你是唯一的决策者，一群 AI 替你干活。
</p>

<p align="center">
  <img alt="Linux" src="https://img.shields.io/badge/platform-Linux-555">
  <img alt="AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-2ea44f">
  <img alt="v0.6.0 alpha" src="https://img.shields.io/badge/version-0.6.0%20alpha-3b82f6">
  <img alt="Claude · Codex · Gemini · Kimi · DeepSeek" src="https://img.shields.io/badge/agents-Claude%20·%20Codex%20·%20Gemini%20·%20Kimi%20·%20DeepSeek-f59e0b">
</p>

<p align="center">
  <img src="docs/images/hero.png" alt="Principal：总部、待你批准的事、和秘书的对话" width="100%">
</p>

> **English** · A Linux desktop app where you are the one decision maker and a team of AI agents works for you. Talk to a secretary from the app, Feishu (飞书) or Telegram; give each project (a "lab") a PI agent and members drawn from the AI CLIs already logged in on your machine — Claude Code, Codex, Gemini, Kimi, DeepSeek. Agents coordinate with a small `lab` command, every step is recorded, risky actions wait for your approval, and you can step in anywhere. Created and led by Yufei Zhao; licensed under AGPL-3.0-only. Version 0.6.0 alpha, Linux only, under active development; the interface is in Chinese for now.

---

## 给试用的朋友

- **仓库是私有的。** 把你的 GitHub 用户名发给作者，收到邀请邮件后点接受，就能克隆了。
- **最省事的装法：让你的 AI 来装。** 克隆下来以后，在文件夹里打开你的 AI 命令行（Claude Code、Codex 都行），对它说：
  > 读 docs/SETUP_FOR_AI.md，照着帮我把 Principal 装好、配好。

  它会检查环境、跑安装脚本，再告诉你哪些要你自己做（登录 AI 工具、填飞书或 Telegram）。说明在 [docs/SETUP_FOR_AI.md](docs/SETUP_FOR_AI.md)。
- **它是作者自己每天在用的工具**，功能是边用边加、边用边改出来的，带着作者的工作习惯（机器人实验室、几家 AI 一起用）。用着不顺手的地方，用左下角的反馈按钮告诉作者。
- **目前只支持 Linux**（在 Ubuntu 24.04 上开发）。想在 Windows 上用，可以自己或让 AI 移植，代码按 AGPL-3.0-only 开放；做好了欢迎发回来。
- **请不要直接往这个仓库推送。** 私有仓库的协作者都有写权限；想改代码请新建分支、提 Pull Request，见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 为什么做它

同时用好几家 AI 时，它们是散的：每个开在各自的终端里，彼此不知道对方在干什么；离开电脑就管不了；额度分散在各家网站；AI 在后台删文件、`git push`、占满 GPU，没人把关。

Principal 把它们组织成一个实验室：**秘书**替你接话、汇报、转达；每个项目一位 **PI** 带几位成员分工；**你**随时介入、拍板。它不需要另外的账号或服务器，用的就是你电脑上已经登录好的 AI 工具和你自己的额度。

## 看看它

### 实验室：AI 按岗位分工

<img src="docs/images/lab.png" alt="实验室：PI 在上，成员在下；动态、任务、后台运行" width="100%">

每个项目文件夹是一个实验室，按真实团队来排：**PI 在中间**，定方案、拆任务、验收，可以自己动手也可以派活；**复核在 PI 右边**，和 PI 平级、独立、只读，只给意见；**执行（工程师）在 PI 下面**，PI 派活，做完交回验收。每个岗位各自选厂商、模型和思考强度。岗位之间用 `lab` 命令协作——问、派任务、上报、记决定——每次往来都记在"动态"里，长期记忆放在项目的 `.lab/` 文件夹，换模型、换会话都不丢。

<table>
<tr>
<td width="44%" valign="top">
<img src="docs/images/chat.png" alt="和 PI 的对话：每一步操作、实际改动、待批准的命令">
</td>
<td valign="top">
<h3>看得到每一步，也能撤销</h3>
<p>点任何岗位，右边就是和它的完整对话。它的思考和每个操作折叠成一行，点开看命令和输出；正在进行的一轮实时显示。</p>
<p>每一轮结束后，Principal <b>自己对比</b>这一轮前后的项目文件，显示"改动了 2 个文件 · +4 −1"，不靠 AI 的自述。改错了，一键撤销。</p>
<p>你直接对任何岗位说的话是<b>最高优先级</b>，PI 也会知道；任何一轮都能随时叫停。</p>
</td>
</tr>
</table>

### 危险操作先问你

<img src="docs/images/approval.png" alt="确认卡片：删除文件，等你批准" width="78%">

你是老板，只有不可挽回或对外的事才问你：`sudo`、`git push`、格式化磁盘、控制机械臂、删除实验室文件夹以外的东西、`pkill python` 这种一扫一大片的……在 APP 和手机（飞书 / Telegram）上请你确认。启动训练、删改自己实验室里的文件、停掉自己的进程这类 PI 本职的事，它自己决定，都记在动态里，10 分钟没回应就按拒绝处理。原始数据可以设成**受保护的文件夹**：操作系统级只读，AI 自己写脚本也删不掉。

<table>
<tr>
<td width="50%" valign="top">
<img src="docs/images/terminal.png" alt="常开终端：真正的 Claude Code">
</td>
<td valign="top">
<h3>真正的 CLI，一直开着</h3>
<p>Claude 或 DeepSeek 担任的秘书和 PI 常开一个<b>真正的 Claude Code</b>，右栏切到"终端"就能直接用：定时任务、后台监控、连接器、<code>/</code> 命令都照常。</p>
<p>手机和其他岗位发来的消息会打进这个终端，回复照常交回给发消息的人；你自己在终端里打字也行，两边不打架。</p>
<img src="docs/images/commands.png" alt="输入 / 弹出命令菜单">
<p>对话框里输入 <code>/</code> 也会像 CLI 一样弹出命令菜单，比如 <code>/usage</code> 看额度。</p>
</td>
</tr>
</table>

### 任务验收，长任务在后台跑

<table>
<tr>
<td width="50%" valign="top"><img src="docs/images/tasks.png" alt="任务板：验收标准、待验收、通过或退回"></td>
<td width="50%" valign="top"><img src="docs/images/runs.png" alt="后台运行：训练日志实时滚动"></td>
</tr>
<tr>
<td valign="top">派任务时可以带<b>验收标准</b>，做完先"待验收"，核对后通过或退回。任务板上能看到每个任务在等什么：正在做、等你批准、在等谁回复。</td>
<td valign="top">训练、评测用 <code>lab run</code> 交给后台：AI 的这一轮结束、断网、关掉 APP 都不影响，跑完结果自动交回给启动它的岗位。</td>
</tr>
</table>

### 深色模式

<img src="docs/images/dark.png" alt="深色模式" width="100%">

---

## 快速开始

**需要**：Linux 桌面（在 Ubuntu 24.04 上开发），[uv](https://docs.astral.sh/uv/)（`curl -LsSf https://astral.sh/uv/install.sh | sh`），以及至少一个装好并登录的 AI 命令行工具：

| 工具 | 担任什么 | 说明 |
|---|---|---|
| [Claude Code](https://docs.claude.com/en/docs/claude-code) | 任何岗位，有终端 | Claude 订阅或 API |
| [Codex CLI](https://github.com/openai/codex) | 任何岗位，有终端 | ChatGPT 账号 |
| Antigravity CLI（`agy`） | 任何岗位 | Gemini 等模型 |
| [Kimi CLI](https://github.com/MoonshotAI/kimi-cli) | 任何岗位，有终端 | Kimi Code 订阅 |
| DeepSeek | 任何岗位 | 借 Claude Code 运行，在 APP 设置里填 API key |

```bash
git clone git@github.com:zhaoyufei122/Principal.git    # 或 https://github.com/zhaoyufei122/Principal.git
cd Principal
./install.sh
```

`install.sh` 不需要 sudo：建 Python 环境、装依赖、准备 Node 22（没有就下载到 `~/.local/opt`，只用来构建界面）、下载 Electron、构建界面、加到应用菜单。国内网络先 `export https_proxy=…`；Electron 下载慢可以加 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`。

> 仓库目前是私有的：需要作者把你加为协作者，并且你的 git 能登录 GitHub（推荐用 SSH 地址克隆；用 HTTPS 的话先 `gh auth login`）。APP 检查更新时用的就是这份登录。不想自己一步步来，就让你的 AI 照着 [docs/SETUP_FOR_AI.md](docs/SETUP_FOR_AI.md) 装。

**第一次打开**：从应用菜单打开 **Principal**（或 `./principal.sh`），会弹出设置，都可以以后在左下角 ⚙ 里改：

- **飞书**（可选，国内推荐）：想在手机上和秘书说话时填，不用代理。在[飞书开放平台](https://open.feishu.cn/app)建一个机器人，把 App ID 和 App Secret 填进来，步骤见下面。
- **Telegram**（可选）：同样是在手机上和秘书说话，国内要代理。找 @BotFather 新建 bot 拿 token，问 @userinfobot 拿你的 chat id，只有这个 id 的消息会被理会。飞书和 Telegram 可以同时开：秘书在哪收到消息就在哪回；主动发的（PI 上报、`lab send`）发到你最近用的那个；要你确认的事两边都发，在哪点都算。
- **DeepSeek API key**（可选）：想让 DeepSeek 担任岗位时填。
- **代理**（可选）：连不上 Telegram 或各家 AI 时填（飞书始终直连），AI 工具也会走这个代理。

<details>
<summary><b>飞书机器人怎么建</b>（约 5 分钟，设置页里也有这份步骤）</summary>

1. 电脑上打开 [飞书开放平台](https://open.feishu.cn/app)（用手机飞书扫码登录），创建「企业自建应用」，名字随意（比如"秘书"）。个人版飞书也能建，自己就是管理员。
2. 「添加应用能力」里加上「机器人」。
3. 「权限管理」开通 `im:message`、`im:message.p2p_msg:readonly`、`im:resource`。
4. 把「凭证与基础信息」里的 App ID 和 App Secret 填进 Principal 的设置，重启 APP，等总部显示「飞书 已连接」。下一步要求 Principal 已经连上飞书。
5. 「事件与回调」→ 事件配置：订阅方式选「使用长连接接收事件」并保存，添加「接收消息 im.message.receive_v1」。回调配置：也选长连接，添加「卡片回传交互 card.action.trigger」（确认按钮要用）。保存时提示"未建立长连接"，就是第 4 步还没连上。
6. 「版本管理与发布」创建版本并发布，可用范围要包含你自己。要审核的话，在飞书里收到的审核通知里点通过（你是管理员）。
7. 手机飞书里搜这个机器人的名字，给它发一句话：第一个发消息的人会被绑定，以后它只听你的。要换人在设置里解绑。

长连接由 Principal 主动连出去，不需要公网地址；APP 关着的时候发的消息不会被处理。
</details>

设置存在 `config.json`（只有你的用户能读，不进 git）。秘书说明里你本机的部分（工具、项目在哪）写在 `secretary/local.md`，参考 `secretary/local.example.md`。

## 用起来

- **和秘书说话**：右栏对话框，或手机上的飞书、Telegram。秘书能查各实验室的状态、替你派任务、把 PI 的请示报给你。
- **秘书在做什么**：总部的秘书卡片上是她本人：思考、查资料、分派任务、等你确认、完成、出错……随真实事件切换，身边的 AI Core 是她现在用的模型。点她的图可以预览所有状态。
- **建实验室**：总部点"新建实验室"，新建文件夹或导入已有项目；选协作模板（单人、主导 + 复核、主导 + 分工），之后随时加岗位。
- **接续已有会话**：岗位可以接着你在终端里开过的 Claude Code / Codex 会话干，原来的上下文都在。
- **机器人**：总部"添加机器人"，用 SSH 连或者接在本机上。每台配一位负责人，给它开发接口、替别人用它，开发目录放在 Principal 里面（`data/robots/<名字>`）。跟秘书说"让树莓派拍张照"，秘书交给负责人去做。想自己上手测试，点机器人页面的「直连」，就是 ssh 到它上面的终端。
- **服务器**：本机和租的 GPU 服务器登记在总部，各实验室共用；训练这类重活同一时间只给一个实验室，其他排队。
- **岗位之间的命令**：`bin/lab --help`。

## 安全

AI 岗位能在你的电脑上执行命令。Principal 做了几层防护，也请清楚它们的边界：

- **危险命令先请示**：规则在 `core/hooks/guard_rules.json`。它只认得常见命令，挡不住 AI 自己写脚本去删。
- **受保护的文件夹**：操作系统级只读，挡得住脚本；但同一个用户能把权限改回来，所以防的是误操作，不是恶意。
- **检查点**：代码改错了能按轮撤销（数据、权重、超过 10 MB 的文件不记）。
- **授权只看你**：其他岗位说什么都批不了，确认只能由你在手机或 APP 里点。Codex 岗位在它自己的沙箱里运行。
- 后台只监听本机地址，带随机令牌。

## 更新与反馈

- **更新**：左下角会提示新版本，点开能看更新说明，"更新并重启"一键完成。你改过的文件不会被覆盖。也可以手动：`git pull && ./install.sh --update`。设置、对话记录、检查点都在 `config.json`、`data/` 和各项目的 `.lab/`，更新不会动。
- **反馈**：左下角的反馈按钮会打开 GitHub 新建 Issue 的页面，自动带上版本、系统和最近的警告（不带任何对话内容，提交前你能看到全部）。也可以直接在 [Issues](../../issues) 里提。

完整设计见 [docs/DESIGN.md](docs/DESIGN.md)，给别人看的概览见 [docs/Principal_设计概览.md](docs/Principal_设计概览.md)，版本记录见 [CHANGELOG.md](CHANGELOG.md)。

## 开发

```bash
.venv/bin/python -m core.main --no-telegram   # 只跑后台，飞书和 Telegram 都保持安静
cd app && npm run build                       # 改了界面后重新构建
./principal.sh                                # 打开 APP
```

- **隔离测试**：`LAB_SUPERVISOR_DATA=/tmp/p-data PRINCIPAL_CONFIG=/tmp/p-data/config.json`，不碰你的真实数据和配置。
- **截图**：`PRINCIPAL_SCREENSHOT=/tmp/shot.png PRINCIPAL_THEME=dark ./principal.sh`；`PRINCIPAL_DEMO=<accounts.json>` 用演示额度代替你的真实账号（README 的图就是这样拍的）。
- **发新版本**：改 `app/package.json` 的 version，在 `CHANGELOG.md` 最上面写一节 `## vX.Y.Z`，提交后打 tag（`git tag -a v0.6.0 -m … && git push && git push --tags`）。APP 只认 tag，平时的提交不会推给别人。

<details>
<summary>打开 Chromium 沙箱（可选）</summary>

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
</details>

<details>
<summary>目录</summary>

| 路径 | 内容 |
|---|---|
| `core/` | Python 后台：飞书和 Telegram 中继、会话、常开终端、实验室、确认、额度 |
| `app/` | Electron + React 界面 |
| `bin/lab` | 给 AI 岗位用的命令行工具 |
| `secretary/` | 秘书的工作目录：`CLAUDE.base.md` 是共用说明，`local.md` 是你本机的部分 |
| `tools/` | 秘书默认会用的本机工具（GPU、磁盘） |
| `examples/` | 作者实验室用的工具示例（相机、训练进度、机械臂），默认不启用 |
| `docs/` | 设计文档和截图 |
| `data/` | 运行数据，不进 git |
</details>

## 项目

**Principal** — One principal. Many agents.

Created and led by Yufei Zhao ([@zhaoyufei122](https://github.com/zhaoyufei122)).

Principal is an independently initiated, AI-assisted software project developed and maintained under the direction of Yufei Zhao. Contributions from other developers are acknowledged according to their actual contributions.

Licensed under AGPL-3.0-only.

Principal 由 Yufei Zhao 发起和主持，在 AI 编程工具的协助下开发和维护。其他开发者的贡献按实际贡献署名。

当前版本 **v0.6.0 Alpha**：目前只正式支持 Linux，仍在积极开发中，功能和界面还会变化。想参与开发请看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可

Copyright (C) 2026 Yufei Zhao

Principal 的代码以 **GNU Affero General Public License v3.0 only**（SPDX：`AGPL-3.0-only`）发布，全文见 [LICENSE](LICENSE)。只适用第 3 版，不包括"或任何更新的版本"。

下面是通俗的说明，一切以 LICENSE 原文为准：

- 任何人都可以使用、研究、修改和再分发 Principal，**包括用于商业目的**。AGPL 不禁止商业使用。
- 分发 Principal 或它的修改版时，必须以同样的 AGPL-3.0-only 许可提供完整的对应源码，并保留版权和许可声明，不能把它变成闭源软件再分发。
- 修改版通过网络让别人与它交互时，也要向这些用户提供修改版的源码（AGPL 第 13 条）。
- 本软件不提供任何担保（AGPL 第 15、16 条）。

如果你希望在 AGPL 以外的条款下使用 Principal（比如集成进闭源产品），可以通过 GitHub [@zhaoyufei122](https://github.com/zhaoyufei122) 联系维护者，商量单独的商业许可。目前没有现成的商业许可。

## 名称、Logo 和第三方内容

- 代码许可不包括 "Principal" 名称、Logo 和秘书形象的使用权。可以怎么用、修改版（fork）要注意什么，见 [docs/TRADEMARKS.md](docs/TRADEMARKS.md)。
- 界面里的 Claude、ChatGPT、Gemini、Kimi、DeepSeek 图标是各公司的商标，只用来标明是哪家的工具；Principal 与这些公司没有隶属或背书关系。第三方素材和依赖的来源与许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)，它们不随本项目改为 AGPL。
- 截图里的额度、项目和对话都是演示数据。
