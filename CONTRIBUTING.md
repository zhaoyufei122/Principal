# 参与 Principal

谢谢你愿意帮忙。Principal 目前是 **v0.7 Alpha**：一个人在维护，功能和界面还在变。Issue 和 Pull Request 都欢迎，回复可能不快。

## 提 Issue

在 GitHub 的 Issues 里选模板：

- **问题**：写清楚版本号（界面左下角）、系统、你做了什么、期望看到什么、实际看到什么。能复现的步骤最有用，再附上截图或 `data/logs/` 里相关日志的片段。
- **想法**：说说你想做成什么事、现在卡在哪，比直接给方案更有用。

贴截图和日志之前，先把**令牌、密钥、聊天内容、个人路径和实验数据**遮掉。永远不要贴 `config.json`。

## 提 Pull Request

1. Fork 这个仓库，从 `main` 新建分支，一个 PR 只做一件事。`main` 只由维护者合并；有写权限的协作者也请走 PR，不要直接推送到 `main`。
2. PR 说明里写：改了什么、为什么改、你是怎么测的。改了界面的，附改动前后的截图（浅色和深色都要）。
3. 大一点的改动（新功能、改架构、加依赖），先开 Issue 讨论，免得白做。

## 代码风格

- 和周围的代码保持一致：命名、注释密度、写法都跟着现有文件走。
- 注释写"为什么这样做"，不复述代码在做什么。
- Python 3.12，能用标准库就不加依赖；前端是 TypeScript（strict）+ React + Tailwind。
- 界面文字用中文，短而直白，说清楚发生了什么、你要做什么。颜色规范见 [docs/BRAND.md](docs/BRAND.md)：琥珀色只用在"需要你出手"的地方。
- 不改动和这次 PR 无关的代码。

## 基本测试

提交前至少跑：

```bash
# 前端：类型检查和构建
cd app && npm run build

# 后台：全部测试（用临时数据目录和替身 CLI，不碰你的真实数据，不调用模型）
.venv/bin/python -m unittest discover -s tests -t .
```

改了后台行为的，用临时数据目录跑一个独立的后台来测，**不要拿你自己真实的实验室和会话测试**：

```bash
T=$(mktemp -d)
echo '{"secretary":{"provider":"claude","model":"claude-sonnet-5-5","effort":"low"}}' > $T/config.json
LAB_SUPERVISOR_DATA=$T PRINCIPAL_CONFIG=$T/config.json .venv/bin/python -m core.main --no-telegram
```

改了岗位能执行的命令或确认规则（`core/hooks/`）的，要说明测过哪些命令会被拦、哪些放行。

## 发布一个版本（维护者）

装发布版的人不需要 Node：构建好的界面随版本放在 `app/prebuilt/` 里。它只在发布时更新，平时改界面不用管它（源码和它对不上时，`install.sh` 自动改为在本机构建，不会用到过时的那份）。

1. 改 `app/package.json` 的版本号，写好 `CHANGELOG.md`。
2. `tools/prebuilt.py make`（需要 Node 22 和 `npm ci` 过的 `app/node_modules`）：构建界面，放进 `app/prebuilt/`，记下界面源码的哈希、Electron 的版本和压缩包的 sha256，收集打包进去的各个库的许可全文。
3. 跑全部测试；`tools/prebuilt.py check` 应当成功（界面源码在第 2 步之后没有再动过）。
4. 把 `app/prebuilt/` 和其余改动一起提交，打标签 `vX.Y.Z` 并推送。APP 的「检查更新」只认标签。

## 不要提交的东西

- `config.json`、`data/`、`logs/`、`secretary/local.md`、`secretary/notes.md`（`.gitignore` 已经排除，不要强行加进来）
- `app/prebuilt/` 的改动（它由维护者在发布时生成；你的 PR 里不要带）
- 任何令牌、密钥、密码，包括测试用的
- 真实的聊天记录、实验室的研究数据、个人信息

不小心提交了密钥：马上告诉维护者，并且**先去对应的平台作废、换新**。只从 git 里删掉是不够的。

## 许可和你的权利

- Principal 以 [AGPL-3.0-only](LICENSE) 发布。你提交的贡献也以 AGPL-3.0-only 许可提供给项目和所有人。
- 你必须有权提交这些内容：是你自己写的；或者是你有权按 AGPL-3.0-only 提供的。如果你的雇主或学校可能对你写的代码有权利，先取得他们同意。
- **不要提交来源不明或许可不兼容的第三方代码和素材。** 确实需要引入时，在 PR 里写明来源、版权人和许可，并把它加进 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 用 AI 工具辅助写代码可以，但你要读过、测过，并对提交的内容负责。
- 你的贡献会按实际贡献署名：提交记录里保留你的作者信息，较大的贡献会在发布说明里提到。

## 关于以后的商业许可

维护者以后可能在 AGPL 之外，另外提供商业许可（双重许可）。要这样做，需要贡献者授予项目相应的再许可权，所以以后可能会请贡献者签署一份贡献者许可协议（CLA）。

**目前还没有 CLA，也不要求签任何东西。** 方案草案在 [docs/CLA_PROPOSAL.md](docs/CLA_PROPOSAL.md)，还在等维护者审阅。在 CLA 生效之前，较大的外部贡献合并前，维护者会先单独和你确认。

## 名称和 Logo

代码许可不包括 Principal 名称、Logo 和秘书形象的使用权，见 [docs/TRADEMARKS.md](docs/TRADEMARKS.md)。
