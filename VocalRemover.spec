# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, copy_metadata

datas = [("vocalremover/web", "vocalremover/web"), ("tools", "tools"), ("models", "models"), ("LICENSE", ".")]
datas += copy_metadata("yt-dlp")     # ใช้เทียบรุ่นกับตัวที่อัปเดตจากในโปรแกรม
binaries, hiddenimports = [], []
for package in ("yt_dlp", "yt_dlp_ejs"):
    d, b, h = collect_all(package)
    datas += d; binaries += b; hiddenimports += h

a = Analysis(["vocalremover/__main__.py"], pathex=["."], datas=datas, binaries=binaries,
             hiddenimports=hiddenimports,
             excludes=["torch", "torchaudio", "demucs", "imageio_ffmpeg", "deno", "webview", "pythonnet", "matplotlib", "pytest", "IPython"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="VocalRemoverEngine", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="engine")
