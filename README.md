<p align="center">
  <a href="https://zhaoyufei122.github.io/Principal/docs/video/#play">
    <img src="docs/images/principal-banner.webp" width="100%" alt="Principal · 这次，不用我传话了。点击播放 1 分 38 秒宣传片">
  </a>
</p>

<p align="center">
  <strong>One principal. Many agents.</strong><br>
  让不同的 AI 一起推敲想法，和一位秘书聊所有项目。
</p>

<p align="center">
  <a href="https://zhaoyufei122.github.io/Principal/docs/video/#play"><b>▶ 宣传片</b></a> ·
  <a href="https://zhaoyufei122.github.io/Principal/docs/demo/"><b>在线体验</b></a> ·
  <a href="#快速开始"><b>快速开始</b></a> ·
  <a href="#english">English</a>
</p>

<p align="center">
  <a href="CHANGELOG.md"><img alt="v0.7.0 Alpha" src="https://img.shields.io/badge/v0.7.0-Alpha-7654ef?style=flat-square&amp;labelColor=292541"></a>
  <img alt="Linux desktop" src="https://img.shields.io/badge/Linux-Desktop-116e7a?style=flat-square&amp;labelColor=292541">
  <a href="LICENSE"><img alt="AGPL-3.0-only" src="https://img.shields.io/badge/License-AGPL--3.0--only-855188?style=flat-square&amp;labelColor=292541"></a>
</p>

## 为什么做它

> `[Pasted text #1 +42 lines]`<br>
> **这是一个 Agent 的看法，你怎么看？**

我想知道，只做 200 次实验，怎么公平比较两套机械臂抓取策略？A 写了好几屏方案。我扫了眼结尾，整段复制给 B，只补了上面这一句。

B 又回了 56 行。我切回 A，粘贴，再问一遍。**明明是想让它们一起讨论，怎么成了我在来回传话？**

于是有了 **Principal**。这个 Linux 桌面应用把你已经登录的 Claude Code、Codex、Gemini、Kimi 和 DeepSeek 组织成团队。你可以让不同的 AI 直接讨论方案，保留每一轮的问答，随时加入讨论或改变方向。

## 一个项目，一个 Lab

先建一个实验室（Lab），选好负责人（PI）。简单的事，PI 自己就能做。要跑实验、核对结果时，再给团队加上**执行**和**复核**，每个岗位都能单独选模型。

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/lab-poster.webp">
    <img src="docs/images/create-lab.webp" width="100%" alt="创建实验室后，依次点加号加入 PI、执行和复核。三个岗位各自使用一个示例模型。">
  </picture>
</p>

<sub>建组过程为动画示意。模型名称仅作举例，实际可选项取决于你接入的工具和账号。</sub>

## 一位秘书，多个 Lab

「让抓取组讨论怎么比两套方案。复现组进展如何？」

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/secretary-poster.webp">
    <img src="docs/images/one-secretary.webp" width="100%" alt="紫色机器人秘书把你的要求分别交给两个 Lab 的 PI，收到回复后逐项打勾。视觉抓取组正在讨论方案，论文复现组正在比对基线。">
  </picture>
</p>

有了第二个、第三个 Lab，你仍然只需要和**同一位秘书**说话。她能把你的要求转给对应的 PI，查各组的进度，再把需要你决定的事带回来。在桌面、飞书或 Telegram 上，都能接着聊。

## 跟着橙色小球，看一项任务怎么做完

短片里，两套抓取策略一共只能试 200 次。PI 提议用同一批物体，各测 100 次。复核员提议沿用论文的标准，**落点误差不超过 2 厘米才算成功**。PI 把这条写进任务，再交给执行。

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/pi-poster.webp">
    <img src="docs/images/pi-loop.webp" width="100%" alt="橙色 PI 把任务交给蓝色执行，发现问题后退回。执行修改并再次交回，PI 核对后交给白色复核员独立检查，最后由 PI 验收。">
  </picture>
</p>

