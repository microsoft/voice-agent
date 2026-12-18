import { VoiceAudio } from "./audio.mjs";
import { nextQuestions, pcmToFloat, readPcmWave } from "./guided.mjs";
import { LANGUAGE_NAMES, LANGUAGE_TAGS, LOCALES, readLocale, saveLocale, words } from "./i18n.mjs";
import { MicFilter } from "./mic-filter.mjs";

const $ = id => document.getElementById(id);
const app = document.querySelector(".app");
const icons = {
  bills: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6"/>',
  moving: '<path d="m3 11 9-8 9 8M5 10v11h14V10M9 21v-8h6v8"/>',
  payment: '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M10 18h4M9 7h6M9 11h6"/>',
  ebill: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 6 9 7 9-7"/>',
  estimate: '<path d="M4 20V4m0 16h17M8 16v-4m5 4V8m5 8v-6"/>',
  outage: '<path d="m13 2-9 12h7l-1 8 10-13h-8z"/>',
};
const CHUNK = 1920; // 40 ms of 24 kHz PCM16
let config = null;
let locale = readLocale();
let call = null;
let statusKey = "idle";
const text = key => words[locale][key];
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

function status(key) {
  statusKey = key;
  $("status").textContent = text(key);
}

function hasAudio(question, language) {
  return config?.mode === "demo" || !!config?.audio[language]?.includes(question.id);
}

function questionCard(question) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "question-card";
  button.disabled = !hasAudio(question, locale) || !!call?.connecting;
  button.title = hasAudio(question, locale) ? question.text[locale] : text("needAudio");
  button.innerHTML = `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"
    stroke-linecap="round" aria-hidden="true">${icons[question.id] ?? icons.bills}</svg>`;
  const title = document.createElement("strong");
  title.textContent = question.title[locale];
  button.append(title);
  button.addEventListener("click", () => void ask(question, locale));
  return button;
}

function followUp(question) {
  const card = document.createElement("div");
  card.className = "suggestion";
  const title = document.createElement("span");
  title.textContent = question.title[locale];
  const choices = document.createElement("div");
  choices.className = "choices";
  for (const language of LOCALES) {
    const button = document.createElement("button");
    button.type = "button";
    button.lang = language;
    button.textContent = LANGUAGE_TAGS[language];
    button.title = hasAudio(question, language) ? question.text[language] : text("needAudio");
    button.setAttribute("aria-label", `${question.title[language]} (${LANGUAGE_NAMES[language]})`);
    button.disabled = !hasAudio(question, language);
    button.addEventListener("click", () => void ask(question, language));
    choices.append(button);
  }
  card.append(title, choices);
  return card;
}

function render() {
  document.documentElement.lang = locale;
  document.title = text("brand");
  for (const [id, key] of Object.entries({
    brand: "brand", sample: "sample", "language-label": "language", welcome: "welcome", "hero-title": "title",
    "popular-label": "popular", "tap-hint": "tap", "conversation-title": "assistant", "follow-label": "follow",
    privacy: "privacy", disclosure: "disclosure", end: "end",
  })) $(id).textContent = text(key);
  $("mode").textContent = config?.mode === "demo" ? "OFFLINE" : "LIVE";
  $("languages").replaceChildren(...LOCALES.map(language => {
    const button = document.createElement("button");
    button.type = "button";
    button.lang = language;
    button.textContent = LANGUAGE_NAMES[language];
    button.setAttribute("aria-pressed", String(language === locale));
    button.addEventListener("click", () => setLocale(language));
    return button;
  }));
  $("status").textContent = text(statusKey);
  app.dataset.state = call ? "call" : "home";
  app.dataset.busy = String(!!call?.busy);
  $("home").hidden = !!call;
  $("conversation").hidden = !call;
  $("session").textContent = call?.sessionId ?? "";
  $("start").hidden = !!call;
  $("start").disabled = !config;
  $("start").textContent = text(config?.mode === "demo" ? "startDemo" : "start");
  $("mute").hidden = !call?.mic;
  $("mute").textContent = text(call?.muted ? "unmute" : "mute");
  $("mute").setAttribute("aria-pressed", String(!!call?.muted));
  $("end").hidden = !call;
  const note = config?.mode === "demo" ? "demoNote" : call?.micPending ? "micPending" : call?.micDenied ? "micDenied"
    : config && !Object.values(config.audio).some(list => list.length) ? "needAudio" : null;
  $("note").hidden = !note;
  $("note").textContent = note ? text(note) : "";
  if (config) {
    const byId = id => config.catalog.questions.find(question => question.id === id);
    $("popular").replaceChildren(...config.catalog.home.map(id => questionCard(byId(id))));
  }
  const next = call?.next ?? [];
  $("follow-ups").hidden = !next.length;
  $("follow-hint").textContent = text(call?.busy ? "followEarly" : "followHint");
  $("suggestions").replaceChildren(...next.map(followUp));
  for (const node of document.querySelectorAll("[data-word]")) node.textContent = text(node.dataset.word);
}

function setLocale(next) {
  locale = next;
  saveLocale(next);
  render();
}

