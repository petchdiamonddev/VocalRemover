@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist %PY% set PY=python

echo [1/4] ติดตั้ง PyInstaller...
%PY% -m pip install pyinstaller -q || goto :err

echo [2/4] เตรียม ffmpeg...
if not exist tools mkdir tools
if not exist tools\ffmpeg.exe for /f "delims=" %%p in ('where ffmpeg 2^>nul') do copy /y "%%p" tools\ >nul
if not exist tools\ffprobe.exe for /f "delims=" %%p in ('where ffprobe 2^>nul') do copy /y "%%p" tools\ >nul
if not exist tools\deno.exe for /f "delims=" %%p in ('where deno 2^>nul') do copy /y "%%p" tools\ >nul
if not exist tools\ffmpeg.exe (echo ไม่พบ ffmpeg.exe ใน PATH - วางไฟล์ไว้ที่ tools\ เอง & goto :err)

echo [3/4] เตรียมโมเดล htdemucs...
%PY% -c "from demucs.pretrained import get_model; get_model('htdemucs')" || goto :err
if not exist models\hub\checkpoints mkdir models\hub\checkpoints
copy /y "%USERPROFILE%\.cache\torch\hub\checkpoints\*.th" models\hub\checkpoints\ >nul

echo [4/4] สร้าง exe...
%PY% -m PyInstaller VocalRemover.spec --noconfirm --clean || goto :err

echo.
echo เสร็จแล้ว: dist\VocalRemover\VocalRemover.exe
pause & exit /b 0
:err
echo เกิดข้อผิดพลาด ดูข้อความด้านบน
pause & exit /b 1
