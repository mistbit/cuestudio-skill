"""Shared audio helpers, speaker catalogs, and HuggingFace model cache resolver."""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Any

import numpy as np

from cuestudio_sdk.paths import resolve_hf_cache_dir, sdk_cache_dir

DEFAULT_AUDIO_CACHE_DIR = sdk_cache_dir() / "audio"

VOLC_SPEAKER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "zh_female_tianmeixiaoyuan_uranus_bigtts",
        "name": "甜美小源 2.0",
        "resource": "seed-tts-2.0",
        "tag": "推荐 · 大陆普通话",
        "recommended": True,
        "note": "年轻清亮、口语自然，搭配语速 +12 与硬核科普指令可呈现代入感解说腔。",
    },
    {
        "id": "zh_female_vv_uranus_bigtts",
        "name": "Vivi 2.0",
        "resource": "seed-tts-2.0",
        "tag": "活力日常 · 中英混读稳",
        "recommended": False,
        "note": "灵动松弛，适合轻科普与产品介绍，中英词汇衔接流畅。",
    },
    {
        "id": "zh_female_liuchangnv_uranus_bigtts",
        "name": "流畅女声 2.0",
        "resource": "seed-tts-2.0",
        "tag": "偏播报 · 咬字工整",
        "recommended": False,
        "note": "逻辑条理感强、略偏资讯口播，适合高密度干货。",
    },
    {
        "id": "zh_female_mizai_uranus_bigtts",
        "name": "米仔 2.0",
        "resource": "seed-tts-2.0",
        "tag": "亲切轻快",
        "recommended": False,
        "note": "清晰温和，节奏轻松。",
    },
    {
        "id": "zh_female_xiaohe_uranus_bigtts",
        "name": "小何 2.0",
        "resource": "seed-tts-2.0",
        "tag": "台湾腔调",
        "recommended": False,
        "note": "语感轻松，带明显台湾腔调。",
    },
    {
        "id": "zh_female_zhixingnvsheng_mars_bigtts",
        "name": "知性女声 1.0",
        "resource": "seed-tts-1.0",
        "tag": "1.0 知性",
        "recommended": False,
        "note": "经典 1.0 音色（不支持 context_texts 指令微调）。",
    },
    {
        "id": "en_male_tim_uranus_bigtts",
        "name": "Tim 2.0 (EN)",
        "resource": "seed-tts-2.0",
        "tag": "英文男声 2.0",
        "language": "en",
        "recommended": False,
        "note": "原生纯正英文 Seed-TTS 2.0 男声，沉稳清晰，适合硬核 AI 原理讲解与 YouTube 频道。",
    },
    {
        "id": "en_female_dacey_uranus_bigtts",
        "name": "Dacey 2.0 (EN)",
        "resource": "seed-tts-2.0",
        "tag": "推荐 · 英文女声",
        "language": "en",
        "recommended": True,
        "note": "原生英文 Seed-TTS 2.0 女声，清脆明快，节奏干练，适合 YouTube 频道主讲。",
    },
    {
        "id": "en_male_adam_mars_bigtts",
        "name": "Adam 1.0 (EN)",
        "resource": "seed-tts-1.0",
        "tag": "英文男声 1.0",
        "language": "en",
        "recommended": False,
        "note": "经典英文 1.0 男声（不支持 context_texts 指令微调）。",
    },
    {
        "id": "en_female_sarah_mars_bigtts",
        "name": "Sarah 1.0 (EN)",
        "resource": "seed-tts-1.0",
        "tag": "英文女声 1.0",
        "language": "en",
        "recommended": False,
        "note": "经典英文 1.0 女声（不支持 context_texts 指令微调）。",
    },
]

MLX_SPEAKER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "Uncle_Fu",
        "name": "Uncle_Fu (本机 MLX)",
        "resource": "mlx-local",
        "tag": "离线 · 沉稳男声",
        "recommended": False,
        "note": "Apple Silicon 本地离线运行，零接口费用。",
    },
    {
        "id": "Vivian",
        "name": "Vivian (本机 MLX)",
        "resource": "mlx-local",
        "tag": "离线 · 女声",
        "recommended": True,
        "note": "Apple Silicon 本地离线运行女声。",
    },
    {
        "id": "Serena",
        "name": "Serena (本机 MLX)",
        "resource": "mlx-local",
        "tag": "离线 · 柔和女声",
        "recommended": False,
        "note": "Apple Silicon 本地离线运行女声。",
    },
]

DEFAULT_VOLC_SPEAKERS = [
    "zh_female_liuchangnv_uranus_bigtts",
    "zh_female_vv_uranus_bigtts",
    "zh_female_mizai_uranus_bigtts",
    "zh_female_tianmeixiaoyuan_uranus_bigtts",
]
DEFAULT_MLX_SPEAKERS = ["Uncle_Fu", "Vivian", "Serena"]

