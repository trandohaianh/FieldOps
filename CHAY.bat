@echo off
rem ============================================================
rem  FieldOps RAG - chay o may
rem  Bam dup file nay. Mo 2 cua so: API (cong 8000) va Web (cong 3000, hoac 3001 neu 3000 da bi chiem).
rem  Can file .env co GEMINI_API_KEY va SECRET_KEY.
rem  Tuy chon: dat REDIS_URL de gioi han tan suat dung chung giua cac tien trinh.
rem  Tai khoan: xem TAI-KHOAN.md
rem  Ban day du (Airflow, Grafana, Prometheus): docker compose up --build
rem ============================================================
setlocal
cd /d "%~dp0"

rem backend\config.py doc backend\.env roi .env o thu muc goc (goc duoc uu tien); chi can mot trong hai.
if not exist ".env" if not exist "backend\.env" (
  copy ".env.example" ".env" >nul
  echo [!] Da tao .env tu .env.example. Mo .env, dien GEMINI_API_KEY va SECRET_KEY roi chay lai.
  notepad ".env"
  pause & exit /b 1
)

netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul && (
  echo [!] Cong 8000 dang bi chiem. Tat chuong trinh dang dung cong 8000 roi chay lai.
  pause & exit /b 1
)

if not exist "backend\.venv\Scripts\python.exe" (
  echo [1/2] Lan dau: tao backend\.venv va cai thu vien...
  python -m venv backend\.venv || goto :loi
  "backend\.venv\Scripts\python.exe" -m pip install --upgrade pip || goto :loi
  "backend\.venv\Scripts\python.exe" -m pip install -r backend\requirements.txt || goto :loi
)

set WEBPORT=3000
netstat -ano | findstr /r /c:":3000 .*LISTENING" >nul && set WEBPORT=3001

echo [2/2] Khoi dong API va Web, web o cong %WEBPORT%...
start "FieldOps API :8000" cmd /k "cd /d "%~dp0backend" && .venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000"
start "FieldOps Web :%WEBPORT%" cmd /k "cd /d "%~dp0frontend" && (if not exist node_modules npm ci) && npm run dev -- -p %WEBPORT%"

echo Doi web khoi dong...
timeout /t 15 /nobreak >nul
start "" http://localhost:%WEBPORT%
echo Xong. API docs: http://localhost:8000/docs
echo Dung: dong 2 cua so "FieldOps API" va "FieldOps Web".
pause
exit /b 0

:loi
echo [LOI] Buoc tren that bai, xem thong bao phia tren.
pause
exit /b 1
