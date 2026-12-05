# 第三方内容与许可说明

Principal 自己的代码以 AGPL-3.0-only 发布（见 [LICENSE](LICENSE)）。下面这些内容**不是** Principal 的作品，或者权利状态需要单独说明，它们**不随本项目改为 AGPL**，以各自的权利人和许可为准。

> 整理于 2026-10-13。标 ⚠ 的是公开发布前必须解决的问题。

## 1. 各家 AI 的名称和图标

| 文件 | 内容 | 权利人 |
|---|---|---|
| `app/src/assets/providers/claude.svg` | Claude 图标 | Anthropic |
| `app/src/assets/providers/chatgpt.svg` | ChatGPT / OpenAI 图标 | OpenAI |
| `app/src/assets/providers/gemini.svg` | Gemini 图标 | Google |
| `app/src/assets/providers/kimi.png` | Kimi 图标 | Moonshot AI（月之暗面） |
| `app/src/assets/providers/deepseek.svg` | DeepSeek 图标 | DeepSeek（深度求索） |

这些名称和图标是各公司的商标，Principal 只用它们标明界面里的模型来自哪一家，与这些公司没有隶属、合作或背书关系。

- ⚠ 这些图标取自一个第三方整理的品牌素材包（`AI_Product_Logos_*`，没有放进仓库），素材包本身的来源和许可**没有记录**。公开前要逐个确认来源，最好换成各公司官方品牌资源页提供的版本，并核对各自的品牌使用规范。

## 2. 秘书的 AI Core 图

`app/src/assets/secretary/cores/{claude,chatgpt,gemini,kimi,deepseek}.webp`：AI 生成的"核心"外观，上面画着对应公司的标志，所以包含第 1 节那些公司的商标元素。

- ⚠ 很多公司的品牌规范不允许改动标志的造型或颜色。公开前要确认这种风格化的用法是否可以；不行就把标志换成中性的图形（比如只用颜色区分），或者直接用官方原样图标。

## 3. Principal 的 Logo 和秘书形象（AI 生成）

| 文件 | 生成方式 |
|---|---|
| `assets/brand/*`、`app/build/icon.png`、`app/build/tray*.png`、`app/src/assets/logo.png` | Yufei Zhao 撰写提示词，ChatGPT（gpt-image）生成，2026-10-11 |
| `app/src/assets/secretary/states/*`、`alt/*`、`cores/*` | ChatGPT（gpt-image）生成，2026-10-12，`tools/secretary_assets.py` 处理 |

原图内嵌 C2PA 来源记录（softwareAgent: ChatGPT / gpt-image；digitalSourceType: trainedAlgorithmicMedia）。

- 按 OpenAI 的使用条款，在用户和 OpenAI 之间，输出内容归用户所有（以适用法律允许为限）。公开前请按生成时有效的条款再核对一次。
- AI 生成的图像能否获得版权保护、保护到什么程度，在不同国家和地区并不确定。项目不主张超出适用法律承认范围的权利。它们作为项目标识的使用规则见 [docs/TRADEMARKS.md](docs/TRADEMARKS.md)。
- ⚠ 这些图片随软件一起分发。公开前要决定它们的许可：比如"随官方版本原样分发；修改版须换掉 Logo"，以及秘书形象能不能在修改版里继续使用。
- ⚠ 秘书是动漫风格的人物。公开前请确认她不和现有的版权角色明显相似。

## 4. 截图

`docs/images/*.png`：Principal 自己的界面截图。额度、项目和对话都是演示数据，没有个人信息。截图里出现第 1 节的图标，以及 Claude Code 终端的界面（Anthropic 的产品界面），只用于说明 Principal 怎么工作。

## 5. 字体

界面的西文和数字用 **Geist** 和 **Geist Mono**（Vercel 与 basement.studio），随仓库一起放在 `app/src/assets/fonts/`，只取了拉丁字符的可变字重文件：

| 文件 | 字体 | 许可 |
|---|---|---|
| `geist-latin-wght-normal.woff2` | Geist | SIL Open Font License 1.1 |
| `geist-mono-latin-wght-normal.woff2` | Geist Mono | SIL Open Font License 1.1 |

许可全文和版权声明在同一目录的 `OFL.txt`（取自 https://github.com/vercel/geist-font ）。OFL 允许随软件一起分发，和 AGPL-3.0 不冲突；字体文件没有改动，也没有单独出售。

中文和其它文字不打包字体，用系统已安装的（Noto Sans CJK SC、苹方等）。

## 6. 运行时依赖

依赖的源码不放在仓库里，由 npm 和 uv 下载（版本见 `app/package-lock.json` 和 `core/requirements.txt`），各自保留原许可。

一个例外：每个发布版自带构建好的界面（`app/prebuilt/`，这样安装不需要 Node），里面打包了 React、xterm.js、react-markdown 等运行时依赖的代码（114 个包，113 个 MIT、1 个 ISC）。它们的版权声明和许可全文随这份构建一起放在 `app/prebuilt/THIRD_PARTY_LICENSES.txt`，由 `tools/prebuilt.py make` 从各个包里收集。Electron 不在仓库里，安装时单独下载。

| 依赖 | 许可 |
|---|---|
| Electron | MIT；内含 Chromium 等组件，许可见 Electron 发行包里的 `LICENSES.chromium.html` |
| React、react-dom、react-markdown、remark-gfm、remark-breaks | MIT |
| xterm.js（`@xterm/*`） | MIT |
| Vite、TypeScript、Tailwind CSS、PostCSS、autoprefixer（只用于构建） | MIT / Apache-2.0 |
| FastAPI、lark-oapi | MIT |
| uvicorn、httpx | BSD-3-Clause |
| pyte | LGPL-3.0 |

以上都和 AGPL-3.0 兼容。

- ⚠ 以后如果发布打包好的安装包（里面带 Electron、Chromium 和 node_modules），安装包里要附上这些组件的许可声明。可以用 `npx license-checker` 之类的工具生成完整清单，同时核对间接依赖。

## 7. 示例和外部工具

- `examples/tools/` 是作者为自己实验室写的示例脚本。它们调用外部软件，比如松灵 Piper 机械臂的 SDK，但**不包含**这些软件的代码。
- Principal 调用你电脑上已安装的 Claude Code、Codex、Gemini CLI / Antigravity、Kimi CLI 等命令行工具，这些工具不随 Principal 分发，使用它们要遵守各自的服务条款。

## 8. 第三方源代码

经检查，仓库里没有复制进来的第三方源代码。如果以后加入，必须在这里写明来源、版权人和许可，并确认许可和 AGPL-3.0-only 兼容。
