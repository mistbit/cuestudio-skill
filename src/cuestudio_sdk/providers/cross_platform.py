"""Cross-platform TTS providers (Edge-TTS with WordBoundary alignment, OpenAI, and custom HTTP)."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from cuestudio_sdk import tts_backends
from cuestudio_sdk.audio_utils import read_pcm
from cuestudio_sdk.media import (
    decode_audio_to_pcm16_wav,
    trim_and_normalize_waveform,
    write_pcm16_wav,
)
from cuestudio_sdk.providers.base import (
    DEFAULT_AUDIO_CACHE_DIR,
    compress_internal_pauses,
    default_speaker_for_provider,
)

PROVIDER_WORD_ALIGNER_KEY = "provider-word-boundary-v1"

_VTT_CUE_RE = re.compile(
    r"(?P<s_h>\d+):(?P<s_m>\d+):(?P<s_s>\d+[.,]\d+)\s*-->\s*"
    r"(?P<e_h>\d+):(?P<e_m>\d+):(?P<e_s>\d+[.,]\d+)\s*\n(?P<txt>.+?)(?=\n\n|\Z)",
    re.S,
)


def is_edge_tts_available() -> bool:
    """Return True when the `edge_tts` Python package or `edge-tts` CLI is installed."""
    return bool(importlib.util.find_spec("edge_tts") or shutil.which("edge-tts"))


def _format_edge_rate(speech_rate: int) -> str:
    clamped = max(-50, min(100, int(speech_rate)))
    return f"{clamped:+d}%"


def _parse_vtt_seconds(h: str, m: str, s: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + float(s.replace(",", "."))


def _parse_vtt_boundaries(vtt_text: str) -> list[tuple[str, float, float]]:
    items: list[tuple[str, float, float]] = []
    for match in _VTT_CUE_RE.finditer(vtt_text or ""):
        txt = " ".join(match.group("txt").split()).strip()
        if not txt:
            continue
        s_t = _parse_vtt_seconds(match.group("s_h"), match.group("s_m"), match.group("s_s"))
        e_t = _parse_vtt_seconds(match.group("e_h"), match.group("e_m"), match.group("e_s"))
        items.append((txt, max(0.0, s_t), max(s_t, e_t)))
    return items


def _compress_pauses_and_remap_boundaries(
    raw_samples: np.ndarray,
    rate: int,
    raw_boundaries: list[tuple[str, float, float]],
    *,
    pad_head_ms: int = 20,
    pad_tail_ms: int = 50,
    threshold: float = 0.006,
    max_pause_sec: float = 0.22,
    target_pause_sec: float = 0.14,
    silence_rms: float = 0.010,
) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    arr = np.asarray(raw_samples, dtype=np.float32).reshape(-1)
    if not arr.size:
        return arr, []

    active = np.flatnonzero(np.abs(arr) > threshold)
    head_cut_samples = 0
    if active.size:
        head_pad = int(rate * max(0, pad_head_ms) / 1000.0)
        head_cut_samples = max(0, int(active[0]) - head_pad)
    trimmed = trim_and_normalize_waveform(
        arr,
        rate,
        pad_head_ms=pad_head_ms,
        pad_tail_ms=pad_tail_ms,
        threshold=threshold,
    )
    head_shift_sec = head_cut_samples / float(rate)

    step = max(1, round(rate * 0.01))
    n_frames = len(trimmed) // step
    pause_edits: list[tuple[int, int, int]] = []
    if n_frames >= 10:
        blocks = trimmed[: n_frames * step].reshape(n_frames, step)
        quiet = np.sqrt(np.mean(blocks * blocks, axis=1)) < silence_rms
        edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
        min_frames = max(4, round(max_pause_sec / 0.01))
        long_runs = [
            (int(a), int(b))
            for a, b in edges
            if a > 2 and b < n_frames - 2 and (b - a) > min_frames
        ]
        keep = max(step, round(target_pause_sec * rate))
        fade = min(round(0.012 * rate), keep // 2)
        for a, b in long_runs:
            s0, s1 = a * step, b * step
            if s1 - s0 > keep + 2 * fade:
                pause_edits.append((s0, s1, keep))

    compressed = compress_internal_pauses(
        trimmed,
        rate,
        max_pause_sec=max_pause_sec,
        target_pause_sec=target_pause_sec,
        silence_rms=silence_rms,
    )
    final_dur = len(compressed) / float(rate)
    if not raw_boundaries or final_dur <= 0:
        return compressed, []

    def _remap_sec(t_raw: float) -> float:
        t_trim = max(0.0, t_raw - head_shift_sec)
        sample_pos = t_trim * rate
        removed_total = 0.0
        for s0, s1, keep in pause_edits:
            orig_len = float(s1 - s0)
            removed = orig_len - float(keep)
            if sample_pos <= s0:
                break
            if sample_pos >= s1:
                removed_total += removed
            else:
                frac = (sample_pos - s0) / max(1.0, orig_len)
                removed_total += removed * frac
                break
        mapped = max(0.0, (sample_pos - removed_total) / float(rate))
        return min(final_dur, mapped)

    mapped_items: list[tuple[str, float, float]] = []
    for token, s_raw, e_raw in raw_boundaries:
        tok = str(token or "").strip()
        if not tok:
            continue
        s_m = _remap_sec(float(s_raw))
        e_m = max(s_m, _remap_sec(float(e_raw)))
        mapped_items.append((tok, s_m, e_m))
    return compressed, mapped_items


def _write_alignment_sidecar(
    wav_path: Path,
    spoken_text: str,
    items: list[tuple[str, float, float]],
) -> None:
    if not items:
        return
    try:
        wav_size = wav_path.stat().st_size
        sidecar = wav_path.with_suffix(".align.json")
        payload = {
            "v": 1,
            "aligner": PROVIDER_WORD_ALIGNER_KEY,
            "spoken": spoken_text,
            "wav_size": wav_size,
            "items": [[t, round(s, 4), round(e, 4)] for t, s, e in items],
        }
        tmp = sidecar.with_suffix(".align.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        tmp.replace(sidecar)
    except OSError:
        pass


def _stream_edge_one(
    text: str,
    voice: str,
    rate_str: str,
) -> tuple[bytes, list[tuple[str, float, float]]]:
    has_module = bool(importlib.util.find_spec("edge_tts"))
    cli = None if has_module else shutil.which("edge-tts")
    if not has_module and not cli:
        raise RuntimeError(
            "未检测到 edge-tts，请运行 `pip install edge-tts` 或 `uv pip install edge-tts`。"
        )

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            if has_module:
                edge_mod = importlib.import_module("edge_tts")
                comm_kwargs: dict[str, Any] = {"rate": rate_str}
                try:
                    sig = inspect.signature(edge_mod.Communicate.__init__)
                    if "boundary" in sig.parameters:
                        comm_kwargs["boundary"] = "WordBoundary"
                except (TypeError, ValueError):
                    pass

                async def _collect(
                    _edge_mod: Any = edge_mod,
                    _comm_kwargs: dict[str, Any] = comm_kwargs,
                ) -> tuple[bytes, list[tuple[str, float, float]]]:
                    comm = _edge_mod.Communicate(text, voice, **_comm_kwargs)
                    mp3_buf = bytearray()
                    words: list[tuple[str, float, float]] = []
                    sentences: list[tuple[str, float, float]] = []
                    async for chunk in comm.stream():
                        ctype = chunk.get("type")
                        if ctype == "audio":
                            data = chunk.get("data")
                            if data:
                                mp3_buf.extend(data)
                        elif ctype in ("WordBoundary", "SentenceBoundary"):
                            w_txt = str(chunk.get("text") or "").strip()
                            off = float(chunk.get("offset") or 0.0) * 1e-7
                            dur = float(chunk.get("duration") or 0.0) * 1e-7
                            if w_txt:
                                entry = (w_txt, max(0.0, off), max(off, off + dur))
                                if ctype == "WordBoundary":
                                    words.append(entry)
                                else:
                                    sentences.append(entry)
                    return bytes(mp3_buf), (words if words else sentences)

                mp3_bytes, boundaries = asyncio.run(asyncio.wait_for(_collect(), timeout=45.0))
                if not mp3_bytes:
                    raise RuntimeError(f"Edge-TTS 未返回有效音频数据 ({voice})：{text[:40]}")
                return mp3_bytes, boundaries

            assert cli is not None
            with tempfile.TemporaryDirectory() as tmp:
                mp3_path = Path(tmp) / "edge.mp3"
                vtt_path = Path(tmp) / "edge.vtt"
                proc = subprocess.run(
                    [
                        cli,
                        "--voice",
                        voice,
                        f"--rate={rate_str}",
                        "--text",
                        text,
                        "--write-media",
                        str(mp3_path),
                        "--write-subtitles",
                        str(vtt_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=45,
                    check=False,
                )
                if proc.returncode != 0 or not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                    detail = (proc.stderr or proc.stdout or "").strip()[:200]
                    raise RuntimeError(f"edge-tts CLI 合成失败 ({voice})：{detail}")
                vtt_items = (
                    _parse_vtt_boundaries(vtt_path.read_text(encoding="utf-8", errors="ignore"))
                    if vtt_path.is_file()
                    else []
                )
                return mp3_path.read_bytes(), vtt_items
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.8)
                continue
    raise RuntimeError(f"Edge-TTS 合成失败 ({voice})：{last_exc}") from last_exc


def synthesize_edge_tts_lines(
    lines: list[tuple[str, str]],
    speaker: str,
    cache_dir: Path | None = None,
    *,
    speech_rate: int = 0,
    language: str = "zh",
    stream_edge_fn: Any = None,
    decode_wav_fn: Any = None,
) -> list[Path]:
    """Synthesize lines via Edge-TTS, caching 24kHz mono WAVs + WordBoundary `.align.json` sidecars."""
    target_cache = (cache_dir or DEFAULT_AUDIO_CACHE_DIR).resolve()
    target_cache.mkdir(parents=True, exist_ok=True)
    voice_clean = speaker.strip()
    if not voice_clean or "Neural" not in voice_clean:
        voice_clean = default_speaker_for_provider("edge", language=language)
    rate_str = _format_edge_rate(speech_rate)

    paths: list[Path] = []
    missing_indices: list[int] = []
    for idx, (text, _) in enumerate(lines):
        digest_key = "\0".join(["explainer-edge-v1", voice_clean, rate_str, text])
        wav_path = target_cache / (
            hashlib.sha256(digest_key.encode("utf-8")).hexdigest() + ".wav"
        )
        paths.append(wav_path)
        if not wav_path.is_file():
            missing_indices.append(idx)

    if not missing_indices:
        return paths

    target_rate = 24000

    eff_stream = stream_edge_fn or _stream_edge_one
    eff_decode = decode_wav_fn or decode_audio_to_pcm16_wav

    def _synth_idx(idx: int) -> int:
        text, _ = lines[idx]
        wav_path = paths[idx]
        mp3_bytes, raw_boundaries = eff_stream(text, voice_clean, rate_str)
        with tempfile.TemporaryDirectory(dir=target_cache) as tmp:
            decoded_wav = Path(tmp) / "decoded.wav"
            eff_decode(
                mp3_bytes,
                decoded_wav,
                suffix=".mp3",
                sample_rate=target_rate,
            )
            sr, raw_pcm = read_pcm(decoded_wav)
            raw_samples = np.frombuffer(raw_pcm, dtype="<i2").astype(np.float32) / 32768.0
            samples, mapped_boundaries = _compress_pauses_and_remap_boundaries(
                raw_samples,
                sr,
                raw_boundaries,
                pad_head_ms=20,
                pad_tail_ms=50,
            )
            if len(samples) < 0.20 * sr or float(np.sqrt(np.mean(samples**2))) < 0.003:
                raise RuntimeError(f"第 {idx + 1} 句 Edge-TTS 音频过短或近静音：{text}")
            tmp_wav = Path(tmp) / "voice.wav"
            write_pcm16_wav(tmp_wav, samples, sr)
            tmp_wav.replace(wav_path)
        if mapped_boundaries:
            _write_alignment_sidecar(wav_path, text, mapped_boundaries)
        return idx

    max_workers = max(1, min(4, len(missing_indices)))
    if max_workers == 1:
        _synth_idx(missing_indices[0])
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_synth_idx, i) for i in missing_indices]
            for fut in as_completed(futures):
                fut.result()
    return paths


def synthesize_external_backend_lines(
    lines: list[tuple[str, str]],
    speaker: str,
    cache_dir: Path | None = None,
    *,
    provider: str = "openai",
    speech_rate: int = 0,
    language: str = "zh",
) -> list[Path]:
    """Synthesize lines via OpenAI `/audio/speech` or custom HTTP webhook."""
    eff_provider = provider.strip().lower()
    if eff_provider not in ("openai", "http"):
        raise ValueError(f"不支持的外部 TTS 后端：{eff_provider}")

    cfg = tts_backends.resolve_tts_config()
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    api_key = str(cfg.get("api_key") or "").strip()
    if eff_provider == "openai" and not base_url:
        llm_base = os.getenv("LLM_BASE_URL", "").strip().rstrip("/")
        base_url = llm_base or "https://api.openai.com/v1"
        if not api_key:
            api_key = os.getenv("LLM_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()
    if not base_url.startswith(("http://", "https://")):
        raise RuntimeError(
            f"尚未配置有效的 {eff_provider.upper()} TTS 接口地址（请设置 STUDIO_TTS_BASE_URL）。"
        )

    lang_norm = "en" if str(language).lower().startswith("en") else "zh"
    voice_clean = speaker.strip()
    if not voice_clean or voice_clean.endswith("_bigtts") or "Neural" in voice_clean:
        voice_clean = default_speaker_for_provider(eff_provider, language=lang_norm)
    if eff_provider == "http" and voice_clean == "default":
        voice_clean = str(cfg.get("en_voice" if lang_norm == "en" else "zh_voice") or "default")

    model = str(cfg.get("model") or ("tts-1" if eff_provider == "openai" else "")).strip()
    speed_mult = round(max(0.5, min(2.0, 1.0 + int(speech_rate) / 100.0)), 2)

    target_cache = (cache_dir or DEFAULT_AUDIO_CACHE_DIR).resolve()
    target_cache.mkdir(parents=True, exist_ok=True)

    paths: list[Path] = []
    missing_indices: list[int] = []
    for idx, (text, _) in enumerate(lines):
        digest_key = "\0".join(
            [
                f"explainer-{eff_provider}-v1",
                base_url,
                model,
                voice_clean,
                str(speed_mult),
                lang_norm,
                text,
            ]
        )
        wav_path = target_cache / (
            hashlib.sha256(digest_key.encode("utf-8")).hexdigest() + ".wav"
        )
        paths.append(wav_path)
        if not wav_path.is_file():
            missing_indices.append(idx)

    if not missing_indices:
        return paths

    target_rate = 24000
    limits = httpx.Limits(max_connections=6, max_keepalive_connections=6)

    def _synth_idx(client: httpx.Client, idx: int) -> int:
        text, _ = lines[idx]
        wav_path = paths[idx]
        with tempfile.TemporaryDirectory(dir=target_cache) as tmp:
            raw_wav = Path(tmp) / "raw.wav"
            if eff_provider == "openai":
                url = base_url if base_url.endswith("/audio/speech") else f"{base_url}/audio/speech"
                payload: dict[str, Any] = {
                    "model": model or "tts-1",
                    "input": text,
                    "voice": voice_clean,
                    "response_format": "wav",
                    "speed": speed_mult,
                }
                headers = {"Authorization": f"Bearer {api_key or 'local'}"}
                resp = client.post(url, json=payload, headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(
                        f"OpenAI TTS HTTP {resp.status_code} ({voice_clean}): {resp.text[:200]}"
                    )
                ctype = (resp.headers.get("content-type") or "").lower()
                suffix = ".mp3" if ("mpeg" in ctype or "mp3" in ctype) else ".wav"
                decode_audio_to_pcm16_wav(
                    resp.content,
                    raw_wav,
                    suffix=suffix,
                    sample_rate=target_rate,
                )
            else:
                tts_backends.synthesize_to_wav(
                    text,
                    raw_wav,
                    lang=lang_norm,
                    voice=voice_clean,
                    config_override={
                        "provider": "http",
                        "base_url": base_url,
                        "api_key": api_key,
                        "model": model,
                    },
                    http_client=client,
                )
            sr, pcm = read_pcm(raw_wav)
            samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
            samples = compress_internal_pauses(
                samples, sr, max_pause_sec=0.22, target_pause_sec=0.14
            )
            if len(samples) < 0.20 * sr or float(np.sqrt(np.mean(samples**2))) < 0.003:
                raise RuntimeError(f"第 {idx + 1} 句 {eff_provider} 音频过短或近静音：{text}")
            tmp_wav = Path(tmp) / "voice.wav"
            write_pcm16_wav(tmp_wav, samples, sr)
            tmp_wav.replace(wav_path)
        return idx

    max_workers = max(1, min(4, len(missing_indices)))
    with httpx.Client(timeout=60.0, limits=limits) as client:
        if max_workers == 1:
            _synth_idx(client, missing_indices[0])
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [pool.submit(_synth_idx, client, i) for i in missing_indices]
                for fut in as_completed(futures):
                    fut.result()
    return paths
