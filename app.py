"""VocalRemover - แยกเสียงร้อง/ดนตรี จากลิงก์ YouTube"""
import os, re, sys, shutil, queue, threading, tempfile
from pathlib import Path
from urllib.parse import urlparse
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ---------- ตั้งค่าให้ทำงานได้ทั้งตอนรันปกติและตอนเป็น exe ----------
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
os.environ["PATH"] = str(BASE) + os.pathsep + str(BASE / "tools") + os.pathsep + os.environ["PATH"]
if (BASE / "models").exists():                      # โมเดลที่ฝังมากับ exe
    os.environ["TORCH_HOME"] = str(BASE / "models")
if sys.stdout is None: sys.stdout = open(os.devnull, "w")   # exe แบบไม่มีคอนโซล
if sys.stderr is None: sys.stderr = open(os.devnull, "w")

OUT_DIR = Path.home() / "Music" / "VocalRemover"
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}


def is_youtube(url):
    p = urlparse(url)
    return p.scheme in ("http", "https") and p.netloc.lower().split(":")[0] in YT_HOSTS and bool(p.path.strip("/") or p.query)


def clean_name(name):
    name = re.sub(r'[\\/*?:"<>|\x00-\x1f]', "", name)
    return re.sub(r"\s+", " ", name).strip(" .") or "Track"


class Progress:
    """รับข้อความ tqdm จาก demucs แล้วดึงเปอร์เซ็นต์ส่งให้ GUI"""
    def __init__(self, callback): self.cb = callback
    def write(self, text):
        m = re.findall(r"(\d+)%", text)
        if m: self.cb(int(m[-1]))
    def flush(self): pass


