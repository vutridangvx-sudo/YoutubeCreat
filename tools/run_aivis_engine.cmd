@echo off
REM Start the local AivisSpeech Engine (VOICEVOX-compatible API) for tts_engine "aivis".
REM Installed from https://github.com/Aivis-Project/AivisSpeech-Engine/releases (1.3.1, Windows x64, CPU).
REM Models live in %APPDATA%\AivisSpeech-Engine\Models. Add --use_gpu if a CUDA/DirectML GPU is available.
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "AIVIS_DIR=D:\tools\AivisSpeech-Engine\Windows-x64"
if not exist "%AIVIS_DIR%\run.exe" (
  echo AivisSpeech Engine not found at %AIVIS_DIR%
  exit /b 1
)
"%AIVIS_DIR%\run.exe" --host 127.0.0.1 --port 10101 %*
