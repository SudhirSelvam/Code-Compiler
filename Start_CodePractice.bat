@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto setup_failed
)

call ".venv\Scripts\activate.bat"
python -m pip install -r requirements.txt
if errorlevel 1 goto setup_failed

python desktop_app.py
goto end

:setup_failed
echo Setup did not finish. Check that Python is installed and try again.
pause

:end
endlocal
