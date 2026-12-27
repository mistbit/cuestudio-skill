"""Schema-free storyboard.json -> master_audio.wav + captions.srt + timeline.json pipeline."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import resample_poly

from cuestudio_sdk.alignment import (
    align_line_captions,
    compute_voice_rms_envelope,
    compute_voice_visemes,
    load_cached_alignment,
    load_forced_aligner,
    resolve_aligner_spec,
    resolve_cue_time,
    save_cached_alignment,
)
from cuestudio_sdk.audio_utils import level_voice_clip, phrases, read_pcm
from cuestudio_sdk.media import SubtitleCue, write_srt_file
from cuestudio_sdk.pronunciation import resolve_spoken_text
from cuestudio_sdk.providers import (
    clear_mlx_cache,
    default_speaker_for_provider,
    synthesize_custom_voice_lines,
    synthesize_edge_tts_lines,
    synthesize_external_backend_lines,
    synthesize_volc_tts_lines,
)
from cuestudio_sdk.sfx import SUPPORTED_SFX, mix_audio_track, write_pcm16_wav_multi


def synthesize_storyboard_audio(
    spec_path: Path | str,
    out_dir: Path | str,
    *,
    provider: str | None = None,
    speaker: str | None = None,
    cache_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run full Audio-First voiceover pipeline from a schema-free storyboard JSON."""
    s_path = Path(spec_path).expanduser().resolve()
    spec = json.loads(s_path.read_text(encoding="utf-8"))
    raw_lines = spec.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise ValueError("Storyboard spec must contain a non-empty 'lines' array.")

    target_dir = Path(out_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    eff_cache = Path(cache_dir).expanduser().resolve() if cache_dir else (target_dir / ".tts_cache")

    fps = int(spec.get("fps") or 30)
    lang = "en" if str(spec.get("language") or "zh").strip().lower() == "en" else "zh"
    eff_provider = str(provider or spec.get("tts_provider") or "edge").strip().lower()
    eff_speaker = str(speaker or spec.get("speaker") or "").strip() or default_speaker_for_provider(
        eff_provider, language=lang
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
        spoken, _ = resolve_spoken_text(text, ln.get("spoken"), pron_map, language=lang)
        spoken_texts.append(spoken)
        tts_inputs.append((spoken, str(ln.get("direction") or "")))

    print(f"[1/3] Synthesizing {len(tts_inputs)} lines via {eff_provider} ({eff_speaker})...", flush=True)
    if eff_provider == "volc":
        wav_paths = synthesize_volc_tts_lines(
            tts_inputs, eff_speaker, cache_dir=eff_cache, speech_rate=speech_rate, tts_context=tts_context
        )
    elif eff_provider == "mlx":
        wav_paths = synthesize_custom_voice_lines(
            tts_inputs, eff_speaker, cache_dir=eff_cache, language=lang
        )
    elif eff_provider == "edge":
        wav_paths = synthesize_edge_tts_lines(
            tts_inputs, eff_speaker, cache_dir=eff_cache, speech_rate=speech_rate, language=lang
        )
    else:
        wav_paths = synthesize_external_backend_lines(
            tts_inputs, eff_speaker, cache_dir=eff_cache, provider=eff_provider, speech_rate=speech_rate, language=lang
        )

    print("[2/3] Running forced word alignment and cue resolution...", flush=True)
    rate, _ = read_pcm(wav_paths[0])
    aligner_language = "English" if lang == "en" else "Chinese"
    _, _, base_aligner_key = resolve_aligner_spec()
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
                samples = resample_poly(samples, rate // factor, sr // factor).astype(np.float32, copy=False)
            samples = level_voice_clip(samples)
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
                cached = load_cached_alignment(wav_path, spoken_text, aligner_key)
                if cached is not None:
                    aligned_items = cached
                else:
                    if not aligner_loaded:
                        aligner = load_forced_aligner()
                        aligner_loaded = True
                    if aligner is not None:
                        try:
                            res = aligner.generate(str(wav_path), text=spoken_text, language=aligner_language)
                            aligned_items = [
                                (item.text, float(item.start_time), float(item.end_time))
                                for item in res.items
                            ]
                            save_cached_alignment(wav_path, spoken_text, aligner_key, aligned_items)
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
                    cue_match, spoken_text, offsets, spans, dur_sec, min_search_char=search_char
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
                next_rel = caption_timings[c_idx + 1][0] if c_idx + 1 < len(caption_timings) else dur_sec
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

    master_wav = target_dir / "master_audio.wav"
    write_pcm16_wav_multi(master_wav, mixed, rate)
    srt_path = target_dir / "captions.srt"
    write_srt_file(srt_cues, srt_path)

    timeline = {
        "title": str(spec.get("title") or "Untitled"),
        "language": lang,
        "fps": fps,
        "total_frames": total_frames,
        "duration_sec": round(total_frames / fps, 4),
        "sample_rate": rate,
        "tts_provider": eff_provider,
        "speaker": eff_speaker,
        "cues_sec": all_cues_sec,
        "cues_frame": all_cues_frame,
        "lines": lines_out,
        "voice_rms": voice_rms,
        "voice_viseme": voice_viseme,
    }
    timeline_path = target_dir / "timeline.json"
    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "duration_sec": timeline["duration_sec"],
        "total_frames": total_frames,
        "lines": len(lines_out),
        "master_audio": str(master_wav),
        "captions_srt": str(srt_path),
        "timeline_json": str(timeline_path),
    }
