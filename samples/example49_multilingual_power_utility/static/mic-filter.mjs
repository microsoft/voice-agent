// Browser echo cancellation is on, but residual playback can still reach the
// microphone. Zero frames that strongly correlate with recently played audio
// (answers or sample callers) so they are neither sent nor treated as barge-in.
const RATE = 24000;

function echoes(frame, reference, position) {
  const step = 12;
  let power = 0;
  for (let index = 0; index < frame.length; index += step) power += frame[index] ** 2;
  if (!power) return false;
  const last = Math.min(reference.length - frame.length, position + 480);
  for (let offset = Math.max(0, position - 6000); offset <= last; offset += 3) {
    let dot = 0;
    let norm = 0;
    for (let index = 0; index < frame.length; index += step) {
      const value = reference[offset + index];
      dot += frame[index] * value;
      norm += value * value;
    }
    if (norm && dot * dot > 0.48 * power * norm) return true;
  }
  return false;
}

export class MicFilter {
  frames = [];
  voiced = 0;
  references = [];

  // samples: Float32Array at 24 kHz; start: AudioContext time when playback starts.
  remember(samples, start) {
    if (!this.references.length || start < this.references.at(-1).start) this.references = [];
    this.references.push({ samples, start });
  }

  reset() {
    this.frames = [];
    this.voiced = 0;
  }

  interrupt() {
    this.reset();
    this.references = [];
  }

  // Returns the frames to send. While a sample caller is playing (replacing),
  // frames are held until about 150 ms of sustained, non-echo speech.
  accept(bytes, at, replacing) {
    const frame = new Int16Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 2);
    while (this.references.length
      && this.references[0].start + this.references[0].samples.length / RATE < at - 0.25) {
      this.references.shift();
    }
    let power = 0;
    for (const value of frame) power += value * value;
    const rms = Math.sqrt(power / frame.length) / 32768;
    const scaled = this.references.length ? Float32Array.from(frame, value => value / 32768) : null;
    const echo = rms > 0.003 && this.references.some(({ samples, start }) =>
      start <= at + 0.02 && echoes(scaled, samples, Math.round((at - start) * RATE)));
    const input = { bytes: echo ? new Uint8Array(bytes.length) : bytes, at };
    if (!replacing) return [input];
    this.frames.push(input);
    if (this.frames.length > 5) this.frames.shift();
    this.voiced = !echo && rms > 0.014 ? this.voiced + 1 : 0;
    if (this.voiced < 3) return [];
    const captured = this.frames;
    this.reset();
    return captured;
  }
}
