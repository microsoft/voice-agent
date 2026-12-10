# VoiceLiveSpeechRecogizer

`VoiceLiveSpeechRecogizer` is a Python and Java sample adapter for apps that use Azure Speech SDK continuous recognition. It sends your audio to Voice Live and delivers interim text and finalized turns through callbacks. Azure Speech supplies the transcript, and `microsoft-decision-1` can hold a turn through a mid-sentence pause instead of treating each pause as the end of the answer. The adapter does not generate assistant responses or synthesize audio.

This is not a drop-in replacement for `SpeechRecognizer`. It uses a direct Voice Live `v1` session with a cascaded text model and `create_response: false`. `intent=transcription` does not support this turn detector. Use a resource that supports both the selected cascaded model and `microsoft-decision-1`; the adapter validates the session before sending audio. See the [Voice Live overview](https://learn.microsoft.com/azure/ai-services/speech-service/voice-live).

## Migrate an existing Speech SDK app

If your app already writes 16 kHz mono signed little-endian PCM16 to a Speech SDK push stream, **keep the capture loop and the code that consumes transcript text**. Replace `SpeechConfig`, `AudioConfig`, and the SDK recognizer with this sample's adapter, a Voice Live endpoint, and an Azure credential. Write the same PCM bytes to the adapter instead of the push stream. If the Speech SDK currently opens the microphone for you, you must capture and supply those bytes yourself.

**Python:** In your existing async audio loop, keep the `recognized.connect(...)` pattern. The callback receives the transcript directly: use `result.text` instead of `evt.result.text`. Here `handle_text` is your existing text handler and `pcm_frames` is your paced async source of raw audio frames.

```python
from samples.VoiceLiveSpeechRecogizer.python.recognizer import VoiceLiveSpeechRecogizer

recognizer = VoiceLiveSpeechRecogizer(
    endpoint=endpoint, credential=credential, model="gpt-4.1", language="en-US"
)
recognizer.recognized.connect(lambda result: handle_text(result.text))
try:
    await recognizer.start_continuous_recognition()
    async for pcm in pcm_frames:
        await recognizer.write(pcm)  # replaces push_stream.write(pcm)
    await recognizer.stop_continuous_recognition()
finally:
    await recognizer.aclose()
```

**Java:** Pass a listener to the constructor instead of registering `recognized.addEventListener(...)`. Forward `result.text()` to the same handler that received `event.getResult().getText()`. Unlike the Speech SDK's async start and stop methods, these adapter calls block; run the loop off your UI thread.

```java
import com.azure.samples.decisionstt.VoiceLiveSpeechRecogizer;

// Inside your capture method; pcmFrames supplies paced byte[] chunks.
try (var recognizer = new VoiceLiveSpeechRecogizer(
        URI.create(endpoint), credential, "gpt-4.1", "en-US", 1000,
        result -> handleText(result.text()))) {
    recognizer.startContinuousRecognition();
    for (byte[] pcm : pcmFrames) {
        recognizer.write(pcm);  // replaces pushStream.write(pcm)
    }
    recognizer.stopContinuousRecognition();
}
```

See the runnable [Python example](python/sample.py) and [Java example](java/src/main/java/com/azure/samples/decisionstt/Sample.java) for credential setup, paced WAV input, and error handling. The adapter exposes its own transcript and error types, not Speech SDK event objects; see the callback mapping below if your handlers need more than text.

## Run the samples

Sign in with `az login` and set `AZURE_VOICELIVE_ENDPOINT` to the Voice Live resource origin, such as `https://<resource>.services.ai.azure.com`. Both samples accept a 16 kHz, mono, signed PCM16 WAV, stream it at its original speed, and print finalized turns. Leave about one second of silence at the end so the server can detect when speech stops. Use synthetic audio when testing transcripts you don't want in your terminal history.

**Python 3.12+** uses the Azure Voice Live SDK. From the repository root, in an activated virtual environment:

```text
python -m pip install -r samples/VoiceLiveSpeechRecogizer/python/requirements.txt
python -m samples.VoiceLiveSpeechRecogizer.python.sample speech.wav --interim
```

**Java 17+** uses the Azure Identity SDK and the JDK WebSocket client. The Java Voice Live SDK 1.1.1 does not select `v1` or expose the raw payloads for the v1-only interim and close events, so the Java adapter uses the same wire contract directly.

```text
mvn -f samples/VoiceLiveSpeechRecogizer/java/pom.xml compile exec:java -Dexec.mainClass=com.azure.samples.decisionstt.Sample -Dexec.args="speech.wav"
```

Both default to `gpt-4.1`, `en-US`, and a 1,000 ms Decision hold. Python accepts `--model`, `--language`, `--decision-timeout-ms`, and `--prompt`. Java accepts `wav [model [language [timeout-ms [spoken-prompt]]]]`. To try a split answer, record a synthetic ten-digit number with a natural pause between digit groups, pass `Could you tell me your ten-digit phone number?` as the spoken prompt, and use a 5,000 ms hold.

## Use the adapter

Register callbacks before starting. Feed raw PCM frames from your existing capture code, without a WAV header, and pace recorded input. Await Python writes (Java writes block until sent) to avoid buffering audio in the application. Callbacks run on the receiver; keep them fast and don't call recognizer methods from them. Create a new recognizer for each session.

| Meaning | Python | Java |
| --- | --- | --- |
| Start / send audio / drain and stop | `start_continuous_recognition()` / `write(pcm)` / `stop_continuous_recognition()` | `startContinuousRecognition()` / `write(pcm)` / `stopContinuousRecognition()` |
| Interim hypothesis, replaces the previous interim for the item | `recognizing.connect(...)` | `Listener.onRecognizing(...)` |
| Finalized turn with nonempty text | `recognized.connect(...)` | `Listener.onRecognized(...)` |
| Item failure / terminal receive failure | `recognition_failed.connect(...)` / `canceled.connect(...)` | `Listener.onRecognitionFailed(...)` / `Listener.onCanceled(...)` |
| Supply the assistant words the speaker actually heard | `set_last_spoken_prompt(text)` | `setLastSpokenPrompt(text)` |

An acoustic `speech_stopped` or audio commit is not a semantic turn. During a pause, Voice Live can settle a segment with an empty transcript and place its words in a later, joined result. The adapter never promotes provisional text or reassembles the final transcript. A final callback does not expose a Decision score or distinguish acceptance from timeout or fallback. The optional prompt must be added **before** streaming the user's answer; it does not play audio.

Stop attempts a final audio commit and waits for the final service events. A commit is not a guarantee that speech cut off at the end of the stream can be recovered. If Voice Live closes without settling detected speech or a committed item, stop reports `recognition_drain_incomplete`. For example, some deployments can deliver the joined transcript but omit the earlier segment's empty completion. Keep the finals already delivered, but do not treat them as proof that the whole stream drained. Use `aclose()` or Java try-with-resources to release the connection if a caller stops early or an operation fails. The adapter does not reconnect or replay audio.

## Test without Azure

```text
python -m pip install pytest
python -m pytest samples/VoiceLiveSpeechRecogizer/python/test_recognizer.py -q
mvn -f samples/VoiceLiveSpeechRecogizer/java/pom.xml test
```

For the opt-in live smoke test, use the same Azure sign-in and endpoint, set `DECISION_STT_LIVE_TEST=1`, and set `DECISION_STT_LIVE_WAV` to a WAV of someone saying the synthetic area code “four one five” followed by about one second of silence. Run `python -m pytest samples/VoiceLiveSpeechRecogizer/python/test_live.py -q`. Pass the same WAV to the Java sample to exercise the Java transport.
