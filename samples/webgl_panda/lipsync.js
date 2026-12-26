// Mouth shapes from the reply's own audio, with LipSyncNet: a small ONNX model that hears sounds, not words,
// so any voice and language works. https://huggingface.co/fatehbmz/vasdk-lipsync-net (Apache 2.0)
import * as ort from '/ort/ort.wasm.bundle.min.mjs';

ort.env.wasm.numThreads = 1; // about 1 ms per 100 ms of speech, and no cross-origin isolation needed
const STEP = 320, // one shape per 20 ms at 16 kHz
  CONTEXT = 11872, // what the model hears for each shape
  AHEAD = 0.08, // seconds of it that come after the shape
  QUIET = 0.001;
const HALF = 16; // input samples on each side of the resampler's filter

// The model's 15 shapes, as sizes of Miso's mouth: width and height, tongue and teeth from 0 to 1.
const SHAPES = [
  { width: 0.95, height: 0.05, tongue: 0, teeth: 0 }, // silence
  { width: 0.8, height: 0.02, tongue: 0, teeth: 0 }, // p b m: lips pressed together
  { width: 1, height: 0.34, tongue: 0, teeth: 1 }, // f v: teeth on the lower lip
  { width: 1, height: 0.42, tongue: 1, teeth: 0.5 }, // th
  { width: 1, height: 0.42, tongue: 0.7, teeth: 0.5 }, // t d
  { width: 1, height: 0.55, tongue: 0, teeth: 0.2 }, // k g
  { width: 0.7, height: 0.55, tongue: 0, teeth: 0.7 }, // ch j sh
  { width: 1.15, height: 0.32, tongue: 0, teeth: 1 }, // s z
  { width: 1, height: 0.42, tongue: 0.8, teeth: 0.2 }, // n l
  { width: 0.75, height: 0.5, tongue: 0, teeth: 0 }, // r
  { width: 1.1, height: 1.3, tongue: 1, teeth: 0 }, // a: jaw dropped
  { width: 1.2, height: 0.85, tongue: 0.7, teeth: 0.3 }, // e
  { width: 1.35, height: 0.55, tongue: 0.3, teeth: 0.6 }, // i: wide
  { width: 0.7, height: 1, tongue: 0, teeth: 0 }, // o: round
  { width: 0.45, height: 0.65, tongue: 0, teeth: 0 }, // u: small and round
];
const REST = SHAPES.map((_, i) => +(i === 0));
const pressed = (weights) => weights[1] + weights[2];

// Low-pass filter taps at 7.2 kHz for a point `offset` input samples after a sample.
function taps(offset) {
  const cutoff = 0.6;
  const values = Array.from({ length: 2 * HALF }, (_, i) => {
    const t = i - HALF + 1 - offset;
    const sinc = t === 0 ? cutoff : Math.sin(Math.PI * cutoff * t) / (Math.PI * t);
    return sinc * (0.5 + 0.5 * Math.cos((Math.PI * t) / (HALF + 1)));
  });
  const sum = values.reduce((a, b) => a + b);
  return values.map((v) => v / sum);
}
const PHASES = [taps(0), taps(0.5)];

/** 24 kHz pieces of any size to 16 kHz: every 1.5 input samples make one output sample. */
export class Resampler {
  tail = new Float32Array(HALF - 1);
  half = 0; // the next output's place, in half input samples from the tail's sample HALF - 1
  process(samples) {
    const input = new Float32Array(this.tail.length + samples.length);
    input.set(this.tail);
    input.set(samples, this.tail.length);
    const output = [];
    let first = this.half >> 1;
    for (; first + 2 * HALF <= input.length; first = this.half >> 1) {
      const filter = PHASES[this.half & 1];
      let sum = 0;
      for (let i = 0; i < filter.length; i++) sum += filter[i] * input[first + i];
      output.push(sum);
      this.half += 3;
    }
    const used = Math.min(first, input.length);
    this.tail = input.slice(used);
    this.half -= 2 * used;
    return output;
  }
}

export class LipSync {
  static async load(model = '/lipsync_net.onnx') {
    return new LipSync(await ort.InferenceSession.create(model));
  }
  constructor(session) {
    this.session = session;
    this.work = Promise.resolve();
    this.reset();
  }
  reset() {
    if (this.reply) this.reply.dropped = true; // no shapes from what is still being heard
    this.reply = null;
    this.queue = [];
    this.now = REST;
  }
  /** Speech that isn't a continuation of the last: its first sample plays at `start`, in seconds. */
  begin(start) {
    this.reply = {
      start,
      made: 0,
      resampler: new Resampler(),
      heard: new Float32Array(CONTEXT - STEP),
    };
  }
  /** The next 24 kHz samples of the speech. */
  push(samples) {
    const { reply } = this;
    this.work = this.work
      .then(() => this.listen(reply, samples))
      .catch((error) => console.error('Lip sync:', error));
    return this.work;
  }
  async listen(reply, samples) {
    if (reply.dropped) return;
    const fresh = reply.resampler.process(samples);
    const audio = new Float32Array(reply.heard.length + fresh.length);
    audio.set(reply.heard);
    audio.set(fresh, reply.heard.length);
    reply.heard = audio;
    if (audio.length < CONTEXT) return;
    const count = Math.floor((audio.length - CONTEXT) / STEP) + 1;
    const length = CONTEXT + (count - 1) * STEP;
    const input = new ort.Tensor('float32', audio.slice(0, length), [1, length]);
    const { weights } = await this.session.run({ audio: input });
    reply.heard = audio.slice(count * STEP);
    if (reply.dropped) return;
    for (let i = 0; i < count; i++) {
      const end = CONTEXT + i * STEP;
      // After a voice that stops dead the model goes on with its last sound for a moment.
      const quiet = audio.subarray(end - 2 * AHEAD * 16000 - STEP, end).every((v) => Math.abs(v) <= QUIET);
      this.queue.push({
        at: reply.start + (reply.made++ * STEP) / 16000 - AHEAD,
        weights: quiet ? REST : weights.data.slice(i * SHAPES.length, (i + 1) * SHAPES.length),
      });
    }
  }
  /** The mouth at `time`, on the clock begin() was given. */
  at(time) {
    const due = [];
    while (this.queue.length && this.queue[0].at <= time) due.push(this.queue.shift().weights);
    // Lips can close for less than a frame: that shape wins.
    if (due.length)
      this.now = due.reduce((best, w) => (pressed(best) > 0.5 && pressed(best) > pressed(w) ? best : w));
    const total = this.now.reduce((a, b) => a + b, 0) || 1;
    const mouth = { closing: pressed(this.now) / total > 0.5 };
    for (const key in SHAPES[0])
      mouth[key] = this.now.reduce((sum, w, i) => sum + w * SHAPES[i][key], 0) / total;
    return mouth;
  }
}
