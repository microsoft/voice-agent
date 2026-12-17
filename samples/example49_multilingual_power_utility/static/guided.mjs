// Pick up to two follow-up intents: the chosen question's own links first, then
// the same topic, then the home list, preferring questions not asked yet.
export function nextQuestions(catalog, topic, lastId, seen) {
  const all = catalog.questions;
  const byId = id => all.find(question => question.id === id);
  const last = all.find(question => question.id === lastId && question.topic === topic);
  const candidates = [
    ...(last?.next ?? []).map(byId),
    ...all.filter(question => question.topic === topic),
    ...catalog.home.map(byId),
    ...all,
  ].filter(question => question && question.id !== lastId);
  const unique = [...new Map(candidates.map(question => [question.id, question])).values()];
  return [...unique.filter(question => !seen.has(question.id)), ...unique.filter(question => seen.has(question.id))]
    .slice(0, 2);
}

export function readPcmWave(buffer) {
  const view = new DataView(buffer);
  const tag = offset => String.fromCharCode(...new Uint8Array(buffer, offset, 4));
  if (buffer.byteLength < 44 || tag(0) !== "RIFF" || tag(8) !== "WAVE") throw new Error("Invalid caller WAV.");
  let format = false;
  let pcm;
  for (let offset = 12; offset + 8 <= buffer.byteLength;) {
    const size = view.getUint32(offset + 4, true);
    if (offset + 8 + size > buffer.byteLength) throw new Error("Truncated caller WAV.");
    if (tag(offset) === "fmt ") {
      format = size >= 16 && view.getUint16(offset + 8, true) === 1 && view.getUint16(offset + 10, true) === 1
        && view.getUint32(offset + 12, true) === 24000 && view.getUint16(offset + 22, true) === 16;
    } else if (tag(offset) === "data") {
      pcm = new Uint8Array(buffer.slice(offset + 8, offset + 8 + size));
    }
    offset += 8 + size + size % 2;
  }
  if (!format || !pcm?.length || pcm.length % 2) throw new Error("Expected mono 24 kHz PCM16 caller audio.");
  return pcm;
}

export function pcmToFloat(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  return Float32Array.from({ length: bytes.byteLength / 2 }, (_, index) => view.getInt16(index * 2, true) / 32768);
}
