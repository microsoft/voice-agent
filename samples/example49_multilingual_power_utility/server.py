"""Loopback-only Harbour Power Demo UI; no cloud writes on import, startup or connection."""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import logging
import os
import re
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp
from aiohttp import WSMsgType, web
from azure.core.exceptions import AzureError

from power_utility import (
    FEATURES, MODEL, ROOT, VOICE, FoundryAgents, check_definition, configured_definition,
    load_bindings, project_endpoint,
)
from voice_bridge import MAX_PACKET, handshake, run

LOG = logging.getLogger(__name__)
FAQ = json.loads((ROOT / "knowledge/faq.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))
QUESTIONS = {question["id"]: question for question in CATALOG["questions"]}
LOCALES = ("zh-HK", "zh-CN", "en")
SPOKEN = {"zh-HK": "Cantonese", "zh-CN": "Mandarin", "en": "English"}
AUDIO_ROOT = ROOT / "question-audio"
ASSETS = {
    "app.mjs", "audio.mjs", "guided.mjs", "i18n.mjs", "mic-filter.mjs", "pcm.mjs", "pcm-worklet.mjs",
    "style.css", "mark.svg",
}


@dataclass
class Settings:
    demo: bool = False
    port: int = 8767
    endpoint: str = ""
    binding: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)
    credential_mode: str = "cli"
    sockets: set[web.WebSocketResponse] = field(default_factory=set)
    agents: FoundryAgents | None = None
    http: aiohttp.ClientSession | None = None


SETTINGS = web.AppKey("settings", Settings)


@web.middleware
async def local_only(request: web.Request, handler):
    settings = request.app[SETTINGS]
    try:
        loopback = ipaddress.ip_address(request.remote or "").is_loopback
    except ValueError:
        loopback = False
    if not loopback or request.host not in {f"127.0.0.1:{settings.port}", f"localhost:{settings.port}"}:
        raise web.HTTPForbidden(text="Open this sample on its printed loopback address.")
    origin = request.headers.get("Origin")
    if origin is not None and origin != f"{request.scheme}://{request.host}":
        raise web.HTTPForbidden(text="Cross-origin requests are not allowed.")
    if request.path == "/api/voice" and not origin:
        raise web.HTTPForbidden(text="Voice connections require a same-origin browser.")
    failure = None
    try:
        response = await handler(request)
    except web.HTTPException as error:
        response = failure = error
    if not response.prepared:
        response.headers.update({
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer", "Permissions-Policy": "microphone=(self), camera=()",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                "img-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'"
            ),
        })
    if failure is not None:
        raise failure
    return response


async def home(_request):
    return web.FileResponse(ROOT / "static/index.html")


async def asset(request):
    name = request.match_info["name"]
    if name not in ASSETS:
        raise web.HTTPNotFound()
    return web.FileResponse(ROOT / "static" / name)


def audio_path(locale: str, question: str) -> Path:
    if locale not in LOCALES or question not in QUESTIONS:
        raise web.HTTPNotFound()
    return AUDIO_ROOT / locale / f"{question}.wav"


async def config(request):
    demo = request.app[SETTINGS].demo
    available = {
        locale: [name for name in QUESTIONS if audio_path(locale, name).is_file()] for locale in LOCALES
    }
    return web.json_response({
        "mode": "demo" if demo else "cloud", "model": MODEL, "voice": VOICE,
        "catalog": CATALOG, "audio": available, "synthetic": True,
    })


async def question_audio(request):
    path = audio_path(request.match_info["locale"], request.match_info["question"])
    if not path.is_file():
        raise web.HTTPNotFound(text="Run build_question_audio.py to create caller audio.")
    return web.FileResponse(path, headers={"Content-Type": "audio/wav"})


def voice_url(endpoint: str, binding: dict[str, Any]) -> str:
    query = urlencode({
        "api-version": "v1", "agent_session_id": f"harbour-{uuid.uuid4().hex}",
        "x-agent-version-override": binding["agent_version"],
    })
    return (
        f"wss://{endpoint.removeprefix('https://')}/agents/"
        f"{quote(binding['agent_name'], safe='')}/endpoint/protocols/voice?{query}"
    )


async def cloud_call(settings: Settings, browser: web.WebSocketResponse) -> None:
    binding = settings.binding
    async with asyncio.timeout(45):
        # Read back the pinned version on every call so a changed Agent is never used silently.
        check_definition(
            await settings.agents.get_definition(binding["agent_name"], binding["agent_version"]), settings.expected,
        )
        token = await settings.agents.token()
    async with AsyncExitStack() as stack:
        async with asyncio.timeout(45):
            upstream = await stack.enter_async_context(settings.http.ws_connect(
                voice_url(settings.endpoint, binding), heartbeat=20, max_msg_size=4 * 1024 * 1024,
                headers={"Authorization": f"Bearer {token}", **FEATURES},
            ))
            # Microphone audio is forwarded only after the voice, formats and MCP tool are confirmed.
            session_id = await handshake(upstream)
        await browser.send_json({"type": "ready", "mode": "cloud", "session_id": session_id, "model": MODEL, "voice": VOICE})
        await run(browser, upstream)


