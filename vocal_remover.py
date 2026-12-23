"""ใช้งานผ่านบรรทัดคำสั่ง: python vocal_remover.py "ลิงก์หรือไฟล์" """
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from vocalremover import jobs, youtube
from vocalremover.paths import Cancelled, UserError

STAGES = {"download": "ดาวน์โหลดเสียง", "model": "เตรียมโมเดล", "prepare": "เลือกตัวประมวลผล", "separate": "แยกเสียง"}


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="แยกเสียงร้องและดนตรีจากลิงก์ YouTube หรือไฟล์ในเครื่อง")
    parser.add_argument("source", nargs="?", help="ลิงก์ YouTube หรือไฟล์เสียง/วิดีโอ")
    parser.add_argument("-o", "--output", default=str(Path(__file__).resolve().parent / "outputs"))
    parser.add_argument("-f", "--format", choices=["wav", "mp3", "flac"], default="wav")
    parser.add_argument("-q", "--quality", choices=["fast", "balanced", "best"], default="balanced")
    parser.add_argument("-d", "--device", choices=["auto", "gpu", "cuda", "cpu"], default="auto")
    parser.add_argument("--keep-source", action="store_true", help="เก็บไฟล์เสียงต้นฉบับไว้ด้วย")
    args = parser.parse_args()
    state = {"stage": "", "progress": 0.0}

    def report(**changes):
        state.update(changes)
        print(f"\r{STAGES.get(state['stage'], '')} {state['progress'] * 100:3.0f}%".ljust(40), end="", flush=True)

    try:
        text = args.source or input("วางลิงก์เพลงจาก YouTube: ").strip()
        file = Path(text)
        local = "://" not in text and file.is_file()
        result = jobs.run(file.resolve() if local else youtube.video_url(text), file.stem if local else "Track",
                          Path(args.output).resolve(), args.format, args.quality,
                          "gpu" if args.device == "cuda" else args.device, report, keep_source=args.keep_source)
        print(f"\nเสร็จแล้ว: {result['folder']}")
        return 0
    except (UserError, OSError) as exc:
        print(f"\nผิดพลาด: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError, Cancelled):
        print("\nยกเลิกการทำงาน")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
