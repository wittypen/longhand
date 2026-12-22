@echo off
REM Builds dist\Longhand.exe  (run on a Windows PC with Python 3.10+ installed)
python -m pip install -r requirements.txt pyinstaller || exit /b 1
python -m PyInstaller --noconfirm --onefile --name Longhand --icon static/logo.ico ^
  --add-data "static;static" --collect-data imageio_ffmpeg ^
  app.py || exit /b 1
echo.
echo Done: dist\Longhand.exe  - send this single file to your team.
