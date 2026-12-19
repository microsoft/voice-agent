"""Exercise the recognition adapter against a scripted Voice Live connection."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from azure.core.credentials import AzureKeyCredential

from samples.VoiceLiveSpeechRecognizer.python import recognizer as adapter
from samples.VoiceLiveSpeechRecognizer.python import speech_sdk
from samples.VoiceLiveSpeechRecognizer.python.recognizer import (
    RecognitionError,
    Transcript,
    VoiceLiveSpeechRecognizer,
)

TRANSCRIPTION = "conversation.item.input_audio_transcription."


class _Connection:
    def __init__(self) -> None:
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.sent: list[dict[str, Any]] = []
        self.acknowledge_eou = True
        self.complete_on_close = True

    async def recv_bytes(self) -> bytes:
        return json.dumps(await self.events.get()).encode()

    async def send(self, event: dict[str, Any]) -> None:
        self.sent.append(event)
        match event["type"]:
            case "session.update":
                session = json.loads(json.dumps(event["session"]))
                if not self.acknowledge_eou:
                    del session["audio"]["input"]["turn_detection"][
                        "end_of_utterance_detection"
                    ]
                self.emit("session.updated", session=session)
            case "conversation.item.create":
                self.emit("conversation.item.done", item=event["item"])
            case "input_audio_buffer.commit":
                self.emit("error", error={"code": "input_audio_buffer_commit_empty"})
            case "session.close":
                if self.complete_on_close:
                    self.emit(
                        TRANSCRIPTION + "completed",
                        item_id="last",
                        transcript="Last sentence.",
                    )
                self.emit("session.closed", reason="close_requested")

    def emit(self, kind: str, **fields: Any) -> None:
        self.events.put_nowait({"type": kind, **fields})


@pytest.fixture
def mock_recognizer(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[VoiceLiveSpeechRecognizer, _Connection]:
    """Connect the adapter to a deterministic fake with no Azure calls."""
    connection = _Connection()

    @asynccontextmanager
    async def connect_mock(**kwargs: Any) -> AsyncIterator[_Connection]:
        assert kwargs["api_version"] == "v1"
        connection.emit("session.created")
        yield connection

    monkeypatch.setattr(adapter, "connect", connect_mock)
    return VoiceLiveSpeechRecognizer(
        endpoint="https://sample.example",
        credential=AzureKeyCredential("placeholder"),
        model="gpt-4.1",
        language="en-US",
    ), connection


class TestVoiceLiveSpeechRecognizer:
    def test_recognize_mock_joins_through_service_final(
        self, mock_recognizer: tuple[VoiceLiveSpeechRecognizer, _Connection]
    ) -> None:
        """A revised interim and an empty completion do not create extra recognized turns."""
        asyncio.run(self._recognize(mock_recognizer))

    async def _recognize(
        self, fixture: tuple[VoiceLiveSpeechRecognizer, _Connection]
    ) -> None:
        recognizer, connection = fixture
        partials: list[Transcript] = []
        finals: list[Transcript] = []
        recognizer.recognizing.connect(partials.append)
        recognizer.recognized.connect(finals.append)
        await recognizer.start_continuous_recognition()
        await recognizer.set_last_spoken_prompt("What is your order number?")
        await recognizer.write(b"\x01\x00")
        connection.emit(
            TRANSCRIPTION + "intermediate", item_id="first", intermediate="One"
        )
        connection.emit(
            TRANSCRIPTION + "intermediate", item_id="first", intermediate="One two"
        )
        connection.emit("input_audio_buffer.committed", item_id="first")
        connection.emit(TRANSCRIPTION + "completed", item_id="first", transcript="")
        connection.emit("input_audio_buffer.committed", item_id="second")
        connection.emit(
            TRANSCRIPTION + "completed", item_id="second", transcript="One two three."
        )
        connection.emit(
            TRANSCRIPTION + "completed", item_id="second", transcript="One two three."
        )
        connection.emit("input_audio_buffer.committed", item_id="last")
        await recognizer.stop_continuous_recognition()
        assert [item.text for item in partials] == ["One", "One two"]
        assert finals == [
            Transcript("second", "One two three."),
            Transcript("last", "Last sentence."),
        ]
        assert [event["type"] for event in connection.sent] == [
            "session.update",
            "conversation.item.create",
            "input_audio_buffer.append",
            "input_audio_buffer.commit",
            "session.close",
        ]

    def test_start_mock_rejects_unacknowledged_turn_detection(
        self, mock_recognizer: tuple[VoiceLiveSpeechRecognizer, _Connection]
    ) -> None:
        """No audio is accepted when the service drops the requested EOU model."""
        recognizer, connection = mock_recognizer
        connection.acknowledge_eou = False
        with pytest.raises(
            RecognitionError, match="turn_detection_configuration_not_acknowledged"
        ):
            asyncio.run(recognizer.start_continuous_recognition())

    @pytest.mark.parametrize("boundary", ["speech_started", "committed"])
    def test_stop_mock_reports_unresolved_item(
        self,
        mock_recognizer: tuple[VoiceLiveSpeechRecognizer, _Connection],
        boundary: str,
    ) -> None:
        """A close acknowledgment cannot settle detected speech or a committed item."""
        asyncio.run(self._stop_with_unresolved_item(mock_recognizer, boundary))

    async def _stop_with_unresolved_item(
        self, fixture: tuple[VoiceLiveSpeechRecognizer, _Connection], boundary: str
    ) -> None:
        recognizer, connection = fixture
        connection.complete_on_close = False
        await recognizer.start_continuous_recognition()
        connection.emit(f"input_audio_buffer.{boundary}", item_id="last")
        await recognizer.write(b"\x01\x00")
        with pytest.raises(RecognitionError, match="recognition_drain_incomplete"):
            await recognizer.stop_continuous_recognition()

    def test_observe_mock_separates_item_and_session_failures(
        self, mock_recognizer: tuple[VoiceLiveSpeechRecognizer, _Connection]
    ) -> None:
        """An item failure may precede commit; a response is fatal to the STT-only session."""
        asyncio.run(self._observe_failures(mock_recognizer))

    async def _observe_failures(
        self, fixture: tuple[VoiceLiveSpeechRecognizer, _Connection]
    ) -> None:
        recognizer, connection = fixture
        items: list[RecognitionError] = []
        errors: list[Exception] = []
        recognizer.recognition_failed.connect(items.append)
        recognizer.canceled.connect(errors.append)
        await recognizer.start_continuous_recognition()
        connection.emit(
            TRANSCRIPTION + "failed",
            item_id="first",
            error={"code": "recognition_failure"},
        )
        connection.emit("response.created")
        with pytest.raises(
            RecognitionError, match="unexpected_response_in_stt_session"
        ):
            await recognizer.stop_continuous_recognition()
        assert [item.item_id for item in items] == ["first"]
        assert len(errors) == 1


@pytest.mark.parametrize("use_future", [False, True])
def test_speech_sdk_push_loop(mock_recognizer, monkeypatch, use_future):
    _, connection = mock_recognizer
    send = connection.send

    async def with_audio_events(event):
        await send(event)
        if event["type"] == "input_audio_buffer.append":
            connection.emit("input_audio_buffer.committed", item_id="last")
            connection.emit(
                TRANSCRIPTION + "intermediate", item_id="last", intermediate="Last"
            )

    monkeypatch.setattr(connection, "send", with_audio_events)
    partials, finals = [], []
    with speech_sdk.VoiceLiveSpeechRecognizer(
        endpoint="https://sample.example", credential=AzureKeyCredential("placeholder")
    ) as recognizer:
        recognizer.recognizing.connect(lambda evt: partials.append(evt.result.text))
        recognizer.recognized.connect(lambda evt: finals.append(evt.result.text))
        if use_future:
            recognizer.start_continuous_recognition_async().get()
        else:
            recognizer.start_continuous_recognition()
        stream = recognizer.push_stream
        stream.write(b"\x01\x00")
        stream.close()
        with pytest.raises(RuntimeError, match="input stream is closed"):
            stream.write(b"\x01\x00")
        if use_future:
            recognizer.stop_continuous_recognition_async().get()
        else:
            recognizer.stop_continuous_recognition()
    assert partials == ["Last"]
    assert finals == ["Last sentence."]


def test_speech_sdk_start_error_reaches_caller(mock_recognizer):
    _, connection = mock_recognizer
    connection.acknowledge_eou = False
    with (
        speech_sdk.VoiceLiveSpeechRecognizer(
            endpoint="https://sample.example",
            credential=AzureKeyCredential("placeholder"),
        ) as recognizer,
        pytest.raises(RecognitionError, match="configuration_not_acknowledged"),
    ):
        recognizer.start_continuous_recognition_async().get()
