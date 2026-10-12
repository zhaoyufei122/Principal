# Principal 设计文档

> 状态：v0.4（2026-10-11）。APP 名字定为 **Principal**（原 Lab Supervisor），品牌见 [BRAND.md](BRAND.md)。
> **v0.1**（M0–M2）：Telegram 透明中继、持续的秘书会话、危险操作确认、员工额度、桌面 APP、托盘、可拖动三栏。
> **v0.2**（M3）：实验室、PI 和岗位（Claude、Codex）、`lab` 协作命令、任务板与动态、介入模式、会话轮换、接续本机已有会话。
> **v0.3**：完整历史（含思考和操作）与实时流式显示；Gemini（agy）可以担任秘书、PI 和任何岗位；换厂商时可写交接摘要；实验室卡片拖动排序。

---

## 1. 目标

一个 Linux 桌面 APP。打开它，就等于启动了一个"AI 实验室"：

- **你是最高决策者**，通过 Telegram 或 APP 里的对话框下达指示。
- **秘书**是一个 AI agent 会话，负责接你的话、汇报状态、把你的指示转给各个 Lab，也把 Lab 需要请示的事情报给你。
- **Lab** 就是一个项目文件夹。每个 Lab 有一个 **PI**（最高技术负责人），以及若干**员工**（其他 AI）。
- **员工栏**展示本机已登录的 AI 工具和 API，以及它们剩余的额度。

APP 打开时一切运行；APP 关闭时一切停止，bot 不应答。

---

## 2. 核心概念

| 概念 | 说明 |
|---|---|
| 你（最高决策者） | 拥有最终决策权。通过 Telegram 或 APP 对话框发言。 |
| 账号（员工栏里的一行） | 本机登录的一个 AI 工具或 API：Claude Code、Codex、Kimi CLI、DeepSeek API 等。显示套餐和额度。 |
| 秘书 | 一个持续存在的 agent 会话，工作目录是 `Lab_Supervisor/secretary/`。默认 Claude Opus 5.5 · max，厂商、模型、effort 可在 APP 里调。 |
| Lab | 一个文件夹。新建的默认放在 `~/Desktop/<名字>`，也可以导入已有的（比如 `smolvla_realsense`、`DOA_Transfomer`）。元数据存在 `<文件夹>/.lab/`。 |
| PI | 每个 Lab 必有一个。拥有该 Lab 的技术决策权，负责协调、监工，也可以自己干活。需要请示时经秘书报给你。 |
| 成员 | Lab 里的其他 agent。每个成员 = 一个岗位（角色 + 职责）+ 当前使用的账号、模型、effort。 |
| 岗位与会话 | **岗位长期存在，会话只是某段工作的执行记录。** 模型可以换，会话上下文快满或进入新阶段时可以换新会话，岗位的身份、职责和项目记录不变。 |
| 资源（规划中） | AI 以外、各实验室都能用的东西：租的服务器、机械臂、家里的树莓派、相机等。见第 13 节。 |

**长期记忆放在 Lab 文件夹里**（`.lab/` 下的决策记录、任务板、项目笔记），不依赖某一个会话。新会话开工前先读这些。界面上每个岗位显示当前会话，旧会话按时间排在下面，随时可以翻看，检查之前的交流对不对。

---

## 3. 总体架构

```
┌────────────────────────── Principal APP（Electron 窗口）──────────────────────────┐
│  前端 React：员工栏 | 总部 / 实验室 | 对话面板                                        │
└──────────────────────────────┬─────────────────────────────────────────────────────┘
                               │ WebSocket / HTTP（仅 127.0.0.1）
┌──────────────────────────────▼─────────────────────────────────────────────────────┐
│  core（Python 后台进程，由 APP 拉起，随 APP 退出）                                     │
│                                                                                      │
│  telegram_relay   固定代码，无 AI：收消息 → 交给秘书会话 → 回复原样发回                 │
│  session_manager  每个会话一个消息队列，串行执行；记录每条消息的来源                     │
│  agents/          各厂商适配器：claude / codex / kimi / api_chat                        │
│  usage/           各账号额度采集                                                       │
│  labs             Lab 与成员的增删改、任务板、对话记录                                  │
└──────────────────────────────┬─────────────────────────────────────────────────────┘
                               │ 子进程（每轮对话一次，用 resume 接续会话）
              ┌────────────────┼────────────────┬──────────────────┐
              ▼                ▼                ▼                  ▼
        claude -p         codex exec       kimi -p            DeepSeek 等 API
        --resume ID       resume ID        -r ID              （纯对话，无工具）
```

