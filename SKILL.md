---
name: gpt-gemini-workflow
description: Use whenever the user says "派给 Gemini" or asks to delegate heavy analysis/video/code tasks to Gemini while saving GPT tokens via dual-route video compression + fast GPT keyframes, installed Skill fallback, and 3 parallel forwarding threads.
---

# GPT -> Gemini Dual-Route & 3-Thread Workflow Skill

When triggered (e.g., user says **“派给 Gemini”**), act as the **Orchestrator** with two routes and up to **3 parallel forwarding threads** (`lane-1`, `lane-2`, `lane-3`):

## Routing Priority
1. **Route 2 (Default / Preferred) — Compress for Gemini + Fast Keyframes for GPT**:
   - Regardless of input video size (e.g., 500MB / 1GB), run `bridge/video_prep.py` to:
     - Compress the video into a lightweight MP4 (720p, low fps, full audio preserved) for **Gemini** to run heavy full-video + audio analysis;
     - Extract a small batch of evenly-spaced JPEG keyframes (`max_frames=8`) for **GPT** to do fast, low-token visual inspection and structure planning.
2. **Route 1 (Fallback / Backup) — GPT Direct Analysis + Installed Skill Delegation**:
   - When `ffmpeg` / compression is unavailable, or when the task is primarily text/code/planning: **GPT** analyzes directly, invokes installed Skills, breaks down the heavy subtasks, and dispatches them to **Gemini**.

## Concurrency (3 Parallel Forwarding Threads)
- Support up to **3 parallel forwarding threads** (`lane-1`, `lane-2`, `lane-3`) concurrently—either processing multiple videos/segments in parallel or splitting a complex job into 3 isolated branches (`gpt-gemini/jobs/<task_id>-lane-{1,2,3}`).
- Never commit directly to `main` or `master`; keep immutable snapshots (`task.json` / `result.json`) per attempt and independently verify before accepting.
