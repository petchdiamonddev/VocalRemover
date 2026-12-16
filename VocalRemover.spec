# -*- mode: python ; coding: utf-8 -*-
import os
APP_NAME = "VocalRemover"
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = [], [], []
for pkg in ["demucs", "torch", "julius", "lameenc", "openunmix", "yt_dlp", "yt_dlp_ejs"]:
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception as e:
        print("skip", pkg, e)

if os.path.isdir("tools"):  datas.append(("tools", "tools"))     # ffmpeg.exe, ffprobe.exe
if os.path.isdir("models"): datas.append(("models", "models"))   # โมเดล htdemucs

a = Analysis(["app.py"], datas=datas, binaries=binaries, hiddenimports=hiddenimports,
             excludes=["matplotlib", "pytest", "IPython"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=APP_NAME,
          console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=APP_NAME)
