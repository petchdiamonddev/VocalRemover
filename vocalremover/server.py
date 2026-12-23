"""เซิร์ฟเวอร์ในเครื่องสำหรับหน้าจอโปรแกรม เปิดรับเฉพาะ 127.0.0.1 และต้องมีโทเคนทุกคำขอ"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, engine, youtube
from .jobs import UPLOADS, Queue
from .paths import WEB_DIR, UserError, check_writable, load_settings, safe_name, save_settings

MAX_JSON = 64 * 1024
MAX_UPLOAD = 4 * 1024 ** 3
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".ttf": "font/ttf", ".svg": "image/svg+xml"}


def tk_pick_folder(initial: str) -> str:
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askdirectory(parent=root, initialdir=initial) or ""
    finally:
        root.destroy()


class App(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0):
        super().__init__(("127.0.0.1", port), Handler)
        self.token = secrets.token_urlsafe(24)
        self.queue = Queue()
        self.last_seen = time.monotonic()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/{self.token}/"


class Handler(BaseHTTPRequestHandler):
    server: App
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._handle(self._get)

    def do_POST(self):
        self._handle(self._post)

    def _handle(self, action):
        self.server.last_seen = time.monotonic()
        parsed = urlparse(self.path)
        _, token, *rest = (parsed.path + "/").split("/", 2)
        # ตรวจ Host ด้วย เพื่อกันเว็บอื่นชี้โดเมนมาที่เครื่องนี้
        if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                or not secrets.compare_digest(token.encode(), self.server.token.encode())):
            self.close_connection = True
            return self._send(403, b"", "text/plain")
        try:
            action(unquote(rest[0]).strip("/") if rest else "",
                   {k: v[0] for k, v in parse_qs(parsed.query).items()})
        except UserError as exc:
            self._json({"error": str(exc), "code": exc.code}, 400)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            logging.exception("request failed: %s", self.command)
            self.close_connection = True
            self._json({"error": "โปรแกรมทำคำสั่งนี้ไม่สำเร็จ ลองใหม่อีกครั้ง", "code": "crash"}, 500)

    def _send(self, status: int, body: bytes, kind: str):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value, status: int = 200):
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _length(self, limit: int) -> int:
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > limit:
            self.close_connection = True
            raise UserError("ไฟล์ใหญ่เกินไป (สูงสุด 4 GB)", "size")
        return int(length)

    def _body(self) -> dict:
        try:
            value = json.loads(self.rfile.read(self._length(MAX_JSON)) or b"{}")
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise UserError("คำสั่งไม่ถูกต้อง")
        return value

    # ---------- อ่าน ----------
    def _get(self, path: str, query: dict):
        queue = self.server.queue
        if path == "api/state":
            return self._json({"version": __version__, "settings": load_settings(), "jobs": queue.public()})
        if path == "api/peaks":
            return self._json(queue.get(query.get("id", "")).get("peaks", {}))
        if path == "api/preview":
            job = queue.get(query.get("id", ""))
            if job["status"] != "done":
                raise UserError("งานนี้ยังไม่เสร็จ")
            stems = [Path(job["folder"]) / f"{s}.{job['format']}" for s in ("vocals", "instrumental")]
            if not all(s.is_file() for s in stems):
                raise UserError("ไม่พบไฟล์เสียง อาจถูกย้ายหรือลบไปแล้ว", "missing")
            try:
                start = min(max(float(query.get("start", 0)), 0), 1e6)
            except ValueError:
                start = 0
            return self._send(200, engine.preview(*stems, start, 10), "application/octet-stream")
        file = (WEB_DIR / (path or "index.html")).resolve()
        if not file.is_relative_to(WEB_DIR.resolve()) or not file.is_file():
            return self._send(404, b"", "text/plain")
        kind = TYPES.get(file.suffix) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self._send(200, file.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

    # ---------- สั่งงาน ----------
    def _post(self, path: str, query: dict):
        queue = self.server.queue
        if path == "api/upload":
            return self._json({"id": self._upload(query.get("name", ""))})
        body = self._body()
        job_id = str(body.get("id", ""))
        if path == "api/jobs":
            url = youtube.video_url(str(body.get("url", "")))
            return self._json({"id": queue.add(url, "กำลังอ่านชื่อเพลง")})
        if path == "api/settings":
            if isinstance(body.get("output"), str):
                body["output"] = str(Path(body["output"]))
                if not Path(body["output"]).is_absolute():
                    raise UserError("เลือกโฟลเดอร์ใหม่อีกครั้ง", "folder")
                check_writable(Path(body["output"]))
            return self._json(save_settings(body))
        if path == "api/folder":
            return self._json({"output": tk_pick_folder(load_settings()["output"])})
        if path in ("api/cancel", "api/retry", "api/remove"):
            getattr(queue, path[4:])(job_id)
            return self._json({})
        if path == "api/open":
            folder = Path(queue.get(job_id).get("folder", ""))
            if not folder.is_absolute() or not folder.is_dir():
                raise UserError("ไม่พบโฟลเดอร์ อาจถูกย้ายหรือลบไปแล้ว", "missing")
            os.startfile(folder)
            return self._json({})
        if path == "api/update":
            return self._json({"version": youtube.update()})
        self._send(404, b"", "text/plain")

    def _upload(self, name: str) -> str:
        length = self._length(MAX_UPLOAD)
        name = Path(name.replace("\\", "/")).name
        title, suffix = safe_name(Path(name).stem), safe_name(Path(name).suffix.lower().lstrip("."))[:8]
        folder = UPLOADS / uuid.uuid4().hex
        target = folder / f"source.{suffix}"
        try:
            folder.mkdir(parents=True)
            with target.open("wb") as out:
                left = length
                while left:
                    block = self.rfile.read(min(left, 1 << 20))
                    if not block:
                        raise ConnectionError
                    out.write(block)
                    left -= len(block)
            engine.probe_duration(target)
            return self.server.queue.add(target, title)
        except BaseException as exc:
            engine_error = isinstance(exc, UserError)
            if not engine_error:
                self.close_connection = True
            target.unlink(missing_ok=True)
            if folder.is_dir():
                folder.rmdir()
            if isinstance(exc, OSError) and not isinstance(exc, (ConnectionError, TimeoutError)):
                raise UserError("รับไฟล์ไม่สำเร็จ ตรวจพื้นที่ว่างในดิสก์", "write") from exc
            raise
