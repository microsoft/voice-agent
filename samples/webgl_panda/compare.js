// The same speech on two pandas, without Azure: one mouth follows loudness, the other LipSyncNet.
import { garden } from './motion.js';
import { AudioTurn } from './mic.js';
import { LipSync } from './lipsync.js';

const $ = (selector) => document.querySelector(selector);
const canvases = [...document.querySelectorAll('canvas')];
const buttons = [$('#play'), $('#record')];
let audio, pose, speech;

const lips = await LipSync.load();
await garden(
  canvases[0],
  () => {
    pose = audio?.pose(); // once a frame: the second panda is drawn after the first
    return pose && { open: pose.open };
  },
  true,
);
await garden(canvases[1], () => pose, true);

$('input').onchange = async (e) => {
  const [file] = e.target.files;
  if (!file) return;
  try {
    // As the agent sends it: 24 kHz mono PCM16, in base64 pieces of 100 ms
    const decoder = new OfflineAudioContext(1, 1, 24000);
    const wave = (await decoder.decodeAudioData(await file.arrayBuffer())).getChannelData(0);
    speech = [];
    for (let i = 0; i < wave.length; i += 2400) {
      const pcm = Int16Array.from(wave.subarray(i, i + 2400), (v) => Math.max(-1, Math.min(1, v)) * 32767);
      speech.push(btoa(String.fromCharCode(...new Uint8Array(pcm.buffer))));
    }
    for (const button of buttons) button.disabled = false;
    $('#state').textContent = `${file.name} · ${(wave.length / 24000).toFixed(1)} s`;
  } catch (error) {
    $('#state').textContent = `Can't read ${file.name}: ${error.message}`;
  }
};

$('input').disabled = false;
$('#state').textContent = 'Choose a recording of speech. It stays in this page.';

async function play() {
  audio ??= new AudioTurn(lips);
  await audio.context.resume();
  audio.reset();
  for (const piece of speech) audio.play(piece);
}
$('#play').onclick = play;

// Both pandas and the voice, in one file.
$('#record').onclick = async () => {
  for (const button of buttons) button.disabled = true;
  await play();
  const film = document.createElement('canvas');
  const [w, h] = [canvases[0].width, canvases[0].height];
  film.width = 2 * w;
  film.height = h;
  const draw = film.getContext('2d');
  const frame = () => {
    draw.fillStyle = '#cfe8dc';
    draw.fillRect(0, 0, 2 * w, h);
    draw.fillStyle = '#173f38';
    draw.font = `700 ${h / 22}px sans-serif`;
    draw.textAlign = 'center';
    canvases.forEach((canvas, i) => {
      draw.drawImage(canvas, i * w, 0, w, h);
      draw.fillText(['Loudness', 'LipSyncNet'][i], (i + 0.5) * w, h * 0.96);
    });
    next = requestAnimationFrame(frame);
  };
  let next = requestAnimationFrame(frame);
  const voice = audio.context.createMediaStreamDestination();
  audio.analyser.connect(voice);
  const recorder = new MediaRecorder(
    new MediaStream([...film.captureStream(60).getTracks(), ...voice.stream.getTracks()]),
    { videoBitsPerSecond: 12e6 },
  );
  const pieces = [];
  recorder.ondataavailable = (e) => pieces.push(e.data);
  recorder.onstop = () => {
    cancelAnimationFrame(next);
    audio.analyser.disconnect(voice);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob(pieces, { type: recorder.mimeType }));
    link.download = `miso-lip-sync.${recorder.mimeType.includes('mp4') ? 'mp4' : 'webm'}`;
    link.click();
    for (const button of buttons) button.disabled = false;
  };
  recorder.start();
  setTimeout(() => recorder.stop(), (audio.end - audio.context.currentTime + 0.4) * 1000);
};