async def demo_call(browser: web.WebSocketResponse) -> None:
    """Offline preview: replay the FAQ entry for a chosen suggestion as captions only."""
    await asyncio.sleep(0.1)
    await browser.send_json({"type": "ready", "mode": "demo", "session_id": "offline-preview", "model": MODEL, "voice": VOICE})
    turn = 0
    async for frame in browser:
        if frame.type != WSMsgType.TEXT:
            raise ValueError("The offline preview accepts suggestion choices only.")
        ask = json.loads(frame.data)
        if (
            not isinstance(ask, dict) or set(ask) != {"type", "question", "locale"} or ask["type"] != "ask"
            or ask["question"] not in QUESTIONS or ask["locale"] not in LOCALES
        ):
            if ask == {"type": "replace_input"}:
                continue
            raise ValueError("Unsupported preview request.")
        turn += 1
        question, locale = QUESTIONS[ask["question"]], ask["locale"]
        entry = FAQ[question["topic"]][locale]
        await browser.send_json({"type": "speech_started", "turn": turn})
        await asyncio.sleep(0.2)
        await browser.send_json({
            "type": "knowledge", "turn": turn, "topic": question["topic"],
            "language": SPOKEN[locale], "title": entry["title"],
        })
        for index, sentence in enumerate(re.findall(r"[^。！？.!?]+[。！？.!?]?\s*", entry["summary"])):
            await asyncio.sleep(0.12)
            await browser.send_json({"type": "caption", "turn": turn, "item_id": f"demo-{turn}", "delta": sentence})
        await browser.send_json({"type": "turn_done", "turn": turn})


async def voice_socket(request):
    settings = request.app[SETTINGS]
    if settings.sockets:
        raise web.HTTPServiceUnavailable(text="End the existing call first.")
    browser = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_PACKET + 1024)
    # Reserve the only call slot before awaiting, so concurrent requests cannot both pass.
    settings.sockets.add(browser)
    try:
        await browser.prepare(request)
        await (demo_call(browser) if settings.demo else cloud_call(settings, browser))
    except (aiohttp.ClientError, TimeoutError, ConnectionError, ValueError, TypeError, KeyError, RuntimeError) as error:
        # Service errors can contain resource URLs or request data; report only the type.
        LOG.warning("Voice call stopped (%s).", type(error).__name__)
        if not browser.closed and browser.prepared:
            await browser.send_json({"type": "error", "code": type(error).__name__})
    except AzureError as error:
        LOG.warning("Azure request failed (%s).", type(error).__name__)
        if not browser.closed and browser.prepared:
            await browser.send_json({"type": "error", "code": "authentication"})
    finally:
        settings.sockets.discard(browser)
        await browser.close()
    return browser


async def resources(app):
    settings = app[SETTINGS]
    if settings.demo:
        yield
        return
    from azure.identity.aio import AzureCliCredential, DefaultAzureCredential

    async with (
        AzureCliCredential() if settings.credential_mode == "cli" else DefaultAzureCredential()
    ) as credential, aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=None, connect=20, sock_read=90), trust_env=True,
    ) as http:
        settings.http = http
        settings.agents = FoundryAgents(settings.endpoint, credential, http)
        yield


async def shutdown(app):
    for socket in tuple(app[SETTINGS].sockets):
        if socket.prepared:
            await socket.close(code=1001, message=b"Server shutdown")


def create_app(settings: Settings) -> web.Application:
    app = web.Application(middlewares=[local_only], client_max_size=64 * 1024)
    app[SETTINGS] = settings
    app.router.add_get("/", home)
    app.router.add_get("/assets/{name}", asset)
    app.router.add_get("/api/config", config)
    app.router.add_get("/api/voice", voice_socket)
    app.router.add_get("/question-audio/{locale}/{question}.wav", question_audio)
    app.cleanup_ctx.append(resources)
    app.on_shutdown.append(shutdown)
    return app


def main():
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Offline caption preview; no microphone, Azure or audio.")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    settings = Settings(demo=args.demo, port=args.port)
    if not args.demo:
        try:
            settings.endpoint = project_endpoint(os.getenv("AZURE_AI_PROJECT_ENDPOINT", ""))
            settings.credential_mode = os.getenv("AZURE_CREDENTIAL_MODE", "cli")
            if settings.credential_mode not in {"cli", "default"}:
                raise ValueError("AZURE_CREDENTIAL_MODE must be cli or default.")
            settings.expected = configured_definition()
            path = Path(os.getenv("POWER_AGENT_BINDINGS", "bindings.local.json"))
            settings.binding = load_bindings(path if path.is_absolute() else ROOT / path, settings.endpoint, settings.expected)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("azure").setLevel(logging.WARNING)
    print(f"Open http://127.0.0.1:{args.port}", flush=True)
    web.run_app(create_app(settings), host="127.0.0.1", port=args.port, access_log=None, print=None)


if __name__ == "__main__":
    main()
