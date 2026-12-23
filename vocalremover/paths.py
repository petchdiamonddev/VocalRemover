"""ตำแหน่งไฟล์ เครื่องมือภายนอก และการตั้งค่า"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
WEB_DIR = BUNDLE / "vocalremover" / "web"
DATA_DIR = Path(os.environ.get("VOCALREMOVER_DATA")
                or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "VocalRemover")


def _downloads() -> Path:
    """โฟลเดอร์ดาวน์โหลดจริงของผู้ใช้ (อาจถูกย้ายไปไดรฟ์อื่น)

    ไม่ใช้ Music เพราะ Controlled Folder Access ของ Windows Defender บล็อกโฟลเดอร์นั้น
    """
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            path = Path(os.path.expandvars(
                winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")[0]))
            if path.is_absolute():
                return path
    except (ImportError, OSError):
        pass
    return Path.home() / "Downloads"


DEFAULT_OUTPUT = _downloads() / "VocalRemover"

DEFAULTS = {"output": str(DEFAULT_OUTPUT), "format": "wav", "quality": "balanced", "device": "auto"}
CHOICES = {"format": {"wav", "mp3", "flac"}, "quality": {"fast", "balanced", "best"},
           "device": {"auto", "gpu", "cpu"}}

_lock = threading.RLock()


class UserError(Exception):
    """ข้อผิดพลาดที่มีข้อความพร้อมแสดงให้ผู้ใช้อ่าน"""

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


class Cancelled(Exception):
    pass


def read_json(name: str, fallback):
    try:
        value = json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
        return value if isinstance(value, type(fallback)) else fallback
    except (OSError, ValueError):
        return fallback


def write_json(name: str, value) -> None:
    with _lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = DATA_DIR / (name + ".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, DATA_DIR / name)


def load_settings() -> dict:
    return {**DEFAULTS, **clean_settings(read_json("settings.json", {}))}


def clean_settings(raw: dict) -> dict:
    """เก็บเฉพาะค่าที่รู้จัก ค่าที่ผิดถูกตัดทิ้งแทนที่จะทำให้โปรแกรมพัง"""
    out = {k: raw[k] for k, allowed in CHOICES.items()
           if isinstance(raw.get(k), str) and raw[k] in allowed}
    if isinstance(raw.get("output"), str) and Path(raw["output"]).is_absolute():
        out["output"] = raw["output"]
    return out


def save_settings(changes: dict) -> dict:
    with _lock:
        settings = {**load_settings(), **clean_settings(changes)}
        write_json("settings.json", settings)
        return settings


def find_tool(name: str) -> str | None:
    """หาเครื่องมือจากชุดที่มากับโปรแกรมก่อน แล้วค่อยหาใน PATH"""
    bundled = BUNDLE / "tools" / f"{name}.exe"
    if bundled.is_file():
        return str(bundled)
    scripts = Path(sys.executable).parent / f"{name}.exe"
    if not FROZEN and scripts.is_file():
        return str(scripts)
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    return shutil.which(name)


def ffmpeg() -> str:
    path = find_tool("ffmpeg")
    if not path:
        raise UserError("ไม่พบ ffmpeg กรุณาเปิดโปรแกรมผ่าน VocalRemover.bat เพื่อติดตั้งให้ครบ", "ffmpeg")
    return path


def safe_name(name: str) -> str:
    """แปลงชื่อเพลงให้ใช้เป็นชื่อโฟลเดอร์ Windows ได้"""
    clean = re.sub(r'[\\/*?:"<>|\x00-\x1f]', "", name)
    clean = re.sub(r"\s+", " ", clean)[:100].strip(" .")
    if re.fullmatch(r"(CON|PRN|AUX|NUL|COM\d|LPT\d)", clean.split(".")[0].strip(), re.I):
        clean = "Track_" + clean
    return clean or "Track"


def check_writable(folder: Path) -> None:
    """ลองเขียนจริง เพราะ Windows อาจบล็อกโฟลเดอร์ที่ดูเหมือนใช้ได้"""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".vocalremover-{os.getpid()}.tmp"
        probe.write_bytes(b"x")
        probe.unlink()
    except OSError as exc:
        raise UserError(f"Windows ไม่ให้โปรแกรมบันทึกใน {folder} เลือกโฟลเดอร์อื่น เช่น ในดาวน์โหลด "
                        "(โฟลเดอร์ Music, Documents และ Desktop มักถูกระบบป้องกันของ Windows บล็อก)", "folder") from exc


def unique_dir(root: Path, name: str) -> Path:
    """สร้างโฟลเดอร์ใหม่เสมอ เพื่อไม่ให้เขียนทับผลลัพธ์เดิม"""
    base = safe_name(name)
    root.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        path = root / (base if n == 1 else f"{base} ({n})")
        try:
            path.mkdir()
            return path
        except FileExistsError:
            continue
    raise UserError("มีโฟลเดอร์ชื่อเพลงนี้มากเกินไป กรุณาเลือกที่บันทึกใหม่")
