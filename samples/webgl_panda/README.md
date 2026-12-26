# Meet Miso, a talking WebGL panda

Ask Miso what's growing in the tea garden. A [Foundry Voice Agent](https://learn.microsoft.com/azure/foundry/reference/voice-agent-websocket-api-reference) answers aloud while the browser animates an original 3D panda. Try a text message first, or select **Start talking** for a voice conversation.

![Miso waves while answering a question about tea shrubs and wildflowers. The conversation panel shows the spoken reply beside the 3D garden.](preview.png)

## Run locally

You'll need Node.js 22.9 or newer, Azure CLI, a WebGL 2 browser, and a Foundry project where you can invoke a realtime voice agent. Creating an agent requires additional permissions. Agent calls can incur Azure charges.

1. From `samples/webgl_panda`, run `npm ci` and `az login`.
2. Create `.env` in this folder. Replace the endpoint with the project endpoint from Foundry. To reuse an agent, set its name and skip step 3. Choose an agent with 24 kHz mono PCM16 input and output, server turn detection, and input transcription for spoken gesture cues.

   ```dotenv
   AZURE_VOICE_AGENTS_ENDPOINT=https://<account>.services.ai.azure.com/api/projects/<project>
   AZURE_VOICE_AGENTS_AGENT_NAME=miso-tea-garden
   ```

3. **Optional: create Miso.** [agent.json](agent.json) supplies the tea gardener persona, a managed realtime model, and an Azure HD voice. Check availability in your project and adjust the model and voice if needed. Replace the placeholders below with the same account and project. Running this again creates another agent version.

   ```sh
   az rest --method post --url "https://<account>.services.ai.azure.com/api/projects/<project>/agents/miso-tea-garden/versions?api-version=v1" --resource https://ai.azure.com --headers "Foundry-Features=VoiceAgents=V1Preview" "Content-Type=application/json" --body "@agent.json"
   ```

4. Run `npm start` and open **[http://127.0.0.1:8799](http://127.0.0.1:8799)**. Try **Wave**, **Celebrate**, **Curious**, **Bow**, and **Comfort** without connecting to Azure. Type “Hi Miso! What's growing in your garden?” or select **Start talking** and say “请挥手” (please wave). **Mute mic** stops capture; **End** closes the connection and stops playback.

## How it works

- [server.js](server.js) binds to loopback, checks the browser origin, and uses Azure CLI to authenticate the upstream WebSocket. The browser never receives the Azure token. This is a local development server, not a public hosting configuration.
- [app.js](app.js) waits for `session.updated` before sending text or microphone audio. It shows transcripts and clears queued playback when the user interrupts. Messages and microphone audio go to Azure with `store=false`. Use non-sensitive inputs.
- [mic.js](mic.js) schedules the reply with Web Audio and hands each piece of it to the lip sync before it is heard. It also measures the loudness of the **playing** reply, which moves the mouth when the lip sync can't load.
- [lipsync.js](lipsync.js) runs [LipSyncNet](https://huggingface.co/fatehbmz/vasdk-lipsync-net) in the browser with ONNX Runtime Web. The model hears sounds, not words: every 20 ms it gives the weights of 15 mouth shapes, whatever the voice. Edit `SHAPES` to change how Miso's mouth makes them. The button at the top switches between LipSyncNet and loudness. No audio leaves the page for this. The first visit downloads the 306 KB model and a 15 MB runtime.
- [motion.js](motion.js) loads [miso.glb](miso.glb), an original Blender model, with Three.js. It moves named parts such as `Head`, `Lip`, and `ArmR`. Edit the `cues` list to map more words to gestures. These are local keyword matches, not emotion recognition.

## Compare the two mouths

Open **[http://127.0.0.1:8799/compare.html](http://127.0.0.1:8799/compare.html)** and choose a recording of speech: two pandas say it, one mouth following loudness and one LipSyncNet. **Play and record** saves both, with the sound, as a video. This page doesn't connect to Azure.

## Browser check

With the server running and Microsoft Edge installed, run `npm run check:browser -- "path/to/greeting.wav"` in a second terminal. Use a short, non-sensitive spoken greeting. The check sends a typed turn and the WAV as simulated microphone input to the configured agent. It checks the gesture controls, transcript, audio playback, and disconnect behavior without using the physical microphone.

`npm run check:lip-sync` checks the lip sync alone, without calling Azure. Set `BROWSER_PATH` to use another Chromium browser than Edge.

## Model license

`lipsync_net.onnx` is [LipSyncNet](https://huggingface.co/fatehbmz/vasdk-lipsync-net) from [VASDK](https://github.com/fatehmtd/VASDK), under the [Apache License 2.0](lipsync_net.LICENSE.txt).
