import { garden } from './motion.js';
import { AudioTurn } from './mic.js';
import { LipSync } from './lipsync.js';

const $ = (selector) => document.querySelector(selector);
const state = (text) => {
  $('#state').textContent = text;
};
let audio,
  socket,
  avatar,
  lips,
  lipSync = true,
  reply,
  responding = false,
  ignored;
const talk = $('#talk'),
  end = $('#end'),
  send = $('form button');
function bubble(text, user = false) {
  const line = document.createElement('div');
  if (user) line.className = 'user';
  line.textContent = text;
  $('#chat').append(line);
  line.scrollIntoView({ block: 'nearest' });
  return line;
}
function disconnect(message) {
  socket?.close();
  socket = null;
  audio?.mute();
  audio?.context.close();
  audio = null;
  responding = false;
  end.disabled = true;
  talk.disabled = send.disabled = false;
  talk.textContent = 'Start talking';
  state(message);
}
function readyState() {
  if (!audio || responding || audio.sources.size) return;
  send.disabled = false;
  state(audio.stream ? 'Listening' : 'Connected · mic off');
}
function receive(e) {
  if (e.type === 'input_audio_buffer.speech_started') {
    ignored = reply?.id;
    audio.reset();
    state('Listening…');
  }
  if (e.type === 'conversation.item.input_audio_transcription.completed' && e.transcript) {
    bubble(e.transcript, true);
    avatar.react(e.transcript);
  }
  if (e.type === 'response.created') {
    audio.reset();
    reply = { id: e.response.id };
    responding = send.disabled = true;
    state('Thinking…');
  }
  if (e.response_id && e.response_id === ignored) return;
  if (e.type === 'response.output_audio_transcript.delta') {
    reply.line ??= bubble('');
    reply.line.textContent += e.delta;
    $('#chat').scrollTop = $('#chat').scrollHeight;
  }
  if (e.type === 'response.output_audio.delta') {
    audio.play(e.delta);
    state('Speaking');
  }
  if (e.type === 'response.done') {
    responding = false;
    if (e.response.status === 'completed' && reply.line) avatar.react(reply.line.textContent);
    readyState();
  }
}
async function connect() {
  if (socket?.readyState === 1) return;
  state('Connecting…');
  end.disabled = false;
  audio = new AudioTurn(lips);
  const current = (socket = new WebSocket(
    `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/talk`,
  ));
  await Promise.all([
    audio.context.resume(),
    new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(Error('Agent connection timed out')), 40000);
      current.onclose = () => {
        clearTimeout(timeout);
        if (socket === current) disconnect('Disconnected');
        resolve();
      };
      current.onmessage = ({ data }) => {
        if (socket !== current) return;
        const e = JSON.parse(data);
        if (e.type === 'error') {
          bubble(e.error.message);
          disconnect('Agent error');
        } else if (e.type === 'session.updated') {
          clearTimeout(timeout);
          responding = false;
          resolve();
        } else receive(e);
      };
    }),
  ]);
}
async function start(text) {
  talk.disabled = send.disabled = true;
  try {
    await connect();
    if (!audio) return;
    if (text) {
      socket.send(text);
      bubble(text, true);
      avatar.react(text);
      $('input').value = '';
      responding = true;
      state('Thinking…');
    } else {
      const active = socket;
      await audio.listen((buffer) => {
        if (socket === active && active.readyState === 1) active.send(buffer);
      });
      if (socket !== active) return;
      talk.textContent = 'Mute mic';
      readyState();
    }
  } catch (error) {
    bubble(error.message);
    disconnect('Unable to connect');
  } finally {
    talk.disabled = false;
  }
}
talk.disabled = send.disabled = true;
try {
  avatar = await garden($('canvas'), () => {
    if (!responding && audio && !audio.sources.size && send.disabled && !talk.disabled) readyState();
    const pose = audio?.pose();
    return pose && !lipSync ? { open: pose.open } : pose;
  });
  try {
    lips = await LipSync.load();
    $('#mouth').disabled = false;
  } catch (error) {
    console.error('The mouth follows loudness:', error);
    $('#mouth').textContent = 'Mouth: loudness';
  }
  state('Ready · mic off');
  talk.disabled = send.disabled = false;
} catch (error) {
  state('WebGL unavailable');
  bubble(error.message);
}
$('#gestures').onclick = (e) => {
  if (e.target.matches('button')) avatar?.trigger(e.target.textContent);
};
$('#mouth').onclick = (e) => {
  lipSync = !lipSync;
  e.target.textContent = `Mouth: ${lipSync ? 'LipSyncNet' : 'loudness'}`;
};
end.onclick = () => disconnect('Ready · mic off');
talk.onclick = () => {
  if (!audio?.stream) return start();
  audio.mute();
  talk.textContent = 'Start talking';
  readyState();
};
$('form').onsubmit = (e) => {
  e.preventDefault();
  const text = $('input').value.trim();
  if (text && !send.disabled) start(text);
};
window.addEventListener('pagehide', () => disconnect('Ready · mic off'));
