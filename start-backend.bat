@echo off
cd /d D:\Projects\mission-control\backend
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8016 > D:\Projects\mission-control\backend-dev.log 2>&1
