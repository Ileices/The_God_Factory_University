@echo off
REM ─────────────────────────────────────────────────────────────────────────────
REM  post_discussions.bat
REM  Commits the cross-repo synergy work and posts GitHub Issues.
REM  Run this from the repo root after reviewing the changes.
REM ─────────────────────────────────────────────────────────────────────────────

echo.
echo === Step 1: Staging changes ===
git add docs\discussion_video_editor_repo.md
git add docs\discussion_university_repo.md
git add core\clip_manager_headless.py
git add core\scene_detector_adapter.py
git add core\proxy_manager_adapter.py
git add media\ffmpeg_export_engine.py
git add media\caption_exporter.py
git add media\hw_detect.py
git add media\audio_engine.py
git add ui\progress_ux.py
git add llm\video_editing_agent.py
git add pages\04_Timeline_Editor.py
git add pages\05_Batch_Render.py
git status --short

echo.
echo === Step 2: Committing ===
git commit -m "feat: Video Editor synergy — FFmpeg pipeline, undo/redo, scene detection, captions

Ports 8 backend components from Ileices/The_God_Factory_Video_Editor:

NEW FILES:
  core/clip_manager_headless.py    — snapshot undo/redo (50 steps), split/merge
  core/scene_detector_adapter.py   — PySceneDetect lecture scene detection
  core/proxy_manager_adapter.py    — FFmpeg 480p proxy with MD5 cache
  media/ffmpeg_export_engine.py    — FFmpeg batch export (50-100x faster)
  media/caption_exporter.py        — WebVTT/SRT from edge-TTS word boundaries
  media/hw_detect.py               — NVENC/VAAPI/libx264 GPU encoder detection
  ui/progress_ux.py                — ETA tracker with rotating tips
  llm/video_editing_agent.py       — Professor AI scene analysis

MODIFIED:
  pages/04_Timeline_Editor.py      — undo/redo, auto scene detect, AI analysis
  pages/05_Batch_Render.py         — ETA display with rotating tips
  media/audio_engine.py            — synth_tts_with_timing() for caption export

DOCS:
  docs/discussion_video_editor_repo.md  — GitHub Issue for GFVE repo
  docs/discussion_university_repo.md    — GitHub Issue for University repo

Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>"

echo.
echo === Step 3: Pushing branch ===
git push

echo.
echo === Step 4: Posting GitHub Issues (requires gh CLI) ===
where gh >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo gh CLI not found. Post issues manually using the content in docs\
    echo   - docs\discussion_video_editor_repo.md  → Ileices/The_God_Factory_Video_Editor
    echo   - docs\discussion_university_repo.md    → SSohumShah/The_God_Factory_University
    goto :done
)

echo Posting to Ileices/The_God_Factory_Video_Editor...
gh issue create ^
  --repo Ileices/The_God_Factory_Video_Editor ^
  --title "🎓 Synergy Opportunity: University Integration — Backend Components as AI-Driven Video Pipeline" ^
  --body-file docs\discussion_video_editor_repo.md

echo.
echo Posting to SSohumShah/The_God_Factory_University...
gh issue create ^
  --repo SSohumShah/The_God_Factory_University ^
  --title "🎬 Implementation Plan: Video Editor Engine Integration for Lecture Pipeline" ^
  --body-file docs\discussion_university_repo.md

:done
echo.
echo Done! Check the output above for issue URLs.
pause
