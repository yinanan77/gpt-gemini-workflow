#!/usr/bin/env python3
"""Dual-track video preprocessor for ChatGPT + Gemini division of labor.

Route 2 (Preferred):
  - Compress any large video into a lightweight MP4 with full audio preserved for Gemini.
  - Extract evenly-spaced JPEG keyframes for fast, low-token GPT inspection.
Supports up to 3 parallel forwarding threads.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, Sequence

MAX_PARALLEL_THREADS = 3


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_ffmpeg() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError(
            "ffmpeg/ffprobe not found. Fall back to Route 1 (GPT direct + Skill)."
        )


def probe_video(src: Path) -> Dict[str, Any]:
    ensure_ffmpeg()
    src = Path(src)
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration,size:stream=width,height,codec_type",
            "-of", "json", str(src),
        ],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {
        "path": str(src),
        "bytes": src.stat().st_size,
        "duration_sec": round(float(fmt.get("duration") or 0.0), 2),
        "width": int(v_stream.get("width") or 0),
        "height": int(v_stream.get("height") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def compress_for_gemini(
    src: Path, dst: Path, *, max_height: int = 720, fps: int = 2, crf: int = 30, audio_bitrate: str = "64k"
) -> Dict[str, Any]:
    ensure_ffmpeg()
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    orig_bytes = src.stat().st_size
    vf = f"fps={max(1, int(fps))},scale=-2:'min({int(max_height)},ih)'"
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(int(crf)), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", audio_bitrate, "-ac", "1", "-movflags", "+faststart",
            str(dst),
        ],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0 or not dst.is_file():
        raise RuntimeError(f"ffmpeg compress failed: {proc.stderr.strip()}")
    out_bytes = dst.stat().st_size
    return {
        "path": str(dst), "bytes": out_bytes, "original_bytes": orig_bytes,
        "ratio": round(out_bytes / orig_bytes, 4) if orig_bytes else 1.0,
        "sha256": _sha256_file(dst),
    }


def extract_keyframes_for_gpt(
    src: Path, out_dir: Path, *, max_frames: int = 8, max_width: int = 640, quality: int = 6
) -> Dict[str, Any]:
    ensure_ffmpeg()
    src, out_dir = Path(src), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    duration = max(probe_video(src)["duration_sec"], 0.1)
    n_frames = max(1, int(max_frames))
    vf = f"fps={n_frames / duration:.6f},scale='min({int(max_width)},iw)':-2"
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-vf", vf, "-frames:v", str(n_frames), "-q:v", str(int(quality)),
            str(out_dir / "frame_%03d.jpg"),
        ],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg keyframe extract failed: {proc.stderr.strip()}")
    frames = sorted(out_dir.glob("frame_*.jpg"))
    return {
        "dir": str(out_dir), "count": len(frames),
        "total_bytes": sum(f.stat().st_size for f in frames),
        "frames": [str(f) for f in frames],
    }


def prepare_video_dual_track(
    src: Path, out_dir: Path, *, max_frames: int = 8, max_height: int = 720, fps: int = 2, crf: int = 30
) -> Dict[str, Any]:
    src, out_dir = Path(src), Path(out_dir)
    info = probe_video(src)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_gemini = pool.submit(compress_for_gemini, src, out_dir / f"{src.stem}.gemini.mp4", max_height=max_height, fps=fps, crf=crf)
        f_gpt = pool.submit(extract_keyframes_for_gpt, src, out_dir / f"{src.stem}_gpt_frames", max_frames=max_frames)
        return {
            "route": "route_2_compress_and_keyframe",
            "source": info, "gemini_video": f_gemini.result(), "gpt_keyframes": f_gpt.result(),
        }


def prepare_batch_parallel(
    sources: Sequence[Path], out_dir: Path, *, workers: int = MAX_PARALLEL_THREADS,
    max_frames: int = 8, max_height: int = 720, fps: int = 2, crf: int = 30,
) -> Dict[str, Any]:
    bounded = max(1, min(int(workers), MAX_PARALLEL_THREADS))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=bounded) as pool:
        futures = [
            pool.submit(prepare_video_dual_track, Path(s), out_dir / f"lane-{i + 1}",
                        max_frames=max_frames, max_height=max_height, fps=fps, crf=crf)
            for i, s in enumerate(sources)
        ]
        return {"workers": bounded, "lanes": [f.result() for f in futures]}
