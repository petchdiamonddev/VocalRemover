import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np
import pytest

os.environ["VOCALREMOVER_DATA"] = tempfile.mkdtemp(prefix="vr_test_")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vocalremover import engine, jobs, paths, server, youtube  # noqa: E402
from vocalremover.paths import Cancelled, UserError  # noqa: E402


class HalfModel:
    """แทนโมเดลจริง: ดนตรี = ครึ่งหนึ่งของต้นฉบับ ทำให้ตรวจการตัดต่อช่วงได้แม่นยำ"""
    device = "cpu"

    def prepare(self, path, wanted="auto"):
        return "cpu"

    def instrumental(self, wave, path):
        return wave * 0.5


def write_wav(path, samples, amplitude=0.4):
    noise = np.random.default_rng(1).uniform(-amplitude, amplitude, (samples, 2))
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, 44100, 0, "NONE", ""))
        out.writeframes((noise * 32767).astype("<i2").tobytes())


def read_wav(path):
    with wave.open(str(path)) as f:
        return np.frombuffer(f.readframes(f.getnframes()), "<i2").reshape(-1, 2).astype(int)


USABLE = engine.CHUNK - 2 * engine.TRIM


@pytest.mark.parametrize("quality", ["fast", "balanced", "best"])
@pytest.mark.parametrize("samples", [1, 1000, USABLE, USABLE + 1, engine.CHUNK, 700_001])
def test_separation_keeps_every_sample(tmp_path, samples, quality):
    source = tmp_path / "in.wav"
    write_wav(source, samples)
    out = {s: tmp_path / f"{s}.wav" for s in jobs.STEMS}
    result = engine.separate(source, tmp_path, out, "wav", quality, HalfModel(), Path())
    mix, vocals, music = read_wav(source), read_wav(out["vocals"]), read_wav(out["instrumental"])
    assert len(vocals) == len(music) == samples
    assert np.abs(vocals + music - mix).max() <= 2
    assert np.abs(music - mix / 2).max() <= 2
    assert 1 <= len(result["peaks"]["vocals"]) <= engine.PEAK_BINS


def test_loud_stems_are_scaled_not_clipped(tmp_path):
    class Loud(HalfModel):
        def instrumental(self, wave, path):
            return wave * 2

    source = tmp_path / "in.wav"
    write_wav(source, 50_000, 0.9)
    out = {s: tmp_path / f"{s}.wav" for s in jobs.STEMS}
    result = engine.separate(source, tmp_path, out, "wav", "fast", Loud(), Path())
    mix, music = read_wav(source), read_wav(out["instrumental"])
    assert np.corrcoef(mix.ravel(), music.ravel())[0, 1] > 0.99999
    assert 0.99 < max(result["peaks"]["instrumental"]) <= 1


def test_stft_round_trip():
    signal = np.random.default_rng(0).normal(0, 0.1, (2, engine.CHUNK)).astype(np.float32)
    # ตัดเฉพาะความถี่สูงสุดหนึ่งช่องออก จึงต้องได้เกือบเท่าเดิม
    assert np.abs(engine.istft(engine.stft(signal)) - signal).max() < 0.02


def test_gpu_failure_falls_back_to_cpu(monkeypatch):
    class Broken:
        def run(self, *args):
            raise RuntimeError("device removed")

    class Works:
        def run(self, _, feed):
            return [feed["input"]]

    s = engine.Separator()
    s.session, s.device = Broken(), "gpu"
    monkeypatch.setattr(s, "_open", lambda path, device: Works())
    s.instrumental(np.ones((2, engine.CHUNK), np.float32), Path())
    assert s.device == "cpu"


@pytest.mark.parametrize("text", [
    "https://youtu.be/KmOVNVZEP9o?si=abc", "youtu.be/KmOVNVZEP9o",
    " https://www.youtube.com/watch?v=KmOVNVZEP9o&list=PL1 ",
    "https://music.youtube.com/watch?v=KmOVNVZEP9o", "https://youtube.com/shorts/KmOVNVZEP9o"])
def test_accepts_youtube_links(text):
    assert youtube.video_url(text) == "https://www.youtube.com/watch?v=KmOVNVZEP9o"


@pytest.mark.parametrize("text", [
    "", "hello", "https://youtube.com.evil.com/watch?v=KmOVNVZEP9o", "file:///c:/x", "http://[",
    "https://youtube.com/", "https://evil.com/watch?v=KmOVNVZEP9o"])
def test_rejects_other_links(text):
    with pytest.raises(UserError):
        youtube.video_url(text)


def fake_ytdlp(monkeypatch, outcomes):
    """จำลอง yt-dlp: แต่ละรอบใช้ผลถัดไปใน outcomes"""
    import yt_dlp
    calls = []

    class Fake:
        def __init__(self, options): self.options = options
        def __enter__(self): return self
        def __exit__(self, *args): pass

        def extract_info(self, url, download):
            calls.append(self.options["format"])
            outcome = outcomes[len(calls) - 1]
            if outcome:
                raise yt_dlp.utils.DownloadError(outcome)
            Path(self.options["outtmpl"].replace("%(ext)s", "webm")).write_bytes(b"x")
            return {"title": "เพลง"}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    return calls


FORBIDDEN = "unable to download video data: HTTP Error 403: Forbidden"


def test_403_is_retried_with_a_new_link(monkeypatch, tmp_path):
    calls = fake_ytdlp(monkeypatch, [FORBIDDEN, FORBIDDEN, None])
    file, title = youtube.download("u", tmp_path, wait=lambda s: None)
    assert file.name == "source.webm" and title == "เพลง" and len(calls) == 3