EDGE_SPEAKER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "zh-CN-XiaoxiaoNeural",
        "name": "晓晓 · 自然清亮女声",
        "resource": "edge-tts",
        "tag": "推荐 · 免 Key",
        "recommended": True,
        "note": "微软 Edge 在线神经女声，自带原生词边界时间戳，跨平台免 Key 开箱即用。",
    },
    {
        "id": "zh-CN-YunxiNeural",
        "name": "云希 · 阳光清朗男声",
        "resource": "edge-tts",
        "tag": "免 Key · 男声",
        "recommended": False,
        "note": "节奏明快自然，适合科普故事与开源工具拆解。",
    },
    {
        "id": "zh-CN-YunjianNeural",
        "name": "云健 · 沉稳硬核男声",
        "resource": "edge-tts",
        "tag": "免 Key · 硬核",
        "recommended": False,
        "note": "厚重干练，适合架构深度剖析与反直觉破案。",
    },
    {
        "id": "zh-CN-XiaoyiNeural",
        "name": "晓伊 · 灵动轻快女声",
        "resource": "edge-tts",
        "tag": "免 Key · 轻快",
        "recommended": False,
        "note": "语调活泼有亲和力，适合轻科普与效率工具盘点。",
    },
    {
        "id": "en-US-AriaNeural",
        "name": "Aria · Crisp Explainer (EN)",
        "resource": "edge-tts",
        "tag": "推荐 · 英文免 Key",
        "language": "en",
        "recommended": True,
        "note": "微软 Edge 英文女声，支持词级时间轴对齐，适合 YouTube 英文科普。",
    },
    {
        "id": "en-US-AndrewNeural",
        "name": "Andrew · Warm Narrator (EN)",
        "resource": "edge-tts",
        "tag": "英文男声 · 免 Key",
        "language": "en",
        "recommended": False,
        "note": "自然流畅的美式英文男声解说。",
    },
    {
        "id": "en-US-BrianNeural",
        "name": "Brian · Tech Presenter (EN)",
        "resource": "edge-tts",
        "tag": "英文技术男声",
        "language": "en",
        "recommended": False,
        "note": "干脆清晰的英文技术演示男声。",
    },
]

OPENAI_SPEAKER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "nova",
        "name": "Nova · 清亮自然女声",
        "resource": "openai-tts",
        "tag": "推荐 · OpenAI",
        "recommended": True,
        "note": "OpenAI / 兼容网关清亮女声，中英混读自然。",
    },
    {
        "id": "alloy",
        "name": "Alloy · 中性平衡音色",
        "resource": "openai-tts",
        "tag": "推荐 · 英文/通用",
        "recommended": True,
        "note": "平衡沉稳的中性播报音色。",
    },
    {
        "id": "echo",
        "name": "Echo · 沉稳男声",
        "resource": "openai-tts",
        "tag": "OpenAI 男声",
        "recommended": False,
        "note": "温和清晰男声。",
    },
    {
        "id": "shimmer",
        "name": "Shimmer · 柔和女声",
        "resource": "openai-tts",
        "tag": "OpenAI 女声",
        "recommended": False,
        "note": "柔和有叙事感的女声。",
    },
    {
        "id": "onyx",
        "name": "Onyx · 浑厚纪录男声",
        "resource": "openai-tts",
        "tag": "纪录片男声",
        "recommended": False,
        "note": "低沉浑厚，适合硬核深度纪录风。",
    },
]

HTTP_SPEAKER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "default",
        "name": "自定义 HTTP 默认音色",
        "resource": "http-webhook",
        "tag": "自定义网关",
        "recommended": True,
        "note": "调用 STUDIO_TTS_BASE_URL 配置的本地或私有 HTTP 语音服务。",
    },
]

DEFAULT_EDGE_SPEAKERS = [
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-YunjianNeural",
]
DEFAULT_OPENAI_SPEAKERS = ["nova", "alloy", "echo"]
DEFAULT_HTTP_SPEAKERS = ["default"]


def default_speaker_for_provider(provider: str, *, language: str = "zh") -> str:
    """Return the recommended default speaker ID for a given TTS provider and language."""
    is_en = str(language).lower().startswith("en")
    p = (provider or "volc").strip().lower()
    if p == "mlx":
        return "Vivian" if is_en else "Uncle_Fu"
    if p == "edge":
        return "en-US-AriaNeural" if is_en else "zh-CN-XiaoxiaoNeural"
    if p == "openai":
        return "alloy" if is_en else "nova"
    if p == "http":
        return "default"
    return "en_female_dacey_uranus_bigtts" if is_en else "zh_female_tianmeixiaoyuan_uranus_bigtts"


