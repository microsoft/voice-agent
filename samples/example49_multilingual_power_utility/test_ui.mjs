import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { nextQuestions, pcmToFloat, readPcmWave } from "./static/guided.mjs";
import { LOCALES, readLocale, saveLocale, words } from "./static/i18n.mjs";
import { MicFilter } from "./static/mic-filter.mjs";

const catalog = JSON.parse(readFileSync(new URL("./questions.json", import.meta.url)));

test("follow-ups prefer the asked question's links, then unasked questions on the same topic", () => {
  assert.deepEqual(nextQuestions(catalog, "moving", "moving", new Set(["moving"])).map(q => q.id), ["deposit", "move-together"]);
  const seen = new Set(["moving", "deposit"]);
  assert.deepEqual(nextQuestions(catalog, "moving", "moving", seen).map(q => q.id), ["move-together", "bills"]);
  assert.deepEqual(nextQuestions(catalog, null, null, new Set()).map(q => q.id), ["bills", "moving"]);
  for (const question of catalog.questions) {
    const next = nextQuestions(catalog, question.topic, question.id, new Set([question.id]));
    assert.equal(next.length, 2);
    assert.ok(next.every(item => item.id !== question.id));
  }
});

function wave(samples, rate = 24000, channels = 1) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const text = (offset, value) => [...value].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  text(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVE");
  text(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, channels, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, "data"); view.setUint32(40, samples.length * 2, true);
  samples.forEach((value, index) => view.setInt16(44 + index * 2, value, true));
  return buffer;
}

test("sample caller audio must be mono 24 kHz PCM16", () => {
  const pcm = readPcmWave(wave([16384, -16384]));
  assert.deepEqual([...pcmToFloat(pcm)], [0.5, -0.5]);
  assert.throws(() => readPcmWave(wave([1, 2], 16000)), /24 kHz/);
  assert.throws(() => readPcmWave(wave([1, 2], 24000, 2)), /24 kHz/);
  assert.throws(() => readPcmWave(new ArrayBuffer(10)), /Invalid/);
});

function frame(samples) {
  return new Uint8Array(Int16Array.from(samples, value => Math.round(value * 32767)).buffer);
}

test("played audio is zeroed as echo, while sustained speech can replace a sample caller", () => {
  const reference = Float32Array.from({ length: 24000 }, (_, index) => Math.sin(index / 7) * 0.4);
  const filter = new MicFilter();
  filter.remember(reference, 0);
  const echo = frame(reference.slice(2400, 3600).map(value => value * 0.3));
  const [sent] = filter.accept(echo, 0.1, false);
  assert.ok(sent.bytes.every(value => value === 0));
  for (let index = 0; index < 4; index++) assert.deepEqual(filter.accept(echo, 0.1 + index * 0.05, true), []);
  const speech = Array.from({ length: 1200 }, (_, index) => Math.sin(index / 3 + index * index / 9000) * 0.3);
  assert.deepEqual(filter.accept(frame(speech), 0.3, true), []);
  assert.deepEqual(filter.accept(frame(speech), 0.35, true), []);
  const released = filter.accept(frame(speech), 0.4, true);
  assert.ok(released.length >= 3);
  assert.ok(released.at(-1).bytes.some(value => value !== 0));
});

test("echo spanning playback blocks, including blocks shorter than a frame, is still zeroed", () => {
  const reference = Float32Array.from({ length: 12000 }, (_, index) => Math.sin(index / 7 + index * index / 4e6) * 0.4);
  const filter = new MicFilter();
  // Same block sizes as VoiceAudio.pump(): up to 2400 samples, plus short service deltas.
  let offset = 0;
  for (const size of [2400, 900, 700, 2400, 2400, 2400, 800]) {
    filter.remember(reference.slice(offset, offset + size), offset / 24000);
    offset += size;
  }
  assert.equal(filter.references.length, 1);
  for (const at of [1800, 2700, 3700, 6500]) {
    const [sent] = filter.accept(frame(reference.slice(at, at + 1200).map(value => value * 0.3)), at / 24000, false);
    assert.ok(sent.bytes.every(value => value === 0), `echo at sample ${at}`);
  }
});

test("every interface string exists in all three languages and the choice is remembered", () => {
  for (const locale of LOCALES) assert.deepEqual(Object.keys(words[locale]).sort(), Object.keys(words.en).sort());
  const values = new Map();
  const storage = () => ({ getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) });
  assert.equal(readLocale(storage), "zh-HK");
  saveLocale("en", storage);
  assert.equal(readLocale(storage), "en");
  assert.throws(() => saveLocale("fr", storage), RangeError);
  assert.equal(readLocale(() => { throw new Error("blocked"); }), "zh-HK");
});
