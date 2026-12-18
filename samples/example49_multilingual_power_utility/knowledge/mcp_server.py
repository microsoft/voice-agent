"""Stateless, read-only MCP knowledge service for the fictional Harbour Power Demo utility."""

from __future__ import annotations

import argparse
import hmac
import json
import os
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

FAQ = json.loads(Path(__file__).with_name("faq.json").read_text(encoding="utf-8"))
Topic = StrEnum("Topic", {key: key for key in FAQ})
KEY_HEADER = "x-mcp-key"
LOCALES = {"Cantonese": "zh-HK", "Mandarin": "zh-CN", "English": "en"}
# Returning the content in the reply's own script keeps the model from copying
# Traditional characters into a Mandarin answer, which the voice would read as Cantonese.
REPLY_IN = {
    "Cantonese": "Answer in spoken Hong Kong Cantonese, written in Traditional Chinese with Cantonese wording (係、唔、嘅).",
    "Mandarin": "Answer in Mandarin (Putonghua), written only in Simplified Chinese characters. "
                "Do not use Traditional characters or Cantonese wording.",
    "English": "Answer in English.",
}
SpokenLanguage = Annotated[Literal["Cantonese", "Mandarin", "English"], Field(
    description="Which language is the caller speaking in the latest audio? Decide by their actual "
                "pronunciation and wording, not by the subject, the region or earlier turns.",
)]


def lookup(topic: str, spoken_language: str) -> dict[str, str]:
    """Return one fictional FAQ localized for spoken_language, with the reply language first."""
    text = FAQ[Topic(topic)][LOCALES[spoken_language]]
    return {
        "reply_in": REPLY_IN[spoken_language], "topic": str(topic), "title": text["title"],
        "scope": text["scope"], "summary": text["summary"],
        "notice": "Fictional demonstration data, not a real utility's policy.",
    }


def create_app(key: str | None, allowed_hosts: list[str]) -> ASGIApp:
    """Build the MCP app. A key is required unless anonymous access is explicitly chosen."""
    secret = key.encode() if key is not None else None
    mcp = FastMCP(
        "Harbour Power Demo FAQ", stateless_http=True, json_response=True, log_level="WARNING",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=allowed_hosts,
        ),
    )

    @mcp.tool(description=(
        "Look up one fictional Harbour Power Demo FAQ, returned in the caller's language. Choose the "
        "closest topic. For follow-ups keep the subject, but identify the latest caller's spoken "
        "language afresh. Topics: " + "; ".join(f"{name}: {row['en']['title']}" for name, row in FAQ.items())
    ))
    def lookup_faq(topic: Topic, spoken_language: SpokenLanguage) -> str:
        return json.dumps(lookup(topic, spoken_language), ensure_ascii=False)

    transport = mcp.streamable_http_app()

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            request = Request(scope)
            if request.url.path == "/healthz" and request.method == "GET":
                await JSONResponse({"status": "ok"})(scope, receive, send)
                return
            if secret is not None and not hmac.compare_digest(request.headers.get(KEY_HEADER, "").encode(), secret):
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
        await transport(scope, receive, send)

    return app


def settings(port: int, allow_anonymous: bool) -> tuple[str | None, list[str]]:
    key = os.getenv("MCP_KEY", "").strip() or None
    if key is None and not allow_anonymous:
        raise ValueError("Set MCP_KEY (at least 32 characters) or pass --allow-anonymous.")
    if key is not None and (len(key) < 32 or not key.isascii()):
        raise ValueError("MCP_KEY must be at least 32 ASCII characters.")
    public = [name.strip() for name in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if name.strip()]
    local = [f"127.0.0.1:{port}", f"localhost:{port}"]
    return key, [*local, *public, *(f"{name}:443" for name in public if ":" not in name)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 only inside a container.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--allow-anonymous", action="store_true", help="Serve without MCP_KEY (synthetic data only).")
    args = parser.parse_args()
    try:
        key, hosts = settings(args.port, args.allow_anonymous)
    except ValueError as error:
        parser.error(str(error))
    import uvicorn

    uvicorn.run(create_app(key, hosts), host=args.host, port=args.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
