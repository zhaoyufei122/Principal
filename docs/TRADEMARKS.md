# Principal 名称与标识使用政策

> 生效：2026-10-13 · 维护者：Yufei Zhao（GitHub [@zhaoyufei122](https://github.com/zhaoyufei122)）
>
> 这份政策说明 Principal 的名称和标识可以怎么用。它和代码许可（[LICENSE](../LICENSE)，AGPL-3.0-only）并行，**不限制 AGPL 授予你的任何权利**：你照样可以按 AGPL 使用、修改、分发代码。它只管名称和标识。

## 1. 适用范围

| 标识 | 说明 |
|---|---|
| 名称 | **Principal**（作为本软件的名称） |
| 标语 | **One principal. Many agents.** |
| Logo | 五色圆桌和琥珀色圆点：`assets/brand/`、`app/build/icon.png`、`app/build/tray*.png`、`app/src/assets/logo.png` |
| 秘书形象 | Principal Secretary：`app/src/assets/secretary/` 里的人物和各状态图 |
| 官方渠道 | GitHub 仓库 `zhaoyufei122/Principal` 及其 Releases；维护者以后公布的其他渠道 |

名称、Logo 和官方渠道由项目维护者 Yufei Zhao 管理。颜色和图形的规范见 [BRAND.md](BRAND.md)。

**目前这些名称和标识都没有注册商标。** 这份政策是项目对名称和标识的使用规则，也是对"什么算官方 Principal"的说明，不是在声称已有注册商标。

## 2. 和 AGPL 的关系

- AGPL-3.0 是版权许可，不涉及商标。依照 AGPLv3 第 7 条 (e) 项，本项目**不授予**使用 Principal 名称、Logo 和秘书形象作为商标或产品标识的权利。
- 依照 AGPLv3 第 7 条 (c) 项，修改版应以合理的方式标明与原版不同，不得歪曲其来源。
- 除此之外，这份政策不对代码附加任何限制。

## 3. 不用问就可以做的

- 在文章、教程、评测、论文、视频、演讲里提到 Principal，介绍它、评价它、和别的软件比较。
- 如实说明你的项目"基于 Principal"或"fork 自 Principal"，并给出原项目链接。
- 展示 Principal 的截图，并注明来源。
- 按 AGPL 使用、修改和分发代码，包括原样转发官方发布的、未经修改的版本（这时保留原名和 Logo 没有问题）。
- 在 Principal 的插件、工具或集成里说明"用于 Principal""兼容 Principal"，只要不让人误以为它是官方出品。

## 4. 不可以做的

- 宣称或暗示你的版本是 Principal 的官方版本。
- 暗示你的项目、产品或服务得到了 Yufei Zhao 或 Principal 项目的认可、背书或合作。
- 冒充 Principal 的官方组织、仓库、发布渠道或账号。
- 把 "Principal" 名称、Logo 或秘书形象用作你自己产品或服务的名称和主要标识，或用容易混淆的相似名称和图形。

## 5. 发布修改版（fork）时

1. 换一个不会和 Principal 混淆的名字和图标。需要改的地方：`app/package.json` 里的 `productName`、`app/build/` 的图标、`assets/brand/`、界面里的 Logo（`app/src/assets/logo.png`）。
2. 写明来源，比如："基于 Principal（https://github.com/zhaoyufei122/Principal）修改"。
3. 保留原有的版权和许可声明，按 AGPL 提供对应源码，并说明你改了什么（这是 AGPL 本身的要求）。
4. 秘书形象在修改版里能否继续使用，见下一节；在维护者明确之前，请换成你自己的形象。

只是自己用、或在组织内部试用修改版，不需要换名字。

## 6. Logo 和秘书形象的来源

- **Logo**：由 Yufei Zhao 构思和撰写提示词（见 [BRAND.md](BRAND.md) 的提示词存档），用 ChatGPT（gpt-image）生成，2026-10-11 选定。文件内嵌 C2PA 来源记录，注明为 AI 生成。
- **秘书形象**（人物各状态图和 AI Core 外观）：用 ChatGPT（gpt-image）生成，2026-10-12，经 `tools/secretary_assets.py` 清理和对齐。原图的 C2PA 记录同样注明为 AI 生成。
- AI 生成的图像在不同国家和地区能否受版权保护、保护到什么程度，目前并不确定。项目**不主张**超出适用法律承认范围的权利。无论是否享有版权，它们作为 Principal 的项目标识，都适用本政策第 4、5 节。
- 秘书的 **AI Core** 图上画的是各家 AI 的标志（见下一节），这部分属于各公司的商标。

## 7. 第三方商标

Claude（Anthropic）、ChatGPT 和 Codex（OpenAI）、Gemini 和 Antigravity（Google）、Kimi（Moonshot AI）、DeepSeek（DeepSeek）等名称和图标归各自的权利人所有。Principal 用它们只是为了标明你在用哪一家的工具，Principal 与这些公司没有隶属、合作或背书关系。详见 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。

## 8. 联系

不确定某种用法是否可以，或者想获得这份政策以外的许可，请通过 GitHub [@zhaoyufei122](https://github.com/zhaoyufei122) 联系维护者。

---

### English summary

The code of Principal is licensed under AGPL-3.0-only; this policy covers only the name and marks and does not restrict any right the AGPL grants. "Principal", the tagline "One principal. Many agents.", the round-table logo, the Principal Secretary character and the official channels (the `zhaoyufei122/Principal` repository and its releases) are managed by the maintainer, Yufei Zhao. None of them is a registered trademark at this time. Under AGPLv3 section 7(e) no trademark rights are granted, and under section 7(c) modified versions must be marked as different from the original. You may refer to Principal, say truthfully that your work is based on it, show screenshots with attribution, and use, modify and distribute the code under the AGPL. You may not present a fork as the official Principal, imply endorsement by Yufei Zhao, impersonate the project's official channels, or use the name, logo or character as your own product's identity. Forks that are distributed should use their own name and icons and state their origin. The logo and the secretary artwork were generated with ChatGPT (gpt-image) from the maintainer's prompts; their copyright status may vary by jurisdiction and no rights beyond what applicable law recognizes are claimed. Third-party names and logos belong to their owners.
