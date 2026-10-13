# 品牌（暂定）

> 2026-10-11 暂定，不合适再换。名称、Logo 和秘书形象可以怎么用，见 [TRADEMARKS.md](TRADEMARKS.md)。

| 项目 | 内容 |
|---|---|
| 名字 | **Principal** |
| 标语 | One principal. Many agents. |
| 含义 | 经济学"委托人–代理人"里的委托人；Lab 里的 PI（Principal Investigator）；主理人。你是 Principal，所有 AI 都是 agent。 |
| 图标风格 | 高级极简（瑞士几何风） |
| 界面风格 | 圆润、亲和、简约 |

## 颜色

| 用途 | 颜色 |
|---|---|
| 深色背景 | `#0D0F12` |
| 主色（agent、数据流、额度条） | `#3B82F6` |
| **人类介入色**（你的位置、等你批准、你的指示） | `#F59E0B` |

琥珀色只用在"和你有关"的地方，界面上看到它就知道要你出手。

## Logo

正式版：`assets/brand/principal-logo-1254.png`（透明底，GPT Image 生成，2026-10-11；文件里有 C2PA 来源记录）。各尺寸在 `assets/brand/principal-<尺寸>.png`。

五个座位的颜色（顺时针，从右上开始）：蓝 `#327EFB`、青 `#01B8DD`、绿 `#0CB888`、紫 `#8652FA`、粉 `#FB4698`；你的圆点：琥珀 `#FD9C00`，带光晕。

## 秘书形象

Principal Secretary：八种状态图和各家模型的 AI Core，2026-10-12 用 ChatGPT（gpt-image）生成，原图在 `assets/secretary/source/`（不进 git），界面用的是 `tools/secretary_assets.py` 处理后的 `app/src/assets/secretary/`。AI Core 上画的是各家 AI 的标志，属于各公司的商标，见 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。

## Logo 第一版提示词（存档）

```
Design an app icon for "Principal", a desktop app where one human runs a
personal organization of AI agents.

THE IDEA
The human is the principal: they set goals and make the final calls. A
secretary agent takes their instructions and dispatches them to several labs;
each lab is led by a PI agent that coordinates a few specialist agents. The
organization keeps working on its own, but the human can step in at any
moment, join any discussion, redirect it, or stop it. The icon should say,
in one glance: "a team that runs itself, with one seat that is always yours."

THE SYMBOL
A round table seen from directly above, drawn as a ring of six rounded seat
segments, evenly spaced, like chairs around a table.
- At the top of the ring, one seat is missing, leaving a clear gap. This gap
  is the principal's seat: the table is built with a place for the human to
  sit down and take over.
- In that gap sits a single small glowing amber dot: the human, present and
  in control, slightly apart from the agents.
- The six blue seat segments are the agents. They are identical in shape and
  calm in color, because they are roles, not personalities.
- Optional: a very faint blue dot at the center of the table for the shared
  work they gather around. Keep it subtle or leave it out.

STYLE
- Swiss-style geometric minimalism: precise, balanced, generous negative space.
- Thick, soft, rounded strokes with fully rounded ends. No thin lines.
- Flat colors, at most a soft inner glow on the amber dot. No 3D, no
  gradients on the seats, no texture.
- Calm and trustworthy, slightly friendly. A serious tool, not a toy.

COLORS
- Background: matte deep charcoal #0D0F12, as a rounded-square (squircle)
  app-icon shape.
- Seats (agents): cool blue #3B82F6.
- Principal dot: amber #F59E0B with a gentle glow.

DO NOT INCLUDE
Any text or letters (not even the app name), robot heads, brains, chat
bubbles, circuit lines, sparkles, stars, people silhouettes, or any existing
company or AI brand logo.

OUTPUT
1024x1024, centered, about 15% padding on every side. It must stay clearly
recognizable when shrunk to 32x32 pixels: the ring, the gap at the top and
the amber dot should all still read.
Please produce 4 variations: (1) as described; (2) seats as small rounded
squares instead of arc segments; (3) a light version on an off-white
background #F7F5F0; (4) a slightly thicker, bolder ring for small sizes.
```