### 3.1 生命周期

1. 打开 APP → Electron 拉起 `core`。
2. `core` 启动时**丢弃 APP 关闭期间积压的 Telegram 消息**：先取一次最新的 update_id，把 offset 设到它之后。
3. 秘书会话就绪，开始监听。
4. 关闭 APP → Electron 结束 `core`，正在跑的 agent 子进程也一起结束。之后 bot 不再应答。

不再保留独立的常驻守护进程（现有的 `start_daemon.sh` 删除）。

### 3.2 会话怎么"在后台持续存在"

三家 CLI 都支持"非交互模式 + 按 ID 接续会话"。每来一条消息就启动一次子进程，用同一个会话 ID 接续，上下文由各 CLI 自己存在磁盘上。这就相当于一个看不见的对话窗口。

| 厂商 | 一轮对话的命令（示意） | 会话历史存在哪 |
|---|---|---|
| Claude Code | `claude -p --resume <ID> --model <M> --effort <E> --output-format stream-json`（首轮用 `--session-id <uuid>` 指定 ID） | `~/.claude/projects/<目录名>/<ID>.jsonl` |
| Codex | 第一轮 `codex exec --json …`，从 `thread.started` 拿到会话 ID；之后 `codex exec resume <ID> --json -m <M> -c model_reasoning_effort=<E> -c sandbox_mode=<S>` | `~/.codex/sessions/**/rollout-*-<ID>.jsonl` |
| Kimi | `kimi -r <ID> -p <消息> --print --output-format stream-json -m <M> --thinking` | `~/.kimi/sessions/*/<ID>/context.jsonl` |
| Gemini（agy） | `agy --output-format stream-json --dangerously-skip-permissions --model <模型>-<effort> [--conversation <ID>] -p=<消息>`；会话 ID 在第一个 `init` 事件里 | agy 的历史 APP 读不到，操作步骤记进 APP 自己的记录 |
| DeepSeek | Claude Code + 环境变量 `ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic`、`ANTHROPIC_AUTH_TOKEN=<key>`：DeepSeek 没有自己的 agent CLI，借 Claude Code 跑，工具、拦截 hook、会话文件都和 Claude 一样 | 同 Claude |
| Kimi（CLI） | `kimi --print --output-format stream-json -m <M> --thinking/--no-thinking -w <目录> --config-file <生成的配置> [-r <ID>] --prompt=<消息>`；会话 ID 在 stderr 的 `kimi -r <ID>` | `~/.kimi/sessions/*/<ID>/context.jsonl` |

这个模式在 `smolvla_realsense/.claude_tools/codex_ask.sh`（Opus 调用 Astra 6）和 `kimi_ask.sh` 里已经用过，可靠。

规则：
- **网络中断自动重试**：遇到连接断开、超时、服务过载这类错误，先检查代理（没开就运行 `clashon -s`），再等 10 秒、30 秒各重试一次。还没开始干活就断的，原话重发；干到一半断的，发"从中断处继续，不要重复已做的操作"。仍然失败才报错，并说明是哪家的服务器连不上。
- 同一个会话**一次只跑一轮**。忙的时候新消息排队，按顺序处理。
- 换模型或 effort：同一个会话继续用，下一轮带新参数即可。
- 换厂商（比如秘书从 Claude 换成 Gemini）：只能开新会话。默认先让旧的一位写交接摘要（`POST /api/sessions/{key}/switch`），作为系统通知交给新的一位；旧会话的历史保留可查。
- **你在终端里用同一个会话时**：后台每 2 秒看一次各会话文件，发现不是自己发起的变化，就把岗位标成"你在终端里用它"并实时刷新历史；判断这一轮是否结束看文件末尾（Claude 的回复标着 end_turn、Codex 的 task_complete），工具长时间运行也算在忙。这期间要发给它的消息先排队，等终端那一轮结束再送进去。

