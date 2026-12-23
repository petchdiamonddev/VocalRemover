# VocalRemover

แยกเสียงร้องและดนตรีจากลิงก์ YouTube หรือไฟล์ในเครื่อง ได้ไฟล์ `vocals` และ `instrumental` พร้อมหน้าจอสำหรับฟังและปรับเสียงทั้งสอง

## เริ่มใช้งาน

**ไม่อยากติดตั้ง Python:** ดาวน์โหลด `VocalRemover-windows.zip` จากหน้า [Releases](https://github.com/petchdiamonddev/VocalRemover/releases) แตกไฟล์แล้วเปิด `VocalRemover.exe`

**ใช้จากซอร์ส:** ดับเบิลคลิก `VocalRemover.bat` ครั้งแรกโปรแกรมจะติดตั้งส่วนประกอบให้เอง ถ้าไม่มี Python จะถามก่อนติดตั้งให้ และครั้งแรกที่แยกเสียงจะดาวน์โหลดโมเดล 59 MB

## เครื่องที่ใช้ได้

- Windows 10 หรือ 11 แบบ 64 บิต (x64)
- ใช้การ์ดจอ NVIDIA, AMD หรือ Intel ที่รองรับ DirectX 12 ผ่าน DirectML ไม่ต้องลง CUDA
- ไม่มีการ์ดจอก็ใช้ได้ โปรแกรมจะวัดความเร็วครั้งแรกแล้วเลือกตัวที่เร็วกว่าเอง และสลับไป CPU ถ้าการ์ดจอมีปัญหาระหว่างงาน
- ถ้าไม่มี WebView2 หน้าจอจะเปิดในเบราว์เซอร์แทน

## ใช้ผ่าน PowerShell

```powershell
.\run.ps1                                   # เปิดหน้าต่างโปรแกรม
.\run.ps1 "https://youtu.be/..."            # แยกเสียงในคอนโซล บันทึกที่ outputs\
.\run.ps1 "D:\เพลง\song.mp3" -f mp3 -q best
```

| ตัวเลือก | ค่า |
| --- | --- |
| `-o`, `--output` | โฟลเดอร์ผลลัพธ์ |
| `-f`, `--format` | `wav` `mp3` `flac` |
| `-q`, `--quality` | `fast` `balanced` `best` |
| `-d`, `--device` | `auto` `gpu` `cpu` |
| `--keep-source` | เก็บไฟล์ต้นฉบับไว้ด้วย |

## แก้ปัญหา

- **YouTube 403:** โปรแกรมขอลิงก์ใหม่และลองซ้ำให้เองสูงสุด 4 รอบ ถ้ายังไม่ได้ กด "อัปเดตตัวดาวน์โหลดแล้วลองใหม่" หรือใช้ไฟล์จากเครื่อง
- **แยกด้วยการ์ดจอแล้วผิดปกติ:** เปลี่ยน "ประมวลผลด้วย" เป็น CPU
- **ตรวจว่าเครื่องพร้อมไหม:** รัน `.\.venv\Scripts\python.exe -m vocalremover --self-test`
- รายละเอียดข้อผิดพลาดอยู่ที่ `%LOCALAPPDATA%\VocalRemover\app.log`

## สำหรับนักพัฒนา

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest
```

| ไฟล์ | หน้าที่ |
| --- | --- |
| `vocalremover/engine.py` | โมเดล การแยกเสียง และการอ่านเขียนไฟล์ |
| `vocalremover/youtube.py` | ดาวน์โหลด ลองซ้ำ และอัปเดต yt-dlp |
| `vocalremover/jobs.py` | คิวงานและประวัติ |
| `vocalremover/server.py` | เซิร์ฟเวอร์ในเครื่องสำหรับหน้าจอ |
| `vocalremover/web/` | หน้าจอ |

`build.bat` สร้าง exe ในเครื่อง การ push แท็ก `v*` จะทดสอบ สร้าง และออก release ผ่าน GitHub Actions

## เครดิต

- โมเดล UVR-MDX-NET Inst HQ 4 จาก [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [ONNX Runtime](https://onnxruntime.ai), [Deno](https://deno.com)
- ฟอนต์ Bai Jamjuree (SIL Open Font License)

ใช้กับเพลงและวิดีโอที่คุณมีสิทธิ์ดาวน์โหลดและใช้งานเท่านั้น และปฏิบัติตามกฎของ YouTube กับกฎหมายลิขสิทธิ์ในพื้นที่ของคุณ
