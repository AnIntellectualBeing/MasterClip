@echo off
cd /d "%~dp0"
python -m venv .venv
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto error
echo Checking FFmpeg (downloads once, about 100 MB, if this PC doesn't have it)...
".venv\Scripts\python.exe" -c "import sys; from clipstudio.media import ensure_ffmpeg; sys.exit(0 if ensure_ffmpeg() else 1)"
if errorlevel 1 (
  echo Could not get FFmpeg. Check your internet and run Setup.cmd again,
  echo or install it yourself: winget install Gyan.FFmpeg
  goto error
)
echo Setup finished. Run Start-ClipStudio.cmd
pause
exit /b 0
:error
echo Setup failed. Check the error above. Python 3.11 or newer is recommended.
pause
exit /b 1
