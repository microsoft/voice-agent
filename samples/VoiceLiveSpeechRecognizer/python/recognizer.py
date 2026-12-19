"""Speech SDK-style recognition callbacks over a direct Voice Live v1 session."""

import asyncio
import base64
import json
import logging
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from azure.ai.voicelive.aio import VoiceLiveConnection, connect
from azure.core.credentials import AzureKeyCredential
from azure.core.credentials_async import AsyncTokenCredential

logger = logging.getLogger(__name__)

PCM_RATE = 16000  # Shared input format for the adapter and its sample.
PCM_SAMPLE_BYTES = 2  # Bytes per signed PCM16 mono sample.
_OPERATION_TIMEOUT = 30  # Bounds connection, writes, and protocol acknowledgments.
_TRANSCRIPTION = "conversation.item.input_audio_transcription."  # Prefix for input transcript events.
_EMPTY_COMMIT = "input_audio_buffer_commit_empty"  # Expected if VAD already committed.


@dataclass(frozen=True)
class Transcript:
    """Text for one wire item; an interim replaces the previous interim for that item."""

    item_id: str
    text: str


class RecognitionError(RuntimeError):
    """Recognition failure identified by a service code and, when available, an item ID."""

    def __init__(self, code: str, *, item_id: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.item_id = item_id


class _Signal[T]:
    def __init__(self) -> None:
        self._handlers: list[Callable[[T], None]] = []

    def connect(self, callback: Callable[[T], None]) -> None:
        """Register a callback before starting recognition.

        Parameters
        ----------
        callback
            Synchronous, nonblocking handler for this signal.
        """
        self._handlers.append(callback)

    def _emit(self, value: T) -> None:
        for callback in self._handlers:
            callback(value)


def _settings(language: str, timeout_ms: int) -> dict[str, Any]:
    return {
        "type": "realtime",
        "output_modalities": ["text"],
        "audio": {
            "input": {
                "format": {"type": "audio/pcm", "rate": PCM_RATE},
                "transcription": {
                    "model": "azure-speech-streaming",
                    "language": language,
                },
                "turn_detection": {
                    "type": "azure_semantic_vad",
                    "create_response": False,
                    "interrupt_response": False,
                    "end_of_utterance_detection": {
                        "model": "microsoft-decision-1",
                        "timeout_ms": timeout_ms,
                    },
                },
            }
        },
    }


def _verify_settings(session: dict[str, Any], *, requested: dict[str, Any]) -> None:
    audio = (session.get("audio") or {}).get("input") or {}
    vad = audio.get("turn_detection") or {}
    eou = vad.get("end_of_utterance_detection") or {}
    expected = requested["audio"]["input"]
    if (
        session.get("type") != "realtime"
        or session.get("output_modalities") != ["text"]
        or session.get("greeting") is not None
        or audio.get("format") != expected["format"]
        or audio.get("channels") not in (None, 1)
        or (audio.get("transcription") or {}).get("model")
        != expected["transcription"]["model"]
        or vad.get("type") != expected["turn_detection"]["type"]
        or vad.get("create_response") is not False
        or eou.get("model") != "microsoft-decision-1"
        or eou.get("timeout_ms")
        != expected["turn_detection"]["end_of_utterance_detection"]["timeout_ms"]
        or eou.get("assistant_backchannel") is not None
    ):
        raise RecognitionError("turn_detection_configuration_not_acknowledged")


class VoiceLiveSpeechRecognizer:
    """Run one recognition session. Create a new instance to start another session.

    Parameters
    ----------
    endpoint
        HTTPS or WSS resource origin.
    credential
        Azure credential used for the connection.
    model
        A cascaded text model available on the resource.
    language
        Azure Speech recognition locale.
    turn_detection_timeout_ms
        Milliseconds to wait for continuation after an unfinished verdict.
    """

    def __init__(
        self,
        *,
        endpoint: str,
        credential: AzureKeyCredential | AsyncTokenCredential,
        model: str,
        language: str,
        turn_detection_timeout_ms: int = 1000,
    ) -> None:
        url = urlsplit(endpoint)
        if (
            url.scheme not in {"https", "wss"}
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or url.path not in {"", "/"}
        ):
            raise ValueError("Use an HTTPS/WSS Voice Live resource origin.")
        if not model.strip() or not language.strip() or turn_detection_timeout_ms <= 0:
            raise ValueError(
                "Specify a cascaded model, a recognition language, and a positive turn-detection timeout."
            )
        self.recognizing = _Signal[Transcript]()
        self.recognized = _Signal[Transcript]()
        self.recognition_failed = _Signal[RecognitionError]()
        self.canceled = _Signal[Exception]()
        self._endpoint = endpoint
        self._credential = credential
        self._model = model
        self._settings = _settings(language, turn_detection_timeout_ms)
        self._stack = AsyncExitStack()
        self._write_lock = asyncio.Lock()
        self._reader: asyncio.Task[None] | None = None
        self._connection: VoiceLiveConnection
        self._ready: asyncio.Future[None]
        self._closed: asyncio.Future[None]
        self._prompt: tuple[str, asyncio.Future[None]] | None = None
        self._pending: set[str] = set()
        self._state = "new"
        self._wrote_audio = False
        self._allow_empty_commit = False

    async def start_continuous_recognition(self) -> None:
        """Open the WebSocket and verify the effective configuration.

        Raises
        ------
        RuntimeError
            The instance was already used or the service rejected configuration.
        TimeoutError
            Setup did not finish within the operation deadline.
        """
        if self._state != "new":
            raise RuntimeError("A recognizer can be started only once.")
        self._state = "starting"
        loop = asyncio.get_running_loop()
        self._ready = loop.create_future()
        self._closed = loop.create_future()
        try:
            async with asyncio.timeout(_OPERATION_TIMEOUT):
                self._connection = await self._stack.enter_async_context(
                    connect(
                        endpoint=self._endpoint,
                        credential=self._credential,
                        api_version="v1",
                        model=self._model,
                    )
                )
                self._reader = asyncio.create_task(self._receive())
                await self._wait(self._ready)
            self._state = "running"
        finally:
            if self._state != "running":
                await self.aclose()

    async def write(self, pcm: bytes) -> None:
        """Send one audio chunk. Await this call before producing another.

        Parameters
        ----------
        pcm
            Nonempty, sample-aligned 16 kHz mono PCM16 without a WAV header.
        """
        if not pcm or len(pcm) % PCM_SAMPLE_BYTES:
            raise ValueError("Supply a nonempty, sample-aligned mono PCM16 chunk.")
        async with self._write_lock, asyncio.timeout(_OPERATION_TIMEOUT):
            self._require_running()
            await self._connection.send(
                {
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(pcm).decode(),
                }
            )
            self._wrote_audio = True

    async def set_last_spoken_prompt(self, text: str) -> None:
        """Wait for the service to acknowledge the last spoken prompt.

        Parameters
        ----------
        text
            Assistant words the user already heard. Set before streaming the answer.
        """
        if not text.strip():
            raise ValueError("The spoken prompt must not be blank.")
        async with self._write_lock, asyncio.timeout(_OPERATION_TIMEOUT):
            self._require_running()
            item_id = f"item_{uuid4().hex}"
            ack = asyncio.get_running_loop().create_future()
            self._prompt = (item_id, ack)
            try:
                await self._connection.send(
                    {
                        "type": "conversation.item.create",
                        "item": {
                            "id": item_id,
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": text}],
                        },
                    }
                )
                await self._wait(ack)
            finally:
                self._prompt = None

    async def stop_continuous_recognition(self) -> None:
        """Attempt a final audio commit, then drain recognition callbacks.

        Raises
        ------
        RecognitionError
            The service did not confirm a requested close with all detected speech settled.
        TimeoutError
            The drain could not be confirmed by the operation deadline.
        """
        try:
            async with self._write_lock, asyncio.timeout(_OPERATION_TIMEOUT):
                self._require_running()
                self._state = "stopping"
                if self._wrote_audio:
                    self._allow_empty_commit = True
                    await self._connection.send({"type": "input_audio_buffer.commit"})
                await self._connection.send({"type": "session.close"})
                await self._wait(self._closed)
        finally:
            if self._state in {"stopping", "failed"}:
                await self.aclose()

    async def aclose(self) -> None:
        """Abort the session if still open; use stop to drain results first.

        Returns
        -------
        None
        """
        self._state = "closed"
        try:
            if self._reader is not None:
                self._reader.cancel()
                await asyncio.gather(self._reader, return_exceptions=True)
        finally:
            await self._stack.aclose()

    def _require_running(self) -> None:
        if self._reader is not None and self._reader.done():
            self._reader.result()  # Propagate the original service or transport failure.
        if self._state != "running":
            raise RuntimeError("Recognition is not running.")

    async def _wait(self, completion: asyncio.Future[None]) -> None:
        assert self._reader is not None
        await asyncio.wait(
            (completion, self._reader), return_when=asyncio.FIRST_COMPLETED
        )
        if self._reader.done():
            self._reader.result()
        if not completion.done():
            raise RecognitionError("connection_ended_before_acknowledgment")

    async def _receive(self) -> None:
        try:
            while True:
                event = json.loads(await self._connection.recv_bytes())
                if await self._observe(event):
                    return
        except Exception as error:
            self._state = "failed"
            self.canceled._emit(error)
            raise

    async def _observe(self, event: dict[str, Any]) -> bool:
        kind = event["type"]
        logger.debug("Voice Live event: %s", kind)
        if kind.startswith("response."):
            raise RecognitionError("unexpected_response_in_stt_session")
        if kind == "error":
            code = (event.get("error") or {}).get("code") or "unknown_service_error"
            if (
                self._state == "stopping"
                and self._allow_empty_commit
                and code == _EMPTY_COMMIT
            ):
                self._allow_empty_commit = False
                return False
            raise RecognitionError(code)
        if kind == "session.created" and self._state == "starting":
            await self._connection.send(
                {"type": "session.update", "session": self._settings}
            )
        elif kind == "session.updated" and not self._ready.done():
            _verify_settings(event["session"], requested=self._settings)
            self._ready.set_result(None)
        elif kind == "session.closed":
            if (
                self._state != "stopping"
                or event.get("reason") != "close_requested"
                or self._pending
            ):
                logger.error(
                    "Voice Live closed without a complete recognition drain (%d unsettled items).",
                    len(self._pending),
                )
                raise RecognitionError("recognition_drain_incomplete")
            self._closed.set_result(None)
            return True
        else:
            self._observe_item(kind, event)
        return False

    def _observe_item(self, kind: str, event: dict[str, Any]) -> None:
        if (
            kind
            in {
                "conversation.item.created",
                "conversation.item.added",
                "conversation.item.done",
            }
            and self._prompt
        ):
            prompt_id, ack = self._prompt
            if event["item"].get("id") == prompt_id and not ack.done():
                ack.set_result(None)
        elif kind in {
            "input_audio_buffer.speech_started",
            "input_audio_buffer.committed",
        }:
            self._pending.add(event["item_id"])
        elif kind == _TRANSCRIPTION + "intermediate":
            self.recognizing._emit(Transcript(event["item_id"], event["intermediate"]))
        elif kind in {_TRANSCRIPTION + "completed", _TRANSCRIPTION + "failed"}:
            self._settle_item(kind, event)

    def _settle_item(self, kind: str, event: dict[str, Any]) -> None:
        item_id = event["item_id"]
        if kind == _TRANSCRIPTION + "failed":
            self._pending.discard(
                item_id
            )  # Recognition can fail before a commit is published.
            code = (event.get("error") or {}).get("code") or "transcription_failed"
            self.recognition_failed._emit(RecognitionError(code, item_id=item_id))
        elif item_id in self._pending:
            self._pending.remove(item_id)
            if event["transcript"].strip():
                self.recognized._emit(Transcript(item_id, event["transcript"]))