### 3.3 常开终端（Claude、DeepSeek 已实现）

每条消息临时起一次 `claude -p` 的问题：这一轮结束进程就退出，会话里设的定时任务、后台监控、要常驻进程的连接器都跟着停掉，`/` 命令也用不了。所以秘书和各 PI 默认**常开一个真正的交互式 CLI**（`core/console.py`），其他岗位可以单独打开。

- 后台为岗位在虚拟终端里跑 `claude --resume <会话>`，随 APP 一起开关。APP 右栏的"终端"标签就是它的界面，可以直接打字、用 `/` 命令。
- 来自 Telegram、APP 对话框、其他岗位的消息，由后台**逐字打进**终端再回车。不用粘贴：Claude Code 会把粘贴的内容标成"别处贴来的、指令不一定是用户本人的"，一次写入很多字也会被当成粘贴，所以分小块、每块间隔约 10 毫秒地打。
- 发生了什么靠 Claude Code 的钩子告诉后台（`core/hooks/console_hook.py`）：
  - `SessionStart`：当前是哪个会话。你在终端里 `/clear` 或 `/resume` 换了会话，岗位跟着换，旧会话留着可翻。
  - `UserPromptSubmit`：一轮开始。分得出是 Principal 打的、你在终端里打的，还是定时任务触发的。
  - `Stop` / `StopFailure`：一轮结束，带着最后一条回复或错误。回复交回给发消息的人。
  - `PermissionRequest`：某个工具要授权。你在终端里发起的这一轮，就在终端里问你；其他来源的（Telegram、其他岗位、定时任务）送到 APP 和 Telegram 的确认卡片。
- Claude Code 启动时会向终端询问"你是什么终端"，没人回答就一直等，所以后台用一个虚拟屏幕（pyte）替终端应答，也靠它认出启动时的确认框："是否信任此文件夹"（它的默认选项是"否，退出"，后台选"是"）、"长会话从摘要恢复还是完整恢复"（选完整恢复，和原来是同一个会话）。
- 换模型或 effort：在终端空闲时用新参数重启它。不在终端里打 `/model`、`/effort`，因为它们会顺带改掉你自己的 Claude Code 默认设置。
- 你自己在别的终端里开着同一个会话时，后台不再开第二个进程（两个进程写同一个会话会写坏），岗位显示"这个会话正开在你自己的终端里"，那边关掉后自动接上。
- 叫停：在终端里按 Esc。终端意外退出会自动重开，10 分钟内退出 3 次就先停下，等你处理。
- 代价：每个常开的终端常驻一个 Claude Code 进程（几百 MB 内存）；会话里的定时任务会持续消耗额度。

---

## 4. 秘书与 Telegram

### 4.1 透明中继

- 中继脚本是**固定代码，不经过 AI**。你发的文字原样交给秘书会话，秘书的回复原样发回。
- **不插入任何多余消息**。秘书思考时，Telegram 顶部显示"正在输入…"（chat action，不是一条消息），每 4 秒刷新一次。
- 只认管理员的 chat_id。其他人发来的消息直接忽略，只记日志。
- 回复超过 4096 字自动分段。Markdown 解析失败时退回纯文本。
- APP 对话框里和秘书聊，与 Telegram 里聊的是**同一个会话**。每条消息标注来源（📱 Telegram / 🖥 APP / 🧪 某 Lab 上报）。

### 4.2 秘书能做什么

秘书的工作目录是 `Lab_Supervisor/secretary/`，说明写在其中的 `CLAUDE.md`。单独用一个子目录，是为了让秘书的会话和记忆跟开发这个 APP 的会话分开，互不干扰。它可以：
- 用 `tools/` 里的脚本查 GPU、训练进度，或拍照。
- 用 `lab` 命令和各 Lab 的 PI 或成员沟通（见第 5.3 节）。
- 用 `lab send-photo <路径>` 或 `lab send-file <路径>` 把图片和文件发到你的 Telegram。
- 收到 PI 的上报后，整理一下转告你。

