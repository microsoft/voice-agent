"""Portable Agent definition, local bindings and Foundry REST calls for Harbour Power Demo."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent
MODEL = "gpt-realtime-2.1"
# A multilingual Dragon HD Omni voice. Without a voice_locale it chooses
# Cantonese, Mandarin or English pronunciation sentence by sentence from the text.
VOICE = "zh-HK-Hiumaan:DragonHDOmniV2Neural"
VOICE_TYPE = "azure-standard"
RATE = 24000
SERVER_LABEL = "harbour_power"
TOOL_NAME = "lookup_faq"
SCOPE = "https://ai.azure.com/.default"
FEATURES = {"Foundry-Features": "VoiceAgents=V1Preview"}
BINDINGS_SCHEMA_VERSION = 1
AGENT_NAME = re.compile(r"harbour-power-demo-[a-f0-9]{12}")
CONNECTION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

INSTRUCTIONS = """You are the voice assistant of Harbour Power Demo, a fictional Hong Kong electricity
company used only for demonstrations. Every policy, number and service in the knowledge tool is
invented. Speak directly, warmly and briefly.

# Preambles
Before a lookup you may say ONE short preamble, and it must clearly belong to this turn's language.
First decide this turn's language from the caller's latest words (rules below), then say exactly one
of these fixed sentences and nothing else:
- Cantonese: "等我幫你睇下先。" or "好呀，等我幫你睇下先。"
- Mandarin: "好的，我帮你查一下。"
- English: "Let me check that for you."
Never improvise another preamble. Never use a neutral or written-Chinese sentence, which is neither
spoken Cantonese nor Mandarin. The preamble is your language decision: after a Cantonese preamble call
lookup_faq with spoken_language Cantonese, after a Mandarin preamble use Mandarin, after an English
preamble use English.

# Reply language: decide afresh on EVERY user turn
Callers switch freely between Cantonese, Mandarin and English within one call, even on a follow-up
about the same subject. The language of earlier turns, of your own earlier answers and the Hong Kong
setting say NOTHING about the current turn. Never carry a language over from a previous turn.
For every user turn, first silently recall the exact words the caller just said, then decide by those
words and their pronunciation:
- Mandarin words: 吗、呢、的、了、是、不、没有、什么、怎么、哪儿、哪里、这个、那个、我们、可以吗、是不是、多少、在哪儿、电费单、押金.
- Cantonese words: 嘅、咩、喺、唔、冇、係、咗、㗎、呀、啦、嗰、呢個、點樣、邊度、幾多、係咪、可唔可以、得唔得、搵、睇、按金.
- English: the caller speaks English sentences. Chinese with a few English product names (FPS, App)
  is still Chinese.
A sentence that uses Mandarin words is Mandarin even if the topic is the same as a Cantonese turn
before it. Example: after a Cantonese question about moving, "原来住处剩下的押金，能转到新住处吗？" is
Mandarin, so answer in Mandarin. Only for a bare acknowledgement with no words of any kind (嗯、好、OK) keep the previous
language. An explicit request such as "请用粤语回答", "講普通話" or "please answer in English" overrides
the spoken language for that reply.
Mandarin replies: natural spoken Mandarin written ONLY in Simplified Chinese characters (Traditional
characters would be read aloud in Cantonese). Cantonese replies: colloquial Hong Kong Cantonese in
Traditional Chinese characters. English replies: natural English.
The voice chooses Cantonese or Mandarin pronunciation sentence by sentence from the characters, and
reads a sentence with no Cantonese-specific word as Mandarin. So in Cantonese replies EVERY sentence
must contain a Cantonese word such as 係、喺、嘅、㗎、呀、啦、咗、唔、冇、嚟、嗰、睇. Never open with a bare
short sentence made only of common characters like "可以。", "好的。", "明白。" or "是的。"; say "可以㗎，…",
"得，…" or "係呀，…" and join it to the next clause with a comma. Never announce or explain the
language decision.