function bubble(role, message = "", language = "") {
  const row = document.createElement("article");
  row.className = `bubble ${role}`;
  if (language) row.lang = language;
  const label = document.createElement("small");
  label.dataset.word = role === "assistant" ? "assistant" : role === "example" ? "example" : "you";
  label.textContent = text(label.dataset.word);
  const content = document.createElement("p");
  content.textContent = message;
  row.append(label, content);
  $("captions").append(row);
  while ($("captions").childElementCount > 80) $("captions").firstElementChild.remove();
  $("captions").scrollTop = $("captions").scrollHeight;
  return content;
}

function answer(current) {
  current.answer ??= bubble("assistant");
  return current.answer;
}

function reveal(current) {
  if (current.revealed) return;
  current.revealed = true;
  current.next = current.pendingNext.length ? current.pendingNext
    : nextQuestions(config.catalog, null, current.lastQuestion, current.seen);
  render();
}

async function stop(current, reason = "ended") {
  if (call !== current) return;
  call = null;
  current.callerHandle?.stop();
  current.ws?.close();
  status(reason);
  render();
  await current.audio.close();
}

// Abandon the turn in progress: stop local playback and ask the server to cancel it.
function interruptTurn(current) {
  current.epoch++;
  current.ignoredThrough = current.turn;
  current.inputSerial++;
  current.early = [];
  current.callerHandle?.stop();
  current.callerHandle = null;
  current.audio.interrupt();
  current.filter.interrupt();
  current.answer = null;
  current.next = [];
  current.pendingNext = [];
  // Also drops any uncommitted audio, so a new question never joins the old one.
  if (current.ws.readyState === WebSocket.OPEN) current.ws.send(JSON.stringify({ type: "replace_input" }));
}

function receive(current, event) {
  if (call !== current) return;
  if (event.type === "error") return void stop(current, "error");
  if (event.turn !== undefined && event.turn <= current.ignoredThrough) return;
  switch (event.type) {
    case "speech_started":
      current.epoch++;
      current.turn = event.turn;
      current.busy = true;
      current.revealed = false;
      current.next = [];
      current.pendingNext = [];
      current.answer = null;
      // Barge-in: the Agent truncates its reply; stop what is already scheduled here.
      current.audio.interrupt();
      if (!current.callerHandle) current.filter.interrupt();
      if (!current.scripted) current.lastQuestion = null;
      status(current.callerHandle ? "caller" : config.mode === "demo" ? "thinking" : "listening");
      render();
      break;
    case "committed": {
      const node = current.scripted ? current.exampleNode : bubble("user", "…");
      current.inputs.set(event.item_id, { node, scripted: current.scripted });
      current.scripted = false;
      if (current.inputs.size > 60) current.inputs.delete(current.inputs.keys().next().value);
      if (!current.callerHandle) status("thinking");
      break;
    }
    case "user_caption": {
      const entry = current.inputs.get(event.item_id);
      current.inputs.delete(event.item_id);
      if (!entry?.node) break;
      if (entry.scripted) entry.node.title = event.text;
      else entry.node.textContent = event.text || text("captionError");
      break;
    }
    case "knowledge": {
      current.pendingNext = nextQuestions(config.catalog, event.topic, current.lastQuestion, current.seen);
      const tag = document.createElement("span");
      tag.className = "knowledge";
      tag.textContent = `${text("knowledge")} · ${event.title}`;
      answer(current).before(tag);
      if (current.revealed) current.next = current.pendingNext;
      status("answering");
      render();
      break;
    }
    case "audio":
      if (current.callerHandle) current.early.push(event.pcm);
      else play(current, event.pcm);
      break;
    case "caption": {
      const node = answer(current);
      // The preamble and the answer are separate items in the same reply bubble.
      if (node.dataset.item && node.dataset.item !== event.item_id) node.append(" ");
      node.dataset.item = event.item_id;
      node.append(event.delta);
      $("captions").scrollTop = $("captions").scrollHeight;
      reveal(current);
      break;
    }
    case "turn_done":
    case "turn_failed":
      void complete(current, event.type === "turn_failed");
      break;
  }
}

function play(current, pcm) {
  current.audio.play(pcm);
  reveal(current);
}

async function complete(current, failed) {
  const epoch = current.epoch;
  if (failed) answer(current).textContent ||= text("turnFailed");
  reveal(current);
  status("playing");
  await current.audio.idle();
  if (call !== current || epoch !== current.epoch) return;
  current.busy = false;
  current.answer = null;
  status(config.mode === "demo" ? "idle" : current.muted ? "muted" : "ready");
  render();
}

function forwardMic(current, bytes) {
  if (call !== current || !current.sessionId || current.ws.readyState !== WebSocket.OPEN) return;
  if (current.ws.bufferedAmount > 64000) return void stop(current, "error");
  const at = Math.max(0, current.audio.context.currentTime - bytes.length / 48000);
  const frames = current.filter.accept(current.muted ? new Uint8Array(bytes.length) : bytes, at, !!current.callerHandle);
  if (!frames.length) return;
  if (current.callerHandle) {
    // The caller spoke over a sample question: drop the sample and use their speech.
    interruptTurn(current);
    current.scripted = false;
    current.lastQuestion = null;
    if (current.exampleNode) current.exampleNode.textContent = text("interrupted");
    status("listening");
  }
  for (const frame of frames) current.ws.send(frame.bytes);
}

