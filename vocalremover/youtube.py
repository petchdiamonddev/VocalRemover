"""ดาวน์โหลดเสียงจาก YouTube ให้ทนต่อ 403 และการเปลี่ยนระบบของ YouTube"""
from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import io
import json
import re
import shutil
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .paths import DATA_DIR, Cancelled, UserError, ffmpeg, find_tool

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
UPDATES = DATA_DIR / "ytdlp"
_lock = threading.Lock()

# แต่ละรอบขอลิงก์ใหม่ทั้งหมด เพราะลิงก์ที่ได้ 403 แล้วใช้ซ้ำไม่ได้
ATTEMPTS = ("bestaudio/best", "bestaudio/best", "bestaudio[ext=m4a]/bestaudio/best",
            "bestaudio[protocol^=m3u8]/best[protocol^=m3u8]/bestaudio/best")


def video_url(text: str) -> str:
    """รับลิงก์ YouTube ทุกรูปแบบ แล้วคืนลิงก์มาตรฐานที่มีแค่รหัสวิดีโอ"""
    text = text.strip().strip("\"'<>")
    if "://" not in text:
        text = "https://" + text
    video = ""
    try:
        parsed = urlparse(text)
        host, parts = (parsed.hostname or "").lower(), parsed.path.strip("/").split("/")
        if parsed.scheme in ("http", "https"):
            if host in ("youtu.be", "www.youtu.be"):
                video = parts[0]
            elif host in HOSTS:
                if parts[0] in ("shorts", "live", "embed") and len(parts) > 1:
                    video = parts[1]
                else:
                    video = parse_qs(parsed.query).get("v", [""])[0]
    except ValueError:
        pass
    if not re.fullmatch(r"[\w-]{11}", video, re.A):
        raise UserError("ลิงก์นี้ไม่ใช่วิดีโอ YouTube คัดลอกลิงก์จากหน้าเพลงแล้ววางใหม่", "url")
    return f"https://www.youtube.com/watch?v={video}"


# ---------- yt-dlp รุ่นที่อัปเดตจากในโปรแกรม ----------
def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def _bundled_version() -> str:
    try:
        return importlib.metadata.version("yt-dlp")
    except importlib.metadata.PackageNotFoundError:
        return "0"


def _load():
    """ใช้รุ่นที่ใหม่กว่าระหว่างรุ่นที่มากับโปรแกรมกับรุ่นที่ผู้ใช้กดอัปเดต"""
    if "yt_dlp" not in sys.modules:
        updated = [p for p in UPDATES.glob("*") if (p / "yt_dlp").is_dir()] if UPDATES.is_dir() else []
        newest = max(updated, key=lambda p: _version(p.name), default=None)
        if newest and _version(newest.name) > _version(_bundled_version()) and str(newest) not in sys.path:
            sys.path.insert(0, str(newest))
    try:
        return importlib.import_module("yt_dlp")
    except ImportError as exc:
        raise UserError("ไม่พบตัวดาวน์โหลด กรุณาเปิดโปรแกรมผ่าน VocalRemover.bat เพื่อติดตั้งให้ครบ", "ytdlp") from exc


