---
name: publisher
description: >-
  Publish any local MP4 video to Bilibili (via biliup) and YouTube (via Google
  OAuth + Data API v3 resumable upload) by reusing CueStudio's existing auth,
  cover handling, chapter formatting, and duplicate-upload guards. Use when the
  user asks to check upload login status, list Bilibili seasons, generate upload
  previews, or upload/publish a finished video to Bilibili or YouTube.
---

# CueStudio 发布助手（`publisher`）

把**任意本地 MP4 视频**投稿到 B 站或上传到 YouTube，直接复用 CueStudio 仓库里成熟的认证、断点续传、封面压缩、章节时间轴与防重复回执能力。不绑定任何制片模板，可独立于 `voiceover`、`open-director` 或主工作台使用。

## 铁律：安全发布

1. **默认先 `--dry-run`，确认后再实传**：除非用户在本轮请求中已明确指示直接上传/无需确认，否则必须先展示完整预览参数并等待确认。
2. **默认最保守可见性**：
   - B 站默认 `only_self`（仅自己可见），便于核对 AI 生成自主声明与封面后再公开；若用户明确要求公开，才传 `--mode public`。
   - YouTube 默认 `private`（私密视频）；若用户明确要求公开，才传 `--privacy public`。
3. **绝不泄露凭据**：不读取、不回显 `cookies.json`、`oauth.json`、`STUDIO_YOUTUBE_CLIENT_SECRET` 等敏感信息。
4. **防重复保护**：尊重 `<视频所在目录>/.publishes/` 下的上传回执，除非用户明确要求重传才加 `--force`。

## 桥接脚本路径

将 `<SKILL_DIR>` 替换为本 `SKILL.md` 所在目录：

```sh
PUB=<SKILL_DIR>/scripts/publish_bridge.py
```

脚本直接调用独立的 `cuestudio-sdk`（无需克隆 CueStudio 主仓库），配置位于 `~/.config/cuestudio-skill/.env`，缓存与登录态位于 `~/.cache/cuestudio-skill/`（或通过 `BILIUP_BIN` / `BILIUP_COOKIES` / `STUDIO_CACHE_DIR` 覆盖）。

## 标准发布流程

### 1. 检查双平台就绪状态
```sh
python3 "$PUB" status
```
若未就绪，引导用户：
- **B 站**：直接运行 `python3 "$PUB" bilibili-install && python3 "$PUB" bilibili-login`（独立安装 `biliup` 并扫码登录）。
- **YouTube**：在 `~/.config/cuestudio-skill/.env` 填入 `STUDIO_YOUTUBE_CLIENT_ID` / `STUDIO_YOUTUBE_CLIENT_SECRET`，完成 Google OAuth 授权。

### 2. （可选）查看 B 站合集 ID
```sh
python3 "$PUB" bilibili-seasons
```

### 3. B 站投稿（先 `--dry-run` 检查）
```sh
python3 "$PUB" bilibili-upload \
  --video /path/to/video.mp4 \
  --title "标题（≤80字）" \
  --desc "简介正文" \
  --tags "标签1,标签2,标签3" \
  --tid 231 \
  --auto-cover \
  --chapters-from /path/to/timeline.json \
  --mode only_self \
  --dry-run
```
常用 B 站分区 `tid`：`201` 科学科普 · `231` 计算机技术 · `229` 软件应用 · `95` 数码 · `122` 野生技术协会。

### 4. YouTube 上传（先 `--dry-run` 检查）
```sh
python3 "$PUB" youtube-upload \
  --video /path/to/video.mp4 \
  --title "Title (<=100 chars)" \
  --desc "Description" \
  --tags "tag1,tag2,tag3" \
  --category-id 28 \
  --language zh \
  --auto-cover \
  --chapters-from /path/to/timeline.json \
  --privacy private \
  --dry-run
```
如有独立 SRT，传入 `--srt /path/to/captions.srt` 并提醒用户在 YouTube Studio 单独上传字幕文件。若回执包含 `thumbnail_warning`，一并提醒用户在 YouTube Studio 补传封面图（常见于尚未完成中级功能/缩略图验证的频道）。

> 配合 `cuestudio-voiceover` / `cuestudio-open-director` 使用时，只要在 `storyboard.json` 每句填好 `"scene"` 字段，`--chapters-from timeline.json` 会自动按 `scene` 聚合生成章节时间轴。