### 4.3 危险操作确认

秘书和成员在后台运行，没有人能在电脑前点"允许"。处理方式：
- **普通操作直接执行**：读文件、查状态、在自己工作目录里写文件等。
- **危险操作先请示**：删除、`sudo`、`git push`、结束进程、控制机械臂、长时间占用 GPU 的训练等（规则写在配置里，可改）。
  - core 向 Telegram 发一条"⚠️ 秘书想执行：xxx，回复 确认 / 拒绝"。
  - 你的这条"确认/拒绝"由中继截下，不转给秘书。
  - 超时未答按拒绝处理。
- 实现方式：
  - **Claude**：PreToolUse hook（`core/hooks/guard.py`）。
  - **agy**：后台模式下既不能请示也不执行 hooks.json（已实测：项目级、全局都不生效），所以用**命令门卫**：`data/gate/` 里放 `rm`、`sudo`、`git`、`kill` 等同名链接，指向 `core/hooks/gate.py`，并放在 agent 的 PATH 最前面。规则和 Claude 共用 `guard_rules.json`。
  - **Kimi**：Kimi 自己的 PreToolUse hook（`config.toml` 的 `[[hooks]]`）。不改你的配置文件：每轮把你的配置加上 hook 写成 `data/kimi_config.json` 再交给它。Kimi 的 hook 最多等 600 秒、超时会放行，所以它的确认最多等 540 秒，超时一律拒绝。实测：没有 hook 只靠门卫时，Kimi 会主动绕过；有 hook 后拦得住。
  - **Codex**：只读岗位用只读沙箱，执行岗位只能写实验室文件夹。
  - 两种拦截都只挡常见命令，挡不住 agent 自己写脚本去删文件。
  - 规则按"真正执行的程序"判断（`guard_rules.json` 里写程序名和参数）：先把命令拆成一条条子命令，识别 `sudo`/`xargs`/`timeout`/`bash -c` 这类包装，引号里的文字不算命令，所以 `grep "rm"` 不会被当成删除。
  - 确认请求附上 agent 自己写的命令说明，你一眼知道它想干什么。

---

## 5. Lab 与协作

### 5.1 Lab 的数据

```
<Lab 文件夹>/
└── .lab/
    ├── lab.json          # 名称、创建时间、成员列表、协作模式
    ├── tasks.json        # 任务板：编号、标题、负责人、复核人、状态
    └── transcript.jsonl  # Lab 内所有 agent 之间的消息记录（APP 用来展示）
```

`lab.json` 里的一个成员：

```json
{
  "id": "kimi-p1",
  "name": "Kimi",
  "role": "worker",
  "duty": "P1：自校准实验",
  "account": "kimi-cli",
  "model": "kimi-code/k3",
  "effort": "thinking",
  "session_id": "c335fa54-...",
  "permission": "write",
  "auto": true
}
```

### 5.2 角色设计（建议）

角色不写死，每个成员由三个属性组合而成：**角色**、**权限**、**是否自动接任务**。

| 角色 | 做什么 | 默认权限 | 例子 |
|---|---|---|---|
| PI | 技术决策、拆任务、分派、验收；也可以自己干 | 可写 | SmolVLA 和 DOA 里的 Opus |
| 执行员 | 负责某一块（P1、P2…），写代码、跑实验 | 可写 | DOA 里 Kimi 做 P1、Codex 做 P2 |
| 顾问 / 复核 | 只读，只给建议，不改任何文件 | 只读 | SmolVLA 里的 Astra 6 |
| 手动成员（后续） | 不自动接任务，只有你手动触发时才干活 | 视情况 | DOA 里做 P3 的 Dot。第一版不做 |

权限对应到各 CLI：
- 只读：`codex -s read-only`、`kimi --plan`、`claude --permission-mode plan`。
- 可写：限制在 Lab 文件夹内。

