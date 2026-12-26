@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Chua co Python. Cai bang lenh: winget install Python.Python.3.13 & pause & exit /b 1)
if not exist .venv python -m venv .venv
echo Dang cap nhat thu vien...
.venv\Scripts\python -m pip install -q -U --disable-pip-version-check -r requirements.txt
.venv\Scripts\python app.py %*
pause
