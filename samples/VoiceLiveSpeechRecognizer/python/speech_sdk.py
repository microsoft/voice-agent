"""Blocking Speech SDK-style surface for continuous recognition of push audio."""

import asyncio
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Lock, Thread, current_thread
from types import TracebackType
from typing import Any, Self

from azure.core.credentials import AzureKeyCredential
from azure.identity.aio import DefaultAzureCredential

from .recognizer import Transcript, _Signal
from .recognizer import VoiceLiveSpeechRecognizer as AsyncRecognizer


@dataclass(frozen=True)
class RecognitionEvent:
    result: Transcript


class ResultFuture:
    """Speech SDK-style completion handle; get() propagates service failures."""

    def __init__(self, future: Future[None]) -> None:
        self._future = future

    def get(self) -> None:
        self._future.result()


class PushAudioInputStream:
    """Write PCM after start. Closing the input leaves recognition open for drain."""

    def __init__(self, write: Callable[[bytes], None]) -> None:
        self._write = write
        self._lock = Lock()
        self._closed = False

    def write(self, buffer: bytes) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("Audio input stream is closed.")
            self._write(buffer)

    def close(self) -> None:
        with self._lock:
            self._closed = True


class VoiceLiveSpeechRecognizer:
    def __init__(
        self,
        *,
        endpoint: str,
        credential: AzureKeyCredential | None = None,
        model: str = "gpt-4.1",
        language: str = "en-US",
        turn_detection_timeout_ms: int = 1000,
    ) -> None:
        self._identity = DefaultAzureCredential() if credential is None else None
        token = self._identity if credential is None else credential
        assert token is not None
        self._core = AsyncRecognizer(
            endpoint=endpoint,
            credential=token,
            model=model,
            language=language,
            turn_detection_timeout_ms=turn_detection_timeout_ms,
        )
        self.recognized = _Signal[RecognitionEvent]()
        self.recognizing = _Signal[RecognitionEvent]()
        self._core.recognized.connect(
            lambda r: self.recognized._emit(RecognitionEvent(r))
        )
        self._core.recognizing.connect(
            lambda r: self.recognizing._emit(RecognitionEvent(r))
        )
        self.canceled = self._core.canceled
        self.recognition_failed = self._core.recognition_failed
        self.push_stream = PushAudioInputStream(self.write)
        self._started: Future[None] = Future()
        self._stopped: Future[None] = Future()
        self._thread: Thread | None = None
        self._submission_lock = Lock()
        self._closing = False
        self._abort = False

    def start_continuous_recognition_async(self) -> ResultFuture:
        if self._thread is not None or self._closing:
            raise RuntimeError("A recognizer can be started only once.")
        self._thread = Thread(target=self._run, name="VoiceLiveSpeech", daemon=True)
        self._thread.start()
        return ResultFuture(self._started)

    def start_continuous_recognition(self) -> None:
        self.start_continuous_recognition_async().get()

    async def _session(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._finish = asyncio.Event()
        try:
            await self._core.start_continuous_recognition()
            self._started.set_result(None)
            await self._finish.wait()
            if not self._abort:
                await self._core.stop_continuous_recognition()
        finally:
            try:
                await self._core.aclose()
            finally:
                if self._identity is not None:
                    await self._identity.close()

    def _run(self) -> None:
        try:
            asyncio.run(self._session())
        except BaseException as error:  # noqa: BLE001 - forward worker failures to get(), including cancellation.
            if not self._started.done():
                self._started.set_exception(error)
            self._stopped.set_exception(error)
        else:
            self._stopped.set_result(None)

    def _check_caller(self) -> None:
        if current_thread() is self._thread:
            raise RuntimeError(
                "Do not call blocking recognizer methods from callbacks."
            )
        if self._thread is None:
            raise RuntimeError("Recognition has not been started.")

    def _submit(self, operation: Callable[[], Coroutine[Any, Any, None]]) -> None:
        self._check_caller()
        self._started.result()
        with self._submission_lock:
            if self._closing:
                raise RuntimeError("Recognition is stopping or closed.")
            future = asyncio.run_coroutine_threadsafe(operation(), self._loop)
        future.result()

    def write(self, pcm: bytes) -> None:
        self._submit(lambda: self._core.write(pcm))

    def set_last_spoken_prompt(self, text: str) -> None:
        self._submit(lambda: self._core.set_last_spoken_prompt(text))

    def stop_continuous_recognition_async(self) -> ResultFuture:
        self._check_caller()
        with self._submission_lock:
            if not self._closing:
                self._closing = True
                self._started.add_done_callback(self._finish_after_start)
        return ResultFuture(self._stopped)

    def _finish_after_start(self, started: Future[None]) -> None:
        if started.exception() is None:
            self._loop.call_soon_threadsafe(self._finish.set)

    def stop_continuous_recognition(self) -> None:
        self.stop_continuous_recognition_async().get()

    def close(self) -> None:
        if self._thread is None:
            self._closing = True
            return
        self._check_caller()
        if not self._closing:
            self._abort = True
            self.stop_continuous_recognition_async()
        self._thread.join()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
