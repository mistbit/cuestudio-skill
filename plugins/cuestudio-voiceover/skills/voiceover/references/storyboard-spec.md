# `storyboard.json` 字段参考

`voiceover_bridge.py audio` 使用极简自由格式 JSON，没有固定模板或栏目枚举。

## 顶层字段

| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `title` | string | `"Untitled"` | 标题，会写入 `timeline.json` |
| `fps` | int | `30` | 帧率，用于把秒数换算为 `start_frame` / `end_frame` / `cues_frame` |
| `language` | `"zh" \| "en"` | `"zh"` | 决定对齐器语言与默认音色 |
| `tts_provider` | string | `"volc"` | `volc` / `mlx` / `edge` / `openai` / `http`（命令行 `--provider` 可覆盖） |
| `speaker` | string | 后端默认 | 具体音色 ID，先跑 `voiceover_bridge.py voices` 查看（命令行 `--speaker` 可覆盖） |
| `speech_rate` | int | `6` | 语速参数（Volc / Edge / External 生效） |
| `tts_context` | string | `""` | Volc Seed-TTS 2.0 情绪/风格指令 |
| `pronunciation_map` | object | `{}` | 全局读音替换表，例如 `{"dsh": "D S H", "rc.1": "R C 1"}` |
| `bgm_enabled` | bool | `true` | 是否叠加自动避让立体声 BGM |
| `bgm_gain` | float | `0.16` | BGM 基础增益（0.08~0.22 较舒适） |
| `bgm_path` | string | null | 自定义 BGM 文件路径（省略则用 CueStudio 内置配乐） |
| `tail_out` | float | `0.8` | 片尾留白秒数 |
| `lines` | array | 必填 | 非空台词数组 |

## `lines[]` 单句字段

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `id` | string | 句子 ID（省略则 `l1`, `l2`, ...），会成为全局 cue 键前缀 `<id>.<cue_id>` |
| `scene` | string | 章节名，供 `cuestudio-publisher --chapters-from timeline.json` 自动生成章节 |
| `text` | string | **字幕展示文本**（必填） |
| `spoken` | string | 可选。实际送给 TTS 的读音文本，解决缩写、小数点、版本号读音 |
| `direction` | string | 可选。单句语气提示 |
| `mood` | string | 可选。透传到 `timeline.json` 给画面端读取 |
| `lead_in` | float | 句前静音秒数 |
| `hold` | float | 句后停顿秒数（默认 `0.28`） |
| `sfx_at_start` | string | 句首触发的拟音名（见 `voiceover_bridge.py voices` 的 `supported_sfx`） |
| `cues` | array | 关键词触发列表：`[{"id": "key", "match": "spoken中的子串", "sfx": "sparkle"}]`（注意：若设置了 `spoken` 或 `pronunciation_map`，`match` 需匹配替换后的实际读音文本，而非展示 `text`） |

## 常用 SFX（以 `voices` 输出为准）

`whoosh` · `stamp_hit` · `sparkle` · `chime` · `muted_thud` · `type_clack` · `page_turn` · `comic_pop` · `alarm_blip` · `shatter` · `snip` · `wood_tick` · `highlighter` · `chalk_draw` · `pencil_circle`
