"""คิวงานและขั้นตอนตั้งแต่ลิงก์หรือไฟล์ ไปจนถึงไฟล์ผลลัพธ์"""
from __future__ import annotations

import logging
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import engine, youtube
from .paths import (DATA_DIR, DEFAULT_OUTPUT, Cancelled, UserError, load_settings, read_json, unique_dir,
                    write_json)

UPLOADS = DATA_DIR / "uploads"
HISTORY_LIMIT = 50
STEMS = ("vocals", "instrumental")
separator = engine.Separator()


def run(source: str | Path, title: str, output: Path, fmt: str, quality: str, device: str,
        report=lambda **changes: None, cancelled=lambda: False, keep_source: bool = False) -> dict:
    """source เป็น str เมื่อเป็นลิงก์ YouTube และเป็น Path เมื่อเป็นไฟล์ในเครื่อง"""
    with tempfile.TemporaryDirectory(prefix="vocalremover_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        share = 0.0
        if isinstance(source, str):
            share = 0.12
            report(stage="download", progress=0.0)
            source, title = youtube.download(
                source, work, lambda f: report(progress=f * share), cancelled, lambda t: report(title=t))
            report(title=title)
        report(stage="model", progress=share)
        model = engine.model_path(lambda done, total: report(model=done / total if total else 0), cancelled)
        report(stage="prepare")
        report(device=separator.prepare(model, device))
        report(stage="separate")
        made = {stem: work / f"{stem}.{fmt}" for stem in STEMS}

        def progress(fraction):
            report(progress=share + (1 - share) * fraction, device=separator.device)

        result = engine.separate(source, work, made, fmt, quality, separator, model, progress, cancelled)
        files = [*made.values()]
        if keep_source:
            files.append(source.rename(work / f"original{source.suffix}") if source.parent == work else source)
        folder = _save(files, output, title)
        moved = "" if folder.is_relative_to(output) else str(output)
        return {**result, "title": title, "folder": str(folder), "format": fmt, "blocked": moved}


def _save(files: list[Path], output: Path, title: str) -> Path:
    """บันทึกในโฟลเดอร์ที่เลือก ถ้า Windows ไม่ยอมให้ใช้โฟลเดอร์ดาวน์โหลดแทน งานที่แยกเสร็จแล้วต้องไม่หาย"""
    for root in dict.fromkeys((output, DEFAULT_OUTPUT)):
        folder = None
        try:
            folder = unique_dir(root, title)
            for path in files:
                shutil.copyfile(path, folder / path.name)
            return folder
        except OSError as exc:
            logging.warning("cannot save to %s: %s", root, exc)
            error = exc
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
    raise UserError("บันทึกไฟล์ไม่ได้ เลือกโฟลเดอร์อื่นหรือตรวจพื้นที่ว่างในดิสก์ แล้วกดลองใหม่", "write") from error


class Queue:
    def __init__(self):
        self.lock = threading.RLock()
        self.wake = threading.Condition(self.lock)
        self.jobs: dict[str, dict] = {}
        shutil.rmtree(UPLOADS, ignore_errors=True)
        for job in read_json("history.json", []):
            if isinstance(job, dict) and job.get("id") and self._files_exist(job):
                self.jobs[job["id"]] = job
        threading.Thread(target=self._work, daemon=True).start()

    def close(self, seconds: float = 8):
        """ยกเลิกงานที่ค้างและรอให้ลบไฟล์ชั่วคราวเสร็จก่อนปิดโปรแกรม"""
        with self.lock:
            for job in self.jobs.values():
                self.cancel(job["id"])
        end = time.monotonic() + seconds
        while self.busy() and time.monotonic() < end:
            time.sleep(0.1)

    @staticmethod
    def _files_exist(job: dict) -> bool:
        return all((Path(job.get("folder", "")) / f"{stem}.{job.get('format')}").is_file() for stem in STEMS)

    def _save(self):
        done = [j for j in self.jobs.values() if j["status"] == "done"][-HISTORY_LIMIT:]
        try:
            write_json("history.json", done)
        except OSError:
            logging.exception("save history")

    def add(self, source: str | Path, title: str) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self.lock:
            self.jobs[job_id] = {"id": job_id, "source": source, "title": title, "status": "queued",
                                 "stage": "", "progress": 0.0, "options": load_settings()}
            self.wake.notify()
        return job_id

    def public(self) -> list[dict]:
        hidden = ("source", "peaks", "options", "started")
        with self.lock:
            return [{k: v for k, v in j.items() if k not in hidden} for j in reversed(self.jobs.values())]

    def get(self, job_id: str) -> dict:
        with self.lock:
            if job_id not in self.jobs:
                raise UserError("ไม่พบงานนี้ในรายการ", "missing")
            return self.jobs[job_id]

    def busy(self) -> bool:
        with self.lock:
            return any(j["status"] in ("queued", "running") for j in self.jobs.values())

    def cancel(self, job_id: str):
        with self.lock:
            job = self.get(job_id)
            if job["status"] == "queued":
                job["status"] = "cancelled"
            elif job["status"] == "running":
                job["stage"], job["cancel"] = "cancelling", True

    def retry(self, job_id: str):
        with self.lock:
            job = self.get(job_id)
            if job["status"] in ("error", "cancelled"):
                for key in ("error", "code", "cancel", "eta", "model"):
                    job.pop(key, None)
                job.update(status="queued", stage="", progress=0.0, options=load_settings())
                self.jobs[job_id] = self.jobs.pop(job_id)
                self.wake.notify()

    def remove(self, job_id: str):
        """เอาออกจากรายการเท่านั้น ไฟล์ผลลัพธ์ยังอยู่ในโฟลเดอร์"""
        with self.lock:
            if self.get(job_id)["status"] == "running":
                raise UserError("ยกเลิกงานก่อนนำออกจากรายการ")
            self._drop_upload(self.jobs.pop(job_id))
            self._save()

    @staticmethod
    def _drop_upload(job: dict):
        if isinstance(job.get("source"), Path):
            shutil.rmtree(job["source"].parent, ignore_errors=True)

    def _work(self):
        while True:
            with self.lock:
                while not (job := next((j for j in self.jobs.values() if j["status"] == "queued"), None)):
                    self.wake.wait()
                job["status"] = "running"
            self._run(job)

    def _run(self, job: dict):
        def report(**changes):
            with self.lock:
                if job.get("cancel"):
                    changes.pop("stage", None)
                if changes.get("stage") == "separate":
                    job["started"] = (time.monotonic(), job["progress"])
                job.update(changes)
                if job["stage"] == "separate" and "progress" in changes:
                    since, begin = job["started"]
                    gained, spent = job["progress"] - begin, time.monotonic() - since
                    if gained > 0.01 and spent > 1:
                        job["eta"] = round(spent * (1 - job["progress"]) / gained)

        options = job["options"]
        try:
            result = run(job["source"], job["title"], Path(options["output"]), options["format"],
                         options["quality"], options["device"], report, lambda: job.get("cancel", False))
            changes = {**result, "status": "done", "progress": 1.0, "source": ""}
            self._drop_upload(job)
        except Cancelled:
            changes = {"status": "cancelled"}
        except UserError as exc:
            logging.warning("job failed: %s", exc, exc_info=True)
            changes = {"status": "error", "error": str(exc), "code": exc.code}
        except Exception:
            logging.exception("job crashed")
            changes = {"status": "error", "code": "crash",
                       "error": "เกิดข้อผิดพลาดที่ไม่คาดคิด ลองใหม่อีกครั้ง หรือเปลี่ยนตัวประมวลผลเป็น CPU"}
        with self.lock:
            job.update(changes)
            for key in ("eta", "started", "model", "cancel"):
                job.pop(key, None)
            if job["status"] == "done":
                self._save()