def test_permanent_errors_are_not_retried(monkeypatch, tmp_path):
    calls = fake_ytdlp(monkeypatch, ["Private video. Sign in"] * 4)
    with pytest.raises(UserError) as error:
        youtube.download("u", tmp_path, wait=lambda s: None)
    assert error.value.code == "private" and len(calls) == 1


def test_403_every_time_gives_a_clear_error(monkeypatch, tmp_path):
    calls = fake_ytdlp(monkeypatch, [FORBIDDEN] * 4)
    with pytest.raises(UserError) as error:
        youtube.download("u", tmp_path, wait=lambda s: None)
    assert error.value.code == "403" and len(calls) == 4


def test_names_and_folders(tmp_path):
    assert paths.safe_name('a/b:c*?"<>| ') == "abc"
    assert paths.safe_name("..") == "Track"
    assert paths.safe_name("con") == "Track_con"
    assert len(paths.safe_name("ก" * 500)) == 100
    assert paths.unique_dir(tmp_path, "x") != paths.unique_dir(tmp_path, "x")


def test_bad_settings_are_ignored():
    saved = paths.save_settings({"format": "exe", "quality": ["x"], "output": "relative", "evil": 1})
    assert saved == paths.DEFAULTS


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "separator", HalfModel())
    monkeypatch.setattr(engine, "model_path", lambda *args: Path())
    paths.save_settings({"output": str(tmp_path / "out"), "format": "wav"})
    app = server.App()
    threading.Thread(target=app.serve_forever, daemon=True).start()
    yield app
    app.shutdown()
    app.server_close()


def call(app, path, data=None, host=None):
    request = urllib.request.Request(app.url + path, data=data, headers={"Host": host} if host else {})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def wait_for(app, job_id):
    for _ in range(200):
        job = next(j for j in app.queue.public() if j["id"] == job_id)
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_upload_to_finished_files(app, tmp_path):
    source = tmp_path / "in.wav"
    write_wav(source, 100_000)
    status, body = call(app, "api/upload?name=..%2F..%2Fsong.wav", source.read_bytes())
    job = wait_for(app, json.loads(body)["id"])
    assert job["status"] == "done", job
    folder = Path(job["folder"])
    assert folder == tmp_path / "out" / "song"
    assert {p.name for p in folder.iterdir()} == {"vocals.wav", "instrumental.wav"}
    assert not any(jobs.UPLOADS.iterdir())
    assert len(call(app, f"api/preview?id={job['id']}&start=0")[1]) == 100_000 * 8
    assert json.loads(call(app, f"api/peaks?id={job['id']}")[1])["vocals"]
    assert jobs.Queue().get(job["id"])["title"] == "song"      # ประวัติอยู่ครบหลังเปิดใหม่
    assert call(app, "api/remove", json.dumps({"id": job["id"]}).encode())[0] == 200
    assert folder.is_dir()


def test_blocked_folder_keeps_the_result(app, tmp_path, monkeypatch):
    """Controlled Folder Access ทำให้สร้างโฟลเดอร์ใน Music ไม่ได้ ผลลัพธ์ต้องไปอยู่โฟลเดอร์สำรอง"""
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, so nothing can be created below it")
    monkeypatch.setattr(jobs, "DEFAULT_OUTPUT", tmp_path / "safe")
    paths.save_settings({"output": str(blocked)})
    source = tmp_path / "in.wav"
    write_wav(source, 5000)
    job = wait_for(app, json.loads(call(app, "api/upload?name=a.wav", source.read_bytes())[1])["id"])
    assert job["status"] == "done" and job["blocked"] == str(blocked)
    assert (tmp_path / "safe" / "a" / "vocals.wav").is_file()


def test_changing_folder(app, tmp_path):
    good, bad = tmp_path / "ใหม่ 1", tmp_path / "file"
    bad.write_text("x")
    status, body = call(app, "api/settings", json.dumps({"output": str(good)}).encode())
    assert status == 200 and json.loads(body)["output"] == str(good) and not list(good.iterdir())
    status, body = call(app, "api/settings", json.dumps({"output": str(bad)}).encode())
    assert status == 400 and json.loads(body)["code"] == "folder"
    assert paths.load_settings()["output"] == str(good)


def test_bad_upload_is_explained(app):
    status, body = call(app, "api/upload?name=a.mp3", b"not audio")
    assert status == 400 and json.loads(body)["code"] == "media"


def test_cancel_and_retry(app, monkeypatch):
    started, allow = threading.Event(), threading.Event()

    def slow(url, work, progress, cancelled, on_title):
        started.set()
        while not allow.is_set():
            if cancelled():
                raise Cancelled
            time.sleep(0.01)
        write_wav(work / "source.wav", 5000)
        return work / "source.wav", "ok"

    monkeypatch.setattr(youtube, "download", slow)
    job_id = json.loads(call(app, "api/jobs", b'{"url": "https://youtu.be/KmOVNVZEP9o"}')[1])["id"]
    body = json.dumps({"id": job_id}).encode()
    assert started.wait(5)
    assert call(app, "api/remove", body)[0] == 400
    call(app, "api/cancel", body)
    assert wait_for(app, job_id)["status"] == "cancelled"
    allow.set()
    call(app, "api/retry", body)
    assert wait_for(app, job_id)["status"] == "done"


def test_server_rejects_outsiders(app):
    assert call(app, "api/state", host="evil.com")[0] == 403
    for path in ("", "api/state", "wrong/api/state"):
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"http://127.0.0.1:{app.server_port}/{path}")
        assert error.value.code == 403
    assert call(app, "..%2f__init__.py")[0] == 404


def test_cli_reports_bad_link():
    script = Path(__file__).resolve().parent.parent / "vocal_remover.py"
    run = subprocess.run([sys.executable, str(script), "https://evil.com/x"], capture_output=True)
    assert run.returncode == 1 and "YouTube" in run.stderr.decode("utf-8")
