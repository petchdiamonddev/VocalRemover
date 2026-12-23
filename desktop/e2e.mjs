// กดใช้งานโปรแกรมที่แพ็กแล้วจริงทุกปุ่ม โดยติดเครื่องหมาย "มาจากอินเทอร์เน็ต" ให้ทุกไฟล์เหมือนที่ผู้ใช้ดาวน์โหลด
// ใช้: node e2e.mjs [--youtube <ลิงก์>] [--blocked <โฟลเดอร์ที่ Windows บล็อก>] [--shots <โฟลเดอร์>] [--app <โฟลเดอร์โปรแกรม>]
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { _electron } from 'playwright-core';

const { values: options } = parseArgs({ options: { youtube: { type: 'string' }, blocked: { type: 'string' }, shots: { type: 'string' }, app: { type: 'string' } } });
const here = path.dirname(fileURLToPath(import.meta.url));
const unpacked = path.resolve(options.app ?? path.join(here, '..', 'dist', 'desktop', 'win-unpacked'));
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'vr e2e ทดสอบ '));
const data = path.join(temp, 'data'), chosen = path.join(temp, 'เพลง ของฉัน');
fs.mkdirSync(data);
fs.mkdirSync(chosen);

for (const entry of fs.readdirSync(unpacked, { recursive: true, withFileTypes: true })) {
  if (entry.isFile()) fs.writeFileSync(`${path.join(entry.parentPath, entry.name)}:Zone.Identifier`, '[ZoneTransfer]\r\nZoneId=3\r\n');
}
const song = path.join(temp, 'เพลงทดสอบ.wav'), long = path.join(temp, 'long.wav');
const ffmpeg = path.join(unpacked, 'resources', 'engine', '_internal', 'tools', 'ffmpeg.exe');
for (const [file, seconds] of [[song, 12], [long, 900]]) {
  execFileSync(ffmpeg, ['-v', 'error', '-f', 'lavfi', '-i', `sine=330:duration=${seconds}`, '-ac', '2', '-ar', '44100', file]);
}
const settings = { output: options.blocked ?? chosen, format: 'wav', quality: 'fast', device: 'auto' };
fs.writeFileSync(path.join(data, 'settings.json'), JSON.stringify(settings));

const app = await _electron.launch({
  executablePath: path.join(unpacked, 'VocalRemover.exe'), env: { ...process.env, VOCALREMOVER_DATA: data }, timeout: 60_000,
});
const pid = app.process().pid;
const saved = () => JSON.parse(fs.readFileSync(path.join(data, 'settings.json'), 'utf8'));
const answer = (method, value) => app.evaluate(({ dialog }, [m, v]) => { dialog[m] = async () => v; }, [method, value]);
let step = 'เปิดโปรแกรม';
const check = async (name, run) => { step = name; const start = Date.now(); await run(); console.log(`ผ่าน  ${name} (${((Date.now() - start) / 1000).toFixed(1)} วิ)`); };