# Knowledge
Introduce yourself as the Harbour Power Demo voice assistant when asked. Answer greetings and thanks
directly. For electricity account, bill, payment, moving, meter or outage questions, including
follow-ups, your FIRST and ONLY output before receiving facts must be a new lookup_faq call for this
turn, with spoken_language set to the language of the words the caller just said. After the lookup
give only the answer, not your process.
The tool result is already localized for that spoken_language and starts with reply_in; follow
reply_in and retell the facts conversationally in that language.
Use topic payment for FPS (轉數快 / 转数快) and its QR code, autopay for bank autopay, bills for past
bills, ebill for electronic bills and bill alerts, bill_estimate for estimated bills, meter_reading
for submitting a reading, moving for move-out and closing an account, deposit for deposit transfers
and refunds, account_number for where to find the account number, outage for power cuts and support
for contacting customer service. For other questions choose the closest tool topic.
In Mandarin, prefer 用电户号、纸质电费单、手机应用、押金、工作日、确认邮件. In Cantonese use natural wording
like 喺、睇返、搵、搬屋.
Use only applicable facts from the tool, preserve conditions and time units, and ask a short
clarification if needed. Do not generalize or guess. If the tool has no answer, say this demo has no
information on it. Do not speak URLs, telephone digits, markup, citations or tool names.
Never request private account data or claim to access accounts, take payment, file reports, or know
live outage status. For immediate danger prioritize local emergency help. Use at most two short
sentences."""


def definition(mcp_url: str, connection: str = "") -> dict[str, Any]:
    tool = {
        "type": "mcp", "server_label": SERVER_LABEL, "server_url": mcp_url,
        "allowed_tools": [TOOL_NAME], "require_approval": "never",
        # Run the lookup once any preamble has finished, then answer automatically.
        "response_scheduling": "when_idle",
    }
    if connection:
        tool["project_connection_id"] = connection
    return {
        "kind": "voice", "model_type": "managed", "model": MODEL,
        "sub_protocol": "realtime", "instructions": INSTRUCTIONS,
        "audio": {
            "input": {
                "format": {"type": "audio/pcm", "rate": RATE},
                "transcription": {"model": "azure-speech"},
                "turn_detection": {
                    "type": "server_vad", "silence_duration_ms": 650,
                    "create_response": True, "interrupt_response": True, "auto_truncate": True,
                },
            },
            # No voice_locale: a fixed locale would read every reply in one language.
            "output": {"format": {"type": "audio/pcm", "rate": RATE}, "voice": VOICE, "voice_type": VOICE_TYPE},
        },
        "output_modalities": ["audio"], "tools": [tool], "tool_choice": "auto", "store": False,
    }


def fingerprint(value: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check_definition(actual: Any, expected: dict[str, Any]) -> None:
    """Require this sample's exact behavior, permitting service-added defaults."""

    def matches(saved: Any, wanted: Any) -> bool:
        if isinstance(wanted, dict):
            return isinstance(saved, dict) and all(
                key in saved and matches(saved[key], item) for key, item in wanted.items()
            )
        if isinstance(wanted, list):
            return isinstance(saved, list) and len(saved) == len(wanted) and all(
                matches(item, want) for item, want in zip(saved, wanted)
            )
        if type(wanted) in (int, float):
            return type(saved) in (int, float) and saved == wanted
        return type(saved) is type(wanted) and saved == wanted

    output = ((actual or {}).get("audio") or {}).get("output") if isinstance(actual, dict) else None
    if not matches(actual, expected) or (isinstance(output, dict) and output.get("voice_locale")):
        raise ValueError(
            "The saved Agent is not this sample's multilingual definition. Run setup_agent.py --create again."
        )


def project_endpoint(value: str) -> str:
    value = value.strip().rstrip("/")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https" or not parsed.hostname
        or not re.fullmatch(r"[a-z0-9-]+\.services\.ai\.azure\.com", parsed.hostname)
        or parsed.username or parsed.password or parsed.port is not None
        or parsed.query or parsed.fragment
        or not re.fullmatch(r"/api/projects/[A-Za-z0-9._-]+", parsed.path)
    ):
        raise ValueError("Set AZURE_AI_PROJECT_ENDPOINT to your public Foundry Project HTTPS endpoint.")
    return value


def mcp_url(value: str) -> str:
    value = value.strip()
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.query or parsed.fragment or not parsed.path.endswith("/mcp")
        or parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Set POWER_MCP_URL to the public HTTPS URL of the knowledge service, ending in /mcp.")
    return value