**协作模式模板**，新建 Lab 时选一个，之后可改：
1. **主导 + 复核**（SmolVLA 式）：PI 干活，复核员审查并给建议。
2. **主导 + 分工**（DOA 式）：PI 定方案、拆任务，执行员各做一块，PI 验收。
3. **自定义**：自己配。

**手动成员（后续再做）**：沿用 DOA 里 `BudyWork/` 的做法。发给手动成员的内容写成文件，放进 `.lab/manual/<成员>/outbox/`，APP 提醒你转交；你把对方的回复放进 `inbox/`，再在 APP 里点"已收到"，PI 就会读到。等测试清楚怎么直接和 Dot 交流后再定。

### 5.3 agent 之间怎么沟通：`lab` 命令（v0.2 已实现）

Lab 里每个 Claude 岗位都能用 `bin/lab`，所有往来都写进 `.lab/transcript.jsonl`，APP 的"动态"里能看到：

| 命令 | 作用 |
|---|---|
| `lab ask <成员> "<内容>"` | 发进对方会话（对方看到"[来自 实验室 · PI]"），等它回复。最多等 9 分钟（agent 的 shell 工具 10 分钟超时），超时给回执号 |
| `lab result <回执号>` | 取回超时的回复 |
| `lab assign <成员> "<任务>"` | 记到任务板，交给对方，不等待；对方做完，结果作为新消息交回给派任务的人 |
| `lab tell <成员> "<内容>"` | 留言，不等回复（秘书转达你的答复时用） |
| `lab report "<内容>"` | 上报给秘书，秘书的回复发到你的 Telegram |
| `lab note "<决定>"` | 记一条决定到 `.lab/decisions.md` |
| `lab status` | 成员、状态、进行中的任务（秘书看到所有实验室） |

秘书写成 `<实验室>/<成员>`，比如 `lab ask smolvla/pi "…"`。

**交回完整过程**：`lab ask` 的回复和交回的任务结果，除了对方最后的回复，还附上这一轮它中途说过的话和**实际执行过的命令、改过的文件**（✓/✗）。秘书转告时以实际操作为准；agent 的说明里也要求最后一段回复把做过的事写全，因为发到 Telegram 的只有最后一段。

**防止互相等待**：A 在等 B 时，B 不能反过来 `lab ask` A，不管是直接的还是绕一圈的，都会被拒绝并提示改用 `lab tell`。转问最多 5 层。

**Codex 岗位**在沙箱里运行，没有 `lab` 命令：它们只回答，回答会自动交回给提问的人。只读岗位用只读沙箱，执行岗位只能写实验室文件夹。

**岗位说明**：每个新会话（以及接续来的已有会话）第一轮开头会附上岗位说明：身份、职责、成员列表、`.lab/` 记忆在哪、怎么沟通、什么时候必须请示。加人或移人时，PI 下一轮开头会收到系统通知，不额外消耗一轮。

**接续已有会话**：岗位可以接着你在这个文件夹里用 Claude Code 或 Codex 开过的会话干（比如 SmolVLA 原来的 Opus 会话和 Astra 6 复核会话），原来的上下文都在。接续后不要在终端里同时用同一个会话。

PI 的说明里写清楚**什么时候必须请示你**：
- 改变研究方向或范围
- 不可逆的操作
- 复核员和 PI 意见冲突，而且没法自己裁决
- 大量占用 GPU 或时间的实验
- 任何对外发布的内容

### 5.4 你直接和任何人说话

在 APP 右侧对话面板里，可以切换对象：秘书、某 Lab 的 PI、某 Lab 的某个成员。切过去显示的就是那个会话的完整历史，包括其他 agent 发给它的消息。

**介入模式**：你直接对某个成员说话时，消息标成"[用户直接指示 · 最高优先级]"，同时写进 Lab 的记录，并通知 PI。这样 PI 知道你改了方向，而不只是聊天记录里多了一句。任何正在跑的一轮都可以随时**叫停**（v0.1 已对秘书实现）。

---

## 6. 员工栏与额度

每个账号一行：图标、名称、套餐标签，下面是额度条。额度数据来源如下（标"待验证"的实现时先确认能拿到）。

