// เล่นเสียงร้องกับดนตรีจากก้อนข้อมูลเดียวกัน สองเสียงจึงตรงกันเสมอ และโหลดทีละ 10 วินาทีเพื่อประหยัดแรม
const RATE = 44100, CHUNK = 10, AHEAD = 6;

export class Player {
  constructor(url, duration, onChange) {
    Object.assign(this, { url, duration, onChange, offset: 0, playing: false, run: 0, volumes: [1, 1] });
  }

  get position() {
    if (!this.playing || this.origin === null) return this.offset;
    return Math.min(this.duration, this.offset + Math.max(0, this.context.currentTime - this.origin));
  }

  setVolume(stem, value) {
    this.volumes[stem] = value;
    if (this.gains) this.gains[stem].gain.setTargetAtTime(value, this.context.currentTime, 0.015);
  }

  async play() {
    if (this.playing) return;
    if (!this.context) {
      this.context = new AudioContext({ sampleRate: RATE });
      this.gains = this.volumes.map(v => {
        const gain = this.context.createGain();
        gain.gain.value = v;
        gain.connect(this.context.destination);
        return gain;
      });
    }
    if (this.offset >= this.duration - 0.05) this.offset = 0;
    this.playing = true;
    this.origin = null;
    this.onChange();
    const run = ++this.run;
    this.sources = new Set();
    try {
      await this.context.resume();
      let at = this.offset, when = 0;
      while (run === this.run && at < this.duration - 0.01) {
        const response = await fetch(`${this.url}&start=${at.toFixed(3)}`);
        if (!response.ok) throw new Error((await response.json()).error);
        const data = new Int16Array(await response.arrayBuffer());
        if (run !== this.run) return;
        const frames = data.length >> 2;
        if (!frames) break;
        if (this.origin === null) {
          this.origin = when = this.context.currentTime + 0.05;
        } else if (when < this.context.currentTime) {      // เครื่องช้า โหลดไม่ทัน: เลื่อนเวลาให้ตรงกับเสียงจริง
          const late = this.context.currentTime + 0.05 - when;
          this.origin += late;
          when += late;
        }
        [0, 1].forEach(stem => this.schedule(data, frames, stem, when));
        at += frames / RATE;
        when += frames / RATE;
        while (run === this.run && when - this.context.currentTime > AHEAD) await new Promise(r => setTimeout(r, 200));
      }
      while (run === this.run && this.context.currentTime < when) await new Promise(r => setTimeout(r, 100));
      if (run === this.run) { this.stop(); this.offset = 0; this.onChange(); }
    } catch (error) {
      if (run === this.run) { this.stop(); this.onChange(error); }
    }
  }

  schedule(data, frames, stem, when) {
    const buffer = this.context.createBuffer(2, frames, RATE);
    for (const side of [0, 1]) {
      const out = buffer.getChannelData(side);
      for (let i = 0, j = stem * 2 + side; i < frames; i++, j += 4) out[i] = data[j] / 32768;
    }
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.gains[stem]);
    source.onended = () => this.sources.delete(source);
    this.sources.add(source);
    source.start(when);
  }

  stop() {
    this.offset = this.position;
    this.playing = false;
    this.run++;
    this.sources?.forEach(s => s.stop());
    this.onChange();
  }

  seek(seconds) {
    const resume = this.playing;
    if (resume) this.stop();
    this.offset = seconds;
    if (resume) this.play(); else this.onChange();
  }

  close() {
    if (this.playing) this.stop();
    this.context?.close();
  }
}