def _wheel(package: str, version: str = "") -> tuple[str, bytes, list[str]]:
    url = f"https://pypi.org/pypi/{package}/{version + '/' if version else ''}json"
    with urllib.request.urlopen(url, timeout=20) as response:
        meta = json.load(response)
    file = next(u for u in meta["urls"] if u["filename"].endswith("-none-any.whl"))
    with urllib.request.urlopen(file["url"], timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != file["digests"]["sha256"]:
        raise UserError("ไฟล์อัปเดตไม่สมบูรณ์ กรุณาลองใหม่", "update")
    return meta["info"]["version"], data, meta["info"].get("requires_dist") or []


def update() -> str:
    """ดึง yt-dlp รุ่นล่าสุดจาก PyPI แล้วใช้ได้ทันทีโดยไม่ต้องเปิดโปรแกรมใหม่"""
    with _lock:
        try:
            version, core, requires = _wheel("yt-dlp")
            target = UPDATES / version
            if _version(version) > _version(_bundled_version()) and not target.exists():
                pin = next((m[1] for r in requires if (m := re.match(r"yt-dlp-ejs==([\d.]+)", r))), "")
                partial = UPDATES / "partial"
                shutil.rmtree(partial, ignore_errors=True)
                for data in (core, _wheel("yt-dlp-ejs", pin)[1]):
                    zipfile.ZipFile(io.BytesIO(data)).extractall(partial)
                partial.rename(target)
        except (OSError, ValueError, KeyError, StopIteration, zipfile.BadZipFile) as exc:
            raise UserError("อัปเดตตัวดาวน์โหลดไม่สำเร็จ ตรวจอินเทอร์เน็ตแล้วลองใหม่", "update") from exc
        for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
            del sys.modules[name]
        sys.path[:] = [p for p in sys.path if not p.startswith(str(UPDATES))]
        importlib.invalidate_caches()
        return _load().version.__version__


# ---------- ดาวน์โหลด ----------
def explain(message: str) -> UserError:
    """แปลข้อความของ yt-dlp เป็นสาเหตุและวิธีแก้"""
    low = message.lower()
    rules = (
        (("private video",), "วิดีโอนี้ตั้งเป็นส่วนตัว จึงดาวน์โหลดไม่ได้", "private"),
        (("confirm your age", "age-restricted"), "วิดีโอนี้จำกัดอายุ จึงดาวน์โหลดไม่ได้ ลองใช้ไฟล์จากเครื่องแทน", "age"),
        (("not a bot",), "YouTube จำกัดการเข้าถึงจากอินเทอร์เน็ตนี้ชั่วคราว รอสักพักแล้วลองใหม่ หรือใช้ไฟล์จากเครื่อง", "blocked"),
        (("in your country", "geo restrict"), "วิดีโอนี้เปิดไม่ได้ในประเทศของคุณ", "region"),
        (("members-only", "join this channel"), "วิดีโอนี้ดูได้เฉพาะสมาชิกช่อง", "members"),
        (("live event", "premieres in"), "วิดีโอนี้ยังไม่เริ่มฉาย", "live"),
        (("video unavailable", "has been removed", "not available"), "วิดีโอนี้ถูกลบหรือไม่มีให้ดูแล้ว", "gone"),
        (("getaddrinfo", "timed out", "failed to resolve", "connection"),
         "เชื่อมต่อ YouTube ไม่ได้ ตรวจอินเทอร์เน็ตแล้วลองใหม่", "network"),
        (("no space left",), "พื้นที่ในดิสก์ไม่พอ", "write"),
        (("403",), "YouTube ปฏิเสธการดาวน์โหลดหลายครั้ง (403) กดอัปเดตตัวดาวน์โหลดแล้วลองใหม่ หรือใช้ไฟล์จากเครื่อง", "403"),
    )
    for needles, text, code in rules:
        if any(n in low for n in needles):
            return UserError(text, code)
    return UserError("ดาวน์โหลดจาก YouTube ไม่สำเร็จ กดอัปเดตตัวดาวน์โหลดแล้วลองใหม่", "ytdlp")


FINAL = {"private", "age", "region", "members", "live", "gone", "write"}    # ลองซ้ำไปก็ไม่ช่วย


def download(url: str, work: Path, progress=lambda fraction: None, cancelled=lambda: False,
             on_title=lambda title: None, wait=time.sleep) -> tuple[Path, str]:
    with _lock:
        yt_dlp = _load()

        def hook(data):
            if cancelled():
                raise yt_dlp.utils.DownloadCancelled
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            if data.get("status") == "downloading" and total:
                progress(min(data.get("downloaded_bytes", 0) / total, 1.0))

        def reject_live(info, *, incomplete=False):
            if info.get("title"):
                on_title(info["title"])
            return "live event" if info.get("is_live") else None

        runtimes = {name: {"path": path} for name in ("deno", "node") if (path := find_tool(name))}
        error = explain("")
        for number, wanted in enumerate(ATTEMPTS):
            for leftover in work.glob("source.*"):
                leftover.unlink()
            if cancelled():
                raise Cancelled
            options = {"format": wanted, "outtmpl": str(work / "source.%(ext)s"), "noplaylist": True,
                       "quiet": True, "no_warnings": True, "noprogress": True, "color": "never",
                       "progress_hooks": [hook], "match_filter": reject_live, "ffmpeg_location": ffmpeg(),
                       "js_runtimes": runtimes, "socket_timeout": 20, "retries": 3, "fragment_retries": 5,
                       "logger": _Silent()}
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(url, download=True) or {}
                files = [p for p in work.glob("source.*") if p.suffix not in (".part", ".ytdl")]
                if files and files[0].stat().st_size:
                    return files[0], info.get("title") or "Track"
                error = explain("live event" if info.get("is_live") else "")
            except (yt_dlp.utils.YoutubeDLError, OSError) as exc:
                if cancelled():
                    raise Cancelled from exc
                error = explain(str(exc))
            if error.code in FINAL:
                break
            if number + 1 < len(ATTEMPTS):
                wait(1 + number * 2)
        raise error


class _Silent:
    def debug(self, message): pass
    info = warning = error = debug
