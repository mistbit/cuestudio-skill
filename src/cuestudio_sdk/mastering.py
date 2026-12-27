"""Broadcast loudness mastering, subtitle burn-in, and contact sheet QA utilities."""

from __future__ import annotations

import json
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from cuestudio_sdk.audio_utils import parse_loudness_stderr, video_encoder_args
from cuestudio_sdk.media import resolve_ffmpeg, resolve_ffprobe


def explainer_master_filter(ff: str, wav: Path, *, target_lufs: float = -13.0) -> str:
    """Stereo-preserving broadcast mastering targeting `target_lufs` with gentle compression."""
    pre_chain = (
        "aresample=48000,"
        "highpass=f=70,"
        "equalizer=f=3400:t=q:w=1.2:g=1.4,"
        "acompressor=threshold=-18dB:ratio=2.0:attack=8:release=120:makeup=1.5"
    )
    probe = subprocess.run(
        [
            ff,
            "-nostats",
            "-i",
            str(wav),
            "-af",
            f"{pre_chain},ebur128=peak=true:framelog=quiet",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    gain = 0.0
    input_i, _ = parse_loudness_stderr(probe.stderr)
    if input_i is not None:
        gain = max(-12.0, min(14.0, target_lufs - input_i))
    return (
        f"{pre_chain},"
        f"volume={gain:.3f}dB,"
        "alimiter=limit=0.8912:attack=5:release=60:level=0:latency=1"
    )


def measure_lufs(ff: str, path: Path) -> float | None:
    """Measure integrated LUFS loudness of a media file."""
    proc = subprocess.run(
        [ff, "-nostats", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    matches = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", proc.stderr)
    return float(matches[-1]) if matches else None


def build_qa_sheet(
    ff: str,
    ffprobe: str,
    video_path: Path,
    out_jpg: Path,
    *,
    cols: int = 4,
    rows: int = 3,
) -> Path:
    """Extract evenly spaced frames into a tiled contact sheet JPG for visual QA."""
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    dur = max(0.5, float(probe.stdout.strip()))
    total = cols * rows
    step = dur / total
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        inputs: list[str] = []
        for idx in range(total):
            t = min(max(0.1, (idx + 0.35) * step), max(0.1, dur - 0.15))
            frame = tmp_dir / f"f{idx:02d}.jpg"
            subprocess.run(
                [ff, "-hide_banner", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video_path), "-vframes", "1", "-vf", "scale=640:-2", "-q:v", "3", str(frame)],
                check=True,
            )
            inputs.extend(["-i", str(frame)])
        layout = "|".join(f"{(i % cols) * 640}_{(i // cols) * 360}" for i in range(total))
        fc_inputs = "".join(
            f"[{i}:v]scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2[v{i}];"
            for i in range(total)
        )
        fc_stack = "".join(f"[v{i}]" for i in range(total)) + f"xstack=inputs={total}:layout={layout}[out]"
        subprocess.run(
            [ff, "-hide_banner", "-v", "error", "-y", *inputs, "-filter_complex", fc_inputs + fc_stack, "-map", "[out]", "-q:v", "2", str(out_jpg)],
            check=True,
        )
    return out_jpg


def master_video(
    raw_video: Path | str,
    audio_wav: Path | str,
    out_mp4: Path | str,
    *,
    srt_path: Path | str | None = None,
    burn_srt: bool = False,
    target_lufs: float = -13.0,
    qa_sheet: Path | str | None = None,
) -> dict[str, Any]:
    """Mux silent video with loudness-mastered stereo audio and optional SRT burn-in / QA sheet."""
    v_path = Path(raw_video).expanduser().resolve()
    a_path = Path(audio_wav).expanduser().resolve()
    o_path = Path(out_mp4).expanduser().resolve()
    o_path.parent.mkdir(parents=True, exist_ok=True)

    ff = resolve_ffmpeg()
    ffprobe = resolve_ffprobe()
    audio_chain = explainer_master_filter(ff, a_path, target_lufs=float(target_lufs))
    v_enc = video_encoder_args(ff)

    vf_args: list[str] = []
    copy_video = not burn_srt
    if burn_srt and srt_path:
        s_path = Path(srt_path).expanduser().resolve()
        flt = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, check=False)
        if " subtitles " in flt.stdout:
            escaped = str(s_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
            font = "PingFang SC" if platform.system() == "Darwin" else "Noto Sans CJK SC"
            style = f"FontName={font},FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,Outline=2,Shadow=1,MarginV=34"
            vf_args = ["-vf", f"subtitles='{escaped}':force_style='{style}'"]
        else:
            print("Warning: ffmpeg lacks libass 'subtitles' filter; keeping SRT as sidecar.", file=sys.stderr)
            copy_video = True

    v_args = ["-c:v", "copy"] if copy_video else [*vf_args, *v_enc]
    with tempfile.TemporaryDirectory(dir=o_path.parent) as tmp:
        tmp_mp4 = Path(tmp) / "final.mp4"
        subprocess.run(
            [
                ff,
                "-hide_banner",
                "-v",
                "warning",
                "-y",
                "-i",
                str(v_path),
                "-i",
                str(a_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                *v_args,
                "-af",
                audio_chain,
                "-ac",
                "2",
                "-ar",
                "48000",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-shortest",
                str(tmp_mp4),
            ],
            check=True,
        )
        tmp_mp4.replace(o_path)

    probe = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(o_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    meta = json.loads(probe.stdout)
    v_stream = next((s for s in meta["streams"] if s["codec_type"] == "video"), {})
    a_stream = next((s for s in meta["streams"] if s["codec_type"] == "audio"), {})
    lufs = measure_lufs(ff, o_path)

    qa_sheet_out = None
    if qa_sheet:
        qa_path = Path(qa_sheet).expanduser().resolve()
        build_qa_sheet(ff, ffprobe, o_path, qa_path)
        qa_sheet_out = str(qa_path)

    return {
        "ok": True,
        "output": str(o_path),
        "size_mb": round(o_path.stat().st_size / (1024 * 1024), 2),
        "duration_sec": round(float(meta["format"]["duration"]), 3),
        "video": f"{v_stream.get('width')}x{v_stream.get('height')} {v_stream.get('codec_name')} {v_stream.get('r_frame_rate')}",
        "audio": f"{a_stream.get('codec_name')} {a_stream.get('sample_rate')}Hz ch={a_stream.get('channels')}",
        "measured_lufs": lufs,
        "qa_sheet": qa_sheet_out,
    }
