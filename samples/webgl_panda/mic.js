const sampleRate = 24000;
if (typeof AudioWorkletProcessor !== 'undefined') {
  class Capture extends AudioWorkletProcessor {
    process([channels]) {
      const input = channels[0];
      if (input) this.port.postMessage(Int16Array.from(input, (v) => Math.max(-1, Math.min(1, v)) * 32767));
      return true;
    }
  }
  registerProcessor('capture', Capture);
}

export class AudioTurn {
  constructor(lips) {
    this.lips = lips;
    this.context = new AudioContext({ sampleRate });
    this.analyser = this.context.createAnalyser();
    this.analyser.fftSize = 512;
    this.wave = new Float32Array(this.analyser.fftSize);
    this.analyser.connect(this.context.destination);
    this.sources = new Set();
    this.reset();
  }
  reset() {
    for (const source of this.sources) source.stop();
    this.sources.clear();
    this.lips?.reset();
    this.end = 0;
  }
  play(delta) {
    const samples = new Int16Array(Uint8Array.from(atob(delta), (c) => c.charCodeAt(0)).buffer);
    const buffer = this.context.createBuffer(1, samples.length, sampleRate);
    const wave = Float32Array.from(samples, (n) => n / 32768);
    buffer.copyToChannel(wave, 0);
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.analyser);
    this.sources.add(source);
    source.onended = () => this.sources.delete(source);
    const start = Math.max(this.end, this.context.currentTime + 0.085);
    if (start > this.end) this.lips?.begin(start);
    this.lips?.push(wave);
    this.end = start + buffer.duration;
    source.start(start);
  }
  pose() {
    if (!this.sources.size) return null;
    this.analyser.getFloatTimeDomainData(this.wave);
    const rms = Math.sqrt(this.wave.reduce((sum, v) => sum + v * v, 0) / this.wave.length);
    // What is heard now left the context a moment ago, longer with Bluetooth headphones.
    const mouth = this.lips?.at(this.context.currentTime - (this.context.outputLatency || 0));
    return { open: Math.min(1, rms * 7), mouth };
  }
  async listen(send) {
    await this.context.audioWorklet.addModule('/mic.js');
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
    });
    this.stream = stream;
    if (this.context.state === 'closed') return this.mute();
    this.capture = new AudioWorkletNode(this.context, 'capture');
    this.context.createMediaStreamSource(stream).connect(this.capture);
    this.capture.connect(this.context.destination);
    this.capture.port.onmessage = (e) => send(e.data.buffer);
  }
  mute() {
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    this.capture?.disconnect();
    this.capture?.port.close();
  }
}
