# Foundry GPT Live samples

English-teacher GPT Live voice agents in an existing Foundry project, built with the
preview Azure AI Projects SDKs. Both versions create or reuse the agents, stream microphone
audio through a GPT Live session, and show the teacher's and your transcripts beside a
Delegation view. Both cover all three delegation types: Responses, a versioned Foundry-managed
prompt agent, and client delegation, where the app answers GPT Live itself. Every agent has a
template greeting and structured inputs (the learner's name and English level) that each
session fills in. With Responses or Foundry-managed delegation you can also type a message
instead of speaking; the backend answers it and GPT Live speaks the reply.

| Folder | Sample |
| --- | --- |
| [`python/`](python/README.md) | Terminal samples with the Python SDK: Responses delegation, managed prompt-agent delegation, a managed prompt agent with MCP and local function tools, client delegation, and a managed GPT Live model that Voice Live hosts (no deployment needed). |
| [`js/`](js/README.md) | A simple browser sample with the JavaScript SDK: the page connects to GPT Live directly with your microphone, and a local Node.js server creates the agents and gives the page an access token from `az login`. Its modes cover Responses, managed prompt-agent (with the MCP calculator and local date/time function), and client delegation. |

Both samples install the published Projects SDK 2.11.0 or later: `azure-ai-projects` from
PyPI and `@azure/ai-projects` from npm.

## Remote MCP without a prompt agent

For either GPT Live model source, the **Responses backend** can call a remote MCP server directly.
After [setup](#shared-settings), leave `AGENT_NAME` blank and opt into the Microsoft Learn example:

| Model source | From `python/` | From `js/` |
| --- | --- | --- |
| Your deployments | `python response_delegation.py --mcp --auto-delete` | `npm start -- --mcp --auto-delete` |
| Managed GPT Live | `python managed_model.py --mcp --auto-delete` | `npm start -- --managed-model --mcp --auto-delete` |

Try “Search Microsoft Learn for Azure Functions triggers and explain them in simple English.”
Only `microsoft_docs_search` is enabled. The backend sends the query to Microsoft Learn without
an extra approval prompt; use non-sensitive questions. Remote tools are opt-in.
This is separate from `foundry_managed_agent`, where a prompt agent owns the tools.

### Foundry IQ and Toolbox with Responses delegation

Use `--foundry-iq` or `--toolbox` in place of `--mcp` in either language, or combine them.
These options require an endpoint with native Foundry tool resolution for Live agents.
Keep `AGENT_NAME` empty. No separate prompt agent or client-side MCP executor is needed.

- **IQ**: set `FOUNDRY_IQ_MCP_URL` to the HTTPS knowledge base MCP endpoint (port 443) without credentials
  or a fragment. The only optional query is `?api-version=YYYY-MM-DD` or `?api-version=YYYY-MM-DD-preview`.
  Set `FOUNDRY_IQ_CONNECTION_ID` to its project connection name and grant the connection identity retrieval
  permission. The example allows only `knowledge_base_retrieve`.
- **Toolbox**: set `FOUNDRY_TOOLBOX_NAME` and `FOUNDRY_TOOLBOX_VERSION` to a published version in the
  same project. The toolbox name doubles as an MCP server label, so avoid `knowledge` with `--foundry-iq`
  and `mslearn` with `--mcp`. Set `FOUNDRY_TOOLBOX_READ_ONLY_TOOL` to the exact published name of one trusted lookup.
  These samples use `require_approval: never` for the explicitly selected read-only tools. Do not select
  tools that change state, require confirmation, or access data you cannot share with the model.

For example, after filling in `.env`, run `python managed_model.py --foundry-iq --toolbox --auto-delete`
from `python/` or `npm start -- --foundry-iq --toolbox --auto-delete` from `js/`. Ask a question about a
policy covered by your knowledge base. Foundry resolves the references to standard MCP when the session
starts. Don't put credentials in the agent definition. Start a new session to change tools.

## Shared settings

Both samples read `samples/gpt_live/.env`. From the repository root, in PowerShell:

```powershell
az login
if (-not (Test-Path -LiteralPath samples\gpt_live\.env)) { Copy-Item samples\gpt_live\.env.example samples\gpt_live\.env }
```

Set `FOUNDRY_PROJECT_ENDPOINT` and, for new self-deployed agents, `GPT_LIVE_DEPLOYMENT` and
`RESPONSE_DELEGATION_DEPLOYMENT`. Set `AGENT_NAME` to reuse an existing GPT Live agent in
the Responses-delegation samples; the managed prompt-agent samples always create fresh
agents. Authentication uses your `az login` account; no API keys are needed. Never commit
`.env`.
