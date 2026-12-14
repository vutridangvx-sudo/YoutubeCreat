@echo off
chcp 65001 >nul
title Publish Hub - Bang Dieu Khien Dang Video Tu Dong (tat ca cac kenh)
echo Dang kiem tra va mo Bang Dieu Khien Publish Hub (http://127.0.0.1:8787)...
powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:8787' -TimeoutSec 2 -UseBasicParsing | Out-Null; Start-Process 'http://127.0.0.1:8787' } catch { Start-Process -FilePath 'D:\social-video-pipeline\.venv\Scripts\python.exe' -ArgumentList 'D:\social-video-pipeline\src\studio_pipeline.py','publish-hub','serve','--open-browser' }"
