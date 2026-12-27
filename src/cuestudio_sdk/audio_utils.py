"""Standalone audio, caption phrasing, text normalization, and FFmpeg encoder helpers."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

_EBUR128_I_RE = re.compile(r"Integrated loudness:\s*I:\s*([-+]?\d+(?:\.\d+)?)\s*LUFS", re.S)
_EBUR128_TP_RE = re.compile(r"True peak:\s*Peak:\s*([-+]?\d+(?:\.\d+)?)\s*dBFS", re.S)


def read_pcm(path: Path | str) -> tuple[int, bytes]:
    """Read a mono 16-bit PCM WAV file and return `(sample_rate, pcm_bytes)`."""
    p = Path(path)
    with wave.open(str(p), "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise ValueError(f"需要单声道 PCM16 WAV：{p.name}")
        return wav.getframerate(), wav.readframes(wav.getnframes())


def spaced_text(text: str) -> str:
    """Insert clean optical spacing between CJK characters and ASCII alphanumerics."""
    if not text:
        return ""
    s = re.sub(r"([\u3400-\u9fff])([A-Za-z0-9])", r"\1 \2", text)
    s = re.sub(r"([A-Za-z0-9])([\u3400-\u9fff])", r"\1 \2", s)
    return s


def normalized(text: str) -> str:
    """Return lowercase alphanumeric characters only for fuzzy alignment matching."""
    return "".join(ch.lower() for ch in text if ch.isalnum())


def display_caption(text: str, lang: str = "zh") -> str:
    """Strip trailing non-expressive punctuation and add clean optical spacing."""
    s = (text or "").strip()
    if not s:
        return s
    if lang == "en":
        s = re.sub(r"[,;:\s]+$", "", s)
        return re.sub(r"\s{2,}", " ", s).strip()
    s = re.sub(r"[，。；：、]+$", "", s)
    s = re.sub(r"[，。；：、]+([”’」』])$", r"\1", s)
    return spaced_text(s)


def _split_long_en_clause(clause: str, limit: int = 56) -> list[str]:
    words = clause.split()
    if len(clause) <= limit or len(words) <= 2:
        return [clause]
    chunks, cur = [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if cur and len(cand) > limit:
            chunks.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        chunks.append(cur)
    if len(chunks) >= 2 and len(chunks[-1]) < 16:
        prev_words = chunks[-2].split()
        if len(prev_words) >= 4:
            moved = prev_words.pop()
            chunks[-2] = " ".join(prev_words)
            chunks[-1] = f"{moved} {chunks[-1]}"
    return chunks


def phrases(line: str, lang: str = "zh") -> list[str]:
    """Segment narration cleanly on clause boundaries."""
    text = (line or "").strip()
    if not text:
        return [text]
    if lang == "en":
        raw_clauses = [
            c.strip()
            for c in re.split(r"(?<=[.!?;])\s+|(?<=,)\s+|(?<=—)\s*", text)
            if c.strip()
        ] or [text]
        parts: list[str] = []
        for clause in raw_clauses:
            parts.extend(_split_long_en_clause(clause, limit=56))
        merged: list[str] = []
        for part in parts:
            if (
                merged
                and len(merged[-1]) + 1 + len(part) <= 56
                and not merged[-1].endswith((".", "!", "?", '."', '!"', '?"'))
            ):
                merged[-1] = f"{merged[-1]} {part}"
            else:
                merged.append(part)
        result: list[str] = []
        for part in merged:
            if result and len(part) < 18 and len(result[-1]) + 1 + len(part) <= 66:
                result[-1] = f"{result[-1]} {part}"
            else:
                result.append(part)
        if len(result) > 1 and len(result[0]) < 18 and len(result[0]) + 1 + len(result[1]) <= 66:
            result[1] = f"{result[0]} {result[1]}"
            result.pop(0)
        return result
    matches = re.findall(r".+?(?:[。！？；，]+[”’」』]?|$)", text)
    parts = [m.strip() for m in matches if m.strip()] or [text]
    merged = []
    for part in parts:
        if (
            merged
            and len(merged[-1]) + len(part) <= 23
            and not merged[-1].endswith(("。", "？", "！", "。”", "？”", "！”"))
        ):
            merged[-1] += part
        else:
            merged.append(part)
    result = []
    for part in merged:
        if result and len(part) < 8 and len(result[-1]) + len(part) <= 28:
            result[-1] += part
        else:
            result.append(part)
    if len(result) > 1 and len(result[0]) < 8 and len(result[0]) + len(result[1]) <= 28:
        result[1] = result[0] + result[1]
        result.pop(0)
    return result


def level_voice_clip(samples: np.ndarray, target_rms: float = 0.096) -> np.ndarray:
    """Normalize per-sentence voice loudness to eliminate TTS take-to-take volume jumps."""
    if len(samples) == 0:
        return samples
    active = samples[np.abs(samples) > 0.012]
    if len(active) < 64:
        return samples
    cur_rms = float(np.sqrt(np.mean(active * active)))
    if cur_rms < 0.004:
        return samples
    gain = float(np.clip(target_rms / cur_rms, 0.42, 3.2))
    leveled = samples * gain
    peak = float(np.max(np.abs(leveled)))
    if peak > 0.89:
        leveled = np.tanh(leveled / 0.85) * 0.85
    return leveled.astype(np.float32, copy=False)


def supports_videotoolbox(ff: str) -> bool:
    """Return True on macOS when FFmpeg supports `h264_videotoolbox`."""
    if sys.platform != "darwin":
        return False
    try:
        out = subprocess.check_output(
            [ff, "-hide_banner", "-encoders"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return "h264_videotoolbox" in out
    except Exception:
        return False


def video_encoder_args(ff: str, *, crf: str = "17", supports_vt_fn=None) -> list[str]:
    """Return FFmpeg H.264 encoder flags with explicit BT.709 HD color signaling."""
    color_flags = [
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_range",
        "tv",
    ]
    choice = os.getenv("STUDIO_VIDEO_ENCODER", "auto").strip().lower()
    check_vt = supports_vt_fn or supports_videotoolbox
    if choice in ("auto", "videotoolbox", "h264_videotoolbox") and check_vt(ff):
        quality = os.getenv("STUDIO_VT_QUALITY", "76").strip() or "76"
        return [
            "-c:v",
            "h264_videotoolbox",
            "-profile:v",
            "high",
            "-q:v",
            quality,
            "-pix_fmt",
            "yuv420p",
            *color_flags,
        ]
    return [
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-preset",
        "veryfast",
        "-crf",
        crf,
        "-pix_fmt",
        "yuv420p",
        *color_flags,
    ]


def parse_loudness_stderr(stderr: str) -> tuple[float | None, float | None]:
    """Parse integrated loudness (LUFS) and true peak (dBFS) from FFmpeg ebur128 or loudnorm output."""
    text = stderr or ""
    summary_pos = text.rfind("Summary:")
    if summary_pos >= 0:
        summary = text[summary_pos:]
        m_i = _EBUR128_I_RE.search(summary)
        m_tp = _EBUR128_TP_RE.search(summary)
        if m_i:
            try:
                val_i = float(m_i.group(1))
                val_tp = float(m_tp.group(1)) if m_tp else None
                return (
                    val_i if math.isfinite(val_i) else None,
                    val_tp if (val_tp is not None and math.isfinite(val_tp)) else None,
                )
            except ValueError:
                pass
    if "{" in text:
        try:
            measurement, _ = json.JSONDecoder().raw_decode(text[text.rindex("{") :])
            raw_i = float(measurement["input_i"])
            raw_tp = float(measurement["input_tp"]) if "input_tp" in measurement else None
            return (
                raw_i if math.isfinite(raw_i) else None,
                raw_tp if (raw_tp is not None and math.isfinite(raw_tp)) else None,
            )
        except (ValueError, KeyError, TypeError):
            pass
    return None, None