def clear_mlx_cache() -> None:
    """Release MLX Metal cache and run Python GC."""
    try:
        import mlx.core as mx

        clear_fn = getattr(mx, "clear_cache", None) or getattr(
            getattr(mx, "metal", None), "clear_cache", None
        )
        if callable(clear_fn):
            clear_fn()
    except Exception:
        pass
    gc.collect()


def compress_internal_pauses(
    samples: np.ndarray,
    rate: int,
    *,
    max_pause_sec: float = 0.22,
    target_pause_sec: float = 0.14,
    silence_rms: float = 0.010,
) -> np.ndarray:
    """Shorten overly long interior breaths/pauses cleanly using short cosine crossfades."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    step = max(1, round(rate * 0.01))
    n_frames = len(arr) // step
    if n_frames < 10:
        return arr

    blocks = arr[: n_frames * step].reshape(n_frames, step)
    quiet = np.sqrt(np.mean(blocks * blocks, axis=1)) < silence_rms
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)

    min_frames = max(4, round(max_pause_sec / 0.01))
    long_runs = [
        (int(a), int(b))
        for a, b in edges
        if a > 2 and b < n_frames - 2 and (b - a) > min_frames
    ]
    if not long_runs:
        return arr

    target_samples = max(round(rate * 0.04), round(rate * target_pause_sec))
    xfade = max(8, min(target_samples // 3, round(rate * 0.015)))

    pieces: list[np.ndarray] = []
    cursor = 0
    for f_start, f_end in long_runs:
        s_idx = f_start * step
        e_idx = f_end * step
        if s_idx < cursor:
            continue
        keep_head = max(xfade + 4, target_samples // 2)
        keep_tail = max(xfade + 4, target_samples - keep_head)
        left_end = min(e_idx, s_idx + keep_head + xfade // 2)
        right_start = max(left_end, e_idx - keep_tail - xfade // 2)

        left_seg = arr[cursor:left_end].copy()
        right_head_end = min(len(arr), right_start + xfade)
        if len(left_seg) >= xfade and (right_head_end - right_start) >= xfade:
            fade_out = np.cos(np.linspace(0.0, np.pi * 0.5, xfade, dtype=np.float32)) ** 2
            fade_in = np.sin(np.linspace(0.0, np.pi * 0.5, xfade, dtype=np.float32)) ** 2
            overlap = (
                left_seg[-xfade:] * fade_out
                + arr[right_start : right_start + xfade] * fade_in
            )
            pieces.append(left_seg[:-xfade])
            pieces.append(overlap)
            cursor = right_start + xfade
        else:
            pieces.append(left_seg)
            cursor = right_start

    pieces.append(arr[cursor:])
    return np.concatenate(pieces).astype(np.float32, copy=False)


def resolve_hf_model_dir(
    repo_id: str,
    revision: str | None = None,
    required_files: tuple[str, ...] = ("model.safetensors",),
    *,
    extra_cache_dirs: tuple[Path | str, ...] = (),
) -> str:
    """Resolve local HuggingFace model directory, checking local caches before downloading."""
    from huggingface_hub import snapshot_download, try_to_load_from_cache

    local = Path(repo_id).expanduser()
    if local.is_dir() and all((local / f).is_file() for f in required_files):
        return str(local.resolve())

    cache_candidates: list[str | None] = []
    home_hub = Path.home() / ".cache" / "huggingface" / "hub"
    if home_hub.is_dir():
        cache_candidates.append(str(home_hub))
    for extra in (resolve_hf_cache_dir(), *extra_cache_dirs):
        p = Path(extra)
        if p.is_dir() and str(p) not in cache_candidates:
            cache_candidates.append(str(p))
    cache_candidates.append(None)

    for cache_dir in cache_candidates:
        resolved_paths: list[Path] = []
        ok = True
        for fname in required_files:
            kwargs: dict[str, Any] = {"revision": revision}
            if cache_dir is not None:
                kwargs["cache_dir"] = cache_dir
            hit = try_to_load_from_cache(repo_id, fname, **kwargs)
            if isinstance(hit, str) and Path(hit).is_file():
                resolved_paths.append(Path(hit))
            else:
                ok = False
                break
        if ok and resolved_paths:
            model_dir = resolved_paths[0].parent
            if (model_dir / "config.json").is_file():
                return str(model_dir)

    return snapshot_download(repo_id, revision=revision)


def collect_script_lines(script: Any) -> list[tuple[int, Any]]:
    """Flatten scene lines in narrative order alongside their zero-based scene index."""
    flat: list[tuple[int, Any]] = []
    for scene_idx, scene in enumerate(script.scenes):
        for line in scene.lines:
            flat.append((scene_idx, line))
    return flat
