# Foundry GPT Live with the Azure AI Projects Python SDK

English-teacher voice samples that create or reuse agents in an existing Foundry
project, stream microphone audio through a GPT Live session, and display user/agent
transcripts, all with the Azure AI Projects SDK. They cover all three ways GPT Live can
delegate work:

| Delegation | Sample | Who answers |
| --- | --- | --- |
| Responses (`responses`) | `response_delegation.py` | A Responses model deployment that Foundry calls. |
| Foundry-managed agent (`foundry_managed_agent`) | `prompt_agent_delegation.py`, `prompt_agent_delegation_tools.py` | A versioned prompt agent that Foundry runs; the tools sample adds an MCP calculator and a local function. |
| Client (`client`) | `client_delegation.py` | This app: it reads the computer's clock or adds two whole numbers, and replies on the Live session. |

`managed_model.py` uses Responses delegation too, but on a **managed GPT Live model** that Voice Live
hosts (`model_type: managed`, for example `gpt-live-1-datazone`), so the project needs no GPT Live or
Responses deployment; see [Managed GPT Live model](#managed-gpt-live-model).

Every agent also has a **greeting** and **structured inputs**: the learner's name and
English level personalize the instructions and the greeting for each session (see
[Greeting and structured inputs](#greeting-and-structured-inputs)). With Responses or
Foundry-managed delegation you can also **type** a message instead of speaking (see
[Typed messages](#typed-messages)). The Agent area has separate **GPT Live** and
**Delegation** panes; delegation IDs, status, and guidance appear in the Delegation pane.

Agents are defined with the SDK's typed `VoiceAgentLiveDefinition` and
`PromptAgentDefinition` models and created, read back, and deleted through
`AIProjectClient.agents`. Audio sessions use the SDK's Live WebSocket client,
`AIProjectClient.beta.voice_agents.live.connect(...)`, with the same credential.
`requirements.txt` installs `azure-ai-projects[voice]` 2.11.0 or later from PyPI, the
first release with these GPT Live APIs.

The samples send and receive Live messages only through the SDK; they do not use the
OpenAI SDK. The SDK returns generated models for known Live events and plain dicts for
any event it does not model yet. Both are mappings, so the samples dispatch on
`event.get("type")`. Every event these samples handle is modeled except
`session.delegation.done`, which Foundry sends when a managed delegation finishes
(`delegation_id`, `status`, `error_code`, `response_id`); the samples show it as the
delegation's final status.

## Files

| File | Description |
| --- | --- |
| `response_delegation.py` | Checks deployments, runs the voice conversation, and prints its ID and download command. |
| `prompt_agent_delegation.py` | Creates a prompt agent first, creates a GPT Live voice agent pinned to it, and runs the shared voice conversation. |
| `prompt_agent_delegation_tools.py` | Adds a server-executed MCP calculator and a client-executed current date/time function to the managed prompt agent. |
| `client_delegation.py` | Creates a GPT Live agent with client delegation and answers its delegations in this app. |
| `managed_model.py` | Creates a GPT Live agent on a managed GPT Live model with a managed Responses backend, a local current date/time function, noise suppression, and echo cancellation; talks through the microphone or a WAV file. |
| `audio_common.py` | Captures microphone audio and plays the agent's response. |
| `transcript_common.py` | Independently scrollable GPT Live, Delegation, and User terminal panes. |
| `../../download_conversation_artifacts.py` | Shared downloader for conversation JSON, per-item audio, and merged audio; it detects GPT Live agents. |
| `requirements.txt` | Required Python packages and versions, including the Projects SDK 2.11.0 or later. |
| `../.env.example` | Configuration template, shared with the [JavaScript sample](../js/README.md). |
| `../.env` | Your local project, agent, deployment, and subscription settings; git-ignored and shared with the JavaScript sample. |

## How to run

Requires Python 3.11+, Azure CLI, a microphone/headset, and a Foundry project with the
Voice Agents / GPT Live preview, a GPT Live deployment, and a Responses deployment.
On Linux, install the PortAudio runtime (`libportaudio2` on Ubuntu/Debian).

These samples use their own virtual environment, `samples/gpt_live/python/.venv`, with
pinned packages, not the shared repository-root `.venv`. From the repository root, in
PowerShell:

```powershell
az login
if (-not (Test-Path -LiteralPath samples\gpt_live\python\.venv\Scripts\python.exe)) { python -m venv samples\gpt_live\python\.venv }
$py = "samples\gpt_live\python\.venv\Scripts\python.exe"
& $py -m pip install --index-url https://pypi.org/simple -r samples\gpt_live\python\requirements.txt
if (-not (Test-Path -LiteralPath samples\gpt_live\.env)) { Copy-Item samples\gpt_live\.env.example samples\gpt_live\.env }
```

The commands below use `$py` from this block.

In `samples/gpt_live/.env`, set `FOUNDRY_PROJECT_ENDPOINT`. Authentication uses
your `az login` account through `AzureCliCredential`, with automatically refreshed
Entra tokens for agent management and the Live WebSocket handshake. No API keys or manually
copied tokens are needed. If you have multiple signed-in subscriptions, set
`AZURE_SUBSCRIPTION_ID` to select the right account without changing the CLI default.

To use an existing GPT Live agent, set `AGENT_NAME=your-agent-name` in `.env`.
Its latest version and saved configuration are used without creating, updating,
or deleting the agent. The deployment variables below are ignored in this mode.

Leave `AGENT_NAME` blank to create a new English-teacher agent, and configure both
deployments:

```dotenv
GPT_LIVE_DEPLOYMENT=YOUR-GPT-LIVE-DEPLOYMENT
RESPONSE_DELEGATION_DEPLOYMENT=YOUR-DELEGATION-DEPLOYMENT
```

If you used the older sample, rename `GPT_LIVE_DELEGATION_DEPLOYMENT` in your
local `.env` to `RESPONSE_DELEGATION_DEPLOYMENT`, and run
`response_delegation.py` instead of `foundry_gpt_live_openai_sdk.py`.

Both names are required for new self-deployed agents. Existing agents' saved deployments are
checked instead. The sample does not create deployments. Never commit `.env`.

Run:

```powershell
& $py samples\gpt_live\python\response_delegation.py
```

Wait for **Ready**, speak into your microphone, and press **Ctrl+C** to stop.
Text starts at the top of each pane and fills downward.
Scroll each pane with the mouse wheel, or use **Tab / Shift+Tab** to focus it and
**arrows / PgUp / PgDn / Home** to scroll. **End** resumes following new text.
Scrolling one pane does not move the others; full history remains after exit.
New agents are kept by default; add `--auto-delete` to delete only an agent created
by this run. Existing agents are never deleted, even with `--auto-delete`.

New agents are created with `store=True`. When `AGENT_NAME` is set, the existing
agent's storage policy is left as-is; no session override or agent update is sent.
After close, if a persisted conversation ID is returned,
the sample prints the Foundry conversation ID and a command for the shared
`samples/download_conversation_artifacts.py`; it does not download anything itself.
Run that command from the repository root, with `AZURE_VOICE_AGENTS_ENDPOINT` set to the
same value as `FOUNDRY_PROJECT_ENDPOINT` (for example,
`$env:AZURE_VOICE_AGENTS_ENDPOINT = "<your FOUNDRY_PROJECT_ENDPOINT>"` in PowerShell).
It uses this environment's Python, which has every package the downloader needs, and
signs in with your `az login` account.

The downloader sees that the agent uses `sub_protocol: live` and reads the GPT Live
conversation routes (`AIProjectClient.beta.voice_agents.live_conversations`). It waits
until the conversation is `completed`, then saves to `voice-agent-output/<conversation-id>/`:

- `conversation.json`: the conversation and its ordered items: `input` (what the
  learner said), `output` (what GPT Live said), each with `transcription` and `audio`
  metadata, and `delegation` items with the backend's `output`.
- `turns/*.wav`: one mono clip per speech item that the service aligned with the
  recording. It may omit a clip it cannot align; the downloader names those items.
- `merged.wav`: the whole session in stereo, learner on the left channel and the agent
  on the right.

Keep the agent (omit `--auto-delete`) if you want to download later.

On macOS/Linux, also run from the repository root: use `python3` to create
`samples/gpt_live/python/.venv` if needed, `samples/gpt_live/python/.venv/bin/python` for
install/run commands, and `/` path separators. Keep `.env` in `samples/gpt_live/`, not in the
environment directory; the Python and JavaScript samples read the same file.

## Native MCP with Responses delegation

Keep `AGENT_NAME` blank. Run `python response_delegation.py --mcp --auto-delete` for your own
deployments, or `python managed_model.py --mcp --auto-delete` for Voice Live's managed models.
Ask “Search Microsoft Learn for Azure Functions triggers and explain them in simple English.”
The Delegation pane shows remote tool activity, not the raw tool result. On a managed model the
local date/time function stays available alongside the MCP server.

The `--mcp` flag adds `LiveMCPToolInputParam` to `delegation.responses.tools`, **not** the root
agent tools. The Responses backend calls Microsoft Learn directly. The sample skips approval
only for the explicitly allowed, read-only `microsoft_docs_search` tool. Do not send sensitive
queries or put credentials in the agent definition. For tools needing review, handle
`mcp_approval_request` explicitly, return `mcp_approval_response` with `connection.response.item.create`,
then call `connection.response.create()` after all decisions. This sample stops rather than
automatically approving an unexpected request.

For authenticated lookups, use [`--foundry-iq` or `--toolbox`](../README.md#foundry-iq-and-toolbox-with-responses-delegation)
with a project connection or pinned toolbox version. Both model sources support these flags.

## Greeting and structured inputs

Every voice agent these samples create declares two structured inputs and a template
greeting that uses them:

```json
{
  "structured_inputs": {
    "learner_name": {"description": "What the teacher calls the learner.", "default_value": "friend"},
    "level": {
      "description": "The learner's English level.",
      "default_value": "intermediate",
      "schema": {"type": "string", "enum": ["beginner", "intermediate", "advanced"]}
    }
  },
  "instructions": "... The learner's name is {{learner_name}}, and their English level is {{level}}. ...",
  "greeting": {"type": "template", "text": "Hi {{learner_name}}! I'm your English teacher. What would you like to practice today?"}
}
```

Each session supplies the values when it connects, with
`live.connect(..., structured_inputs={"learner_name": ..., "level": ...})`; the SDK sends
them as JSON in the handshake query. Foundry fills them into the instructions and the
greeting, and GPT Live speaks the greeting as soon as the session starts. Choose the
values with `--learner-name` (default `Alex`) and `--level` (default `intermediate`) on
any sample:

```powershell
& $py samples\gpt_live\python\response_delegation.py --learner-name Mei --level beginner
```

The sample prints the inputs it sends. With `AGENT_NAME`, only the inputs that agent
declares are sent; an agent that declares none gets none.

## Typed messages

Below the panes is a text box. Once the session is ready, press **Tab** until the text box
has focus, type a message, and press **Enter**. The message appears in the User pane as
`[typed] ...`; the backend answers it and GPT Live speaks the reply, so you can mix typing
and speaking in one lesson.

A typed message goes to the session's **backend**, not to the voice model. The sample sends
a user message item, then asks the backend to answer it:

```python
await connection.response.item.create(
    item={"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]},
    event_id=item_id,
)
await connection.response.create(event_id=run_id)
```

The same two commands work with both backends:

- **Responses delegation** (`response_delegation.py`): GPT Live delegates the message to the
  Responses model and speaks its answer.
- **Foundry-managed agent** (`prompt_agent_delegation.py`, `prompt_agent_delegation_tools.py`):
  Foundry runs the prompt agent with the message, and GPT Live speaks the accepted guidance.

The `session.delegation.created` event that answers a typed message names the `response.create`
event ID in `client_event_id`, so the Delegation pane labels it **(typed message)**. If the
service rejects a typed message (for example, `typed_input_too_large`), the error names that
event ID too; the sample shows it in the status line and the lesson continues. Other errors
still end the session.

**Client delegation** has no backend to answer typed messages: the service rejects
`response.create` for it, so `client_delegation.py` keeps the text box disabled and says why.

## Managed prompt-agent delegation

Use the same environment, dependencies, and `az login` setup above. The project
must support GPT Live **Foundry-managed delegation with tagged-text results**.
Both agents are created in that same project; cross-project delegation is not used.
Set both `GPT_LIVE_DEPLOYMENT` and `RESPONSE_DELEGATION_DEPLOYMENT` in `.env`.
Here the latter is the **text-model deployment for the prompt agent**, not a
direct Responses backend.

From the repository root, run:

```powershell
& $py samples\gpt_live\python\prompt_agent_delegation.py
```

This sample always creates two fresh agents; it ignores `AGENT_NAME` and leaves
existing agents untouched. The voice agent has the same greeting and structured inputs:

1. Create an English-teacher **prompt agent** with plain-text output and versioned
   instructions requiring `[commentary]` and optional `[thinking]` sections.
2. Create a **GPT Live voice agent** with `store=True` and the prompt's exact
   returned version:
   ```json
   {
     "delegation": {
       "type": "foundry_managed_agent",
       "agent_name": "<created-prompt-agent>",
       "agent_version": "<returned-prompt-version>"
     }
   }
   ```
   The result format defaults to `tagged_text`, matching the demo portal.
3. Connect through the SDK's Live client. Foundry executes the prompt agent and
   forwards accepted guidance; the client only streams audio and displays events.

Ask: **"Please correct my English: I goed to school yesterday. Explain why."**
The service emits `session.delegation.created` with
`delegation.target="foundry_managed_agent"` as an ownership notification, not a
request for the client to execute the prompt agent. Native `client` or `responses`
targets are rejected in managed mode; no fallback executor is started.
The prompt agent's Responses stream then arrives as `response.event` with that
delegation ID, and the Delegation pane shows its status and raw tagged-text output.
Foundry validates that output and appends accepted sections to GPT Live itself;
each `session.commentary.appended` or `session.thinking.appended` acknowledgment
marks the delegation as forwarded. These acknowledgments carry no text or
delegation ID, so the sample attributes them to the latest delegation. When the
delegation finishes, Foundry sends `session.delegation.done` with its final status.
The `[thinking]` section is factual background, not private reasoning. Backend
guidance is kept separate from the transcript of what GPT Live says. Backend
failures stay visible without a client-side retry or fallback executor.

Add `--create-only` to create and keep both agents without opening the microphone.
Otherwise, press **Ctrl+C** to finish. Both agents are kept by default; add
`--auto-delete` to delete only this run's agents on exit, voice agent first.
It also cleans up the prompt agent if voice-agent creation fails. Keep both
agents if you want to reconnect or download the voice conversation later.
`response_delegation.py` can reconnect using `AGENT_NAME=<created-voice-agent>`.

Prompt/backend conversations follow their own persistence policy, independently
of the voice agent's `store` setting. The sample does not set `store` on the prompt
definition. `--auto-delete` deletes the two agent resources; it is not a separate
purge of backend responses or conversations.

## Managed prompt agent with MCP and local function tools

Use the same setup and `.env`, then run:

```powershell
& $py samples\gpt_live\python\prompt_agent_delegation_tools.py
```

The new prompt agent has two tools:

- **MCP calculator:** the public, unauthenticated
  `https://voice-mcp-auth-tests.graysky-8afcdfd2.eastus2.azurecontainerapps.io/noauth/mcp`
  server. Only its `add(a, b)` tool is exposed; both arguments are integers.
  Foundry calls this server directly, with `require_approval="never"` and no
  credentials. This test endpoint is not a production dependency.
- **`get_current_datetime`:** a local Python function returning the sample
  computer's current local time, timezone, and corresponding UTC time as ISO 8601
  timestamps with UTC offsets. It takes no arguments.

Try **"What is 17 plus 25?"**, **"What is the current date and time?"**, or
**"Add 17 and 25, and tell me the current date and time."**

This still uses `foundry_managed_agent`, not client delegation or a direct
Responses fallback. It requires a backend deployment with **managed client-function
continuation** support. The client collects completed `function_call` items from
`response.event` observations, waits for `response.completed`, submits each
`function_call_output` using `connection.response.item.create`, then sends one
`connection.response.create` to resume the same managed delegation. Foundry owns
the prompt-agent conversation and forwards only validated tagged-text guidance
to GPT Live; the client never speaks raw tool output.

Keep the script running to execute the local clock function. `--create-only` and
`--auto-delete` behave as in the original managed example, but creating the agents
alone does not prove that the deployed backend supports function continuation.
A different client reconnecting to these agents must implement that handler too;
the basic `response_delegation.py` client does not execute their local function.
No additional packages or `.env` settings are needed.

## Client delegation

Use the same setup and `.env`; only `GPT_LIVE_DEPLOYMENT` is needed. Run:

```powershell
& $py samples\gpt_live\python\client_delegation.py
```

This sample always creates a fresh agent with `"delegation": {"type": "client"}` and
ignores `AGENT_NAME`. Its instructions tell GPT Live to delegate current date/time
questions and adding two numbers, so this app is the backend:

1. GPT Live sends `session.delegation.created` with `target: "client"` and waits.
2. The event does not repeat the request, so the app waits until the learner's input
   transcript has been quiet briefly, then reads what the learner said since the
   previous delegation. It adds two whole numbers ("seventeen plus twenty-five",
   "add 3 and 4") and reads the computer's clock for time questions.
3. It replies on the same session with `connection.session.thinking.append(...)`
   (unspoken facts) and `connection.session.commentary.append(...)` (the answer GPT
   Live says), both with the delegation's `delegation_id`. Anything else gets a short
   commentary saying what the app can do.

Try **"What is 17 plus 25?"** or **"What is the current date and time?"**. The
Delegation pane shows what the app heard and its answer. No backend model, prompt
agent, or `response.*` commands are involved.

## Managed GPT Live model

Use the same setup; only `FOUNDRY_PROJECT_ENDPOINT` is needed. Run:

```powershell
& $py samples\gpt_live\python\managed_model.py
```

This sample always creates a fresh agent and ignores `AGENT_NAME`. Instead of your own GPT Live
deployment, the agent names a GPT Live model that Voice Live hosts and bills:

```json
{
  "kind": "voice",
  "sub_protocol": "live",
  "model_type": "managed",
  "model": "gpt-live-1-datazone",
  "audio": {
    "format": {"type": "audio/pcm", "rate": 24000},
    "input": {
      "noise_reduction": {"type": "azure_deep_noise_suppression"},
      "echo_cancellation": {"type": "server_echo_cancellation"}
    },
    "output": {"voice": "marin"}
  },
  "delegation": {
    "type": "responses",
    "responses": {
      "model": "gpt-6.1-sol",
      "instructions": "...",
      "tools": [{
        "type": "function",
        "name": "get_current_datetime",
        "description": "Get the current date and time on the learner's computer, ...",
        "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": false},
        "strict": true
      }]
    }
  },
  "store": true
}
```

The greeting and its structured inputs are the same as in the other samples (omitted above; see
[Greeting and structured inputs](#greeting-and-structured-inputs)).

- `--model` picks the managed model: `gpt-live-1-datazone` (default, data zone) or `gpt-live-1`
  (global). Managed GPT Live is offered in a few regions only; both models were tested in a Central US
  project.
- `--backend` picks the model's Responses backend: `gpt-6.1-sol` (default) or `gpt-6-luna`. A managed
  model delegates only to its own backends, not to a deployment in your project. To answer with your own
  model, use `foundry_managed_agent` delegation to a prompt agent instead.
- Noise suppression and server echo cancellation are Voice Live features, available only for managed
  models.
- The service checks the model and backend against the region when the agent is saved. An unsupported
  choice fails with HTTP 400, and the sample prints the service's reason, for example
  `Model 'gpt-4.1' is not a Responses delegation backend of 'gpt-live-1-datazone' in this region.
  Supported: gpt-6.1-sol, gpt-6-luna.`

### Local function on the Responses backend

The Responses backend has one function tool, `get_current_datetime`, which this app runs. GPT Live
delegates questions about the current date or time, and the backend calls the function. The sample
then works as in the [prompt-agent tools sample](#managed-prompt-agent-with-mcp-and-local-function-tools):

1. It collects the completed `function_call` from the backend's `response.event` stream.
2. When the backend's response completes, it reads this computer's clock and sends the result with
   `connection.response.item.create` (a `function_call_output` item).
3. It sends one `connection.response.create` so the backend answers with that result, and GPT Live
   speaks the answer.

Ask **"What is the current date and time?"**. The Delegation pane shows
`[local function] get_current_datetime() -> {...}` with the local time, timezone, and UTC time,
followed by the backend's guidance. The function runs only while this sample is connected.

### SDK support

Projects SDK 2.11.0 can create and talk to these agents; two fields are not modeled yet. Its type
hints allow only `self_deployed` for Live `model_type`, but the SDK sends `"managed"` unchanged.
`audio.input` is not part of its Live audio model, so the sample sets that JSON on the definition
directly. Agent readback still returns `VoiceAgentLiveDefinition`, and the Live session, delegation,
typed messages, and stored conversation work as for a deployment.

To try it without a microphone, speak a 24 kHz mono PCM16 WAV file instead:

```powershell
& $py samples\gpt_live\python\managed_model.py --input-wav question.wav --auto-delete
```

The sample streams the file, then keeps sending silence for 20 seconds so the agent can delegate and
answer. It then ends the session and prints the transcripts and the delegation. Replies are shown, not
played. Good recordings to try are "Please correct my English: I go to school yesterday. Explain why."
and "What is the current date and time?"

The agent is kept unless you pass `--auto-delete`. `response_delegation.py` can reconnect to it with
`AGENT_NAME=<created-agent>`, and for a managed agent it skips the deployment check. That client does not
run `get_current_datetime`, though, so date and time questions get no answer there.

## Tests

Run the offline payload, function-continuation, client-delegation, typed-message, cleanup, and SDK loopback tests
(no Azure resources or audio devices). They drive the real Projects SDK client:
agent calls go to an in-memory transport, and the Live client's `wss://` handshake
is routed to a local WebSocket server:

```powershell
& $py -m unittest discover -s samples/gpt_live/python -p "test_*.py" -v
```