try {
  const page = await app.firstWindow();
  const problems = [];
  page.on('pageerror', error => problems.push(String(error)));
  const track = index => page.locator('.track').nth(index);
  const finished = index => track(index).locator('.player').waitFor({ timeout: 180_000 });
  const shot = async name => { if (options.shots) await page.screenshot({ path: path.join(options.shots, `${name}.png`) }); };
  const until = async (test, message) => {
    for (let i = 0; i < 100; i++) { if (await test()) return; await new Promise(r => setTimeout(r, 100)); }
    throw new Error(message);
  };

  await check('เปิดหน้าต่างและโหลดหน้าจอ', async () => {
    await page.locator('#url').waitFor({ timeout: 60_000 });
    await until(async () => await page.locator('#output').textContent() === settings.output, 'ไม่แสดงโฟลเดอร์');
    await page.locator('#empty').waitFor();
    await shot('1-empty');
  });

  await check('เลือกไฟล์จากเครื่องแล้วได้ไฟล์ผลลัพธ์', async () => {
    const chooser = page.waitForEvent('filechooser');
    await page.locator('#choose').click();
    await (await chooser).setFiles(song);
    await finished(0);
    const status = await track(0).locator('.status').textContent();
    const folder = status.match(/บันทึกที่ (.+?)( แทน)?$/)[1];
    assert.ok(fs.statSync(path.join(folder, 'vocals.wav')).size > 1_000_000, 'ไม่มีไฟล์เสียงร้อง');
    assert.ok(fs.statSync(path.join(folder, 'instrumental.wav')).size > 1_000_000, 'ไม่มีไฟล์ดนตรี');
    assert.equal(status.includes('แทน'), Boolean(options.blocked), status);
    await shot('2-done');
    if (options.blocked) fs.rmSync(folder, { recursive: true });
  });

  await check('เปลี่ยนโฟลเดอร์', async () => {
    await answer('showOpenDialog', { canceled: true, filePaths: [] });
    await page.locator('#folder').click();
    await until(() => page.locator('#folder').isEnabled(), 'ปุ่มค้าง');
    assert.equal(saved().output, settings.output);
    await answer('showOpenDialog', { canceled: false, filePaths: [chosen] });
    await page.locator('#folder').click();
    await until(async () => await page.locator('#output').textContent() === chosen, 'โฟลเดอร์ไม่เปลี่ยน');
    assert.equal(saved().output, chosen);
    if (options.blocked) {
      await answer('showOpenDialog', { canceled: false, filePaths: [options.blocked] });
      await page.locator('#folder').click();
      await page.locator('#notice', { hasText: 'Windows ไม่ให้' }).waitFor({ timeout: 10_000 });
      assert.equal(saved().output, chosen);
      await shot('3-blocked');
    }
  });

  await check('ตั้งค่าทุกตัวเลือก', async () => {
    for (const [name, choices] of Object.entries({
      quality: ['balanced', 'best', 'fast'], device: ['gpu', 'cpu', 'auto'], format: ['flac', 'wav', 'mp3'] })) {
      for (const value of choices) {
        await page.locator(`#settings [name=${name}][value=${value}]`).check();
        await until(() => saved()[name] === value, `${name}=${value} ไม่ถูกบันทึก`);
      }
    }
  });

  await check('ปุ่มวางและลิงก์ที่ผิด', async () => {
    const before = await app.evaluate(({ clipboard }) => clipboard.readText());
    await app.evaluate(({ clipboard }) => clipboard.writeText('https://example.com/x'));
    try {
      await page.locator('#paste').click();
      await until(async () => await page.locator('#url').inputValue() === 'https://example.com/x', 'ปุ่มวางไม่ทำงาน');
    } finally {
      await app.evaluate(({ clipboard }, text) => clipboard.writeText(text), before);
    }
    await page.locator('.go').click();
    await page.locator('#add-error', { hasText: 'ไม่ใช่วิดีโอ YouTube' }).waitFor({ timeout: 5000 });
    await page.locator('#url').fill('');
  });

  if (options.youtube) {
    await check('ลิงก์ YouTube จนได้ไฟล์ในโฟลเดอร์ที่เปลี่ยน', async () => {
      await page.locator('#url').fill(options.youtube);
      await page.locator('.go').click();
      await until(async () => await page.locator('.track').count() === 2, 'ไม่มีงานใหม่');
      await finished(0);
      const [folder] = fs.readdirSync(chosen);
      assert.deepEqual(fs.readdirSync(path.join(chosen, folder)).sort(), ['instrumental.mp3', 'vocals.mp3']);
      await shot('4-youtube');
    });
  }

  await check('เล่น เลื่อนตำแหน่ง ปิดเสียงร้อง และหยุด', async () => {
    const play = track(0).locator('.play'), time = track(0).locator('.time');
    await play.click();
    await until(async () => (await time.textContent()).startsWith('0:01'), 'เสียงไม่เดิน');
    await track(0).locator('.seek').evaluate(el => { el.value = 6; el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change')); });
    await until(async () => (await time.textContent()).startsWith('0:07'), 'เลื่อนตำแหน่งไม่ได้');
    await track(0).locator('.vocals .mute').click();
    assert.equal(await track(0).locator('.vocals .mute').getAttribute('aria-pressed'), 'true');
    await play.click();
    assert.equal(await play.getAttribute('aria-label'), 'เล่น');
  });

  await check('ยกเลิก ลองใหม่ และนำออกจากรายการ', async () => {
    const count = await page.locator('.track').count();
    await page.locator('#file').setInputFiles(long);
    await track(0).locator('.status', { hasText: 'กำลังแยกเสียง' }).waitFor({ timeout: 60_000 });
    await track(0).locator('[data-do=cancel]').click();
    await track(0).locator('.status', { hasText: 'ยกเลิกแล้ว' }).waitFor({ timeout: 30_000 });
    await track(0).locator('[data-do=retry]').click();
    await track(0).locator('.status', { hasText: 'กำลังแยกเสียง' }).waitFor({ timeout: 60_000 });
    await track(0).locator('[data-do=cancel]').click();
    await track(0).locator('.status', { hasText: 'ยกเลิกแล้ว' }).waitFor({ timeout: 30_000 });
    await track(0).locator('[data-do=remove]').click();
    await until(async () => await page.locator('.track').count() === count, 'นำออกไม่ได้');
  });

  await check('ปิดโปรแกรมระหว่างทำงาน', async () => {
    await page.locator('#file').setInputFiles(long);
    await track(0).locator('.status', { hasText: 'กำลังแยกเสียง' }).waitFor({ timeout: 60_000 });
    const close = () => app.evaluate(({ BrowserWindow }) => { BrowserWindow.getAllWindows()[0].close(); });
    await answer('showMessageBox', { response: 0 });
    await close();
    await new Promise(r => setTimeout(r, 1500));
    assert.ok(await page.locator('#url').isVisible(), 'เลือกทำงานต่อแล้วแต่โปรแกรมปิด');
    assert.deepEqual(problems, []);
    await answer('showMessageBox', { response: 1 });
    const gone = app.waitForEvent('close', { timeout: 20_000 });
    await close().catch(() => {});
    await gone;
    const left = execFileSync('powershell', ['-NoProfile', '-Command',
      `@(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '${unpacked.replaceAll("'", "''")}*' }).Count`]).toString().trim();
    assert.equal(left, '0', `มีโปรเซสค้าง ${left} ตัว`);
    assert.deepEqual(fs.readdirSync(os.tmpdir()).filter(n => n.startsWith('vocalremover_') &&
      fs.statSync(path.join(os.tmpdir(), n)).birthtimeMs > fs.statSync(temp).birthtimeMs), [], 'มีไฟล์ชั่วคราวค้าง');
  });
  fs.rmSync(temp, { recursive: true, force: true });
  console.log('ผ่านทั้งหมด');
} catch (error) {
  console.error(`ไม่ผ่าน  ${step}\n`, error);
  const log = path.join(data, 'app.log');
  if (fs.existsSync(log)) console.error(fs.readFileSync(log, 'utf8').slice(-3000));
  try { execFileSync('taskkill', ['/pid', String(pid), '/t', '/f'], { stdio: 'ignore' }); } catch { /* ปิดไปแล้ว */ }
  process.exit(1);
}
process.exit(0);
