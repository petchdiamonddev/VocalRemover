"""เตรียม tools/ และ models/ สำหรับสร้าง exe (ไฟล์ที่มีอยู่แล้วจะไม่ถูกแทนที่)"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vocalremover.engine import MODEL_NAME, model_path  # noqa: E402
from vocalremover.paths import ffmpeg, find_tool  # noqa: E402

deno = find_tool("deno")
if not deno:
    sys.exit("deno not found")
for source, target in ((ffmpeg(), "tools/ffmpeg.exe"), (deno, "tools/deno.exe"),
                       (model_path(), f"models/{MODEL_NAME}")):
    path = ROOT / target
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        shutil.copy2(source, path)
    print(target)