| 账号 | 显示 | 数据来源（v0.1 均已实现） |
|---|---|---|
| Claude（Pro） | 5 小时、每周、Fable 每周 | `GET api.anthropic.com/api/oauth/usage`，用 `~/.claude/.credentials.json` 里的令牌 |
| ChatGPT（Pro 100） | 每周（这个套餐没有 5 小时额度） | `GET chatgpt.com/backend-api/wham/usage`，用 `~/.codex/auth.json`，和 Codex 的 `/status` 一致 |
| Kimi（Kimi Code） | 5 小时、每周、每月（¥） | `GET api.kimi.com/coding/v1/usages`。令牌约 15 分钟过期，先用 Kimi CLI **自带的代码**刷新（它自己加锁、自己保存），再查询 |
| DeepSeek（API） | 余额（¥） | `GET api.deepseek.com/user/balance`，key 来自 `config.json` 里 `api_accounts` 指定的文件 |
| Gemini（Antigravity） | Gemini 和 Claude/GPT 两组，各有 5 小时、每周 | `agy -p /usage --output-format json`：本地斜杠命令，不调用模型，不耗额度 |

- 令牌只在后台进程里使用，只发给对应厂商自己的接口，**不显示、不记录**。
- 额度每 5 分钟刷新一次，每轮对话结束后也会刷新（最多一分钟一次），也可以手动刷新。刷新失败时保留上次的数字，并标为过期。
- 额度条显示**剩余**量。剩余不足 20% 时用珊瑚色加 ⚠，用完时用红色并写明重置时间。不用黄色，因为琥珀色专门表示"和你有关"。
- 第一版只展示，不在 APP 里登录或退出。

---

## 7. 界面

风格：图标走高级极简，界面圆润、亲和、简约。布局参考 Claude 桌面版、Codex 桌面版、VS Code。浅色、深色、跟随系统三种外观。**琥珀色只用在和你有关的地方**：你发的消息、等你批准的事、代表你的圆点。

### 7.1 主界面（三栏，v0.1 已实现）

| 左栏 · 员工 | 中间 · 总部 | 右栏 · 对话 |
|---|---|---|
| Logo 和名字；每个账号一张卡片：图标、套餐、额度条或余额；手动刷新；外观切换 | Telegram 和后台的连接状态；待你批准的事（琥珀色卡片，可直接确认或拒绝）；秘书卡片（模型、状态、正在做什么、最近一次回复）；实验室区（v0.2 开放） | 和秘书的完整对话（与 Telegram 同一会话，每条标来源）；模型和 effort 选择；工作中显示正在做的事；叫停按钮；确认卡片 |

### 7.2 总部和实验室（v0.2）

不再用圆桌。界面按组织层级来：
- **总部视图**：秘书的状态和总进度，各实验室的卡片（显示 PI、成员数、进行中的任务、待批事项）。
- **进入某个实验室**：PI 在最上面，成员在下面，呼应 Logo 的层级；旁边是任务板和文件。点任何一个岗位，右侧对话面板切到它的当前会话，旧会话可以展开翻看。
- 点 ⊕ 添加岗位：选角色、职责、账号、模型、effort。
- 岗位状态：空闲 / 工作中 / 等待请示。

### 7.3 图标

- 厂商图标来自 `AI_Product_Logos_2026-10-11/`，拷在 `app/src/assets/providers/`。界面上统一放在白色圆角底块上（有的厂商图标是黑色透明底）。ChatGPT 图标去掉了随系统变白的样式，否则在白底块上看不见。
- APP 自己的 Logo 在 `assets/brand/`，窗口、任务栏和应用菜单都用它。

---

## 8. 技术选型

| 部分 | 选择 | 理由 |
|---|---|---|
| 桌面外壳 | Electron | Claude、Codex 桌面版都是 Electron，前端做漂亮最方便。关窗即退出，生命周期好控制。 |
| 前端 | React 18 + TypeScript + Vite 5 + Tailwind 3 | 颜色全部用 CSS 变量，浅色和深色是两套单独调过的配色。 |
| 后台 core | Python（FastAPI + WebSocket） | 复用现有 `tools/` 和 Python 环境，调用 CLI 子进程方便。 |
| 通信 | 只监听 127.0.0.1，带随机令牌 | 不对外暴露。 |

