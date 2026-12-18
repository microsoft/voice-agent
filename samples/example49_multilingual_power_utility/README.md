# Multilingual power utility Voice Agent (Cantonese, Mandarin, English)

A phone-shaped browser sample for a **Foundry Voice Agent** that answers
electricity customer questions for **Harbour Power Demo**, a fictional Hong
Kong power company. Callers can switch freely between **Hong Kong Cantonese,
Mandarin and English** within one call, even on a follow-up about the same
subject, and hear each answer in the language they just used, from **one
voice without a fixed locale**.

**Entirely fictional:** the company, app, policies, deadlines, amounts and
FAQ text are invented and synthetic. No real utility, customer record,
payment or outage system is connected. The Agent has one read-only tool, a
small FAQ knowledge base served by a local MCP server.

The sample demonstrates:

- Per-turn language detection with a multilingual Dragon HD Omni voice that
  pronounces each sentence from its characters.
- A remote MCP knowledge tool whose `spoken_language` argument selects the
  script-matched FAQ (Traditional for Cantonese, Simplified for Mandarin).
- The Voice Agent MCP event order, fixed per-language preambles and
  interruption at any time.
- Hands-free calling: the microphone opens when the call starts, and
  suggested questions are spoken into the same call by a synthesized caller.

## Architecture

```mermaid
sequenceDiagram
    participant UI as Browser
    participant Local as Loopback Python server
    participant Agent as Reader's Foundry Voice Agent
    participant MCP as knowledge/mcp_server.py (public HTTPS)
    UI->>Local: Start call
    Local->>Agent: Read back and validate the pinned saved definition
    Local->>Agent: Open voice WebSocket with x-agent-version-override
    Agent->>MCP: tools/list (project connection adds x-mcp-key)
    Agent-->>Local: session.updated, mcp_list_tools.completed
    Local-->>UI: ready (microphone audio is forwarded only now)
    UI->>Local: 24 kHz PCM16 from the microphone or a sample caller
    Local->>Agent: input_audio_buffer.append
    Agent-->>Local: Preamble audio, then response.done(output=[mcp_call])
    Agent->>MCP: lookup_faq(topic, spoken_language)
    Agent-->>Local: mcp_call result, then the spoken answer in a new response
    Local-->>UI: Knowledge tag, captions and audio
```

The Agent owns turn detection, the language decision, tool calls, response
creation and truncation. The local server never sends instructions,
`session.update`, `response.create` or tool output. It only relays audio,
replaces the turn in progress when the user clicks a question or speaks over
a sample caller, and projects events for the page. Credentials stay on the server.

## Why the Agent is configured this way

These settings come from repeated live testing of mixed-language calls.

| Setting | Reason |
| --- | --- |
| `gpt-realtime-2.1` with voice `zh-HK-Hiumaan:DragonHDOmniV2Neural` and **no `voice_locale`** | The Omni voice chooses Cantonese, Mandarin or English pronunciation sentence by sentence from the text. A fixed `voice_locale` would read every reply in one language. |
| Agent created with REST by `setup_agent.py` | `azd` infers `voice_locale` from the voice name. Setup sends the definition exactly as written, reads the saved version back and refuses any `voice_locale`. The server repeats this check on every call. |
| Language decided afresh on **every** turn | Callers switch languages on follow-ups. The instructions list Mandarin and Cantonese marker words and forbid carrying the previous turn's language over. |
| `spoken_language` is an explicit MCP argument | The model must state its language decision in the tool call. The MCP server returns the FAQ in the matching script, with a `reply_in` instruction first. Returning Traditional text for a Mandarin turn invites the model to copy it, and the voice then reads the Mandarin answer in Cantonese. |
| Every Cantonese sentence contains a Cantonese character | The voice reads a sentence without Cantonese-specific characters, such as "可以。", in Mandarin. The instructions require words such as 係、喺、嘅、㗎. The same rule applies to the sample caller lines. |
| Fixed preambles per language | `gpt-realtime-2.1` may speak a short preamble (commentary) before a tool call. Cantonese uses "等我幫你睇下先。" or "好呀，等我幫你睇下先。", Mandarin uses "好的，我帮你查一下。", and English uses "Let me check that for you.". Improvised wording such as "好呀，等我查下。" was read in Mandarin. |
| `response_scheduling: when_idle` | The lookup result is spoken after the preamble finishes, in a response created automatically by the Agent. |

**MCP event order.** For a lookup the Agent sends `response.done` whose
`output` contains the `mcp_call`, then `response.mcp_call.completed`, then
`response.output_item.done` with the tool output, and only then creates a
new response with the spoken answer. `voice_bridge.py` does not treat the first
`response.done` as the end of the turn.

## Prerequisites and installation

Requires Python **3.11+** and, for the JavaScript tests, Node.js **22+**. Use a
current Edge or Chrome browser with AudioWorklet. The printed loopback URL is
a secure context for the microphone. The application is intentionally
loopback-only and serves one call at a time; it is not a hosted gateway.

