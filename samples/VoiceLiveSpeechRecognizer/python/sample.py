"""Stream a paced mono PCM16 WAV file through the Voice Live recognition adapter."""

import argparse
import asyncio
import logging
import os
import sys
import wave
from pathlib import Path

from azure.identity.aio import DefaultAzureCredential

from samples.VoiceLiveSpeechRecognizer.python.recognizer import (
    PCM_RATE,
    PCM_SAMPLE_BYTES,
    VoiceLiveSpeechRecognizer,
)

logger = logging.getLogger(__name__)
transcripts = logging.getLogger(f"{__name__}.transcripts")
transcripts.propagate = False  # Explicit console output, never diagnostic handlers.
CHUNK_FRAMES = PCM_RATE // 10  # Send 100 ms at a time.
DEFAULT_TURN_DETECTION_TIMEOUT_MS = (
    1000  # Wait this long for continuation after an unfinished verdict.
)


async def _stream(args: argparse.Namespace) -> None:
    with wave.open(str(args.wav), "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (
            1,
            PCM_SAMPLE_BYTES,
            PCM_RATE,
        ):
            raise ValueError("Use an uncompressed 16 kHz, mono PCM16 WAV file.")
        async with DefaultAzureCredential() as credential:
            recognizer = VoiceLiveSpeechRecognizer(
                endpoint=args.endpoint,
                credential=credential,
                model=args.model,
                language=args.language,
                turn_detection_timeout_ms=args.turn_detection_timeout_ms,
            )
            if args.interim:
                recognizer.recognizing.connect(
                    lambda result: transcripts.info("Recognizing: %s", result.text)
                )
            recognizer.recognized.connect(
                lambda result: transcripts.info("Recognized: %s", result.text)
            )
            recognizer.recognition_failed.connect(
                lambda error: logger.error("Item %s: %s", error.item_id, error.code)
            )
            try:
                await recognizer.start_continuous_recognition()
                if args.prompt:
                    await recognizer.set_last_spoken_prompt(args.prompt)
                while pcm := audio.readframes(CHUNK_FRAMES):
                    await recognizer.write(pcm)
                    await asyncio.sleep(len(pcm) / PCM_SAMPLE_BYTES / PCM_RATE)
                await recognizer.stop_continuous_recognition()
            finally:
                await recognizer.aclose()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    endpoint = os.getenv("AZURE_VOICELIVE_ENDPOINT")
    parser.add_argument("--endpoint", default=endpoint, required=not endpoint)
    parser.add_argument("--model", default="gpt-4.1")
    parser.add_argument("--language", default="en-US")
    parser.add_argument(
        "--turn-detection-timeout-ms",
        type=int,
        default=DEFAULT_TURN_DETECTION_TIMEOUT_MS,
    )
    parser.add_argument(
        "--prompt", help="Optional assistant question already heard by the speaker."
    )
    parser.add_argument(
        "--interim", action="store_true", help="Also display provisional recognition."
    )
    return parser.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    transcripts.addHandler(logging.StreamHandler(sys.stdout))
    transcripts.setLevel(logging.INFO)
    asyncio.run(_stream(_parse_args()))
