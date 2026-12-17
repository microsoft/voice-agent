"""Synthesize the suggested caller questions with your own Azure Speech resource (Microsoft Entra ID)."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import struct
import wave
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from power_utility import ROOT, project_endpoint

CALLER_VOICE = "zh-HK-WanLung:DragonHDOmniV2Neural"
FORMAT = "riff-24khz-16bit-mono-pcm"
SSML_LANG = {"zh-HK": "zh-HK", "zh-CN": "zh-CN", "en": "en-US"}
OUTPUT = ROOT / "question-audio"


def tts_endpoint() -> str:
    """Use SPEECH_TTS_ENDPOINT, or the Speech endpoint of the Foundry project's own account."""
    value = os.getenv("SPEECH_TTS_ENDPOINT", "").strip()
    if not value:
        account = urlsplit(project_endpoint(os.getenv("AZURE_AI_PROJECT_ENDPOINT", ""))).hostname.split(".")[0]
        value = f"https://{account}.cognitiveservices.azure.com/tts/cognitiveservices/v1"
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or not parsed.path.endswith("/cognitiveservices/v1"):
        raise ValueError("SPEECH_TTS_ENDPOINT must be an https://.../cognitiveservices/v1 Speech endpoint.")
    return value


def ssml(locale: str, text: str) -> str:
    # The explicit <lang> makes the multilingual caller voice speak Cantonese, Mandarin or English.
    lang = SSML_LANG[locale]
    return (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{lang}">'
        f'<voice name="{CALLER_VOICE}"><lang xml:lang="{lang}">{escape(text)}</lang></voice></speak>'
    )


def signature(value: str) -> str:
    return hashlib.sha256(f"{CALLER_VOICE}\n{FORMAT}\n{value}".encode()).hexdigest()


def check_wave(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 24000):
            raise ValueError("Speech returned an unexpected WAV format.")
        samples = audio.readframes(audio.getnframes())
    if len(samples) < 4800 or max(abs(value) for (value,) in struct.iter_unpack("<h", samples)) < 32:
        raise ValueError("Speech returned empty or silent audio.")
    return len(samples) / 2 / 24000


async def build(args) -> None:
    import aiohttp
    from azure.identity.aio import AzureCliCredential, DefaultAzureCredential

    mode = os.getenv("AZURE_CREDENTIAL_MODE", "cli")
    if mode not in {"cli", "default"}:
        raise ValueError("AZURE_CREDENTIAL_MODE must be cli or default.")
    catalog = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))
    manifest_path = OUTPUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    endpoint = tts_endpoint()
    async with (AzureCliCredential() if mode == "cli" else DefaultAzureCredential()) as credential, aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=90), trust_env=True,
    ) as http:
        for question in catalog["questions"]:
            if args.question and question["id"] not in args.question:
                continue
            for locale in args.locale or SSML_LANG:
                relative = f"{locale}/{question['id']}.wav"
                path, body = OUTPUT / relative, ssml(locale, question["text"][locale])
                if path.is_file() and manifest.get(relative) == signature(body):
                    print(f"cached {relative}")
                    continue
                token = (await credential.get_token("https://cognitiveservices.azure.com/.default")).token
                headers = {
                    "Authorization": f"Bearer {token}", "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": FORMAT, "User-Agent": "harbour-power-demo-sample",
                }
                async with http.post(endpoint, headers=headers, data=body.encode()) as response:
                    if response.status != 200:
                        raise RuntimeError(f"Speech synthesis failed with HTTP {response.status}.")
                    data = await response.read()
                seconds = check_wave(data)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                manifest[relative] = signature(body)
                manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
                print(f"wrote {relative} ({seconds:.1f}s)")


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    ids = [question["id"] for question in json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))["questions"]]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", action="append", choices=ids, help="Only this question; repeatable.")
    parser.add_argument("--locale", action="append", choices=list(SSML_LANG), help="Only this language; repeatable.")
    args = parser.parse_args()
    try:
        asyncio.run(build(args))
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