async function enableMic(current) {
  current.micPending = true;
  render();
  try {
    await current.audio.capture(bytes => forwardMic(current, bytes));
    if (call !== current) return;
    current.mic = true;
  } catch (error) {
    console.warn("Microphone unavailable:", error.name);
    current.micDenied = true;
  } finally {
    current.micPending = false;
    if (call === current) render();
  }
}

async function connect() {
  if (call) return call;
  const current = {
    connecting: true, busy: false, mic: false, muted: false, turn: 0, ignoredThrough: 0, epoch: 0,
    inputSerial: 0, early: [], seen: new Set(), next: [], pendingNext: [], inputs: new Map(),
    revealed: false, scripted: false, filter: new MicFilter(),
  };
  current.audio = new VoiceAudio({
    onError: error => { console.error(error); void stop(current, "error"); },
    onScheduled: (samples, at) => current.filter.remember(samples, at),
  });
  call = current;
  $("captions").replaceChildren();
  status("connecting");
  render();
  try {
    // Resume audio in the click gesture; the microphone opens as soon as the call starts.
    await current.audio.context.resume();
    if (config.mode === "cloud") void enableMic(current);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Voice connection timed out.")), 45000);
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      current.ws = new WebSocket(`${scheme}://${location.host}/api/voice`);
      current.ws.binaryType = "arraybuffer";
      current.ws.onclose = () => {
        clearTimeout(timer);
        reject(new Error("Voice connection closed."));
        void stop(current, "error");
      };
      current.ws.onmessage = ({ data }) => {
        const event = JSON.parse(data);
        if (event.type === "ready") {
          clearTimeout(timer);
          current.sessionId = event.session_id;
          current.connecting = false;
          current.next = nextQuestions(config.catalog, null, null, current.seen);
          resolve();
        } else {
          receive(current, event);
        }
        if (event.type === "error") reject(new Error(event.code));
      };
    });
    status(config.mode === "demo" ? "idle" : "ready");
    render();
    return current;
  } catch (error) {
    console.error(error);
    await stop(current, "error");
    return null;
  }
}

async function ask(question, language) {
  setLocale(language);
  const current = call ?? await connect();
  if (!current || call !== current) return;
  if (current.busy || current.callerHandle) interruptTurn(current);
  const serial = ++current.inputSerial;
  current.busy = true;
  current.lastQuestion = question.id;
  current.seen.add(question.id);
  current.next = [];
  current.exampleNode = bubble("example", question.text[language], language);
  current.scripted = true;
  render();
  if (config.mode === "demo") {
    current.ws.send(JSON.stringify({ type: "ask", question: question.id, locale: language }));
    status("thinking");
    return;
  }
  try {
    const response = await fetch(`/question-audio/${language}/${question.id}.wav`, { cache: "no-store" });
    if (!response.ok) throw new Error(`Sample caller audio unavailable (${response.status}).`);
    const pcm = readPcmWave(await response.arrayBuffer());
    if (call !== current || serial !== current.inputSerial) return;
    const handle = current.audio.playCaller(pcmToFloat(pcm));
    current.callerHandle = handle;
    status("caller");
    void handle.ended.then(() => {
      if (current.callerHandle !== handle) return;
      current.callerHandle = null;
      current.filter.reset();
      // Answer audio that arrived while the caller was still speaking.
      for (const audio of current.early.splice(0)) play(current, audio);
      if (call === current && !current.revealed) status("thinking");
    });
    // Stream the sample in real time, like a caller. Without a microphone, a
    // second of silence lets the Agent's VAD detect the end of the question.
    const tail = current.mic ? 0 : 48000;
    const samples = new Uint8Array(pcm.length + tail);
    samples.set(pcm);
    const started = performance.now();
    for (let offset = 0; offset < samples.length; offset += CHUNK) {
      await delay(Math.max(0, started + offset / 48 - performance.now()));
      if (call !== current || serial !== current.inputSerial) return;
      if (current.ws.bufferedAmount > 64000) throw new Error("Upload is falling behind.");
      current.ws.send(samples.subarray(offset, Math.min(offset + CHUNK, samples.length)));
    }
  } catch (error) {
    if (call === current && serial === current.inputSerial) {
      console.error(error);
      void stop(current, "error");
    }
  }
}

$("start").addEventListener("click", () => void connect());
$("end").addEventListener("click", () => { if (call) void stop(call); });
$("mute").addEventListener("click", () => {
  if (!call) return;
  call.muted = !call.muted;
  call.filter.reset();
  if (!call.busy) status(call.muted ? "muted" : "ready");
  render();
});
addEventListener("pagehide", () => { if (call) void stop(call); });
status("idle");
render();
fetch("/api/config").then(async response => {
  if (!response.ok) throw new Error(`Configuration unavailable (${response.status}).`);
  config = await response.json();
  render();
}).catch(error => {
  console.error(error);
  status("error");
});