# ---------- งานหลัก (รันใน thread แยก) ----------
def process(source, fmt, out_root, say, bar):
    work = Path(tempfile.mkdtemp(prefix="vr_"))
    try:
        # 1) ดาวน์โหลดเสียงจาก YouTube
        say("กำลังดาวน์โหลดเสียง...")
        from yt_dlp import YoutubeDL
        hook = lambda d: d["status"] == "downloading" and bar(
            20 * d.get("downloaded_bytes", 0) / (d.get("total_bytes") or d.get("total_bytes_estimate") or 1))
        opts = {"format": "bestaudio/best", "outtmpl": str(work / "source.%(ext)s"),
                "noplaylist": True, "quiet": True, "progress_hooks": [hook]}
        with YoutubeDL(opts) as y:
            info = y.extract_info(source, download=True)
        title, src = info.get("title", "Track"), next(work.glob("source.*"))

        # 2) แยกเสียงด้วย Demucs (เลือก GPU อัตโนมัติ)
        import torch, demucs.separate
        device = "cuda" if torch.cuda.is_available() else "cpu"
        say(f"กำลังแยกเสียง ({'การ์ดจอ' if device == 'cuda' else 'CPU'})...")
        args = ["-n", "htdemucs", "--two-stems=vocals", "-d", device, "--segment", "7",
                "--filename", "{stem}.{ext}", "-o", str(work / "out")]
        if fmt == "MP3": args += ["--mp3", "--mp3-bitrate", "192"]
        old = sys.stderr
        sys.stderr = Progress(lambda p: bar(20 + p * 0.8))
        try:
            demucs.separate.main(args + [str(src)])
        finally:
            sys.stderr = old

        # 3) ย้ายผลลัพธ์ไปโฟลเดอร์ชื่อเพลง
        ext = fmt.lower()
        final = Path(out_root) / clean_name(title)
        final.mkdir(parents=True, exist_ok=True)
        res = work / "out" / "htdemucs"
        shutil.move(res / f"vocals.{ext}", final / f"vocals.{ext}")
        shutil.move(res / f"no_vocals.{ext}", final / f"instrumental.{ext}")
        return final
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------- หน้าต่างโปรแกรม ----------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("VocalRemover")
        self.geometry("560x330"); self.resizable(False, False)
        self.q, self.final = queue.Queue(), None
        pad = {"padx": 14, "pady": 6}

        ttk.Label(self, text="วางลิงก์ YouTube", font=("", 11, "bold")).pack(anchor="w", **pad)
        row = ttk.Frame(self); row.pack(fill="x", padx=14)
        self.src = tk.StringVar()
        ttk.Entry(row, textvariable=self.src).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="วาง", command=self.paste_link).pack(side="left", padx=(6, 0))

        ttk.Label(self, text="บันทึกผลลัพธ์ที่").pack(anchor="w", **pad)
        row = ttk.Frame(self); row.pack(fill="x", padx=14)
        self.out = tk.StringVar(value=str(OUT_DIR))
        ttk.Entry(row, textvariable=self.out).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="เปลี่ยน...", command=self.pick_dir).pack(side="left", padx=(6, 0))

        row = ttk.Frame(self); row.pack(fill="x", **pad)
        ttk.Label(row, text="รูปแบบไฟล์:").pack(side="left")
        self.fmt = tk.StringVar(value="WAV")
        ttk.Combobox(row, textvariable=self.fmt, values=["WAV", "MP3"], width=6, state="readonly").pack(side="left", padx=6)

        self.btn = ttk.Button(self, text="เริ่มแยกเสียง", command=self.start)
        self.btn.pack(fill="x", padx=14, pady=(6, 2), ipady=6)
        self.bar = ttk.Progressbar(self, maximum=100); self.bar.pack(fill="x", padx=14, pady=6)
        self.status = ttk.Label(self, text="พร้อมใช้งาน"); self.status.pack(anchor="w", padx=14)
        self.open_btn = ttk.Button(self, text="เปิดโฟลเดอร์ผลลัพธ์", command=self.open_folder)
        self.bind_all("<Control-KeyPress>", self.ctrl_keys)
        self.after(100, self.poll)

    def paste_link(self):
        try: self.src.set(self.clipboard_get().strip())
        except tk.TclError: pass

    def ctrl_keys(self, e):
        # แป้นพิมพ์ภาษาไทย: keysym ไม่ใช่ v/c/x/a จึงใช้ keycode แทน
        if e.keysym.lower() in ("v", "c", "x", "a"): return
        ev = {86: "<<Paste>>", 67: "<<Copy>>", 88: "<<Cut>>"}.get(e.keycode)
        if ev: e.widget.event_generate(ev); return "break"
        if e.keycode == 65 and isinstance(e.widget, ttk.Entry):
            e.widget.select_range(0, "end"); return "break"

    def pick_dir(self):
        d = filedialog.askdirectory()
        if d: self.out.set(d)

    def open_folder(self):
        if self.final: os.startfile(self.final)

    def start(self):
        s = self.src.get().strip().strip('"')
        if not is_youtube(s):
            return messagebox.showwarning("ลิงก์ไม่ถูกต้อง", "วางลิงก์ YouTube เช่น https://www.youtube.com/watch?v=...")
        self.btn.state(["disabled"]); self.open_btn.pack_forget(); self.bar["value"] = 0
        threading.Thread(target=self.run, args=(s,), daemon=True).start()

    def run(self, s):
        try:
            final = process(s, self.fmt.get(), self.out.get(),
                            lambda t: self.q.put(("say", t)), lambda v: self.q.put(("bar", v)))
            self.q.put(("done", final))
        except Exception as e:
            self.q.put(("err", str(e)))

    def poll(self):                       # อัปเดตหน้าจอจาก thread อย่างปลอดภัย
        while not self.q.empty():
            kind, val = self.q.get()
            if kind == "say": self.status["text"] = val
            elif kind == "bar": self.bar["value"] = val
            elif kind == "done":
                self.final = val; self.bar["value"] = 100
                self.status["text"] = f"เสร็จแล้ว: {val}"
                self.btn.state(["!disabled"]); self.open_btn.pack(pady=4)
            elif kind == "err":
                self.status["text"] = "เกิดข้อผิดพลาด"; self.btn.state(["!disabled"])
                messagebox.showerror("ผิดพลาด", val)
        self.after(100, self.poll)


if __name__ == "__main__":
    App().mainloop()
