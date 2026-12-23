"""เปิดหน้าต่างโปรแกรม: ใช้ WebView2 ถ้ามี ไม่มีก็เปิดในเบราว์เซอร์"""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

if sys.stdout is None:      # exe และ pythonw ไม่มีคอนโซล
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from vocalremover.paths import DATA_DIR  # noqa: E402

TITLE = "VocalRemover"
BROWSER_IDLE = 180      # แท็บที่ถูกพับไว้เรียกเซิร์ฟเวอร์ได้แค่นาทีละครั้ง


def message(text: str, flags: int) -> int:
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags | 0x10000)


def has_webview2() -> bool:
    import winreg
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, prefix in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"),
                         (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"), (winreg.HKEY_CURRENT_USER, "SOFTWARE")):
        try:
            with winreg.OpenKey(root, rf"{prefix}\{key}") as handle:
                if winreg.QueryValueEx(handle, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def open_window(app) -> bool:
    if not has_webview2():
        return False
    try:
        import webview
        window = webview.create_window(TITLE, app.url, width=1120, height=760, min_size=(380, 520),
                                       text_select=True)
        dialog = getattr(webview, "FileDialog", None)
        folder = dialog.FOLDER if dialog else webview.FOLDER_DIALOG

        def pick(initial: str) -> str:
            chosen = window.create_file_dialog(folder, directory=initial if Path(initial).is_dir() else "")
            return chosen[0] if chosen else ""

        def closing():
            if app.queue.busy():
                return message("ยังแยกเสียงไม่เสร็จ ปิดโปรแกรมแล้วงานที่ค้างจะหายไป ต้องการปิดไหม", 0x34) == 6
            return True

        app.pick_folder = pick
        window.events.closing += closing
        webview.start(gui="edgechromium", private_mode=True)
        return True
    except Exception:
        logging.exception("webview failed, using browser")
        return False


def self_test() -> int:
    """แยกเสียงสังเคราะห์สั้นๆ เพื่อยืนยันว่าทุกส่วนทำงานได้ในเครื่องนี้"""
    import wave

    import numpy as np

    from vocalremover import engine, youtube
    from vocalremover.paths import find_tool
    with tempfile.TemporaryDirectory() as tmp:
        source, t = Path(tmp) / "test.wav", np.arange(engine.RATE * 8) / engine.RATE
        tone = (np.sin(2 * np.pi * 220 * t) * 8000).astype("<i2")
        with wave.open(str(source), "wb") as out:
            out.setparams((2, 2, engine.RATE, 0, "NONE", ""))
            out.writeframes(np.column_stack([tone, tone]).tobytes())
        separator, model = engine.Separator(), engine.model_path()
        device = separator.prepare(model)
        for fmt in engine.CODECS:
            targets = {s: Path(tmp) / f"{s}.{fmt}" for s in ("vocals", "instrumental")}
            engine.separate(source, Path(tmp), targets, fmt, "fast", separator, model)
            assert all(p.stat().st_size > 1000 for p in targets.values())
        report = (f"OK device={device} yt-dlp={youtube._load().version.__version__} "
                  f"js={find_tool('deno') or find_tool('node')} webview2={has_webview2()}")
        import yt_dlp_ejs  # noqa: F401
        assert find_tool("deno") or find_tool("node"), "no JavaScript runtime"
    logging.info(report)
    print(report)
    return 0


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[
        logging.handlers.RotatingFileHandler(DATA_DIR / "app.log", maxBytes=500_000, backupCount=1, encoding="utf-8")])
    try:
        if "--self-test" in sys.argv:
            return self_test()
        from vocalremover.server import App
        port = next((int(a[7:]) for a in sys.argv if a.startswith("--port=")), 0)
        app = App(port)
        threading.Thread(target=app.serve_forever, daemon=True).start()
        if "--serve" in sys.argv:
            print(app.url, flush=True)
            threading.Event().wait()
        if not open_window(app):
            import webbrowser
            webbrowser.open(app.url)
            while app.queue.busy() or time.monotonic() - app.last_seen < BROWSER_IDLE:
                time.sleep(2)
        return 0
    except Exception as exc:
        logging.exception("startup failed")
        if "--self-test" in sys.argv:
            print(f"FAILED {exc!r}", file=sys.stderr)
        else:
            message(f"เปิดโปรแกรมไม่สำเร็จ\n\n{exc}\n\nรายละเอียด: {DATA_DIR / 'app.log'}", 0x10)
        return 1


if __name__ == "__main__":
    code = main()
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)      # ไม่ต้องรอ thread งานที่ผู้ใช้ยืนยันปิดแล้ว