- Electron 44 的安装脚本需要 Node 22.12 以上，所以在 `~/.local/opt/node-v22.23.3-linux-x64/` 另装了 Node 22（不需要 sudo，系统的 Node 18 不变）。只有构建前端时需要它，运行 APP 不需要。
- Ubuntu 24.04 下，Chromium 沙箱需要 root 配置 `chrome-sandbox`，所以暂时用 `--no-sandbox` 启动。APP 只加载自己的本地页面，外部链接交给系统浏览器。打开沙箱的方法见 README。
- 在国内，所有外网请求都走 `config.json` 里 `network.proxy` 指定的代理（clash，7890）。从桌面图标启动时继承不到终端的代理变量，所以由后台统一设置，并传给 agent 子进程；代理没开时自动运行 `clashon -s`。

---

## 9. 目录结构

```
Lab_Supervisor/
├── principal.sh          # 启动 APP（桌面图标也调用它）
├── app/                  # Electron + React 前端
│   ├── electron/         # 主进程：拉起后台、关窗时停止后台
│   └── src/              # 界面
├── core/                 # Python 后台
│   ├── main.py           # 入口、单实例锁、代理、退出清理
│   ├── relay.py          # Telegram 透明中继
│   ├── telegram.py       # Telegram 接口、Markdown 转换
│   ├── sessions.py       # 持续会话：一个会话一个队列，一次一轮
│   ├── console.py        # 常开终端：交互式 CLI 跑在虚拟终端里
│   ├── agents/           # 各厂商适配器：claude、codex
│   ├── labs.py           # 实验室、岗位、lab 命令、任务板、防死锁
│   ├── providers.py      # 各厂商可选的模型和 effort
│   ├── approvals.py      # 危险操作确认
│   ├── accounts.py       # 员工与额度
│   ├── server.py         # 本机 HTTP + WebSocket 接口
│   └── hooks/            # guard.py 拦截危险 Bash 命令（规则在 guard_rules.json）；console_hook.py 常开终端的报告
├── bin/lab               # 给 agent 用的命令行工具
├── tools/                # 本机工具：GPU、训练、相机（机械臂暂缓）
├── secretary/            # 秘书的工作目录，CLAUDE.md 是它的说明
├── assets/brand/         # APP Logo
├── docs/                 # DESIGN.md、BRAND.md
├── config.example.json   # 提交到 git
├── config.json           # 实际配置，含 token，不提交
└── data/                 # 运行数据，不提交：会话、对话记录、额度缓存、日志
```

---

## 10. 安全

- Telegram token 只放在 `config.json`，并加入 `.gitignore`。从 README 里删除。建议在 @BotFather 换一个新 token。
- 删除现有的 `/cmd` 任意命令通道。秘书本身能执行命令，统一受第 4.3 节的确认规则约束。
- 只认管理员 chat_id。
- core 只监听本机地址。
- `data/`、`logs/`、照片、聊天记录都不提交到 git。

---

## 11. 分阶段计划

| 阶段 | 内容 | 验收标准 |
|---|---|---|
| ✅ M0 清理 | `.gitignore`、token 移出 README、删除 agy 的关键词逻辑和守护进程、第一次提交 | 仓库里没有密钥 |
| ✅ M1 核心中继 | core + Telegram 透明中继 + 秘书会话（先做 Claude 适配器）+ 丢弃离线消息 + "正在输入" + 发照片 + 危险操作确认 | 不开 APP 窗口，单独跑 core：手机发消息，收到秘书真正的 AI 回复，上下文能延续 |
| ✅ M2 APP 外壳 | Electron 窗口；左栏员工和额度；右栏和秘书对话（与 Telegram 同一会话）；秘书的模型和 effort 可选 | 关窗后 bot 不再应答 |
| ✅ M3 实验室（v0.2） | 新建或导入 Lab、PI、添加岗位、层级视图、切换会话看历史、`lab` 命令、任务板、上报给秘书、介入模式 | 能复现"Opus 主导 + Astra 6 复核"的流程 |
| M4 扩展 | Kimi、agy（Gemini）适配器；API 类成员；接续会话时导入原有历史；Dot 等手动成员；会话快满时提醒轮换；界面打磨 | 能复现 DOA 的分工流程 |
| M5 常开终端 | Claude、DeepSeek 先做（已完成）；Codex、Kimi、Gemini 随后 | 定时任务、后台监控、连接器、`/` 命令在 Principal 里照常可用 |
| M6 整体布局和形象 | 重新设计布局和视觉 | 待定 |
| M7 资源 | 第 13 节 | 待定 |

