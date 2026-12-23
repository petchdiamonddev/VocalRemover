@echo off
rem Builds dist\VocalRemover\VocalRemover.exe using the .venv created by VocalRemover.bat
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist %PY% (echo Run VocalRemover.bat once first. & goto :err)
%PY% -m pip install -q pyinstaller || goto :err
%PY% scripts\prepare_bundle.py || goto :err
%PY% -m PyInstaller VocalRemover.spec --noconfirm --clean || goto :err
start "" /wait dist\VocalRemover\VocalRemover.exe --self-test || goto :err
echo Done: dist\VocalRemover\VocalRemover.exe
pause & exit /b 0
:err
echo Build failed. See the messages above and %LOCALAPPDATA%\VocalRemover\app.log
pause & exit /b 1
