@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "D:\social-video-pipeline"
echo [1/2] Running Studio Config & Agent Pointer Sync Check...
"D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" validate-configs --strict-exit
if errorlevel 1 exit /b 1
echo [2/2] Running Samwise Gardener Audit + Verification Tests...
"D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" garden --run-tests
if errorlevel 1 exit /b 1
echo DONE: Report saved to D:\social-video-pipeline\data\gardener_report_latest.md
