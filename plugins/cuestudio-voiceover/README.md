# CueStudio 配音工坊（`cuestudio-voiceover`）

独立的配音、词级对齐、拟音/BGM 混音与广播级响度母带插件。**不绑定任何视频渲染流程**，适合：

- 单独为口播/播客/外部剪辑视频（剪映、PR、达芬奇）生成高质量旁白与 `captions.srt`
- 产出精确到毫秒/帧的 `timeline.json`（含 `cues` 关键词触发点、`voice_rms`、`voice_viseme` 与逐词时间戳）
- 将任意无声视频与音轨按 `-13.0 LUFS` 响度压制为成片（可选烧录字幕与生成 `--qa-sheet`）

## 安装与卸载

```sh
# 安装（默认 Antigravity；支持 --target antigravity|claude|codex|project）
./install.sh --repo /path/to/cuestudio
./install.sh --target claude --repo /path/to/cuestudio

# 卸载已安装副本
./uninstall.sh
```

## 快速命令示例

```sh
VO=~/.gemini/config/plugins/cuestudio-voiceover/skills/voiceover/scripts/voiceover_bridge.py

# 1. 检查音频后端与本地对齐模型
python3 "$VO" status

# 2. 查看可用音色与 SFX 列表
python3 "$VO" voices

# 3. 合成配音 + 词级对齐 + 拟音/自动避让立体声 BGM
python3 "$VO" audio --spec work/storyboard.json --out work/audio

# 4. 音画母带压制（-13.0 LUFS）
python3 "$VO" master --video work/raw.mp4 --audio work/audio/master_audio.wav --srt work/audio/captions.srt --lufs -13.0 --out work/final.mp4
```
