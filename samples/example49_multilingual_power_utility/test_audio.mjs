import assert from "node:assert/strict";
import test from "node:test";
import { VoiceAudio } from "./static/audio.mjs";
import { PACKET_FRAMES, PcmEncoder, RATE } from "./static/pcm.mjs";

test("capture resamples native browser rates to 24 kHz PCM16 packets", () => {
  for (const inputRate of [44100, 48000]) {
    const encoder = new PcmEncoder(inputRate);
    const packets = [];
    for (let offset = 0; offset < inputRate; offset += 128) packets.push(...encoder.push(new Float32Array(128).fill(0.5)));
    assert.ok(Math.abs(packets.length * PACKET_FRAMES + encoder.offset - RATE) <= 130);
    assert.equal(new DataView(packets[0]).getInt16(0, true), 16384);
  }
});

class Context {
  constructor() {
    this.state = "running";
    this.currentTime = 0;
    this.destination = {};
    this.scheduled = [];
  }
  createBuffer(_channels, frames, rate) {
    const data = new Float32Array(frames);
    return { duration: frames / rate, getChannelData: () => data };
  }
  createBufferSource() {
    const node = { connect() {}, disconnect() {}, start: time => this.scheduled.push({ node, time }), stop() { node.stopped = true; } };
    return node;
  }
  async resume() {}
  async close() { this.state = "closed"; }
}

test("playback reports echo references, stops on barge-in and releases idle waiters", async t => {
  t.mock.method(globalThis, "setInterval", () => 0);
  t.mock.method(globalThis, "clearInterval", () => {});
  const previous = globalThis.AudioContext;
  globalThis.AudioContext = Context;
  const references = [];
  const player = new VoiceAudio({ onError: error => { throw error; }, onScheduled: (samples, at) => references.push([samples.length, at]) });
  try {
    player.play(Buffer.alloc(RATE * 2 * 10).toString("base64"));
    assert.ok(references.length > 0 && references.every(([, at]) => at < 0.3));
    assert.ok(player.playing);
    const idle = player.idle();
    const scheduled = [...player.context.scheduled];
    player.interrupt();
    await idle;
    assert.ok(scheduled.every(item => item.node.stopped));
    assert.equal(player.playing, false);
    assert.throws(() => player.play("AA=="), /PCM16/);
    assert.throws(() => player.play(Buffer.alloc(RATE * 2 * 121).toString("base64")), /120 seconds/);
    const caller = player.playCaller(new Float32Array(2400));
    assert.equal(references.at(-1)[0], 2400);
    caller.stop();
  } finally {
    await player.close();
    globalThis.AudioContext = previous;
  }
});
