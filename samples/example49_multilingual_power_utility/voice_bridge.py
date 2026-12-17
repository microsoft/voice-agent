"""Bridge one browser call to the saved Voice Agent; the Agent owns VAD, tools and responses."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from typing import Any

import aiohttp

from power_utility import MODEL, RATE, SERVER_LABEL, TOOL_NAME, VOICE, VOICE_TYPE

LOG = logging.getLogger(__name__)
MAX_PACKET = 9600
# Realtime error codes caused by one request racing the current turn. The
# session remains usable, so the call continues. Every other error ends it.
RECOVERABLE_ERROR_CODES = {
    "conversation_already_has_active_response",
    "input_audio_buffer_commit_empty",
    "response_cancel_not_active",
}


async def receive(upstream) -> dict[str, Any]:
    frame = await upstream.receive()
    if frame.type != aiohttp.WSMsgType.TEXT:
        raise ConnectionError("Voice Agent connection closed.")
    event = json.loads(frame.data)
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        raise ValueError("Malformed Voice Agent event.")
    if event["type"] == "error":
        code = (event.get("error") or {}).get("code")
        if code in RECOVERABLE_ERROR_CODES:
            LOG.info("Voice Agent rejected one turn request (%s); the call continues.", code)
            return {"type": "ignored"}
        raise ValueError(f"Voice Agent error: {code or 'unknown'}")
    return event


def verify_session(session: dict[str, Any]) -> None:
    audio = session.get("audio") or {}
    output, source = audio.get("output") or {}, audio.get("input") or {}
    voice = output.get("voice")
    name = voice.get("name") if isinstance(voice, dict) else voice
    voice_type = voice.get("type") if isinstance(voice, dict) else output.get("voice_type")
    pcm = {"type": "audio/pcm", "rate": RATE}
    vad = source.get("turn_detection") or {}
    if (
        session.get("model") != MODEL or name != VOICE or voice_type not in (None, VOICE_TYPE)
        # A fixed locale would read every reply in one language.
        or output.get("voice_locale") or (isinstance(voice, dict) and voice.get("locale"))
        or any({k: (direction.get("format") or {}).get(k) for k in pcm} != pcm for direction in (source, output))
        or any(vad.get(key) is not True for key in ("create_response", "interrupt_response", "auto_truncate"))
    ):
        raise ValueError("The service did not confirm the multilingual voice, 24 kHz PCM and automatic turns.")


async def handshake(upstream) -> str:
    """Wait until the saved configuration is confirmed and the knowledge tool is listed."""
    session_id = None
    tools, completed = set(), set()
    async with asyncio.timeout(30):
        while not session_id or not tools & completed:
            event = await receive(upstream)
            kind, item = event["type"], event.get("item") or {}
            if item.get("type") == "mcp_list_tools" and item.get("server_label") == SERVER_LABEL and item.get("id"):
                tools.add(item["id"])
            if kind == "mcp_list_tools.completed" and event.get("item_id"):
                completed.add(event["item_id"])
            elif kind == "mcp_list_tools.failed":
                raise ConnectionError("The Voice Agent could not reach the knowledge MCP server.")
            elif kind == "session.updated":
                session = event.get("session") or {}
                verify_session(session)
                session_id = session.get("id") or "unknown"
    return session_id


def knowledge(item: dict[str, Any]) -> dict[str, str]:
    if item.get("server_label") != SERVER_LABEL or item.get("name") != TOOL_NAME or item.get("error"):
        raise ValueError("Unexpected knowledge tool result.")
    args, data = json.loads(item.get("arguments") or "{}"), json.loads(item.get("output") or "{}")
    if not isinstance(args, dict) or not isinstance(data, dict) or not isinstance(data.get("title"), str):
        raise ValueError("Malformed knowledge tool result.")
    return {
        "topic": str(args.get("topic", ""))[:64], "language": str(args.get("spoken_language", ""))[:16],
        "title": data["title"][:200],
    }


async def run(browser, upstream) -> None:
    """Relay one call until either side closes. Raises on session-level failures."""
    state = {"turn": 0, "input": None, "active": None, "awaiting": False, "voiced": False, "replaced": False}
    pending_tools: dict[str, str] = {}
    captions: dict[str, int] = {}

    def invalidate():
        state.update(input=None, active=None, awaiting=False, replaced=False)
        pending_tools.clear()

    async def to_agent():
        async for frame in browser:
            if frame.type == aiohttp.WSMsgType.BINARY:
                if not frame.data or len(frame.data) > MAX_PACKET or len(frame.data) % 2:
                    raise ValueError("Expected small 24 kHz mono PCM16 packets.")
                await upstream.send_json({
                    "type": "input_audio_buffer.append", "audio": base64.b64encode(frame.data).decode("ascii"),
                })
                continue
            if frame.type != aiohttp.WSMsgType.TEXT:
                raise ConnectionError("Browser WebSocket closed.")
            if json.loads(frame.data) != {"type": "replace_input"}:
                raise ValueError("Only audio and replace_input are accepted.")
            # A suggestion click or caller speech replaces the turn in progress:
            # cancel the reply and drop any uncommitted audio before the new input.
            cancel, speaking = state["active"] is not None, state["input"] is not None
            invalidate()
            # If the Agent's VAD was mid-utterance, it keeps that state after the clear:
            # the new input gets no speech_started or committed, only a response.
            state["replaced"] = speaking
            if cancel:
                await upstream.send_json({"type": "response.cancel", "event_id": f"cancel-{uuid.uuid4().hex}"})
            await upstream.send_json({"type": "input_audio_buffer.clear"})

    async def from_agent():
        while True:
            event = await receive(upstream)
            kind, item = event["type"], event.get("item") or {}
            turn = state["turn"]
            if kind == "session.updated":
                verify_session(event.get("session") or {})
            elif kind == "input_audio_buffer.speech_started":
                invalidate()
                state["turn"] = turn = turn + 1
                state["input"] = event.get("item_id")
                await browser.send_json({"type": "speech_started", "turn": turn})
            elif kind == "input_audio_buffer.committed" and state["input"] and event.get("item_id") == state["input"]:
                captions[state["input"]] = turn
                while len(captions) > 60:
                    captions.pop(next(iter(captions)))
                state.update(input=None, awaiting=True)
                await browser.send_json({"type": "committed", "turn": turn, "item_id": event["item_id"]})
            elif kind in (
                "conversation.item.input_audio_transcription.completed",
                "conversation.item.input_audio_transcription.failed",
            ):
                caption_turn = captions.pop(event.get("item_id"), None)
                if caption_turn is not None:
                    text = event.get("transcript", "") if kind.endswith("completed") else ""
                    await browser.send_json({
                        "type": "user_caption", "turn": caption_turn, "item_id": event["item_id"],
                        "text": text[:4000] if isinstance(text, str) else "",
                    })
            elif kind == "response.created" and state["replaced"] and not state["active"]:
                state["turn"] = turn = turn + 1
                state.update(active=(event.get("response") or {}).get("id"), replaced=False, voiced=False)
                await browser.send_json({"type": "speech_started", "turn": turn})
                await browser.send_json({"type": "committed", "turn": turn, "item_id": None})
            elif kind == "response.created" and state["awaiting"]:
                state.update(active=(event.get("response") or {}).get("id"), awaiting=False, voiced=False)
            elif (
                kind == "response.output_item.added" and state["active"]
                and event.get("response_id") == state["active"] and item.get("type") == "mcp_call"
            ):
                pending_tools[item["id"]] = state["active"]
            elif kind == "response.mcp_call.failed" and event.get("item_id") in pending_tools:
                raise ConnectionError("The knowledge lookup failed.")
            elif (
                kind == "response.output_item.done" and item.get("type") == "mcp_call"
                and pending_tools.get(item.get("id")) == event.get("response_id")
            ):
                del pending_tools[item["id"]]
                if not state["active"] and not pending_tools:
                    state["awaiting"] = True
                await browser.send_json({"type": "knowledge", "turn": turn, **knowledge(item)})
            elif (
                kind in ("response.output_audio.delta", "response.output_audio_transcript.delta")
                and state["active"] and event.get("response_id") == state["active"]
            ):
                delta = event.get("delta")
                if not isinstance(delta, str) or len(delta) > 4 * 1024 * 1024:
                    raise ValueError("Invalid Voice Agent delta.")
                audio = kind == "response.output_audio.delta"
                state["voiced"] |= audio
                await browser.send_json({
                    "type": "audio" if audio else "caption", "turn": turn,
                    "item_id": event.get("item_id"), ("pcm" if audio else "delta"): delta,
                })
            elif kind == "response.done" and state["active"] and (event.get("response") or {}).get("id") == state["active"]:
                response = event["response"]
                state["active"] = None
                status = response.get("status")
                if status == "cancelled":
                    invalidate()
                    continue
                output = response.get("output") or []
                # The MCP response.done arrives before the lookup result and the
                # automatically created spoken answer; it is not the end of the turn.
                if status == "completed" and any(entry.get("type") == "mcp_call" for entry in output):
                    state["awaiting"] = not pending_tools
                    continue
                done = status == "completed" and state["voiced"]
                await browser.send_json({"type": "turn_done" if done else "turn_failed", "turn": turn})

    tasks = [asyncio.create_task(to_agent()), asyncio.create_task(from_agent())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
