# CueStudio SDK & Skills (`cuestudio-skill`)

[![Validate](https://github.com/mistbit/cuestudio-skill/actions/workflows/validate.yml/badge.svg)](https://github.com/mistbit/cuestudio-skill/actions/workflows/validate.yml)

完全独立的 **`cuestudio-sdk`** Python 包 + 三个零主仓依赖的 Agent 插件 / Skill，覆盖**配音对齐混音 → 自由导演渲染 → B 站 / YouTube 发布**全链路。

[CueStudio](https://github.com/mistbit/cuestudio) 主仓库反向依赖本 SDK，但**安装和使用本仓库完全不需要克隆 CueStudio**。

## 插件清单（v0.2.0）

| 插件 | Skill | 职责 |
| :--- | :--- | :--- |
| `cuestudio-voiceover` | `voiceover` | 多后端 TTS（Volc / Edge / OpenAI / HTTP / MLX）、发音修正、词级对齐、15 种程序化拟音 + 立体声自动避让 BGM、`SRT` / `timeline.json` 导出、`-13.0 LUFS` 响度母带 |
| `cuestudio-open-director` | `open-director` | 事实调研、免 Key 多源素材检索（Openverse / Wikimedia / NASA / Internet Archive / arXiv）、自由视觉渲染（Three.js/WebGL、Canvas 2D/SVG、Remotion、Manim、Blender）与 `--qa-sheet` 自检 |
| `cuestudio-publisher` | `publisher` | 任意本地 MP4 投稿 B 站（内置 `biliup` 安装与扫码登录）与上传 YouTube（Data API v3 断点续传 + 自动封面压缩 + 章节生成 + 防重复回执） |

## 独立安装

```sh
# 1. 安装独立 cuestudio-sdk 运行时（默认 ~/.local/share/cuestudio-skill/.venv）+ 全部 3 个插件
./install.sh --all

# 可选扩展依赖（按需安装）
./install.sh --all --extras edge      # 免 Key 微软 Edge-TTS
./install.sh --all --extras mlx       # Apple Silicon 本地 MLX TTS & 强制对齐模型
./install.sh --all --extras all       # 安装全部可选扩展

# 只安装指定插件 / 其他 Agent 目标
./install.sh --plugin cuestudio-publisher
./install.sh --all --target claude
./install.sh --all --target codex
./install.sh --all --target project --project /path/to/your-project
```

也可直接作为 Python SDK 安装：

```sh
uv pip install -e .
# 或
pip install -e ".[edge]"
```

## 独立配置与凭据目录（不依赖 CueStudio）

- 配置文件：`~/.config/cuestudio-skill/.env`（可用 `CUESTUDIO_SDK_HOME` 覆盖）
- 缓存与登录态：`~/.cache/cuestudio-skill/`（可用 `STUDIO_CACHE_DIR` / `CUESTUDIO_SDK_CACHE` 覆盖）
  - B 站 Cookie：`~/.cache/cuestudio-skill/bilibili/cookies.json`（或 `BILIUP_COOKIES`）
  - YouTube OAuth：`~/.cache/cuestudio-skill/youtube/oauth.json`
- 工具二进制：`~/.local/share/cuestudio-skill/bin/biliup`（或 `BILIUP_BIN`）

> 若你同时在使用 CueStudio，CueStudio 会直接通过 `pyproject.toml` 依赖 `cuestudio-sdk`，并把自身的 `.cache/`、`.tools/bin/biliup` 和 `.env` 注入进来，零重复实现、完全隔离互不干扰。

## 卸载

```sh
./uninstall.sh --all
./uninstall.sh --plugin cuestudio-publisher --target claude
```

## 目录结构

```text
cuestudio-skill/
├── pyproject.toml                  # 独立 Python 包 cuestudio-sdk (v0.2.0)
├── src/cuestudio_sdk/
│   ├── paths.py / security.py      # 独立配置路径、原子 JSON、凭据脱敏
│   ├── media.py / audio_utils.py   # FFmpeg、SRT、PCM WAV、分句、编码与响度解析
│   ├── pronunciation.py            # 中文数字/小数/百分比/术语读音规范化
│   ├── sfx.py (+ assets/)          # 15 种程序化拟音 + 105 BPM 立体声 BGM 混音
│   ├── tts_backends.py             # 多后端 TTS 配置、探针与合成
│   ├── providers/                  # Volc / Edge / OpenAI / HTTP / MLX 引擎
│   ├── alignment.py                # 词级强制对齐、触发点解析、RMS/口型包络
│   ├── mastering.py                # -13.0 LUFS 母带、字幕烧录与 4x3 QA 联系表
│   ├── media_search.py             # 纯 HTTP 多源素材与 arXiv 检索
│   ├── voiceover_pipeline.py       # storyboard.json -> wav/srt/timeline.json
│   └── publishing/
│       ├── bilibili.py             # biliup 安装、登录、投稿、重试、合集与回执
│       └── youtube.py              # Google OAuth + Data API v3 断点续传与缩略图
├── plugins/
│   ├── cuestudio-voiceover/
│   ├── cuestudio-open-director/
│   └── cuestudio-publisher/
└── tests/                          # 零主仓依赖的 SDK 单元测试
```

## 开发校验

```sh
bash ./scripts/validate.sh
pytest
```

## 可选搭配插件

在 Antigravity Agent Marketplace 还可单独安装官方插件 `Gemini API`（`antigravity-plugins-official/plugin/gemini-api`），用于补充视频镜头生成、音色设计或视频理解分析，产出物可直接交给本 SDK 的 `voiceover` / `publisher` 处理。

## License

[MIT](LICENSE)
