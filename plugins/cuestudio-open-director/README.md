# CueStudio 自由导演（`cuestudio-open-director`）

把**创意与画面表现层**彻底交给大模型，把**配音、词级对齐、拟音/BGM 混音、响度母带与素材检索**交给 CueStudio 底座的可插拔 Skill / Plugin。

- **零模板限制**：不再局限于固定 `REGISTERED_COMPONENTS`、栏目预设或 `editorial_preset`，模型可以按主题自由选择 `Three.js / WebGL`、`Canvas 2D`、`自定义 Remotion TSX`、`Manim` 或 `Blender Python` 实时建模与写动画。
- **不污染主仓库**：完整复用 CueStudio 现有 Python 模块，无需改动 `explainer/` 主流程代码。
- **单一音频源码，安装自包含**：仓库内音频桥接只维护在 `cuestudio-voiceover`；通过 `install.sh` 安装本插件时会自动把 `voiceover_bridge.py` 一并复制进目标目录，确保单独启用 `open-director` 也能运行。

## 安装与卸载

```sh
# 安装（默认 Antigravity；支持 --target antigravity|claude|codex|project）
./install.sh --repo /path/to/cuestudio
./install.sh --target claude --repo /path/to/cuestudio

# 卸载已安装副本
./uninstall.sh
```

> 若从仓库根目录统一安装，也可执行 `../../install.sh --plugin cuestudio-open-director --repo /path/to/cuestudio`。
