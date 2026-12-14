@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "D:\social-video-pipeline"
echo [SVP] Dang chay Zero-Touch Smart Autopilot 2 Tang (API + Playwright CDP Fallback)...
"D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" autopilot --json
exit /b %ERRORLEVEL%
