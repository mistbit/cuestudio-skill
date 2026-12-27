# CueStudio 发布助手（`cuestudio-publisher`）

独立的 B 站 / YouTube 发布插件与 Skill。**不耦合具体视频制片流程**，任何本地 `MP4` 成片（无论是 CueStudio、`cuestudio-open-director`、剪映还是其他工具导出的）都可以复用 CueStudio 现有登录态、封面处理、章节格式化与防重复回执完成投稿或上传。

## 安全默认策略

- **默认先 `--dry-run` 预览确认**：除非用户已明确授权直接发布，否则不执行真实上传。
- **B 站默认 `only_self`（仅自己可见）**：方便核对标题、封面与 AI 生成声明后再公开。
- **YouTube 默认 `private`（私密视频）**：支持断点续传与封面自动压缩（≤ 2 MB）。
- **防重复回执**：默认在 `<视频所在目录>/.publishes/` 下记录上传回执，避免同一成片误传两次（B 站可用 `--force` 显式跳过）。
- **零凭据泄漏**：绝不输出 Cookie、OAuth Token 或 Client Secret。

## 安装与卸载

```sh
# 安装（默认 Antigravity；也支持 --target claude | codex | project）
./install.sh --repo /path/to/cuestudio
./install.sh --target claude --repo /path/to/cuestudio

# 卸载已安装副本
./uninstall.sh
```

## 快速命令示例

```sh
PUB=~/.gemini/config/plugins/cuestudio-publisher/skills/publisher/scripts/publish_bridge.py

# 1. 检查双平台登录与配置状态
python3 "$PUB" status

# 2. 查看 B 站合集列表（用于 --section-id）
python3 "$PUB" bilibili-seasons

# 3. 预览投稿 B 站（去掉 --dry-run 后才会真正上传）
python3 "$PUB" bilibili-upload \
  --video /path/to/video.mp4 \
  --title "你的标题（≤80字）" \
  --desc "简介正文" \
  --tags "科普,AI,开源" \
  --tid 231 \
  --auto-cover \
  --chapters-from /path/to/timeline.json \
  --mode only_self \
  --dry-run

# 4. 预览上传 YouTube 私密视频（去掉 --dry-run 后才会真正上传）
python3 "$PUB" youtube-upload \
  --video /path/to/video.mp4 \
  --title "Your Title (<=100 chars)" \
  --desc "Description" \
  --tags "ai,open-source,tech" \
  --auto-cover \
  --chapters-from /path/to/timeline.json \
  --privacy private \
  --dry-run
```