---

## 12. 已确认的决定

1. **Dot**：OpenAI 的产品，对标 Grok。第一版不做，等测试清楚怎么直接和它交流后再加。
2. **新建 Lab**：默认放在 `~/Desktop/<名字>`，同时支持导入已有文件夹。
3. **秘书默认**：Claude Opus 5.5 · max，可在 APP 里调。
4. **Gemini**：放进员工栏，通过 agy 调用，后续的 Gemini Argon 也是可用的成员。
5. **Node**：Node 18 装不了 Electron 44，已在用户目录装 Node 22，只用于构建。
6. **名字和 Logo**：Principal，标语 "One principal. Many agents."，Logo 是五色缺口圆环加琥珀色圆点（见 BRAND.md）。
7. **岗位与会话分开**：岗位长期，模型和会话可换，记忆放在 Lab 文件夹里（Budy 和 GPT 的建议）。
8. **界面按层级**：总部 → 实验室 → 岗位，不再用圆桌（Gemini 的缺口圆桌只用在 Logo 上）。
9. **介入模式**：你直接下的指示是最高优先级，并通知 PI；随时可以叫停。
10. **常开终端**：先做 Claude 和 DeepSeek，Codex、Kimi、Gemini 随后；秘书和所有 PI 默认常开，其他岗位按需，每个岗位可单独开关。

---

## 13. 资源（设计理念，暂不实现）

账号是"会思考的员工"，资源是"员工可以用的东西"：租的 GPU 服务器、机械臂、家里的树莓派、相机、开发板等。资源属于总部，不属于某个实验室，所以**各实验室都能用**。

**你登记一次，大家都能用**
- 在 APP 里添加一个资源：名字、类型（服务器 / 机械臂 / 树莓派 / 相机 / 其他）、怎么连（地址、端口、用户名、密码或密钥）、用途说明、哪些实验室可以用。
- 界面上一眼能看到所有资源和状态：在线还是离线，服务器的 GPU 占用和到期时间，机械臂正被谁用。位置可以和员工栏并列，具体等整体布局改完再定。

**密码和密钥只有 Principal 拿着**
- 密码、密钥存在 Principal 自己的受保护位置（只有你的用户能读），不写进任何 agent 的提示词、对话记录或 Lab 文件夹。
- agent 用的是资源的名字，不是密码。比如 `lab source ssh gpu-a100 "nvidia-smi"`、`lab source copy gpu-a100 本地路径 远端路径`，由后台替它连上去。界面上可以点"显示"查看密码，但 agent 看不到。
- 只有密码的服务器，第一次登记时由 Principal 生成专用密钥并装到服务器上，之后都用密钥。

**用资源也要守规矩**
- 每个资源有自己的危险规则，沿用确认卡片：远端的 `rm -rf`、关机、长时间占满 GPU 的训练要你同意；机械臂和真实硬件的运动指令默认每次都要你同意，或者先在仿真里跑过。
- 独占的资源（机械臂、相机）同一时间只给一个实验室用，用完释放；共享的资源（服务器）记录谁在用、用了多久。
- 每次使用都记一笔：哪个实验室、哪个岗位、做了什么。实验室的 `.lab/` 记忆里也记下"用过哪些资源、结果如何"。

**以后可以接的**：云服务器到期提醒和续费提示；树莓派上的传感器读数；机械臂的状态面板和急停按钮。