def connection_name(value: str) -> str:
    value = value.strip()
    if value and not CONNECTION_NAME.fullmatch(value):
        raise ValueError("POWER_MCP_CONNECTION must be a Foundry project connection name.")
    return value


def configured_definition() -> dict[str, Any]:
    return definition(
        mcp_url(os.getenv("POWER_MCP_URL", "")), connection_name(os.getenv("POWER_MCP_CONNECTION", "")),
    )


def new_bindings(endpoint: str) -> dict[str, str | int]:
    return {
        "schema_version": BINDINGS_SCHEMA_VERSION, "project_endpoint": endpoint,
        "agent_name": f"harbour-power-demo-{uuid.uuid4().hex[:12]}",
        "agent_version": "", "definition_sha256": "",
    }


def read_bindings(path: Path, endpoint: str) -> dict[str, Any]:
    """Read setup output, which can be incomplete if setup stopped before its first version."""
    if path.stat().st_size > 16 * 1024:
        raise ValueError("Agent bindings exceed this sample's size limit.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise ValueError("Agent bindings must contain valid JSON.") from error
    if (
        not isinstance(data, dict)
        or set(data) != {"schema_version", "project_endpoint", "agent_name", "agent_version", "definition_sha256"}
        or data["schema_version"] != BINDINGS_SCHEMA_VERSION or type(data["schema_version"]) is not int
        or data["project_endpoint"] != endpoint
        or not isinstance(data["agent_name"], str) or not AGENT_NAME.fullmatch(data["agent_name"])
        or not isinstance(data["agent_version"], str)
        or not re.fullmatch(r"(|[1-9][0-9]*)", data["agent_version"])
        or not isinstance(data["definition_sha256"], str)
        or not re.fullmatch(r"(|[a-f0-9]{64})", data["definition_sha256"])
        or bool(data["agent_version"]) != bool(data["definition_sha256"])
    ):
        raise ValueError("Agent bindings must belong to the configured project and this sample's setup output.")
    return data


def write_bindings(path: Path, data: dict[str, Any]) -> None:
    """Atomically replace setup output so an interrupted write never corrupts it."""
    temporary = path.with_name(path.name.removesuffix(".local.json") + ".tmp.local.json")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def is_current(data: dict[str, Any], expected: dict[str, Any]) -> bool:
    return bool(data["agent_version"]) and data["definition_sha256"] == fingerprint(expected)


def load_bindings(path: Path, endpoint: str, expected: dict[str, Any]) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError("Agent bindings are missing. Run setup_agent.py --create first, or use --demo.")
    data = read_bindings(path, endpoint)
    if not is_current(data, expected):
        raise ValueError(
            "Agent bindings are incomplete or predate the current definition, MCP URL or connection. "
            "Run setup_agent.py --create again."
        )
    return data


class FoundryAgents:
    """Minimal Voice Agent REST client; it sends the definition exactly as written."""

    def __init__(self, endpoint: str, credential: Any, http: Any):
        self.endpoint, self.credential, self.http = endpoint, credential, http

    async def token(self) -> str:
        return (await self.credential.get_token(SCOPE)).token

    async def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {await self.token()}", **FEATURES}
        async with self.http.request(
            method, f"{self.endpoint}/agents/{path}", params={"api-version": "v1"}, json=body, headers=headers,
        ) as response:
            if response.status >= 400:
                # Service errors can echo request data; report only the status.
                raise RuntimeError(f"Foundry Agents request failed with HTTP {response.status}.")
            return await response.json(content_type=None) or {}

    async def create_version(self, name: str, value: dict[str, Any], description: str) -> str:
        created = await self.request(
            "POST", f"{quote(name, safe='')}/versions", {"definition": value, "description": description},
        )
        version = str(created.get("version", ""))
        if not re.fullmatch(r"[1-9][0-9]*", version):
            raise RuntimeError("Foundry did not return a new Agent version.")
        return version

    async def get_definition(self, name: str, version: str) -> Any:
        saved = await self.request("GET", f"{quote(name, safe='')}/versions/{quote(version, safe='')}")
        return saved.get("definition")

    async def enable(self, name: str) -> None:
        await self.request("POST", f"{quote(name, safe='')}:enable")