1. **执行交回记录。** 评测结束后，PI 拿到每次抓取的实际落点。另一项训练任务还在后台运行。
2. **PI 初审并退回。** 有一次偏了 4 厘米，脚本却判定成功。PI 请执行检查判定条件。
3. **执行修正，再次交回。** 脚本把允许误差写成了 5 厘米。执行改为 2 厘米，PI 核对后请复核员独立检查。
4. **复核员确认，PI 验收。** 复核员对照论文确认标准一致，PI 安排重测。要把改动推到远端时，由你在手机上确认。

这是一个带验收标准和独立复核的协作示例。简单任务也可以只让 PI 完成。

<p align="center">
  <a href="#看看它">界面截图</a> ·
  <a href="https://github.com/zhaoyufei122/Principal/raw/refs/heads/main/docs/video/principal.mp4">下载 MP4</a> ·
  <a href="docs/DESIGN.md">设计文档</a> ·
  <a href="CHANGELOG.md">版本记录</a>
</p>

> [!NOTE]
> 当前版本为 **v0.7.0 Alpha**，仅支持 Linux，界面为中文。短片和在线演示使用示例数据，手机消息为示意。Principal 使用你自己的订阅或 API 额度。

## 它能做什么

| 你想做的事 | Principal 怎么配合 |
| --- | --- |
| **推敲一个想法** | 各岗位可以选不同厂商、模型和思考强度。让一个 AI 提方案，另一个提出质疑，再请前者回应。 |
| **同时跟进几个项目** | 问秘书查进度、传达指示、汇总各组的请示。每个 Lab 有自己的 PI 和历史记录。 |
| **查看过程或接手** | 展开思考、命令、输出和文件改动。可以直接插话、叫停、撤销，或切到对应的 CLI 终端。 |
| **把关关键操作** | `sudo`、`git push`、删除实验室以外的文件等操作会请你确认。原始数据可以设为只读。 |
| **让长任务继续跑** | 用 `lab run` 在后台训练、评测，关掉桌面应用也能继续，完成后结果交回发起的岗位。 |
| **管理设备和额度** | 在总部登记机器人和 GPU 服务器，重任务排队使用服务器。窗口右上角集中显示各家 AI 的可用额度。 |

## 看看它

