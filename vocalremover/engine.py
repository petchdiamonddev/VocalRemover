"""แยกเสียงร้องด้วยโมเดล MDX-Net บน ONNX Runtime

DirectML ใช้ได้กับการ์ดจอ DirectX 12 ทุกยี่ห้อ (NVIDIA / AMD / Intel) และถ้าใช้ไม่ได้จะสลับไป CPU เอง
เสียงถูกอ่าน ประมวลผล และเขียนเป็นช่วงๆ จึงใช้แรมเท่าเดิมไม่ว่าคลิปจะยาวแค่ไหน
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

from .paths import BUNDLE, DATA_DIR, Cancelled, UserError, ffmpeg, read_json, write_json

RATE = 44100
N_FFT, HOP, DIM_F, DIM_T = 5120, 1024, 2560, 256
CHUNK = HOP * (DIM_T - 1)
TRIM = N_FFT // 2
COMPENSATE = 1.019
OVERLAP = {"fast": 0.1, "balanced": 0.25, "best": 0.5}
PEAK_BINS = 400

MODEL_NAME = "UVR-MDX-NET-Inst_HQ_4.onnx"
MODEL_URL = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/" + MODEL_NAME
MODEL_SHA256 = "3c4b5b9b05090fdf238f38ba5046813982d50e2a652e9cb3324ea79720c3c9c8"

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOW = np.hanning(N_FFT + 1)[:-1].astype(np.float32)
CODECS = {"wav": ["-c:a", "pcm_s16le"], "flac": ["-c:a", "flac"],
          "mp3": ["-c:a", "libmp3lame", "-b:a", "320k"]}


# ---------- โมเดล ----------
def model_path(progress=lambda done, total: None, cancelled=lambda: False) -> Path:
    for path in (BUNDLE / "models" / MODEL_NAME, DATA_DIR / "models" / MODEL_NAME):
        if path.is_file():
            return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    digest, done = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=30) as response, part.open("wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            while block := response.read(1 << 18):
                if cancelled():
                    raise Cancelled
                out.write(block)
                digest.update(block)
                done += len(block)
                progress(done, total)
        if digest.hexdigest() != MODEL_SHA256:
            raise UserError("ไฟล์โมเดลที่ดาวน์โหลดมาไม่สมบูรณ์ กรุณาลองใหม่", "model")
        part.replace(path)
    except OSError as exc:
        raise UserError("ดาวน์โหลดโมเดลไม่สำเร็จ ตรวจอินเทอร์เน็ตและพื้นที่ว่างแล้วลองใหม่", "model") from exc
    finally:
        part.unlink(missing_ok=True)
    return path


# ---------- STFT ----------
def stft(wave: np.ndarray) -> np.ndarray:
    """(2, CHUNK) -> (1, 4, DIM_F, DIM_T)"""
    padded = np.pad(wave, ((0, 0), (TRIM, TRIM)), mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, N_FFT, axis=1)[:, ::HOP]
    spec = np.fft.rfft(frames * WINDOW, axis=2)[:, :, :DIM_F].transpose(0, 2, 1)
    out = np.stack([spec[0].real, spec[0].imag, spec[1].real, spec[1].imag])[None]
    return out.astype(np.float32, copy=False)


def istft(tensor: np.ndarray) -> np.ndarray:
    """(1, 4, DIM_F, DIM_T) -> (2, CHUNK)"""
    x = tensor[0]
    spec = np.zeros((2, DIM_T, N_FFT // 2 + 1), np.complex64)
    spec[0, :, :DIM_F] = (x[0] + 1j * x[1]).T
    spec[1, :, :DIM_F] = (x[2] + 1j * x[3]).T
    frames = np.fft.irfft(spec, n=N_FFT, axis=2) * WINDOW
    out = np.zeros((2, CHUNK + N_FFT), np.float32)
    norm = np.zeros(CHUNK + N_FFT, np.float32)
    for i in range(DIM_T):
        out[:, i * HOP:i * HOP + N_FFT] += frames[:, i]
        norm[i * HOP:i * HOP + N_FFT] += WINDOW ** 2
    return (out / np.maximum(norm, 1e-8))[:, TRIM:-TRIM]


# ---------- ตัวรันโมเดล ----------
class Separator:
    """ถือ session ไว้ใช้ซ้ำ และเลือกอุปกรณ์ที่เร็วที่สุดในเครื่อง"""

    def __init__(self):
        self.session = None
        self.device = None      # "gpu" | "cpu" ที่ใช้อยู่จริง
        self.requested = None
        self.lock = threading.Lock()

    @staticmethod
    def _open(path: Path, device: str):
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise UserError("เปิดตัวประมวลผล AI ไม่ได้ กรุณาติดตั้ง Microsoft Visual C++ Redistributable (x64) "
                            "จาก https://aka.ms/vs/17/release/vc_redist.x64.exe แล้วเปิดโปรแกรมใหม่", "runtime") from exc
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.add_free_dimension_override_by_name("batch_size", 1)
        if device == "cpu":
            return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        if "DmlExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("DirectML unavailable")
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # โน้ตบุ๊กที่มีการ์ดจอสองตัวต้องได้ตัวแรง ไม่ใช่ตัวที่ฝังมากับ CPU
        gpu = ("DmlExecutionProvider", {"performance_preference": "high_performance", "device_filter": "gpu"})
        session = ort.InferenceSession(str(path), options, providers=[gpu, "CPUExecutionProvider"])
        if "DmlExecutionProvider" not in session.get_providers():
            raise RuntimeError("DirectML fell back to CPU")
        return session

    @staticmethod
    def _infer(session, tensor):
        result = session.run(None, {"input": tensor})[0]
        if not np.isfinite(result).all():
            raise RuntimeError("model returned invalid values")
        return result

    def _timed(self, session, warmup: bool) -> float:
        sample = np.random.default_rng(0).normal(0, 1, (1, 4, DIM_F, DIM_T)).astype(np.float32)
        if warmup:
            self._infer(session, sample)
        start = time.perf_counter()
        self._infer(session, sample)
        return time.perf_counter() - start

    def prepare(self, path: Path, wanted: str = "auto") -> str:
        with self.lock:
            if self.session is not None and self.requested == wanted:
                return self.device
            self.session = None
            choice = wanted
            if wanted == "auto":
                choice = read_json("device.json", {}).get("best", "auto")
            gpu = None
            if choice != "cpu":
                try:
                    gpu = self._open(path, "gpu")
                    gpu_time = self._timed(gpu, warmup=True)
                except UserError:
                    raise
                except Exception:       # ไดรเวอร์เก่า แรมการ์ดจอไม่พอ หรือไม่มี DirectX 12
                    gpu = None
            if gpu is not None and choice == "auto":
                # การ์ดจอรุ่นเล็กบางตัวช้ากว่า CPU จึงวัดจริงครั้งเดียวแล้วจำไว้
                cpu = self._open(path, "cpu")
                best = "gpu" if gpu_time <= self._timed(cpu, warmup=False) else "cpu"
                write_json("device.json", {"best": best})
                if best == "cpu":
                    self.session, self.device, self.requested = cpu, "cpu", wanted
                    return self.device
            self.device = "gpu" if gpu is not None else "cpu"
            self.session = gpu if gpu is not None else self._open(path, "cpu")
            self.requested = wanted
            return self.device

    def instrumental(self, wave: np.ndarray, path: Path) -> np.ndarray:
        tensor = stft(wave)
        tensor[:, :, :3] = 0
        try:
            result = self._infer(self.session, tensor)
        except Exception:
            if self.device != "gpu":
                raise
            # การ์ดจอหลุดหรือแรมเต็มกลางทาง: ทำช่วงเดิมต่อด้วย CPU งานไม่ต้องเริ่มใหม่
            self.session, self.device = self._open(path, "cpu"), "cpu"
            result = self._infer(self.session, tensor)
        return istft(result) * COMPENSATE


# ---------- อ่าน/เขียนเสียง ----------
def probe_duration(source: Path) -> float:
    run = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(source)], capture_output=True,
                         creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    text = run.stderr.decode("utf-8", "replace")
    if "Audio:" not in text:
        raise UserError("ไฟล์นี้ไม่มีเสียง หรือเป็นรูปแบบที่เปิดไม่ได้", "media")
    found = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    return int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else 0.0


class Peaks:
    """เก็บรูปคลื่นย่อสำหรับแสดงผล"""

    def __init__(self, total: int):
        self.step = max(1, total // PEAK_BINS + 1)
        self.values = np.zeros(PEAK_BINS, np.float32)
        self.pos = 0

    def add(self, block: np.ndarray) -> None:
        if not block.shape[1]:
            return
        level = np.abs(block).max(axis=0)
        bins = np.minimum((self.pos + np.arange(level.size)) // self.step, PEAK_BINS - 1)
        np.maximum.at(self.values, bins, level)
        self.pos += level.size

    def result(self, loudest: float) -> list[float]:
        used = min(PEAK_BINS, -(-self.pos // self.step))
        return [round(float(v / loudest), 3) for v in self.values[:used]]


def _read(pipe, samples: int) -> np.ndarray:
    data = pipe.read(samples * 8)
    return np.frombuffer(data[:len(data) // 8 * 8], np.float32).reshape(-1, 2).T


def _encode(raw: Path, target: Path, fmt: str, gain: float) -> None:
    run = subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                          "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", str(raw),
                          "-af", f"volume={gain:.6f}", *CODECS[fmt], str(target)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if run.returncode:
        raise UserError("บันทึกไฟล์เสียงไม่สำเร็จ ตรวจพื้นที่ว่างในดิสก์", "write")


def separate(source: Path, work: Path, targets: dict[str, Path], fmt: str, quality: str, separator: Separator,
             model: Path, progress=lambda fraction: None, cancelled=lambda: False) -> dict:
    """เขียน targets["vocals"] และ targets["instrumental"] แล้วคืนรูปคลื่นกับความยาว"""
    total = max(1, int(probe_duration(source) * RATE))
    usable = CHUNK - 2 * TRIM
    fade = int(usable * OVERLAP[quality])
    step = usable - fade
    ramp = np.sin(np.linspace(0, np.pi / 2, fade, dtype=np.float32)) ** 2

    raws = {stem: work / f"{stem}.f32" for stem in targets}
    peaks = {stem: Peaks(total) for stem in targets}
    loudest = 1.0
    decoder = subprocess.Popen([ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(source),
                                "-map", "0:a:0", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    files = {}
    try:
        for stem, raw in raws.items():
            files[stem] = raw.open("wb")
        # หน้าต่างเลื่อน: buffer = [บริบทซ้าย TRIM | ส่วนใช้จริง usable | บริบทขวา TRIM]
        first = _read(decoder.stdout, usable + TRIM)
        if not first.shape[1]:
            raise UserError("อ่านเสียงจากไฟล์นี้ไม่ได้", "media")
        buffer = np.concatenate([np.zeros((2, TRIM), np.float32), first], axis=1)
        real = first.shape[1]           # ตัวอย่างจริงที่เหลือ นับจากต้นส่วนใช้จริงของช่วงนี้
        tail, position = None, 0
        while True:
            if cancelled():
                raise Cancelled
            if buffer.shape[1] < CHUNK:
                buffer = np.pad(buffer, ((0, 0), (0, CHUNK - buffer.shape[1])))
            music = separator.instrumental(buffer, model)[:, TRIM:-TRIM]
            if tail is not None:
                music[:, :fade] = music[:, :fade] * ramp + tail * (1 - ramp)
            last = real <= usable
            size = real if last else step
            block = music[:, :size]
            mix = buffer[:, TRIM:TRIM + size]
            for stem, audio in (("instrumental", block), ("vocals", mix - block)):
                files[stem].write(np.ascontiguousarray(audio.T, np.float32).tobytes())
                peaks[stem].add(audio)
                loudest = max(loudest, float(np.abs(audio).max()))
            position += size
            progress(min(position / total, 1.0) * 0.97)
            if last:
                break
            tail = music[:, step:usable].copy()
            fresh = _read(decoder.stdout, step)
            buffer = np.concatenate([buffer[:, step:], fresh], axis=1)
            real = real - step + fresh.shape[1]
        if decoder.wait():
            raise UserError("ไฟล์เสียงต้นฉบับเสียหาย อ่านได้ไม่ครบ", "media")
        for file in files.values():
            file.close()
        # ลดความดังเท่ากันทั้งสองไฟล์เมื่อจำเป็น เสียงจึงไม่แตกและยังรวมกันได้เหมือนต้นฉบับ
        for stem, target in targets.items():
            if cancelled():
                raise Cancelled
            _encode(raws[stem], target, fmt, 1 / loudest)
        return {"duration": position / RATE, "peaks": {stem: p.result(loudest) for stem, p in peaks.items()}}
    except OSError as exc:
        raise UserError("บันทึกไฟล์เสียงไม่สำเร็จ ตรวจพื้นที่ว่างในดิสก์", "write") from exc
    finally:
        if decoder.poll() is None:
            decoder.kill()
        decoder.wait()
        decoder.stdout.close()
        for file in files.values():
            file.close()
        for raw in raws.values():
            raw.unlink(missing_ok=True)


def preview(vocals: Path, instrumental: Path, start: float, seconds: float) -> bytes:
    """ช่วงเสียงแบบ s16 4 แชนเนล (ร้อง L/R, ดนตรี L/R) เพื่อให้เล่นสองไฟล์ตรงกันทุกตัวอย่าง"""
    cut = ["-ss", f"{start:.3f}", "-t", f"{seconds:.3f}"]
    run = subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin",
                          *cut, "-i", str(vocals), *cut, "-i", str(instrumental),
                          "-filter_complex", "[0:a][1:a]amerge=inputs=2", "-ar", str(RATE), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    return run.stdout
