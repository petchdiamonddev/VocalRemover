import { Player } from './player.js';

const $ = (selector, root = document) => root.querySelector(selector);
const rows = new Map();
const UPDATABLE = new Set(['403', 'ytdlp']);
let settings = {}, timer, lastBusy = false;

async function api(path, body) {
  let response;
  try {
    response = await fetch(`api/${path}`, body === undefined ? {} : {
      method: 'POST', body: body instanceof Blob ? body : JSON.stringify(body),
    });
  } catch {
    throw new Error('โปรแกรมถูกปิดไปแล้ว เปิด VocalRemover ใหม่อีกครั้ง');
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function notice(text = '') {
  $('#notice').textContent = text;
  $('#notice').hidden = !text;
}

const clock = seconds => {
  const s = Math.max(0, Math.floor(seconds)), pad = n => String(n).padStart(2, '0');
  return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${Math.floor(s / 60)}:${pad(s % 60)}`;
};

function describe(job) {
  if (job.status === 'queued') return 'รอคิว';
  if (job.status === 'cancelled') return 'ยกเลิกแล้ว';
  if (job.status === 'error') return job.error;
  if (job.status === 'done') return job.blocked
    ? `Windows ไม่ให้บันทึกใน ${job.blocked} จึงบันทึกที่ ${job.folder} แทน` : `บันทึกที่ ${job.folder}`;
  const percent = `${Math.round(job.progress * 100)}%`;
  if (job.stage === 'cancelling') return 'กำลังยกเลิก';
  if (job.stage === 'download') return `กำลังดาวน์โหลดเสียง ${percent}`;
  if (job.stage === 'model') return job.model === undefined ? 'กำลังเตรียมโมเดล'
    : `กำลังดาวน์โหลดโมเดล 59 MB (ครั้งแรกครั้งเดียว) ${Math.round(job.model * 100)}%`;
  if (job.stage === 'separate') {
    const left = job.eta === undefined ? '' : job.eta < 60 ? ` เหลือไม่ถึง 1 นาที` : ` เหลือประมาณ ${Math.ceil(job.eta / 60)} นาที`;
    return `กำลังแยกเสียงด้วย${job.device === 'gpu' ? 'การ์ดจอ' : ' CPU'} ${percent}${left}`;
  }
  return 'กำลังเลือกตัวประมวลผลที่เร็วที่สุด';
}

/* ---------- แถวเพลง ---------- */
class Row {
  constructor(id) {
    this.id = id;
    this.el = $('#track').content.firstElementChild.cloneNode(true);
    this.el.addEventListener('click', e => {
      const action = e.target.closest('[data-do]')?.dataset.do;
      if (action) this.act(action, e.target);
    });
  }

  async act(action, button) {
    button.disabled = true;
    try {
      notice();
      if (action === 'update') {
        $('.status', this.el).textContent = 'กำลังอัปเดตตัวดาวน์โหลด';
        await api('update', {});
        action = 'retry';
      }
      await api(action, { id: this.id });
      await refresh();
    } catch (error) {
      notice(error.message);
      this.key = '';
    }
    button.disabled = false;
  }

  update(job) {
    const running = job.status === 'running';
    this.el.style.setProperty('--sung', `${(job.progress * 100).toFixed(1)}%`);
    const status = describe(job), key = job.status + job.title + status;
    if (key === this.key) return;
    if (this.status && this.status !== job.status) {
      $('#live').textContent = job.status === 'done' ? `แยกเสียงเสร็จแล้ว ${job.title}` : status;
    }
    this.key = key;
    this.status = job.status;
    this.el.classList.toggle('active', running);
    this.el.classList.toggle('failed', job.status === 'error');
    $('.title', this.el).textContent = job.title;
    $('.status', this.el).textContent = status;
    $('.status', this.el).hidden = !status;
    const show = {
      open: job.status === 'done', cancel: running || job.status === 'queued',
      retry: job.status === 'cancelled' || job.status === 'error',
      update: job.status === 'error' && UPDATABLE.has(job.code), remove: !running && job.status !== 'queued',
    };
    for (const button of this.el.querySelectorAll('[data-do]')) button.hidden = !show[button.dataset.do];
    if (job.status === 'done' && !this.player) this.openPlayer(job);
  }

  async openPlayer(job) {
    const el = this.el, seek = $('.seek', el), faders = [...el.querySelectorAll('.fader')];
    this.player = new Player(`api/preview?id=${this.id}`, job.duration, error => {
      if (error) notice(error.message);
      $('.play', el).classList.toggle('playing', this.player.playing);
      $('.play', el).setAttribute('aria-label', this.player.playing ? 'หยุด' : 'เล่น');
      this.draw();
      if (this.player.playing) this.animate();
    });
    seek.max = job.duration;
    seek.addEventListener('input', () => { this.dragging = true; this.draw(+seek.value); });
    seek.addEventListener('change', () => { this.dragging = false; this.player.seek(+seek.value); });
    $('.play', el).addEventListener('click', () => {
      if (this.player.playing) return this.player.stop();
      for (const row of rows.values()) if (row.player?.playing) row.player.stop();
      notice();
      this.player.play();
    });
    faders.forEach((fader, stem) => {
      const slider = $('input', fader), mute = $('.mute', fader);
      const apply = () => {
        const silent = mute.getAttribute('aria-pressed') === 'true' || slider.value === '0';
        this.player.setVolume(stem, silent ? 0 : (slider.value / 100) ** 2);
        this.draw();
      };
      mute.title = 'ปิดหรือเปิดเสียงนี้';
      mute.addEventListener('click', () => {
        mute.setAttribute('aria-pressed', mute.getAttribute('aria-pressed') !== 'true');
        apply();
      });
      slider.addEventListener('input', () => { mute.setAttribute('aria-pressed', 'false'); apply(); });
    });
    $('.player', el).hidden = false;
    new ResizeObserver(() => this.draw()).observe($('.wave', el));
    try { this.peaks = await api(`peaks?id=${this.id}`); this.draw(); } catch { /* เล่นได้แม้ไม่มีรูปคลื่น */ }
  }

  animate() {
    if (this.frame) return;
    const step = () => {
      this.frame = 0;
      if (!this.player.playing) return;
      if (!this.dragging) this.draw();
      this.frame = requestAnimationFrame(step);
    };
    this.frame = requestAnimationFrame(step);
  }

  // เสียงร้องอยู่เหนือเส้นกลาง ดนตรีอยู่ใต้เส้น ความสูงเปลี่ยนตามระดับเสียงที่ปรับ
  draw(position = this.player.position) {
    const canvas = $('canvas', this.el), { duration, volumes } = this.player;
    const time = `${clock(position)} / ${clock(duration)}`;
    if (this.time !== time) {
      this.time = $('.time', this.el).textContent = time;
      $('.seek', this.el).setAttribute('aria-valuetext', time);
    }
    if (!this.dragging) $('.seek', this.el).value = position;
    const width = canvas.clientWidth, height = canvas.clientHeight, ratio = devicePixelRatio || 1;
    if (!this.peaks?.vocals || !width) return;
    if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
    if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
    const pen = canvas.getContext('2d'), style = getComputedStyle(this.el), middle = height / 2;
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
    pen.clearRect(0, 0, width, height);
    const bars = Math.max(1, Math.floor(width / 4)), playedTo = position / duration * width;
    [[this.peaks.vocals, '--vocal', -1], [this.peaks.instrumental, '--music', 1]].forEach(([peaks, color, side], stem) => {
      pen.fillStyle = style.getPropertyValue(color);
      const loud = Math.sqrt(volumes[stem]);
      for (let i = 0; i < bars; i++) {
        const from = Math.floor(i / bars * peaks.length), to = Math.max(from + 1, Math.floor((i + 1) / bars * peaks.length));
        const size = Math.max(1, Math.max(...peaks.slice(from, to)) * (middle - 2) * loud);
        pen.globalAlpha = i * 4 < playedTo ? 1 : 0.4;
        pen.fillRect(i * 4, side < 0 ? middle - 1 - size : middle + 1, 3, size);
      }
    });
    pen.globalAlpha = 1;
    pen.fillStyle = style.getPropertyValue('--ink');
    pen.fillRect(Math.min(playedTo, width - 2), 0, 2, height);
  }

  remove() { this.player?.close(); this.el.remove(); }
}

/* ---------- สถานะ ---------- */
function showSettings(next) {
  settings = next;
  $('#output').textContent = settings.output;
  for (const name of ['format', 'quality', 'device']) {
    const input = $(`#settings [name=${name}][value=${settings[name]}]`);
    if (input) input.checked = true;
  }
}

async function refresh() {
  clearTimeout(timer);
  let busy = lastBusy;
  try {
    const state = await api('state');
    if (!settings.output) showSettings(state.settings);
    const seen = new Set(state.jobs.map(j => j.id)), list = $('#tracks');
    for (const [id, row] of rows) if (!seen.has(id)) { row.remove(); rows.delete(id); }
    state.jobs.forEach((job, index) => {
      if (!rows.has(job.id)) rows.set(job.id, new Row(job.id));
      const row = rows.get(job.id);
      if (list.children[index] !== row.el) list.insertBefore(row.el, list.children[index] ?? null);
      row.update(job);
    });
    $('#empty').hidden = state.jobs.length > 0;
    busy = state.jobs.some(j => j.status === 'running' || j.status === 'queued');
  } catch (error) {
    notice(error.message);
  }
  lastBusy = busy;
  clearTimeout(timer);
  timer = setTimeout(refresh, busy ? 500 : 3000);
}

/* ---------- เพิ่มเพลง ---------- */
const problem = text => {
  $('#add-error').textContent = text;
  $('#url').setAttribute('aria-invalid', Boolean(text));
};

$('#add').addEventListener('submit', async e => {
  e.preventDefault();
  const url = $('#url').value.trim(), button = $('.go');
  if (!url) { problem('วางลิงก์เพลงก่อน แล้วกดแยกเสียง'); return $('#url').focus(); }
  button.disabled = true;
  try {
    await api('jobs', { url });
    $('#url').value = '';
    notice();
    problem('');
    await refresh();
  } catch (error) {
    problem(error.message);
    $('#url').focus();
  }
  button.disabled = false;
});
$('#url').addEventListener('input', () => problem(''));

$('#paste').addEventListener('click', async () => {
  $('#url').focus();
  try {
    $('#url').value = (await navigator.clipboard.readText()).trim();
    problem('');
  } catch {
    problem('อ่านคลิปบอร์ดไม่ได้ กด Ctrl+V เพื่อวางแทน');
  }
});

async function sendFiles(files) {
  const button = $('#choose'), label = button.textContent;
  button.disabled = true;
  notice();
  const failed = [];
  for (const file of files) {
    button.textContent = `กำลังเปิด ${file.name}`;
    try { await api(`upload?name=${encodeURIComponent(file.name)}`, file); } catch (error) { failed.push(`${file.name}: ${error.message}`); }
    await refresh();
  }
  if (failed.length) notice(failed.join('\n'));
  button.textContent = label;
  button.disabled = false;
}
$('#choose').addEventListener('click', () => $('#file').click());
$('#file').addEventListener('change', e => { const files = [...e.target.files]; e.target.value = ''; sendFiles(files); });

let depth = 0;
const hasFiles = e => e.dataTransfer?.types.includes('Files');
addEventListener('dragenter', e => { if (hasFiles(e)) { depth++; $('#drop').hidden = false; } });
addEventListener('dragleave', e => { if (hasFiles(e) && --depth <= 0) { depth = 0; $('#drop').hidden = true; } });
addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });
addEventListener('drop', e => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  depth = 0;
  $('#drop').hidden = true;
  sendFiles([...e.dataTransfer.files]);
});

/* ---------- ตั้งค่า ---------- */
$('#settings').addEventListener('submit', e => e.preventDefault());
$('#settings').addEventListener('change', async e => {
  try { showSettings(await api('settings', { [e.target.name]: e.target.value })); } catch (error) { notice(error.message); }
});
$('#folder').addEventListener('click', async e => {
  e.target.disabled = true;
  try {
    const picked = window.desktop ? await window.desktop.pickFolder(settings.output) : (await api('folder', {})).output;
    notice();
    if (picked) showSettings(await api('settings', { output: picked }));
  } catch (error) { notice(error.message); }
  e.target.disabled = false;
});
// จอแคบพับส่วนตั้งค่าไว้ รายการเพลงจะได้อยู่ใกล้มือ
const wide = matchMedia('(min-width: 800px)');
const fold = () => { $('#options').open = wide.matches; };
wide.addEventListener('change', fold);
fold();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => rows.forEach(r => r.player && r.draw()));

refresh();
