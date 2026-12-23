@echo off
rem Builds dist\desktop (installer, zip, win-unpacked). Needs the .venv from VocalRemover.bat and Node.js 22.12+
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist %PY% (echo Run VocalRemover.bat once first. & goto :err)
%PY% -m pip install -q pyinstaller || goto :err
%PY% scripts\prepare_bundle.py || goto :err
%PY% -m PyInstaller VocalRemover.spec --noconfirm --clean || goto :err
dist\engine\VocalRemoverEngine.exe --self-test || goto :err
cd desktop
call npm ci || goto :err
call npm run dist || goto :err
call npm test || goto :err
echo Done: dist\desktop
pause & exit /b 0
:err
echo Build failed. See the messages above.
pause & exit /b 1
