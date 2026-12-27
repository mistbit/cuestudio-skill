---
name: open-director
description: >-
  Unrestricted LLM-directed video production workflow. Use when the user wants
  full creative freedom beyond CueStudio's fixed templates and series presets:
  researching live facts, searching free media/arXiv assets, designing custom
  3D/WebGL (Three.js), Canvas 2D, custom Remotion TSX, Manim, or Blender Python
  visuals, generating Audio-First voiceover with millisecond word alignment,
  mastering audio to broadcast LUFS, and running visual frame QA.
---

# Open Director（自由导演）

当你不受固定模板、栏目预设或 `editorial_preset` 束缚时使用本技能：**创意、研究、叙事结构、美术与 3D 建模全部由大模型主导**，只把「配音、词级对齐、拟音/BGM 混音、响度母带与素材检索」这些确定性底座交给 CueStudio。

## 核心原则

1. **先事实后剧本**：涉及真实数据、参数、日期、论文或开源仓库时，先联网或通过官方 API 核验并记录数值来源，避免凭记忆编造。
2. **Audio-First 音画咬合**：先调用 `voiceover` 技能（或 `cuestudio_bridge.py audio`）合成真实语音并跑强制对齐，拿到精确到毫秒和帧的 `timeline.json`（含每句起止时间、`cues` 关键词触发时刻、`captions` 分句、`words` 与 `voice_rms` 包络），**再按真实时长与触发点驱动画面与运镜**。
3. **按主题选最强渲染引擎**：不要硬套固定卡片，查看 [rendering-recipes.md](references/rendering-recipes.md) 决定使用 Three.js/WebGL、Canvas 2D/SVG、自定义 Remotion TSX、Manim 还是 Blender Python。
4. **先抽帧自检，再出最终母带**：渲染完成后务必用 `--qa-sheet` 或逐帧抽图亲自查看文字遮挡、构图、穿模、曝光与节奏，发现问题当场修代码重渲。

## 桥接工具定位

先运行一次环境探针（将 `<SKILL_DIR>` 替换为本 `SKILL.md` 所在目录）：

```sh
python3 <SKILL_DIR>/scripts/cuestudio_bridge.py status
python3 <SKILL_DIR>/scripts/cuestudio_bridge.py voices
```

`cuestudio_bridge.py` 提供 `status` 与 `media-search`，并将 `voices` / `audio` / `master` 无缝转发给随包安装的 `voiceover_bridge.py`（唯一源码位于 `cuestudio-voiceover` 插件）。若 CueStudio 不在默认目录，可传 `--repo <path>` 或设置 `CUESTUDIO_ROOT`。

## 自由制片五步流程

### 1. 调研与分镜构思
- 根据主题收集最新事实与数据（或用 `cuestudio_bridge.py media-search --query "<关键词>"` 检索 Openverse / Wikimedia / NASA / Internet Archive / arXiv 免费素材）。
- 自由规划开场钩子、视觉隐喻、镜头转场、色调和音乐氛围——**没有任何栏目、字数、时长自指或模板限制**。

### 2. 合成配音与词级时间轴（Audio-First）
编写极简自由格式 `storyboard.json`（每句建议填上 `"scene"` 字段，供 `cuestudio-publisher` 自动生成章节）：

```json
{
  "title": "片名",
  "fps": 30,
  "language": "zh",
  "tts_provider": "volc",
  "speaker": "zh_female_tianmeixiaoyuan_uranus_bigtts",
  "speech_rate": 8,
  "tts_context": "请用自然清晰、富有好奇心和电影感的科普解说语气讲述。",
  "bgm_enabled": true,
  "bgm_gain": 0.16,
  "lines": [
    {
      "id": "l1",
      "scene": "开场",
      "text": "每年一月初，地球其实正处在离太阳最近的位置。",
      "lead_in": 0.4,
      "hold": 0.35,
      "sfx_at_start": "whoosh",
      "cues": [
        { "id": "closest", "match": "离太阳最近", "sfx": "sparkle" }
      ]
    }
  ]
}
```

```sh
python3 <SKILL_DIR>/scripts/cuestudio_bridge.py audio \
  --spec work/storyboard.json \
  --out work/audio
```

输出产物：`master_audio.wav`、`captions.srt`、`timeline.json`。若只需纯配音工作流，可直接使用独立的 `voiceover` 技能。

### 3. 自由视觉开发与 3D 建模渲染
读取 [rendering-recipes.md](references/rendering-recipes.md)，根据本机已安装的引擎挑选最合适的方案：
- **空间关系、架构拓扑、物理光影、3D 数据场景** → 优先 Three.js / WebGL + 无头 Chrome（macOS Apple Silicon 可直走 ANGLE Metal GPU 加速），管道送 FFmpeg 输出 `work/raw.mp4`。
- **公式推导、几何变换、矢量图解** → 若已装 `manim`，用 Manim；否则用 Canvas 2D / SVG + HTML HUD + 无头 Chrome 逐帧渲染。
- **高精度产品/材质/刚体布料模拟** → 若已装 `blender`，编写 Blender Python 脚本 headless 渲染。
- **混剪与动态排版** → 临时项目编写任意自定义 Remotion TSX 或 FFmpeg filtergraph。

所有视觉状态、字幕叠加、镜头切换、数据跳变都直接读取 `work/audio/timeline.json` 中的 `start_sec` / `end_sec` / `cues_sec` / `captions` 驱动，实现帧级同步。

### 4. 母带混音与质检联系表
```sh
python3 <SKILL_DIR>/scripts/cuestudio_bridge.py master \
  --video work/raw.mp4 \
  --audio work/audio/master_audio.wav \
  --srt work/audio/captions.srt \
  --lufs -13.0 \
  --qa-sheet work/qa_sheet.jpg \
  --out work/final.mp4
```

如画面未内嵌字幕，可加 `--burn-srt` 将 SRT 烧录进视频。

### 5. 审片与迭代
- 直接打开并审视 `work/qa_sheet.jpg`（必要时针对复杂转场或封面再抽单帧高清图检查）。
- 检查：文字是否被遮挡或裁切、配色对比度是否足够、3D 模型是否有穿模或过暗、口播触发点是否与画面变化严丝合缝。
- 若发现问题，修改视觉脚本重新渲染并再次 `master`，直到成片达到可发布水准。

## 可选搭配

- 如已安装 `cuestudio-publisher`，成片完成后可预览并发布到 B 站 / YouTube（默认 `--dry-run`）。
- 如已安装官方 `gemini-api` 插件，可用 `gemini-omni-flash-api` 生成补充镜头素材后融入自由导演时间线。
