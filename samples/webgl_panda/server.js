import { execFile } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { extname } from 'node:path';
import { promisify } from 'node:util';
import { WebSocket, WebSocketServer } from 'ws';

const port = 8799;
const host = `127.0.0.1:${port}`;
const project = process.env.AZURE_VOICE_AGENTS_ENDPOINT?.replace(/\/$/, '');
const agent = process.env.AZURE_VOICE_AGENTS_AGENT_NAME || 'miso-tea-garden';
if (
  !/^https:\/\/[a-z0-9-]+\.services\.ai\.azure\.com\/api\/projects\/[\w.-]+$/i.test(project) ||
  !/^[\w-]+$/.test(agent)
) {
  throw Error('Set a Foundry project endpoint and agent name in .env. See README.md.');
}
const endpoint = new URL(`${project}/agents/${agent}/endpoint/protocols/voice?api-version=v1&store=false`);
endpoint.protocol = 'wss:';

async function agentToken() {
  const args = [
    'account',
    'get-access-token',
    '--scope',
    'https://ai.azure.com/.default',
    '--query',
    'accessToken',
    '-o',
    'tsv',
  ];
  const windows = process.platform === 'win32';
  const { stdout } = await promisify(execFile)(
    windows ? 'cmd.exe' : 'az',
    windows ? ['/d', '/c', 'az', ...args] : args,
    { windowsHide: true, timeout: 20000 },
  );
  return stdout.trim();
}

// Only expose the browser entry points, the Three.js modules imported by the loader and the ONNX runtime.
const files = new Map(
  [
    'index.html',
    'app.js',
    'motion.js',
    'mic.js',
    'lipsync.js',
    'lipsync_net.onnx',
    'compare.html',
    'compare.js',
    'miso.glb',
    'style.css',
  ].map((name) => ['/' + name, name]),
);
for (const file of ['ort.wasm.bundle.min.mjs', 'ort-wasm-simd-threaded.wasm']) {
  files.set('/ort/' + file, 'node_modules/onnxruntime-web/dist/' + file);
}
for (const file of [
  'build/three.module.js',
  'build/three.core.js',
  'examples/jsm/loaders/GLTFLoader.js',
  'examples/jsm/utils/BufferGeometryUtils.js',
]) {
  files.set('/three/' + file, 'node_modules/three/' + file);
}
const mime = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript',
  '.mjs': 'text/javascript',
  '.wasm': 'application/wasm',
  '.onnx': 'application/octet-stream',
  '.css': 'text/css',
  '.glb': 'model/gltf-binary',
};
const server = createServer(async (req, res) => {
  if (req.url === '/favicon.ico') return res.writeHead(204).end();
  const file = files.get(req.url === '/' ? '/index.html' : req.url);
  if (!file || req.headers.host !== host || req.method !== 'GET') return res.writeHead(404).end();
  try {
    const bytes = await readFile(new URL(file, import.meta.url));
    res.writeHead(200, {
      'Content-Type': mime[extname(file)],
      'Cache-Control': 'no-store',
      'Content-Security-Policy': `default-src 'self'; script-src 'self' 'nonce-miso' 'wasm-unsafe-eval'; connect-src 'self' ws://${host}; frame-ancestors 'none'`,
    });
    res.end(bytes);
  } catch (error) {
    console.error(file, error.code);
    res.writeHead(500).end('Missing app asset');
  }
});
const sockets = new WebSocketServer({
  server,
  path: '/talk',
  maxPayload: 65536,
  verifyClient: ({ origin, req }) => origin === `http://${host}` && req.headers.host === host,
});

function sendInput(upstream, data, binary) {
  const post = (event) => upstream.send(JSON.stringify(event));
  if (binary) {
    if (!data.length || data.length % 2) throw Error('Expected PCM16 audio');
    return post({ type: 'input_audio_buffer.append', audio: data.toString('base64') });
  }
  const text = data.toString().trim();
  if (!text || text.length > 1500) throw Error('Enter 1–1500 characters');
  post({
    type: 'conversation.item.create',
    item: { type: 'message', role: 'user', content: [{ type: 'input_text', text }] },
  });
  post({ type: 'response.create' });
}

sockets.on('connection', async (client) => {
  let ready = false;
  const send = (event) => {
    if (client.readyState === WebSocket.OPEN) client.send(JSON.stringify(event));
  };
  function fail(message) {
    send({ type: 'error', error: { message } });
    client.close();
  }
  client.on('error', () => client.terminate());
  let token;
  try {
    token = await agentToken();
  } catch {
    return fail('Azure CLI sign-in failed. Run az login and reconnect.');
  }
  if (client.readyState !== WebSocket.OPEN) return;
  const upstream = new WebSocket(endpoint, {
    headers: { Authorization: `Bearer ${token}`, 'Foundry-Features': 'VoiceAgents=V1Preview' },
    handshakeTimeout: 15000,
  });
  client.on('close', () => upstream.close());
  upstream.on('error', (error) => fail('Voice Agent: ' + error.message));
  upstream.on('close', () => client.close());
  upstream.on('message', (data) => {
    const event = JSON.parse(data.toString());
    // Wait for the saved agent settings, not the initial session defaults.
    if (event.type === 'session.updated') ready = true;
    if (event.type === 'error') return fail(event.error.message);
    if (event.type === 'response.done' && event.response.status === 'failed')
      return fail(event.response.status_details?.error?.message || 'Voice response failed');
    send(event);
  });
  client.on('message', (data, binary) => {
    if (!ready || upstream.readyState !== WebSocket.OPEN) return fail('Agent is not ready');
    try {
      sendInput(upstream, data, binary);
    } catch (error) {
      fail(error.message);
    }
  });
});
server.listen(port, '127.0.0.1', () => console.info(`Miso: http://${host}`));
