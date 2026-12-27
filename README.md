# CueStudio Skill Collection

[![Validate](https://github.com/mistbit/cuestudio-skill/actions/workflows/validate.yml/badge.svg)](https://github.com/mistbit/cuestudio-skill/actions/workflows/validate.yml)

把 [CueStudio](https://github.com/mistbit/cuestudio) 的音频、自由导演与双平台发布能力拆成三个可独立安装、独立开关的 Agent 插件 / Skill：

| 插件 | Skill | 职责 |
| :--- | :--- | :--- |
| `cuestudio-voiceover` | `voiceover` | 音色与 SFX 探测、多后端 TTS（Volc / MLX / Edge / OpenAI / HTTP）、发音修正、本地词级强制对齐、拟音/自动避让立体声 BGM 混音、`SRT` / `timeline.json` 导出、`-13.0 LUFS` 响度母带 |
| `cuestudio-open-director` | `open-director` | 事实调研与免费素材检索（Openverse / Wikimedia / NASA / Internet Archive / arXiv）、自由视觉渲染（Three.js/WebGL、Canvas 2D/SVG、Remotion、Manim、Blender）、抽帧联系表 QA（复用 `voiceover` 音频底座） |
| `cuestudio-publisher` | `publisher` | 任意本地 MP4 投稿 B 站（`biliup`）与上传 YouTube（Data API v3 断点续传），复用 CueStudio 登录态、封面提取压缩、章节生成与防重复回执；默认 `--dry-run`、B 站 `only_self`、YouTube `private` |

## 前置依赖

所有桥接脚本均为轻量封装，运行时会自动查找并切入本机 CueStudio 仓库的 `.venv/bin/python`：

- 已克隆并初始化 [CueStudio](https://github.com/mistbit/cuestudio)（含 `.venv` 与所需 `.env` 配置）
- `ffmpeg` / `ffprobe`（建议安装含 `libass` 的 `ffmpeg-full` 以支持字幕烧录）
- 可选渲染工具（按主题使用）：Google Chrome + Playwright / Node.js、Manim、Blender
- 发布依赖（仅 `cuestudio-publisher`）：
  - B 站：在 CueStudio 执行 `./studio bilibili install && ./studio bilibili login`
  - YouTube：在 CueStudio `.env` 配置 OAuth Client 并完成控制台授权

## 安装

支持安装到 **Antigravity**（全局插件）、**Claude Code**、**Codex** 或当前项目 `.agents/skills/`。

```sh
# 1. 一键安装全部 3 个插件，并绑定本机 CueStudio 根目录
./install.sh --all --repo /path/to/cuestudio

# 2. 只安装指定插件
./install.sh --plugin cuestudio-voiceover --repo /path/to/cuestudio
./install.sh --plugin cuestudio-open-director --repo /path/to/cuestudio
./install.sh --plugin cuestudio-publisher --repo /path/to/cuestudio

# 3. 安装为其他 Agent 的独立 Skill
./install.sh --all --target claude --repo /path/to/cuestudio
./install.sh --all --target codex --repo /path/to/cuestudio
./install.sh --all --target project --project /path/to/your-project --repo /path/to/cuestudio
```

也支持直接进入任一插件目录运行其 `install.sh --repo /path/to/cuestudio`，或通过环境变量 `CUESTUDIO_ROOT` 指定主仓库路径。

> 安装 `cuestudio-open-director` 时，脚本会自动将唯一源码 `plugins/cuestudio-voiceover/.../voiceover_bridge.py` 一并复制进目标目录，确保每个已安装插件**独立自包含**、单独启用也能运行，同时仓库内只维护一份音频桥接代码。

## 卸载

```sh
./uninstall.sh --all
./uninstall.sh --plugin cuestudio-publisher --target claude
```

卸载脚本只移除已安装副本，不会删除本仓库源码，也不会修改 `~/.gemini/config/config.json`。在 Antigravity 桌面端移除全局插件后，建议刷新或重启一次应用以同步界面缓存。

## 目录结构

```text
cuestudio-skill/
├── README.md
├── LICENSE
├── install.sh
├── uninstall.sh
├── scripts/
│   └── validate.sh
└── plugins/
    ├── cuestudio-voiceover/
    │   ├── plugin.json
    │   ├── README.md
    │   ├── install.sh
    │   ├── uninstall.sh
    │   ├── assets/logo.svg
    │   └── skills/voiceover/
    │       ├── SKILL.md
    │       ├── references/storyboard-spec.md
    │       └── scripts/voiceover_bridge.py
    ├── cuestudio-open-director/
    │   ├── plugin.json
    │   ├── README.md
    │   ├── install.sh
    │   ├── uninstall.sh
    │   ├── assets/logo.svg
    │   └── skills/open-director/
    │       ├── SKILL.md
    │       ├── references/rendering-recipes.md
    │       └── scripts/cuestudio_bridge.py
    └── cuestudio-publisher/
        ├── plugin.json
        ├── README.md
        ├── install.sh
        ├── uninstall.sh
        ├── assets/logo.svg
        └── skills/publisher/
            ├── SKILL.md
            └── scripts/publish_bridge.py
```

## 可选搭配插件（不打包进本仓库）

如果你还想使用 Google **Gemini API** 官方能力来生成补充视频镜头（`gemini-omni-flash-api`）、语音、音乐或做视频理解分析，可以在 Antigravity Agent Marketplace 单独安装官方插件 `Gemini API`（`antigravity-plugins-official/plugin/gemini-api`）。它生成的音视频素材可直接交给 `cuestudio-voiceover` 做对齐混音与响度母带，或交给 `cuestudio-publisher` 统一发布。

## Roadmap

后续可按需从 CueStudio 主仓拆出更多独立插件：

- `cuestudio-media`：独立封装多源免版权素材与论文检索（当前内置于 `open-director`）
- `cuestudio-topics`：热点选题雷达与资料聚合
- `cuestudio-github-ingest`：GitHub 仓库 / Release 自动拆解简报
- `cuestudio-localize`：多语言脚本本地化与双语字幕导出

## 校验

```sh
./scripts/validate.sh
```

## License

[MIT](LICENSE)
