# 自由视觉与 3D 渲染配方参考

先运行 `cuestudio_bridge.py status` 确认本机可用工具，再按主题选型：

## 1. Three.js / WebGL 实时 3D（首选 · 零重型安装）

适用：天文轨道、地球/大气层散射、物理仿真、3D 柱状塔/曲面、架构拓扑节点、镜头穿越、光束投影实验。

- **渲染方式**：建立独立临时渲染目录（不要污染 CueStudio 仓库），安装 `three`（或加载本地 `three.module.js`），写一个确定性的 `window.setTime(t)` 渲染入口，**禁用 `requestAnimationFrame` 依赖真实时钟**，确保每一帧 `t = frameIdx / fps` 完全可复现。
- **硬件加速启动参数（macOS Apple Silicon）**：
  ```js
  chromium.launch({
    headless: true,
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args: ['--use-gl=angle', '--use-angle=metal', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']
  });
  ```
- **本地随机端口静态服务**：加载 `three.module.min.js` 等 ES Module 时，在 `render.mjs` 内启动 `http.createServer` 绑定 `127.0.0.1:0`，避免 `file://` CORS 限制。
- **先样片与独立封面，再全量渲染**：为页面增加 `?mode=cover` 独立封面模式，为 `render.mjs` 增加 `--cover-only` / `--sample-only`（每场景抽 1 帧关键时刻）。先用几秒钟检查文字遮挡、对比度与封面构图，修完再跑全帧序列。
- **高效管道编码**：逐帧截取 JPEG/PNG（`quality: 92~94` 的 JPEG 速度极快且几乎无肉眼损失，实测 Apple Silicon 1080p Three.js + HUD 可达 ~25 fps；复杂暗场渐变可用 PNG）通过 `stdin` 直接管道喂给 `ffmpeg`（优先使用 `cuestudio_bridge.py status` 返回的 `tools.ffmpeg`）的 `-f image2pipe` 压成 `libx264` 或 `h264_videotoolbox` 的 `yuv420p` BT.709 `raw.mp4`，避免硬盘堆积几千张临时图片。
- **Canvas + HUD 叠加**：可在 Three.js `<canvas>` 上叠一层 `position: absolute` 的 HTML/CSS 玻璃拟态 HUD、SVG 标注线和实时字幕，一次性把 3D 画面、数据看板与字幕合成在一起，清晰度极高。
- **中文字体**：macOS 优先 `'PingFang SC', 'Hiragino Sans GB', 'STHeiti', sans-serif`；Linux 优先 `'Noto Sans CJK SC', sans-serif`。
- **纹理建议**：用离屏 `<canvas>` 程序化生成纹理、网格或粒子贴图，既无版权风险又无需外网下载。

## 2. Canvas 2D / SVG 动态图解

适用：算法推演、软件发布解读、架构分层演化、混沌双摆、傅里叶级数、数据结构演化、经济/历史时间轴。

- 同样采用 `window.setTime(t)` 确定性驱动 + HTML/CSS 排版层 + 无头 Chrome 管道送 FFmpeg。
- 在 `1920x1080` 视口直接画高清矢量并可配合 `deviceScaleFactor: 1`（或 2）保证锐利边缘与快速出片。

## 3. 自定义 Remotion TSX

适用：需要 React 组件生态、弹性物理缓动 `spring()`、多轨音频/视频剪辑或复用部分 CueStudio 动画原语。

- 在独立工作目录初始化最小 Remotion 工程，无需修改 `explainer/schema.py` 的 `REGISTERED_COMPONENTS`。

## 4. Manim（需本机安装 `manim`）

适用：严谨数学证明、微积分曲面、线性代数基变换、LaTeX 公式变形。

- 先查 `timeline.json` 每句精确时长 `duration_sec`，用 `self.wait()` / `run_time` 精确对齐语音节点，渲染 `1920x1080 30fps` 无声视频后交给 `cuestudio_bridge.py master`。

## 5. Blender Python（需本机安装 `blender`）

适用：硬表面机械结构、流体/刚体/布料物理模拟、电影级 Cycles/EEVEE 材质打光。

- 脚本生成场景后用 `blender --background --python scene.py --render-anim` 输出序列帧，再经 FFmpeg 合成为 `raw.mp4`，最后用 `cuestudio_bridge.py master` 混音压制。

## 关键帧 QA 清单

每次生成 `qa_sheet.jpg` 后重点检查：
1. **首帧钩子**：0~1s 是否画面饱满、主题明确，避免纯黑淡入过长。
2. **主体与字幕安全区**：底部约 140px 留给字幕；顶部/左右留至少 48px 边距。
3. **对比度与层级**：暗底亮字或清晰玻璃拟态衬底，避免细线文字撞背景亮斑。
4. **物理与事实准确性**：版本号、数量、日期、架构关系与口播台词严格一致。
5. **音画时长匹配**：`ffprobe` 校验视频与音频时长差 `< 0.15s`，实际响度接近 `-13.0 LUFS`（误差 `±1.0 LU` 内）。
