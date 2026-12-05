# 让 AI 帮你装 Principal

这份说明是写给你的 AI 助手看的。用法：在克隆下来的 Principal 文件夹里打开你的 AI 命令行（Claude Code、Codex、Kimi……都行），对它说：

> 读 docs/SETUP_FOR_AI.md，照着帮我把 Principal 装好、配好。

---

## 给 AI 的规则

你在帮用户把 Principal 装到 TA 自己的 Linux 电脑上。Principal 是一个桌面应用：用户当老板，用户电脑上已经登录的 AI 命令行工具（Claude Code、Codex 等）当员工。动手前先读 `README.md` 的"快速开始"一节。

- **不要用 sudo。** 安装全程不需要 sudo；真遇到要 sudo 的事，停下来把命令和原因告诉用户，让 TA 自己执行。
- **不要碰密钥。** 飞书 App Secret、Telegram token、DeepSeek API key 由用户在 APP 的设置页里自己填。不要让用户把它们贴给你，也不要写进任何文件。
- **不要改 Principal 的代码来"修"安装问题。** 装不上就把完整报错、你查到的原因和建议告诉用户。网络、代理、缺少系统工具这类环境问题可以帮着解决。
- **不要提交或推送任何东西。** 你是来安装的，不是来改代码的。用户想改代码，请 TA fork 后新建分支，按 `CONTRIBUTING.md` 提 Pull Request。
- 每一步做完简短告诉用户结果；要用户亲自做的事（登录 AI 工具、填设置），说清楚在哪里点、填什么。

## 1. 检查环境

```bash
uname -s                      # 必须是 Linux
. /etc/os-release && echo "$PRETTY_NAME"   # 作者在 Ubuntu 24.04 上开发；其他发行版多半也行，没测过
df -h ~ | tail -1             # 需要约 500 MB 空间（Electron、Python 依赖）
echo "${XDG_CURRENT_DESKTOP:-没有桌面}"     # 要在桌面环境里运行
```

不是 Linux 就停下：Principal 目前只支持 Linux。用户在 Windows 11 上的话，可以告诉 TA 有一条**没测过**的路：WSL2 里装 Ubuntu 24.04，WSLg 能显示 Linux 的图形窗口。macOS 不支持。

## 2. 网络

国内网络下载 Electron 和 Python 包可能很慢或失败。安装不需要 Node：每个发布版自带构建好的界面。

```bash
echo "https_proxy=${https_proxy:-未设置}"
curl -sI --max-time 10 https://github.com | head -1
```

- 用户有代理：在同一个终端里 `export https_proxy=http://127.0.0.1:<端口> http_proxy=$https_proxy` 再继续。
- 没有代理：用国内镜像，后面运行安装脚本时加上 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`。
  从镜像下载的 Electron 同样按发布时记下的 sha256 核对，对不上不会使用。

## 3. uv（Python 环境工具）

```bash
command -v uv || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
```

## 4. AI 命令行工具

至少要有一个已经装好**并且登录过**的：

```bash
for c in claude codex kimi agy; do printf '%-7s' $c; $c --version 2>/dev/null | head -1 || echo "没装"; done
```

| 工具 | 怎么装 | 怎么登录（用户自己做） |
|---|---|---|
| Claude Code | 见 https://docs.claude.com/en/docs/claude-code | 终端里运行 `claude`，按提示登录 |
| Codex CLI | 见 https://github.com/openai/codex | `codex login` |
| Kimi CLI | 见 https://github.com/MoonshotAI/kimi-cli | 运行 `kimi`，按提示登录 |
| DeepSeek | 不用装，借 Claude Code 运行 | APP 设置里填 API key |

登录是交互式的，要用户亲自完成。不要替用户输入账号密码。

## 5. 运行安装脚本

```bash
./install.sh
```

它会建 `.venv`、装 Python 依赖、下载 Electron（一个压缩包，约 120 MB）、放好这一版自带的界面（`app/prebuilt/` → `app/dist/`）、加到应用菜单。不需要 sudo，不需要 Node。

只有界面源码和发布时不一样（用户改过 `app/src`，或者检出的不是发布版）时，它才改为在本机构建：需要 Node 22.12 以上，没有就下载到 `~/.local/opt`，再 `npm ci`、构建。这种情况下 `NODE_MIRROR=https://npmmirror.com/mirrors/node` 和 `npm_config_registry=https://registry.npmmirror.com` 可以换镜像。

常见问题：

- Electron 下载失败：设代理，或者加第 2 步里的镜像变量重跑。
- 提示「下载到的 Electron 和发布时记下的不一样」：下载被截断或镜像给的不是原文件。换一个镜像，或者去掉 `ELECTRON_MIRROR` 用代理直接下。不要绕过这个检查。
- `uv` 找不到：`export PATH="$HOME/.local/bin:$PATH"` 后重跑。
- `npm ci` 失败（只有在本机构建界面时才会遇到）：把报错给用户看；常见原因是网络，或者 `app/package-lock.json` 被改过（`git status` 看一下）。

装完检查：

```bash
.venv/bin/python -c "import core.main" && echo "后台 OK"
test -f app/dist/index.html && echo "界面 OK"
test -x app/node_modules/electron/dist/electron && echo "Electron OK"
```

## 6. 第一次打开

告诉用户从应用菜单打开 **Principal**，或在这个文件夹运行 `./principal.sh`。第一次会弹出设置：

- **代理**：第 2 步用了代理的，这里也填上（AI 工具也会走这个代理）。
- **飞书 / Telegram**（可选）：想在手机上和秘书说话再配。飞书的步骤在 README 和设置页里都有。
- **DeepSeek API key**（可选）。

正常的样子：左栏是总部、秘书、"需要你"和各实验室；旁边"总部"最上面是秘书和一个输入框；右上角的小胶囊点开是各家 AI 的额度。让用户在那个输入框里发一句"你好"试试：发出去以后窗口会换成和秘书的对话，回答出现在那里。

## 7. 按用户的情况配置（可选）

- `secretary/local.md`：告诉秘书用户电脑上有什么项目、用什么工具。问用户后，参照 `secretary/local.example.md` 写；它只留在本机，不进 git。
- `examples/tools/` 是作者自己实验室的工具（机械臂、相机、训练进度），用户没有这些设备就不要启用。
- 实验室、机器人、服务器都在 APP 里建，不用改文件。

## 8. 出问题时

- 后台日志：`data/logs/core.log`
- 界面白屏或样式不对：`cd app && npm run build`，再重开 APP。
- 额度列表里（右上角的胶囊点开）某家读不到：多半是那个命令行工具没登录或登录过期，让用户重新登录。
- 右上角手机图标带黄点：点开看"本机的 AI 工具"，是哪个命令行工具更新后少了 Principal 要用的参数；先更新 Principal。
- 解决不了：把日志里相关的几行和你的判断告诉用户，让 TA 用 APP 左下角的反馈按钮报给作者（会自动带上版本和系统信息，不带对话内容）。

## 9. 以后更新

作者发新版本时，APP 左下角会提示，点"更新并重启"即可。手动更新：`git pull && ./install.sh --update`。

仓库是公开的，用 HTTPS 地址克隆的不需要登录 GitHub。用 SSH 地址克隆的要先在 GitHub 上加好 SSH key，否则检查更新会报连不上；这时把地址换成 HTTPS 就行：`git remote set-url origin https://github.com/zhaoyufei122/Principal.git`。
