// Collect one mono statement at the AudioContext's 16 kHz sample rate.
class StatementRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(30 * sampleRate);
    this.length = 0;
    this.finished = false;
    this.port.onmessage = () => this.finish();
  }
  finish() {
    if (this.finished) return;
    this.finished = true;
    const clip = this.samples.slice(0, this.length);
    this.port.postMessage(clip, [clip.buffer]);
  }
  process(inputs) {
    if (this.finished) return false;
    const channel = inputs[0][0];
    if (channel) {
      const count = Math.min(channel.length, this.samples.length - this.length);
      for (let i = 0; i < count; i++) {
        const value = Math.max(-1, Math.min(1, channel[i]));
        this.samples[this.length++] = value < 0 ? value * 32768 : value * 32767;
      }
      if (this.length === this.samples.length) this.finish();
    }
    return !this.finished;
  }
}
registerProcessor("statement-recorder", StatementRecorder);