[打开在线演示](https://zhaoyufei122.github.io/Principal/docs/demo/)，试着问秘书各个项目的进度，或在总部批准一条命令。无需安装，界面使用虚构数据和预录回复。[本地打开方法](docs/demo/README.md)

<details>
<summary>展开操作动图 · 问秘书、查看执行过程、批准命令</summary>

<img src="docs/images/demo.gif" alt="在总部问秘书，进入实验室看成员读日志、改配置，再回到总部批准删除命令" width="100%">

</details>

### 总部：等你拍板的事都在这

<img src="docs/images/hero.webp" alt="Principal 的总部：秘书、等你拍板的事、各个实验室" width="100%">

打开就是**总部**：最上面的输入框直接跟秘书说话；等你批准的命令、岗位向你请示的事集中在"需要你"里，当场处理；下面是每个实验室现在的进度。

### 实验室：AI 按岗位分工

<img src="docs/images/lab.webp" alt="实验室：PI 在中间，复核在旁边，执行在下面；动态、任务、后台运行" width="100%">

每个项目文件夹是一个实验室，按真实团队来排：**PI 在中间**，定方案、拆任务、验收，可以自己动手也可以派活；**复核在 PI 右边**，和 PI 平级、独立、只读，只给意见；**执行（工程师）在 PI 下面**，PI 派活，做完交回验收。每个岗位各自选厂商、模型和思考强度。岗位之间用 `lab` 命令协作——问、派任务、上报、记决定——每次往来都记在"动态"里，长期记忆放在项目的 `.lab/` 文件夹，换模型、换会话都不丢。

### 对话：看得到每一步，也能撤销

<img src="docs/images/chat.webp" alt="和 PI 的对话：它跑的三条命令和输出、回答、实际改动的文件、等你批准的命令" width="100%">

点任何岗位，窗口就换成和它的完整对话，左上角的箭头回到实验室。它做完以后，思考和每个操作折叠成一行，点开看每一步的命令和输出（图里是点开的样子）；正在进行的一轮实时显示，最近的步骤在一个小框里滚动。

每一轮结束后，Principal **自己对比**这一轮前后的项目文件，在回答下面列出改了哪些文件、增删了多少行（图里是 `README.md, eval.py`，+2 −2），不靠 AI 的自述。改错了，一键撤销。

你直接对任何岗位说的话是**最高优先级**，PI 也会知道；任何一轮都能随时叫停。

### 危险操作先问你

<img src="docs/images/approval.webp" alt="需要你：一条递归删除的命令，等你确认或拒绝" width="78%">

你是老板，只有不可挽回或对外的事才问你：`sudo`、`git push`、格式化磁盘、控制机械臂、删除实验室文件夹以外的东西、`pkill python` 这种一扫一大片的……在 APP 和手机（飞书 / Telegram）上请你确认。启动训练、删改自己实验室里的文件、停掉自己的进程这类 PI 本职的事，它自己决定，都记在动态里，10 分钟没回应就按拒绝处理。原始数据可以设成**受保护的文件夹**：操作系统级只读，AI 自己写脚本也删不掉。

### 真正的 CLI，随时接手

<table>
<tr>
<td width="50%" valign="top">
<img src="docs/images/terminal.png" alt="常开终端：真正的 Claude Code">
</td>
<td valign="top">
<p>每个岗位背后是它那一家<b>真正的命令行工具</b>：Claude Code、Codex、Kimi、Gemini（DeepSeek 借 Claude Code 运行）。在它的对话顶上切到"终端"就能直接用，工具自带的功能都照常，比如 Claude Code 的定时任务、后台监控、连接器和 <code>/</code> 命令。</p>
<p>秘书和 PI 的终端一直开着，其他岗位的在有活时拉起来。手机和其他岗位发来的消息会打进这个终端，回复照常交回给发消息的人；你自己在终端里打字也行，两边不打架。</p>
<p>对话框里输入 <code>/</code> 也会像 CLI 一样弹出命令菜单，比如 <code>/usage</code> 看额度（下图）。</p>
</td>
</tr>
</table>

<img src="docs/images/commands.webp" alt="在对话的输入框里输入 /，弹出命令菜单：/usage、/new、/stop、/help" width="78%">

### 任务验收，长任务在后台跑

<table>
<tr>
<td width="50%" valign="top"><img src="docs/images/tasks.webp" alt="任务板：验收标准、待验收、通过或退回"></td>
<td width="50%" valign="top"><img src="docs/images/runs.webp" alt="后台运行：训练日志实时滚动"></td>
</tr>
<tr>
<td valign="top">派任务时可以带<b>验收标准</b>，做完先"待验收"，核对后通过或退回。任务板上能看到每个任务在等什么：正在做、等你批准、在等谁回复。</td>
<td valign="top">训练、评测用 <code>lab run</code> 交给后台：AI 的这一轮结束、断网、关掉 APP 都不影响，跑完结果自动交回给启动它的岗位。</td>
</tr>
</table>

在总部点「查看任务」可以直接打开实验室的任务板。有任务等待验收时，默认只看待验收项，点「全部」可切回完整列表。按 `Ctrl+K` 搜索标题或编号，回车展开对应结果和验收标准。

移出成员时，先核对岗位编号和模型。弹窗会列出该成员负责或派出的未结任务。点击一条可展开详情，点「前往任务板」只看这些任务。处理完后，点「继续移出」并确认。

**秘书简报** 在总部载入任务板时检查一次，运行期间每 5 分钟复查有未结任务的任务板。检查仅读取本地记录，不调用模型。在 `lab status` 中也能看到提示。

- 派出满 7 天且当前查不到本地活动，标为「疑似停滞」。接手线索和重复回执供人工核对。请先检查远程实验，系统不会按时间自动关单。
- 交回满 48 小时还未验收，可以在「整理任务」中给 PI 留下提醒，PI 下次工作时会看到。
- 组织图中的「暂停接单」保留成员和记录，阻止新派单、提问和留言。用户仍可直接对话，已有工作继续。恢复接单不会自动重跑任务。
- 本地缓存明确显示 DeepSeek 余额用完或 Claude、Codex 通用额度耗尽时，暂停向相关成员派单。执行时若明确报额度不足，该任务和同一成员尚未执行的排队任务会暂停。额度恢复后，手动选择「恢复」再派发。
- 暂停的任务仍未结。转派会创建关联的新任务并立即提交给接手人，恢复和转派可能消耗模型额度。原成员派出的任务也可以交给 PI 跟进。已转派的原任务和已归档任务保留记录，不占用未结数，也不算作完成。

复制实验室时，正在执行的任务只在原件中继续。副本会标为「已中断」，确认已有结果后可以在副本中点「重新派发」。

### 深色模式

<img src="docs/images/dark.webp" alt="深色模式：一个岗位正在干活，它的步骤实时滚动" width="100%">

---

## 快速开始

**需要**：Linux 桌面（在 Ubuntu 24.04 上开发），[uv](https://docs.astral.sh/uv/)（`curl -LsSf https://astral.sh/uv/install.sh | sh`），以及至少一个装好并登录的 AI 命令行工具。有一个就能用；装了几个，不同的岗位就能用不同的 AI。

| 工具 | 说明 |
|---|---|
| [Claude Code](https://docs.claude.com/en/docs/claude-code) | Claude 订阅或 API |
| [Codex CLI](https://github.com/openai/codex) | ChatGPT 账号 |
| Antigravity CLI（`agy`） | Gemini 等模型 |
| [Kimi CLI](https://github.com/MoonshotAI/kimi-cli) | Kimi Code 订阅 |
| DeepSeek | 借 Claude Code 运行，在 APP 设置里填 API key |

```bash
git clone https://github.com/zhaoyufei122/Principal.git
cd Principal
./install.sh
```

`install.sh` 不需要 sudo，也不需要 Node：建 Python 环境、装依赖、下载 Electron（一个压缩包，约 120 MB，按发布时记下的 sha256 核对）、放好这一版自带的构建好的界面、加到应用菜单，装完约 400 MB。国内网络先 `export https_proxy=…`；Electron 下载慢可以加 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`。只有你自己改了界面源码（`app/src`）才需要 Node 22：这时 `install.sh` 改为在本机构建，没有合适的 Node 就下载到 `~/.local/opt`。

> [!TIP]
> **最省事的装法：让你的 AI 来装。** 克隆以后，在文件夹里打开你的 AI 命令行（Claude Code、Codex 都行），对它说："读 docs/SETUP_FOR_AI.md，照着帮我把 Principal 装好、配好。"它会检查环境、跑安装脚本，再告诉你哪些要你自己做（登录 AI 工具、填飞书或 Telegram）。说明在 [docs/SETUP_FOR_AI.md](docs/SETUP_FOR_AI.md)。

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

- **和秘书说话**：总部最上面的输入框，或点侧栏的"秘书"打开和她的对话，或手机上的飞书、Telegram。秘书能查各实验室的状态、替你派任务、把 PI 的请示报给你。
- **秘书在做什么**：总部的秘书卡片上是她本人：思考、查资料、分派任务、等你确认、完成、出错……随真实事件切换，身边的 AI Core 是她现在用的模型。点她的图可以预览所有状态。
- **建实验室**：总部点"新建实验室"，新建文件夹或导入已有项目；选协作模板（单人、主导 + 复核、主导 + 分工），之后随时加岗位。
- **用 Codex 做 PI** 时，Principal 会为该岗位加载专用协作工具。可以直接说「让 m2 先核对方案，再派给 m1，交回后你初审，再请 m2 独立检查」。在实验室动态里看派单和回执，展开任务可以进入成员的对话。若任务板与岗位交付记录无法对应，界面会标注「未核实回执」，保留原文并从已完成统计中排除。
- **接续已有会话**：岗位可以接着你在终端里开过的 Claude Code / Codex 会话干，原来的上下文都在。
- **机器人**：总部"添加机器人"，用 SSH 连或者接在本机上。每台配一位负责人，给它开发接口、替别人用它，开发目录放在 Principal 里面（`data/robots/<名字>`）。跟秘书说"让树莓派拍张照"，秘书交给负责人去做。想自己上手测试，点机器人页面的「直连」，就是 ssh 到它上面的终端。
- **服务器**：本机和租的 GPU 服务器登记在总部，各实验室共用；训练这类重活同一时间只给一个实验室，其他排队。
- **岗位之间的命令**：`bin/lab --help`。

## 安全

AI 岗位能在你的电脑上执行命令。Principal 做了几层防护，也请清楚它们的边界：

- **危险命令先请示**：规则在 `core/hooks/guard_rules.json`。它只认得常见命令，挡不住 AI 自己写脚本去删。
- **复核岗位是系统级只读**：复核的 CLI 在沙箱（bubblewrap）里启动，实验室文件夹对它是只读挂载，用什么命令、写什么脚本都改不了。Codex 用它自己的只读沙箱。机器上没装 bubblewrap 或系统不允许时退回各家 CLI 自己的只读方式，APP 里会写明。
- **受保护的文件夹**：操作系统级只读，挡得住脚本；但同一个用户能把权限改回来，所以防的是误操作，不是恶意。
- **检查点**：代码改错了能按轮撤销（数据、权重、超过 10 MB 的文件不记）。
- **授权只看你**：其他岗位说什么都批不了，确认只能由你在手机或 APP 里点。Codex 岗位在它自己的沙箱里运行。
- 后台只监听本机地址，带随机令牌。

## 常见问题

**要花钱吗？**
Principal 本身免费、开源。AI 用的是你自己的订阅或 API，花的是你在各家的额度。

**我的对话和文件会被传到哪里？**
Principal 没有自己的服务器，也不收集使用数据。对话记录和设置存在你的电脑上（`config.json`、`data/`、各项目的 `.lab/`）。和 AI 的对话照常由各家的命令行工具发给各家的模型，这和你直接用它们一样；用飞书或 Telegram 时，消息经过这两家。此外它只在读额度时访问各家的接口，检查更新时访问 GitHub。

**只装了一家 AI 能用吗？**
能。所有岗位都用这一家就行，以后装了别的，再给岗位换厂商。

**macOS、Windows 呢？英文界面呢？**
都还没有。代码按 AGPL-3.0-only 开放，欢迎移植，动手前先开个 Issue 说一声。

## 更新与反馈

- **更新**：左下角会提示新版本，点开能看更新说明，"更新并重启"一键完成。你改过的文件不会被覆盖。也可以手动：`git pull && ./install.sh --update`。设置、对话记录、检查点都在 `config.json`、`data/` 和各项目的 `.lab/`，更新不会动。APP 只跟发布的版本（git 标签），平时的提交不会推给你。
- **反馈**：左下角的反馈按钮会打开 GitHub 新建 Issue 的页面，自动带上版本、系统和最近的警告（不带任何对话内容，提交前你能看到全部）。也可以直接在 [Issues](../../issues) 里提。

完整设计见 [docs/DESIGN.md](docs/DESIGN.md)，给别人看的概览见 [docs/Principal_设计概览.md](docs/Principal_设计概览.md)，版本记录见 [CHANGELOG.md](CHANGELOG.md)。

## 参与

- **提问题、提想法**：在 [Issues](../../issues) 里。贴截图和日志之前，先把令牌、聊天内容和个人路径遮掉。
- **改代码**：欢迎 Pull Request。先看 [CONTRIBUTING.md](CONTRIBUTING.md)：怎么测、哪些东西不要提交、贡献按什么许可。大一点的改动先开 Issue 商量，免得白做。
- **还没有人做的**：macOS 和 Windows 的移植、英文界面。

## 开发

```bash
.venv/bin/python -m core.main --no-telegram   # 只跑后台，飞书和 Telegram 都保持安静
cd app && npm run build                       # 改了界面后重新构建
./principal.sh                                # 打开 APP
```

- **隔离测试**：`LAB_SUPERVISOR_DATA=/tmp/p-data PRINCIPAL_CONFIG=/tmp/p-data/config.json`，不碰你的真实数据和配置。
- **截图**：`PRINCIPAL_SCREENSHOT=/tmp/shot.png PRINCIPAL_THEME=dark ./principal.sh`；`PRINCIPAL_DEMO=<accounts.json>` 用演示额度代替你的真实账号。
- **演示页**：`docs/demo/` 是界面加一个浏览器里的假后台，回放录下来的虚构数据；在仓库根目录 `python3 -m http.server 8000`，打开 `http://127.0.0.1:8000/docs/demo/`。它读的是 `app/prebuilt/`，界面重新构建后自动跟上。说明在 [docs/demo/README.md](docs/demo/README.md)。
- **发新版本**：改 `app/package.json` 的 version，在 `CHANGELOG.md` 最上面写一节 `## vX.Y.Z`，`tools/prebuilt.py make` 更新自带的界面，提交后打 tag（`git tag -a v0.7.0 -m … && git push && git push --tags`）。APP 只认 tag，平时的提交不会推给别人。完整步骤见 [CONTRIBUTING.md](CONTRIBUTING.md)。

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
| `app/` | Electron + React 界面；`app/prebuilt/` 是随版本发布的构建好的界面 |
| `bin/lab` | 给 AI 岗位用的命令行工具 |
| `secretary/` | 秘书的工作目录：`CLAUDE.base.md` 是共用说明，`local.md` 是你本机的部分 |
| `tools/` | 秘书默认会用的本机工具（GPU、磁盘）；`prebuilt.py` 是安装和发布用的 |
| `examples/` | 作者实验室用的工具示例（相机、训练进度、机械臂），默认不启用 |
| `tests/` | 后台的测试，用替身 CLI，不调用模型 |
| `docs/` | 设计文档、截图、演示页 |
| `data/` | 运行数据，不进 git |
</details>

## 项目

**Principal** — One principal. Many agents.

Created and led by Yufei Zhao ([@zhaoyufei122](https://github.com/zhaoyufei122)).

Principal is an independently initiated, AI-assisted software project developed and maintained under the direction of Yufei Zhao. Contributions from other developers are acknowledged according to their actual contributions.

Licensed under AGPL-3.0-only.

Principal 由 Yufei Zhao 发起和主持，在 AI 编程工具的协助下开发和维护。其他开发者的贡献按实际贡献署名。

当前版本 **v0.7.0 Alpha**：目前只正式支持 Linux，仍在积极开发中，功能和界面还会变化。想参与开发请看 [CONTRIBUTING.md](CONTRIBUTING.md)。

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
- 截图、动图、宣传片和演示页里的额度、项目和对话都是虚构的演示数据。

---

## English

**One principal. Many agents.** Principal is a Linux desktop app that brings the AI tools you already use into one team. It works with Claude Code, Codex, Gemini through the Antigravity CLI, Kimi and DeepSeek.

**“Here’s another agent’s take. What do you think?”** I’d paste 42 lines from one terminal into another, add that one question, then copy 56 lines back. The discussion improved the idea. I built Principal so the agents could have that conversation directly, with me free to jump in at any point.

- **One assistant across all labs.** Create a lab for each project, choose a lead (PI) and add members as needed. Tell the same assistant what you want done, ask about several projects at once and make decisions from the desktop, Feishu or Telegram.
- **A second opinion when you need it.** In the film, the PI and reviewer agree on a 2 cm tolerance before the worker runs the experiment. When the PI spots a 4 cm miss marked as a success, the worker fixes the script and sends it back. The PI checks the fix and asks the reviewer to verify it independently before ordering a new test. A PI can also handle a simple task alone.
- **You see every step.** What each agent is thinking, which command it is running, and after each turn which files actually changed, with one-click undo.
- **Risky actions wait for you.** `sudo`, `git push`, deleting outside the lab folder and the like ask for your approval in the app or on your phone.
- **Real CLIs underneath.** Switch any role to its terminal and type into the vendor's own CLI.
- **Long jobs run in the background** with `lab run` and report back when they finish.

**Status:** v0.7.0 alpha, Linux only (developed on Ubuntu 24.04), and the interface is in Chinese for now. It runs on your own AI subscriptions; Principal has no server of its own and collects no usage data.

[Watch the 98-second film](https://zhaoyufei122.github.io/Principal/docs/video/?lang=en#play) with English subtitles, or [try the browser demo](https://zhaoyufei122.github.io/Principal/docs/demo/) with sample data and recorded replies. No installation required.

**Install** (needs [uv](https://docs.astral.sh/uv/) and at least one logged-in AI CLI):

```bash
git clone https://github.com/zhaoyufei122/Principal.git
cd Principal
./install.sh
```

Created and led by Yufei Zhao. Licensed under AGPL-3.0-only; see [LICENSE](LICENSE). The name, logo and secretary character are not covered by the code license; see [docs/TRADEMARKS.md](docs/TRADEMARKS.md).