With [uv](https://docs.astral.sh/uv/), from the repository root:

```bash
cd samples/example49_multilingual_power_utility
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Or with `venv` and pip:

```bash
cd samples/example49_multilingual_power_utility
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

On Windows PowerShell, use `.\.venv\Scripts\python.exe` instead of
`.venv/bin/python` in this and the following commands.

## Preview the UI without Azure

```bash
.venv/bin/python server.py --demo
```

Open **http://127.0.0.1:8767**, choose an interface language and click a
popular question, then try a follow-up in another language.
**The offline preview shows the FAQ entry as captions only.** It does not
request the microphone, recognize speech, invoke a model or play audio.
Use `--port <unused-port>` if 8767 is occupied.

## 1. Run the knowledge MCP server

The Agent calls the MCP server from the cloud, so it needs a **public HTTPS
URL**. The server is stateless and read-only, and it requires the
`x-mcp-key` header unless you explicitly start it with `--allow-anonymous`.

Generate a key and keep it private:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

### Option A: local server with a dev tunnel (quick testing)

Install [dev tunnels](https://learn.microsoft.com/azure/developer/dev-tunnels/get-started),
sign in, and create a tunnel for port 8000:

```bash
devtunnel create --allow-anonymous
devtunnel port create <tunnel-id> -p 8000
devtunnel host <tunnel-id>
```

The tunnel prints a URL such as `https://<tunnel-id>-8000.<region>.devtunnels.ms`.
In another terminal, start the server with that host name allowed:

```bash
MCP_KEY=<key> MCP_ALLOWED_HOSTS=<tunnel-id>-8000.<region>.devtunnels.ms \
  .venv/bin/python knowledge/mcp_server.py --port 8000
```

`--allow-anonymous` on the tunnel only lets Foundry reach it; the MCP server
still rejects requests without the key. Check it with
`curl https://<tunnel-host>/healthz`. Stop the tunnel when you are done.

### Option B: Azure Container Apps (longer-lived)

`knowledge/Dockerfile` builds a small image that listens on port 8000. For
example, with the Azure CLI `containerapp` extension:

```bash
az containerapp up -n harbour-power-faq -g <resource-group> -l <region> \
  --source knowledge --ingress external --target-port 8000
az containerapp secret set -n harbour-power-faq -g <resource-group> --secrets mcp-key=<key>
FQDN=$(az containerapp show -n harbour-power-faq -g <resource-group> \
  --query properties.configuration.ingress.fqdn -o tsv)
az containerapp update -n harbour-power-faq -g <resource-group> \
  --set-env-vars MCP_KEY=secretref:mcp-key MCP_ALLOWED_HOSTS=$FQDN
```

The first revision exits until `MCP_KEY` is set. The MCP URL is
`https://$FQDN/mcp`. Delete the app when you no longer need it.

## 2. Create a project connection for the key

The Agent's MCP tool references a Foundry project connection that stores the
`x-mcp-key` header, so the key never appears in the Agent definition. Create
a custom-keys MCP connection in your project, for example with ARM:

```bash
az rest --method put \
  --url "https://management.azure.com/subscriptions/<subscription-id>/resourceGroups/<resource-group>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>/connections/harbour-power-faq?api-version=2025-06-01" \
  --body '{"properties": {"category": "RemoteTool", "authType": "CustomKeys",
    "target": "https://<public-host>/mcp", "isSharedToAll": false,
    "credentials": {"keys": {"x-mcp-key": "<key>"}},
    "metadata": {"ApiType": "MCP", "Description": "Synthetic Harbour Power Demo FAQ"}}}'
```

Avoid leaving the key in your shell history; for example, write the body to a
private file and pass `--body @file.json`. If you started the MCP server with
`--allow-anonymous`, you can skip the connection and leave
`POWER_MCP_CONNECTION` empty.

## 3. Permissions

- To create the Agent: permission to create and enable Voice Agents in the
  project. To create the connection: write access to project connections on
  the Foundry resource (an ARM management-plane operation), for example
  Contributor or Owner.
- To **use** the Agent, each person needs **Foundry User** (formerly Azure AI
  User) on the **project**, and a role on the Foundry resource (**account**)
  that includes the `voicelive/capabilities/read` data action, such as
  **Cognitive Services Speech User** or **Foundry User** assigned at the
  account. Without the account-level role, the Foundry portal reports an
  error when the Agent is opened.
- To generate the sample caller audio: **Cognitive Services Speech User** on
  the Speech resource you use.

See [Foundry RBAC](https://learn.microsoft.com/azure/ai-foundry/concepts/rbac-azure-ai-foundry).

## 4. Create the Agent in your project

Copy `.env.example` to `.env` (`[ -f .env ] || cp .env.example .env`) and set
your own values:

```dotenv
AZURE_AI_PROJECT_ENDPOINT=https://<account>.services.ai.azure.com/api/projects/<project>
AZURE_CREDENTIAL_MODE=cli
POWER_AGENT_BINDINGS=bindings.local.json
POWER_MCP_URL=https://<public-host>/mcp
POWER_MCP_CONNECTION=harbour-power-faq
```

Sign in with `az login`. `cli` uses Azure CLI credentials; `default` uses
`DefaultAzureCredential`. The project must support `gpt-realtime-2.1` and the
Dragon HD Omni voice; availability depends on region and rollout.

Inspect the plan first. It makes **no Azure requests**:

```bash
.venv/bin/python setup_agent.py
```

Then create the Agent:

```bash
.venv/bin/python setup_agent.py --create
```

`--create` creates, reads back and enables one managed Voice Agent named
`harbour-power-demo-<random>`. It does not create a project, connection,
model deployment or container app. The script writes the Agent name to the
ignored `bindings.local.json` **before** its first Azure request, so rerunning
after a failure reuses the same name. When the definition, MCP URL or
connection changes (for example, a new tunnel URL), rerun it to publish a new
version; with current bindings it makes no Azure changes. The server refuses
outdated bindings and pins the bound version on every call.

## 5. Generate the sample caller audio (optional)

The suggested questions are played by a synthesized caller and streamed into
the call as microphone-like audio, so the Agent hears them exactly like a real
caller. The audio is not committed; generate it with your own Speech resource:

```bash
.venv/bin/python build_question_audio.py
```

By default the script uses the Speech endpoint of the Foundry resource in
`AZURE_AI_PROJECT_ENDPOINT`
(`https://<account>.cognitiveservices.azure.com/tts/cognitiveservices/v1`)
with Microsoft Entra ID, using the same `AZURE_CREDENTIAL_MODE` as setup. Set
`SPEECH_TTS_ENDPOINT` to use another resource.
It writes 66 WAV files (22 questions in three languages) with the
`zh-HK-WanLung:DragonHDOmniV2Neural` caller voice to the ignored
`question-audio/` folder, and skips unchanged files on later runs. Use
`--question moving --locale zh-CN` to generate a subset. Without these files,
the suggestions are disabled and you can still talk through the microphone.

## 6. Talk to the Agent

```bash
.venv/bin/python server.py
```

Open the printed loopback URL and allow the microphone. Use a headset.

- **Start call** opens the microphone as soon as the call is connected.
  Microphone audio is forwarded only after the service confirms the saved
  model, voice (without a locale), 24 kHz PCM, automatic turns and the MCP
  tool list.
- Click a popular question, or a follow-up in **粵 / 普 / EN**, to hear the
  synthesized caller ask it. Follow-ups are curated from `questions.json`
  for the answered topic, not generated by the model.
- Speak or click at any time to interrupt. Clicking a question, or speaking
  over a sample caller, cancels the active response, stops local playback and
  clears any audio the Agent has not yet committed, so the new question is
  never joined to the previous one.
- Each answer shows the FAQ entry it used as a **Knowledge** tag.

Example requests: "我想用轉數快交電費，要點做㗎？", "原来住处剩下的押金能转到新住处吗？",
"What should I do in a power cut?". Try switching languages on follow-ups.

The browser requests echo cancellation and noise suppression. It also
discards microphone frames that strongly correlate with audio it has just
played, so a reply or a sample caller is not taken as a new question.

## Fictional data and privacy

`knowledge/faq.json` contains 15 synthetic topics (bills, e-bills, payment,
autopay, late payment, payment help, estimated bills, meter readings, smart
meters, moving, deposits, account numbers, outages, customer service, new
accounts) written separately in Traditional Chinese, Simplified Chinese and
English. It does not describe any real company. Do not provide real account
numbers or personal information.

`store: false` disables configured conversation persistence for the Agent; it
does not promise zero Azure telemetry or retention under the service terms.
The local server does not persist audio, captions or transcripts and does not
log raw service error messages. Keep `.env`, `bindings.local.json` and the
MCP key private. The UI and icons are self-authored; no third-party logos,
fonts or UI libraries are included.

## Validation and limitations

From this sample directory:

```bash
.venv/bin/python -m unittest discover -s . -p "test_*.py" -q
node --test test_ui.mjs test_audio.mjs
.venv/bin/python setup_agent.py
```

The offline tests cover the FAQ script per language, Cantonese characters in
every Cantonese caller line, the definition without `voice_locale`, readback
validation, resumable setup and new versions, MCP key enforcement and
localized tool output, the MCP event order, interruption and sample
replacement, loopback/origin checks, the offline preview, follow-up
selection, WAV parsing, the echo filter and bounded playback.

The sample was also exercised against a live Voice Agent through a dev
tunnel: repeated calls alternating Cantonese, Mandarin and English sample
callers, including a Mandarin follow-up right after a Cantonese question, and
a click interruption followed by a question in another language. These live
checks are not part of the automated tests; validate your own project,
microphone and speakers before relying on the audio experience.

Known limitations:

- **Preamble language after an interruption.** If the caller interrupts and
  switches language, the preamble of the next reply can occasionally stay in
  the previous language and carry the whole turn with it. Ask again in the
  intended language, or say "請用廣東話", "请用普通话" or "please answer in
  English".
- Language detection is the model's decision. Short or mixed utterances can
  be answered in the previous language, and in live testing a clear Mandarin
  question was occasionally answered in English even though it was
  transcribed correctly. Captions show the text the Agent
  spoke; they are not an independent check of pronunciation.
- One local call at a time, no authentication beyond loopback access, and
  no remote deployment of the web application.
