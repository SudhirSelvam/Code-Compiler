@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto build_failed
)

call ".venv\Scripts\activate.bat"
python -m pip install -r requirements.txt
if errorlevel 1 goto build_failed

python -m PyInstaller --noconfirm --clean --onedir --windowed --name CodePracticeStudio --icon "assets\app.ico" --add-data "assets;assets" --add-data "examples;examples" --add-data "runners;runners" desktop_app.py
if errorlevel 1 goto build_failed

if not exist "build\python_runner" mkdir "build\python_runner"
python -m PyInstaller --noconfirm --clean --onefile --console --name python_exec_runner --distpath "dist\CodePracticeStudio" --workpath "build\python_runner" --specpath "build\python_runner" python_exec_runner.py
if errorlevel 1 goto build_failed

echo.
echo Build complete.
echo Copy the entire dist\CodePracticeStudio folder to the offline computer.
echo The app runs without internet. Java and C still need their local JDK/compiler installed.
pause
goto end

:build_failed
echo.
echo Build failed. Check the messages above, then try again.
pause

:end
endlocal
