#!/usr/bin/env python3
"""Standalone CueStudio voiceover, forced alignment, SFX/BGM mixing, and LUFS mastering bridge."""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def find_cuestudio_root(explicit: str | None = None) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_root = os.getenv("CUESTUDIO_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root).expanduser())
    script_dir = Path(__file__).resolve()
    for hint_file in (
        script_dir.parent.parent / ".cuestudio_root",
        script_dir.parent.parent.parent.parent / ".cuestudio_root",
    ):
        if hint_file.is_file():
            hint = hint_file.read_text(encoding="utf-8").strip()
            if hint:
                candidates.append(Path(hint).expanduser())
    cwd = Path.cwd().resolve()
    candidates.extend([cwd, *cwd.parents[:4]])
    candidates.extend(script_dir.parents[:6])
    home = Path.home()
    candidates.extend(
        [
            home / "OpenSourceProjects" / "OpenAiVideoFactory",
            home / "OpenSourceProjects" / "cuestudio",
            home / "Projects" / "cuestudio",
        ]
    )

    seen: set[str] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        if (resolved / "explainer" / "alignment.py").is_file() and (
            resolved / "explainer" / "providers" / "__init__.py"
        ).is_file():
            return resolved
    return None


def _maybe_reexec_venv(repo: Path | None) -> None:
    if repo is None or os.getenv("_CUESTUDIO_VO_REEXEC") == "1":
        return
    venv_dir = (repo / ".venv").resolve()
    venv_py = repo / ".venv" / "bin" / "python"
    if not venv_py.is_file():
        return
    if Path(sys.prefix).resolve() == venv_dir:
        return
    env = os.environ.copy()
    env["_CUESTUDIO_VO_REEXEC"] = "1"
    # Keep the unresolved .venv/bin/python path so Python loads .venv/pyvenv.cfg and site-packages.
    os.execve(str(venv_py), [str(venv_py), __file__, *sys.argv[1:]], env)


def _extract_repo_arg(argv: list[str]) -> str | None:
    for idx, tok in enumerate(argv):
        if tok == "--repo" and idx + 1 < len(argv):
            return argv[idx + 1]
        if tok.startswith("--repo="):
            return tok.split("=", 1)[1]
    return None


def attach_repo(repo: Path) -> None:
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        from dotenv import load_dotenv

        load_dotenv(repo / ".env", override=False)
    except Exception:
        pass


def probe_audio_status(repo: Path | None) -> dict[str, Any]:
    aligner_cached = False
    volc_ready = False
    edge_ready = False
    mlx_ready = False
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if repo is not None:
        attach_repo(repo)
        try:
            from media_utils import resolve_ffmpeg, resolve_ffprobe

            ffmpeg_bin = resolve_ffmpeg()
            ffprobe_bin = resolve_ffprobe()
        except Exception:
            pass
        try:
            from explainer.providers import is_edge_tts_available, is_volc_configured

            volc_ready = bool(is_volc_configured())
            edge_ready = bool(is_edge_tts_available())
        except Exception:
            pass
        try:
            mlx_ready = importlib.util.find_spec("mlx_audio") is not None
        except Exception:
            pass
        try:
            from explainer.providers.base import resolve_hf_model_dir
            from hexmedia import aligner_model_id

            resolve_hf_model_dir(aligner_model_id(), required_files=("model.safetensors",))
            aligner_cached = True
        except Exception:
            aligner_cached = False

    return {
        "ffmpeg": ffmpeg_bin,
        "ffprobe": ffprobe_bin,
        "volc_configured": volc_ready,
        "edge_tts_available": edge_ready,
        "mlx_available": mlx_ready,
        "local_forced_aligner_cached": aligner_cached,
    }


def cmd_status(args: argparse.Namespace, repo: Path | None) -> int:
    audio = probe_audio_status(repo)
    info = {
        "cuestudio_root": str(repo) if repo else None,
        "python": sys.executable,
        "tools": {
            "ffmpeg": audio["ffmpeg"],
            "ffprobe": audio["ffprobe"],
        },
        "audio_foundation": {
            "volc_configured": audio["volc_configured"],
            "edge_tts_available": audio["edge_tts_available"],
            "mlx_available": audio["mlx_available"],
            "local_forced_aligner_cached": audio["local_forced_aligner_cached"],
        },
    }
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_voices(args: argparse.Namespace, repo: Path | None) -> int:
    if repo is None:
        print("Error: CueStudio repository not found. Pass --repo or set CUESTUDIO_ROOT.", file=sys.stderr)
        return 1
    attach_repo(repo)
    from explainer.providers import (
        EDGE_SPEAKER_CATALOG,
        HTTP_SPEAKER_CATALOG,
        MLX_SPEAKER_CATALOG,
        OPENAI_SPEAKER_CATALOG,
        VOLC_SPEAKER_CATALOG,
        is_edge_tts_available,
        is_volc_configured,
    )
    from explainer.sfx import SUPPORTED_SFX

    payload = {
        "volc_configured": is_volc_configured(),
        "edge_tts_available": is_edge_tts_available(),
        "supported_sfx": sorted(SUPPORTED_SFX),
        "catalogs": {
            "volc": VOLC_SPEAKER_CATALOG,
            "mlx": MLX_SPEAKER_CATALOG,
            "edge": EDGE_SPEAKER_CATALOG,
            "openai": OPENAI_SPEAKER_CATALOG,
            "http": HTTP_SPEAKER_CATALOG,
        },
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_audio(args: argparse.Namespace, repo: Path | None) -> int:
    """Synthesize voice, run forced word alignment, mix SFX/BGM, and export timeline.json."""
    if repo is None:
        print("Error: CueStudio repository not found. Pass --repo or set CUESTUDIO_ROOT.", file=sys.stderr)
        return 1
    attach_repo(repo)

    import numpy as np
    from scipy.signal import resample_poly

    from broadcast import _level_voice_clip, phrases
    from explainer.alignment import (
        _load_cached_alignment,
        _load_forced_aligner,
        _resolve_aligner_spec,
        _save_cached_alignment,
        align_line_captions,
        compute_voice_rms_envelope,
        compute_voice_visemes,
        resolve_cue_time,
    )
    from explainer.pronunciation import resolve_spoken_text
    from explainer.providers import (
        clear_mlx_cache,
        default_speaker_for_provider,
        synthesize_custom_voice_lines,
        synthesize_edge_tts_lines,
        synthesize_external_backend_lines,
        synthesize_volc_tts_lines,
    )
    from explainer.sfx import SUPPORTED_SFX, mix_audio_track, write_pcm16_wav_multi
    from media_utils import SubtitleCue, write_srt_file
    from narration import read_pcm

    spec_path = Path(args.spec).expanduser().resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    raw_lines = spec.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise ValueError("Storyboard spec must contain a non-empty 'lines' array.")

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(args.cache_dir).expanduser().resolve() if args.cache_dir else (out_dir / ".tts_cache")

    fps = int(spec.get("fps") or 30)
    lang = "en" if str(spec.get("language") or "zh").strip().lower() == "en" else "zh"
    provider = str(args.provider or spec.get("tts_provider") or "volc").strip().lower()
    speaker = str(args.speaker or spec.get("speaker") or "").strip() or default_speaker_for_provider(
        provider, language=lang
    )
    speech_rate = int(spec.get("speech_rate") if spec.get("speech_rate") is not None else 6)
    tts_context = str(spec.get("tts_context") or "").strip()
    pron_map = spec.get("pronunciation_map") or {}
    bgm_enabled = bool(spec.get("bgm_enabled", True))
    bgm_gain = float(spec.get("bgm_gain", 0.16))
    bgm_path = spec.get("bgm_path") or None

    tts_inputs: list[tuple[str, str]] = []
    spoken_texts: list[str] = []
    for idx, ln in enumerate(raw_lines):
        text = str(ln.get("text") or "").strip()
        if not text:
            raise ValueError(f"lines[{idx}] is missing non-empty 'text'.")
        spoken_override = ln.get("spoken")
        spoken, _ = resolve_spoken_text(text, spoken_override, pron_map, language=lang)
        spoken_texts.append(spoken)
        tts_inputs.append((spoken, str(ln.get("direction") or "")))

    print(f"[1/3] Synthesizing {len(tts_inputs)} lines via {provider} ({speaker})...", flush=True)
    if provider == "volc":
        wav_paths = synthesize_volc_tts_lines(
            tts_inputs,
            speaker,
            cache_dir=cache_dir,
            speech_rate=speech_rate,
            tts_context=tts_context,
        )
    elif provider == "mlx":
        wav_paths = synthesize_custom_voice_lines(
            tts_inputs, speaker, cache_dir=cache_dir, language=lang
        )
    elif provider == "edge":
        wav_paths = synthesize_edge_tts_lines(
            tts_inputs, speaker, cache_dir=cache_dir, speech_rate=speech_rate, language=lang
        )
    else:
        wav_paths = synthesize_external_backend_lines(
            tts_inputs,
            speaker,
            cache_dir=cache_dir,
            provider=provider,
            speech_rate=speech_rate,
            language=lang,
        )

    print("[2/3] Running forced word alignment and cue resolution...", flush=True)
    rate, _ = read_pcm(wav_paths[0])
    aligner_language = "English" if lang == "en" else "Chinese"
    _, _, base_aligner_key = _resolve_aligner_spec()
    aligner_key = f"{base_aligner_key}:en" if lang == "en" else base_aligner_key
    aligner: Any = None
    aligner_loaded = False

    voice_chunks: list[np.ndarray] = []
    sfx_events: list[tuple[int, str, float]] = []
    srt_cues: list[SubtitleCue] = []
    lines_out: list[dict[str, Any]] = []
    all_cues_sec: dict[str, float] = {}
    all_cues_frame: dict[str, int] = {}
    cursor_sample = 0

    try:
        for idx, (ln, wav_path, spoken_text) in enumerate(
            zip(raw_lines, wav_paths, spoken_texts, strict=True)
        ):
            line_id = str(ln.get("id") or f"l{idx + 1}").strip()
            display_text = str(ln["text"]).strip()
            lead_in = max(0.0, float(ln.get("lead_in") or 0.0))
            hold = max(0.0, float(ln.get("hold") if ln.get("hold") is not None else 0.28))

            if lead_in > 0.0:
                lead_samples = round(lead_in * rate)
                voice_chunks.append(np.zeros(lead_samples, dtype=np.float32))
                cursor_sample += lead_samples

            sr, raw = read_pcm(wav_path)
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            if sr != rate:
                factor = math.gcd(sr, rate)
                samples = resample_poly(samples, rate // factor, sr // factor).astype(
                    np.float32, copy=False
                )
            samples = _level_voice_clip(samples)
            dur_sec = len(samples) / rate

            line_start_sample = cursor_sample
            line_start_sec = line_start_sample / rate
            line_start_frame = round(line_start_sec * fps)

            sfx_start = str(ln.get("sfx_at_start") or "").strip().lower()
            if sfx_start and sfx_start in SUPPORTED_SFX:
                sfx_events.append((line_start_sample, sfx_start, 0.48))

            aligned_items: list[tuple[str, float, float]] = []
            cues_spec = ln.get("cues") or []
            needs_align = bool(cues_spec) or len(phrases(display_text, lang=lang)) > 1
            if needs_align:
                cached = _load_cached_alignment(wav_path, spoken_text, aligner_key)
                if cached is not None:
                    aligned_items = cached
                else:
                    if not aligner_loaded:
                        aligner = _load_forced_aligner()
                        aligner_loaded = True
                    if aligner is not None:
                        try:
                            res = aligner.generate(
                                str(wav_path), text=spoken_text, language=aligner_language
                            )
                            aligned_items = [
                                (item.text, float(item.start_time), float(item.end_time))
                                for item in res.items
                            ]
                            _save_cached_alignment(wav_path, spoken_text, aligner_key, aligned_items)
                        except Exception as exc:
                            print(f"  [Aligner] {line_id} fallback: {exc}", flush=True)

            caption_timings, offsets, spans = align_line_captions(
                display_text, spoken_text, aligned_items, dur_sec, lang=lang
            )

            search_char = 0
            line_cues_sec: dict[str, float] = {}
            line_cues_frame: dict[str, int] = {}
            for cue in cues_spec:
                cue_id = str(cue.get("id") or "").strip()
                cue_match = str(cue.get("match") or "").strip()
                if not cue_id or not cue_match:
                    continue
                rel_sec, search_char = resolve_cue_time(
                    cue_match,
                    spoken_text,
                    offsets,
                    spans,
                    dur_sec,
                    min_search_char=search_char,
                )
                abs_sample = line_start_sample + round(rel_sec * rate)
                abs_sec = round(abs_sample / rate, 4)
                abs_frame = round(abs_sec * fps)
                line_cues_sec[cue_id] = abs_sec
                line_cues_frame[cue_id] = abs_frame
                all_cues_sec[f"{line_id}.{cue_id}"] = abs_sec
                all_cues_frame[f"{line_id}.{cue_id}"] = abs_frame
                cue_sfx = str(cue.get("sfx") or "").strip().lower()
                if cue_sfx and cue_sfx in SUPPORTED_SFX:
                    sfx_events.append((abs_sample, cue_sfx, 0.44))

            audio_end_sample = line_start_sample + len(samples)
            audio_end_sec = round(audio_end_sample / rate, 4)

            voice_chunks.append(samples)
            hold_samples = round(hold * rate)
            if hold_samples > 0:
                voice_chunks.append(np.zeros(hold_samples, dtype=np.float32))
            cursor_sample = audio_end_sample + hold_samples
            line_end_sec = round(cursor_sample / rate, 4)

            captions_out: list[dict[str, Any]] = []
            for c_idx, (t_rel, shown) in enumerate(caption_timings):
                next_rel = (
                    caption_timings[c_idx + 1][0]
                    if c_idx + 1 < len(caption_timings)
                    else dur_sec
                )
                c_start_s = round(line_start_sec + t_rel, 4)
                c_end_s = round(max(c_start_s + 0.08, line_start_sec + next_rel), 4)
                if captions_out and c_start_s < captions_out[-1]["end_sec"]:
                    c_start_s = captions_out[-1]["end_sec"]
                    c_end_s = max(round(c_start_s + 0.08, 4), c_end_s)
                captions_out.append(
                    {
                        "text": shown,
                        "start_sec": c_start_s,
                        "end_sec": c_end_s,
                        "start_frame": round(c_start_s * fps),
                        "end_frame": round(c_end_s * fps),
                    }
                )
                srt_cues.append(SubtitleCue(len(srt_cues) + 1, c_start_s, c_end_s, [shown]))

            lines_out.append(
                {
                    "id": line_id,
                    "scene": ln.get("scene"),
                    "text": display_text,
                    "spoken": spoken_text,
                    "mood": str(ln.get("mood") or ""),
                    "start_sec": round(line_start_sec, 4),
                    "audio_end_sec": audio_end_sec,
                    "end_sec": line_end_sec,
                    "duration_sec": round(line_end_sec - line_start_sec, 4),
                    "start_frame": line_start_frame,
                    "end_frame": round(line_end_sec * fps),
                    "cues_sec": line_cues_sec,
                    "cues_frame": line_cues_frame,
                    "captions": captions_out,
                    "words": [
                        {
                            "text": t,
                            "start_sec": round(line_start_sec + s, 4),
                            "end_sec": round(line_start_sec + e, 4),
                        }
                        for t, s, e in aligned_items
                    ],
                }
            )
    finally:
        if aligner is not None:
            del aligner
            clear_mlx_cache()

    tail_out = max(0.0, float(spec.get("tail_out") if spec.get("tail_out") is not None else 0.8))
    if tail_out > 0.0:
        voice_chunks.append(np.zeros(round(tail_out * rate), dtype=np.float32))
        cursor_sample += round(tail_out * rate)

    total_frames = max(1, round((cursor_sample / rate) * fps))
    target_samples = round(total_frames * rate / fps)
    voice_track = np.concatenate(voice_chunks) if voice_chunks else np.zeros(0, dtype=np.float32)
    if len(voice_track) < target_samples:
        voice_track = np.pad(voice_track, (0, target_samples - len(voice_track)))
    elif len(voice_track) > target_samples:
        voice_track = voice_track[:target_samples]

    print("[3/3] Mixing SFX, ducked stereo BGM, and exporting timeline...", flush=True)
    voice_rms = compute_voice_rms_envelope(voice_track, rate, fps, total_frames)
    voice_viseme = compute_voice_visemes(voice_track, rate, fps, total_frames, rms_envelope=voice_rms)
    mixed = mix_audio_track(
        voice_track,
        rate,
        sfx_events,
        bgm_enabled=bgm_enabled,
        bgm_gain=bgm_gain,
        bgm_path=bgm_path,
        stereo=True,
    )

    master_wav = out_dir / "master_audio.wav"
    write_pcm16_wav_multi(master_wav, mixed, rate)
    srt_path = out_dir / "captions.srt"
    write_srt_file(srt_cues, srt_path)

    timeline = {
        "title": str(spec.get("title") or "Untitled"),
        "language": lang,
        "fps": fps,
        "total_frames": total_frames,
        "duration_sec": round(total_frames / fps, 4),
        "sample_rate": rate,
        "tts_provider": provider,
        "speaker": speaker,
        "cues_sec": all_cues_sec,
        "cues_frame": all_cues_frame,
        "lines": lines_out,
        "voice_rms": voice_rms,
        "voice_viseme": voice_viseme,
    }
    timeline_path = out_dir / "timeline.json"
    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {
        "ok": True,
        "duration_sec": timeline["duration_sec"],
        "total_frames": total_frames,
        "lines": len(lines_out),
        "master_audio": str(master_wav),
        "captions_srt": str(srt_path),
        "timeline_json": str(timeline_path),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _measure_lufs(ff: str, path: Path) -> float | None:
    proc = subprocess.run(
        [ff, "-nostats", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    matches = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", proc.stderr)
    return float(matches[-1]) if matches else None


def _build_qa_sheet(ff: str, ffprobe: str, video_path: Path, out_jpg: Path, cols: int = 4, rows: int = 3) -> None:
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


def cmd_master(args: argparse.Namespace, repo: Path | None) -> int:
    raw_video = Path(args.video).expanduser().resolve()
    audio_wav = Path(args.audio).expanduser().resolve()
    out_mp4 = Path(args.out).expanduser().resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    if repo is not None:
        attach_repo(repo)
        from broadcast import video_encoder_args
        from explainer.render import explainer_master_filter
        from media_utils import resolve_ffmpeg, resolve_ffprobe

        ff = resolve_ffmpeg()
        ffprobe = resolve_ffprobe()
        audio_chain = explainer_master_filter(ff, audio_wav, target_lufs=float(args.lufs))
        v_enc = video_encoder_args(ff)
    else:
        ff = shutil.which("ffmpeg") or "ffmpeg"
        ffprobe = shutil.which("ffprobe") or "ffprobe"
        audio_chain = f"aresample=48000,loudnorm=I={float(args.lufs):.1f}:TP=-1.0:LRA=11"
        v_enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p"]

    vf_args: list[str] = []
    copy_video = not args.burn_srt
    if args.burn_srt and args.srt:
        srt_path = Path(args.srt).expanduser().resolve()
        flt = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, check=False)
        if " subtitles " in flt.stdout:
            escaped = str(srt_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
            font = "PingFang SC" if platform.system() == "Darwin" else "Noto Sans CJK SC"
            style = f"FontName={font},FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,Outline=2,Shadow=1,MarginV=34"
            vf_args = ["-vf", f"subtitles='{escaped}':force_style='{style}'"]
        else:
            print("Warning: ffmpeg lacks libass 'subtitles' filter; keeping SRT as sidecar.", file=sys.stderr)
            copy_video = True

    v_args = ["-c:v", "copy"] if copy_video else [*vf_args, *v_enc]
    with tempfile.TemporaryDirectory(dir=out_mp4.parent) as tmp:
        tmp_mp4 = Path(tmp) / "final.mp4"
        subprocess.run(
            [
                ff,
                "-hide_banner",
                "-v",
                "warning",
                "-y",
                "-i",
                str(raw_video),
                "-i",
                str(audio_wav),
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
        tmp_mp4.replace(out_mp4)

    probe = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(out_mp4)],
        capture_output=True,
        text=True,
        check=True,
    )
    meta = json.loads(probe.stdout)
    v_stream = next((s for s in meta["streams"] if s["codec_type"] == "video"), {})
    a_stream = next((s for s in meta["streams"] if s["codec_type"] == "audio"), {})
    lufs = _measure_lufs(ff, out_mp4)

    qa_sheet_out = None
    if args.qa_sheet:
        qa_path = Path(args.qa_sheet).expanduser().resolve()
        _build_qa_sheet(ff, ffprobe, out_mp4, qa_path)
        qa_sheet_out = str(qa_path)

    report = {
        "ok": True,
        "output": str(out_mp4),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
        "duration_sec": round(float(meta["format"]["duration"]), 3),
        "video": f"{v_stream.get('width')}x{v_stream.get('height')} {v_stream.get('codec_name')} {v_stream.get('r_frame_rate')}",
        "audio": f"{a_stream.get('codec_name')} {a_stream.get('sample_rate')}Hz ch={a_stream.get('channels')}",
        "measured_lufs": lufs,
        "qa_sheet": qa_sheet_out,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="CueStudio voiceover, alignment, SFX/BGM mixing, and mastering bridge.")
    p.add_argument("--repo", help="Path to CueStudio repository root (or set CUESTUDIO_ROOT).")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_status = sub.add_parser("status", help="Inspect audio foundation status.")
    s_status.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_voices = sub.add_parser("voices", help="List available TTS voices and supported SFX names.")
    s_voices.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_audio = sub.add_parser("audio", help="Synthesize voice, forced-align cues, mix SFX/BGM -> timeline.json.")
    s_audio.add_argument("--spec", required=True, help="Free-form storyboard JSON.")
    s_audio.add_argument("--out", required=True, help="Output directory for wav/srt/timeline.json.")
    s_audio.add_argument("--provider", help="Override TTS provider (volc|mlx|edge|openai|http).")
    s_audio.add_argument("--speaker", help="Override speaker ID.")
    s_audio.add_argument("--cache-dir", help="Optional TTS cache dir.")
    s_audio.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_master = sub.add_parser("master", help="Master any silent video with audio to broadcast LUFS + QA sheet.")
    s_master.add_argument("--video", required=True)
    s_master.add_argument("--audio", required=True)
    s_master.add_argument("--out", required=True)
    s_master.add_argument("--srt", help="Optional SRT subtitle file.")
    s_master.add_argument("--burn-srt", action="store_true", help="Burn SRT into video frames if libass exists.")
    s_master.add_argument("--lufs", type=float, default=-13.0)
    s_master.add_argument("--qa-sheet", help="Optional output path for 4x3 contact sheet JPG.")
    s_master.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    return p


def main() -> int:
    raw_repo = _extract_repo_arg(sys.argv[1:])
    repo = find_cuestudio_root(raw_repo)
    _maybe_reexec_venv(repo)

    args = build_parser().parse_args()
    final_repo = find_cuestudio_root(getattr(args, "repo_sub", None) or args.repo)
    if args.cmd == "status":
        return cmd_status(args, final_repo)
    if args.cmd == "voices":
        return cmd_voices(args, final_repo)
    if args.cmd == "audio":
        return cmd_audio(args, final_repo)
    if args.cmd == "master":
        return cmd_master(args, final_repo)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
