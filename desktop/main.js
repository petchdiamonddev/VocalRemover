// หน้าต่างโปรแกรม: เปิดตัวประมวลผล Python แล้วแสดงหน้าจอที่มันให้บริการบน 127.0.0.1
const { app, BrowserWindow, Menu, dialog, ipcMain } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');

const DATA = process.env.VOCALREMOVER_DATA || path.join(process.env.LOCALAPPDATA || app.getPath('home'), 'VocalRemover');
const LOG = path.join(DATA, 'app.log');
app.setPath('userData', path.join(DATA, 'window'));

let window, engine, address, quitting = false;

function startEngine() {
  const root = path.join(__dirname, '..');
  const [command, args, cwd] = app.isPackaged
    ? [path.join(process.resourcesPath, 'engine', 'VocalRemoverEngine.exe'), ['--serve'], process.resourcesPath]
    : [process.env.VOCALREMOVER_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe'), ['-m', 'vocalremover', '--serve'], root];
  return new Promise((resolve, reject) => {
    engine = spawn(command, args, {
      cwd, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'], env: { ...process.env, PYTHONUTF8: '1', VOCALREMOVER_DATA: DATA },
    });
    let output = '', errors = '';
    engine.stdin.on('error', () => {});
    engine.stdout.on('data', chunk => {
      output += chunk;
      const url = output.match(/^(http:\/\/127\.0\.0\.1:\d+\/[\w-]+\/)\r?\n/m)?.[1];
      if (url) resolve(url);
    });
    engine.stderr.on('data', chunk => { errors = (errors + chunk).slice(-2000); });
    engine.on('error', reject);
    engine.on('exit', code => {
      reject(new Error(errors.trim() || `ตัวประมวลผลหยุดทำงาน (รหัส ${code})`));
      if (address && !quitting) fail(new Error(`ตัวประมวลผลหยุดทำงาน (รหัส ${code})`));
    });
  });
}

function fail(error) {
  if (quitting) return;
  quitting = true;
  dialog.showErrorBox('VocalRemover เปิดไม่สำเร็จ', `${error.message}\n\nรายละเอียด: ${LOG}`);
  app.exit(1);
}

// ปิดท่อ stdin เพื่อให้ Python ยกเลิกงานและลบไฟล์ชั่วคราวเอง ถ้าเกิน 10 วินาทีจึงบังคับปิด
function stopEngine() {
  return new Promise(resolve => {
    if (!engine || engine.exitCode !== null || engine.pid === undefined) return resolve();
    const timer = setTimeout(() => { engine.kill(); resolve(); }, 10_000);
    engine.once('exit', () => { clearTimeout(timer); resolve(); });
    engine.stdin.end();
  });
}

async function busy() {
  try {
    const state = await (await fetch(`${address}api/state`, { signal: AbortSignal.timeout(2000) })).json();
    return state.jobs.some(job => job.status === 'running' || job.status === 'queued');
  } catch {
    return false;
  }
}

function createWindow() {
  window = new BrowserWindow({
    width: 1120, height: 760, minWidth: 380, minHeight: 520, title: 'VocalRemover', backgroundColor: '#1f35c7',
    icon: path.join(__dirname, 'icon.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, nodeIntegration: false },
  });
  const contents = window.webContents;
  const ours = url => Boolean(address) && url.startsWith(address);
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.on('will-navigate', (event, url) => { if (!ours(url)) event.preventDefault(); });
  // อนุญาตเฉพาะการอ่านคลิปบอร์ดสำหรับปุ่ม "วาง"
  contents.session.setPermissionRequestHandler((source, permission, done) =>
    done(permission === 'clipboard-read' && ours(source.getURL())));
  contents.session.setPermissionCheckHandler((source, permission) =>
    permission === 'clipboard-read' && Boolean(source) && ours(source.getURL()));

  let closing = false;
  window.on('close', async event => {
    if (quitting) return;
    event.preventDefault();
    if (closing) return;
    closing = true;
    if (address && await busy()) {
      const { response } = await dialog.showMessageBox(window, {
        type: 'warning', title: 'VocalRemover', message: 'ยังแยกเสียงไม่เสร็จ',
        detail: 'ถ้าปิดตอนนี้ งานที่ค้างอยู่จะหายไป', buttons: ['ทำงานต่อ', 'ปิดโปรแกรม'], defaultId: 0, cancelId: 0, noLink: true,
      });
      if (response === 0) { closing = false; return; }
    }
    quitting = true;
    window.hide();
    await stopEngine();
    app.exit(0);
  });
}

ipcMain.handle('pick-folder', async (event, current) => {
  if (!address || !event.senderFrame?.url.startsWith(address)) return '';
  const { canceled, filePaths } = await dialog.showOpenDialog(window, {
    title: 'เลือกโฟลเดอร์สำหรับบันทึกเพลง', buttonLabel: 'ใช้โฟลเดอร์นี้',
    defaultPath: typeof current === 'string' ? path.normalize(current) : undefined, properties: ['openDirectory', 'createDirectory'],
  });
  return canceled ? '' : filePaths[0];
});

if (!app.requestSingleInstanceLock()) {
  app.exit(0);
} else {
  app.on('second-instance', () => {
    if (window?.isMinimized()) window.restore();
    window?.focus();
  });
  app.on('window-all-closed', () => {});
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    createWindow();
    window.loadFile(path.join(__dirname, 'loading.html'));
    const url = await startEngine();
    if (quitting) return;
    address = url;
    await window.loadURL(address);
  }).catch(fail);
}
