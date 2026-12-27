---
name: voiceover
description: >-
  Synthesize studio-quality voiceover (Volc Seed-TTS, MLX offline, Edge, OpenAI,
  or custom HTTP), apply pronunciation overrides, run forced word alignment to
  export SRT captions and millisecond/frame timeline.json cues, mix SFX and
  ducked stereo BGM, and master audio/video to broadcast LUFS. Use when the user
  asks for TTS narration, voiceover, subtitles, word-level alignment, SFX/BGM
  mixing, podcast audio, or loudness mastering without needing a video template.
---

# CueStudio 配音工坊（`voiceover`）

独立音频制作技能：可直接为**播客、口播、剪映/PR 外剪视频**或任意自由导演画面生成广播级配音、对齐字幕与词级时间轴。

## 桥接脚本

将 `<SKILL_DIR>` 替换为本 `SKILL.md` 所在目录：

```sh
VO=<SKILL_DIR>/scripts/voiceover_bridge.py
```

脚本基于独立的 `cuestudio-sdk`（无需克隆 CueStudio 主仓库），首次运行 `./install.sh` 后会自动切入 `~/.local/share/cuestudio-skill/.venv/bin/python`；配置文件位于 `~/.config/cuestudio-skill/.env`。

## 常用流程

### 1. 环境与音色探针
```sh
python3 "$VO" status
python3 "$VO" voices
```
确认 `volc`（豆包 Seed-TTS V3）、`mlx`（Apple Silicon 离线）、`edge`（免 Key）、`openai`、`http` 哪些可用，以及支持的 SFX 名称列表。

### 2. 合成配音 + 词级对齐 + 拟音/BGM 混音
编写自由格式 `storyboard.json`（字段详情见 [storyboard-spec.md](references/storyboard-spec.md)）：

```json
{
  "title": "片名",
  "fps": 30,
  "language": "zh",
  "tts_provider": "volc",
  "speaker": "zh_female_tianmeixiaoyuan_uranus_bigtts",
  "speech_rate": 8,
  "tts_context": "请用自然清晰、节奏紧凑、有冲击力的科技解说语气讲述。",
  "bgm_enabled": true,
  "bgm_gain": 0.16,
  "lines": [
    {
      "id": "l1",
      "scene": "开场",
      "text": "刚刚，这个开源项目又放出了大版本候选版。",
      "spoken": "刚刚，这个开源项目又放出了大版本候选版。",
      "lead_in": 0.35,
      "hold": 0.3,
      "sfx_at_start": "whoosh",
      "cues": [
        { "id": "drop", "match": "大版本候选版", "sfx": "stamp_hit" }
      ]
    }
  ]
}
```

> 建议给每句填上 `"scene"` 字段：`cuestudio-publisher` 的 `--chapters-from timeline.json` 会自动按 `scene` 聚合生成 B 站和 YouTube 章节时间轴。

执行合成：
```sh
python3 "$VO" audio --spec work/storyboard.json --out work/audio
```

输出产物：
- `work/audio/master_audio.wav`：含拟音与自动避让立体声 BGM 的 48kHz/源采样率音轨
- `work/audio/captions.srt`：强制对齐后的字幕文件
- `work/audio/timeline.json`：含 `duration_sec`、`total_frames`、`lines`、`cues_sec` / `cues_frame`、逐词 `words`、`voice_rms` 与 `voice_viseme`

### 3. 响度母带压制（可选烧录字幕 / 抽帧联系表）
```sh
python3 "$VO" master \
  --video work/raw.mp4 \
  --audio work/audio/master_audio.wav \
  --srt work/audio/captions.srt \
  --lufs -13.0 \
  --qa-sheet work/qa_sheet.jpg \
  --out work/final.mp4
```
如画面未内嵌字幕，加 `--burn-srt` 将 SRT 烧录进视频（需 `ffmpeg` 含 `libass`）。

## 常见问题处理

- **英文/版本号/缩写读错**：在顶层加 `"pronunciation_map"` 或在单句加 `"spoken"` 字段控制实际送入 TTS 的读法，同时保留 `"text"` 作为字幕展示文本。
- **想复用配音缓存**：脚本默认把单句 WAV 缓存在 `<out>/.tts_cache`；微调 `hold`、`sfx`、`bgm_gain` 或 `cues` 时重跑几乎瞬时完成。
- **只要干声不要 BGM**：设 `"bgm_enabled": false`。
