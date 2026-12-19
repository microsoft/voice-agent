# VoiceLiveSpeechRecognizer

`VoiceLiveSpeechRecognizer` is a Python and Java sample adapter for apps that use Azure Speech SDK continuous recognition. It sends your audio to Voice Live and delivers interim text and finalized turns through callbacks. Azure Speech supplies the transcript, and `microsoft-decision-1` can hold a turn through a mid-sentence pause instead of treating each pause as the end of the answer. The adapter does not generate assistant responses or synthesize audio.

This is not a drop-in replacement for `SpeechRecognizer`. It uses a direct Voice Live `v1` session with a cascaded text model and `create_response: false`. `intent=transcription` does not support this turn detector. Use a resource that supports both the selected cascaded model and `microsoft-decision-1`; the adapter validates the session before sending audio. See the [Voice Live overview](https://learn.microsoft.com/azure/ai-services/speech-service/voice-live).

## Migrate an existing Speech SDK app

If your app already writes 16 kHz mono signed little-endian PCM16 to a Speech SDK push stream, **keep the capture loop and the code that consumes transcript text**. Replace `SpeechConfig`, `AudioConfig`, and the SDK recognizer with this sample's adapter, a Voice Live endpoint, and an Azure credential. Write the same PCM bytes to the adapter instead of the push stream. If the Speech SDK currently opens the microphone for you, you must capture and supply those bytes yourself.

**Python:** Import the blocking adapter from `speech_sdk`. Change the constructor and bind your existing stream variable to the adapter's input stream. Text-only callbacks, blocking start/stop, and `start_continuous_recognition_async().get()` / `stop_continuous_recognition_async().get()` keep their Speech SDK calling patterns. The adapter uses `DefaultAzureCredential` by default, or accepts an `AzureKeyCredential`.

```python
from samples.VoiceLiveSpeechRecognizer.python.speech_sdk import VoiceLiveSpeechRecognizer

with VoiceLiveSpeechRecognizer(endpoint=endpoint, language="en-US") as recognizer:
    push_stream = recognizer.push_stream
    recognizer.recognized.connect(lambda evt: handle_text(evt.result.text))
    recognizer.start_continuous_recognition_async().get()
    for pcm in pcm_frames:  # your existing paced capture loop
        push_stream.write(pcm)
    push_stream.close()
    recognizer.stop_continuous_recognition_async().get()
```

**Java:** Keep `recognized.addEventListener(...)`, `event.getResult().getText()`, and the start/stop futures. Change the recognizer construction and where the stream variable points. Use inferred lambda parameter types (`var` for the stream); explicitly typed native SDK listeners and streams are different Java types.

```java
import com.azure.samples.turndetectionstt.VoiceLiveSpeechRecognizer;

// Inside your capture method; pcmFrames supplies paced byte[] chunks.
try (var recognizer = new VoiceLiveSpeechRecognizer(
        URI.create(endpoint), credential, "gpt-4.1", "en-US", 1000)) {
    var pushStream = recognizer.pushStream;
    recognizer.recognized.addEventListener((sender, event) -> handleText(event.getResult().getText()));
    recognizer.startContinuousRecognitionAsync().get();
    for (byte[] pcm : pcmFrames) {
        pushStream.write(pcm);
    }
    pushStream.close();
    recognizer.stopContinuousRecognitionAsync().get();
}
```

**Compatibility boundary:** Wait for start before writing. Closing the input stream ends writes; stop the recognizer to drain final results. Callbacks deliver sample types, not native Speech SDK objects. Handlers that use SDK result reasons, timestamps, detailed results, session events, or cancellation details need changes. Single-shot recognition, automatic language detection, and SDK microphone/file capture are not implemented. Turn-detection boundaries can differ from Speech SDK phrase boundaries.

Existing asyncio apps can keep using [the async Python API](python/recognizer.py) instead; its calls are awaited and callbacks receive transcripts directly. See the runnable [Python example](python/sample.py) and [Java example](java/src/main/java/com/azure/samples/turndetectionstt/Sample.java) for paced WAV input and error handling.

## Run the samples

Sign in with `az login` and set `AZURE_VOICELIVE_ENDPOINT` to the Voice Live resource origin, such as `https://<resource>.services.ai.azure.com`. Both samples accept a 16 kHz, mono, signed PCM16 WAV, stream it at its original speed, and print finalized turns. Leave about one second of silence at the end so the server can detect when speech stops. Use synthetic audio when testing transcripts you don't want in your terminal history.

**Python 3.12+** uses the Azure Voice Live SDK. From the repository root, in an activated virtual environment:

```text
python -m pip install -r samples/VoiceLiveSpeechRecognizer/python/requirements.txt
python -m samples.VoiceLiveSpeechRecognizer.python.sample speech.wav --interim
```

**Java 17+** uses the Azure Identity SDK and the JDK WebSocket client. The Java Voice Live SDK 1.1.1 does not select `v1` or expose the raw payloads for the v1-only interim and close events, so the Java adapter uses the same wire contract directly.

```text
mvn -f samples/VoiceLiveSpeechRecognizer/java/pom.xml compile exec:java -Dexec.mainClass=com.azure.samples.turndetectionstt.Sample -Dexec.args="speech.wav"
```

Both default to `gpt-4.1`, `en-US`, and a 1,000 ms turn-detection hold. Python accepts `--model`, `--language`, `--turn-detection-timeout-ms`, and `--prompt`. Java accepts `wav [model [language [timeout-ms [spoken-prompt]]]]`. To try a split answer, record a synthetic ten-digit number with a natural pause between digit groups, pass `Could you tell me your ten-digit phone number?` as the spoken prompt, and use a 5,000 ms hold.

## Use the adapter

Register callbacks before starting. Feed raw PCM frames without a WAV header and pace recorded input. Blocking Python and Java writes wait until sent; await writes when using the asyncio API. Callbacks run on the receiver; keep them fast and don't call recognizer methods from them. Create a new recognizer for each session.

| Meaning | Python | Java |
| --- | --- | --- |
| Start / send audio / drain and stop | `start_continuous_recognition()` / `write(pcm)` / `stop_continuous_recognition()` | `startContinuousRecognition()` / `write(pcm)` / `stopContinuousRecognition()` |
| Interim hypothesis, replaces the previous interim for the item | `recognizing.connect(...)` | `Listener.onRecognizing(...)` |
| Finalized turn with nonempty text | `recognized.connect(...)` | `Listener.onRecognized(...)` |
| Item failure / terminal receive failure | `recognition_failed.connect(...)` / `canceled.connect(...)` | `Listener.onRecognitionFailed(...)` / `Listener.onCanceled(...)` |
| Supply the assistant words the speaker actually heard | `set_last_spoken_prompt(text)` | `setLastSpokenPrompt(text)` |

An acoustic `speech_stopped` or audio commit is not a semantic turn. During a pause, Voice Live can settle a segment with an empty transcript and place its words in a later, joined result. The adapter never promotes provisional text or reassembles the final transcript. A final callback does not expose a turn-detection score or distinguish acceptance from timeout or fallback. The optional prompt must be added **before** streaming the user's answer; it does not play audio.

Stop attempts a final audio commit and waits for the final service events. A commit is not a guarantee that speech cut off at the end of the stream can be recovered. If Voice Live closes without settling detected speech or a committed item, stop reports `recognition_drain_incomplete`. For example, some deployments can deliver the joined transcript but omit the earlier segment's empty completion. Keep the finals already delivered, but do not treat them as proof that the whole stream drained. Use `aclose()` or Java try-with-resources to release the connection if a caller stops early or an operation fails. The adapter does not reconnect or replay audio.

## Test without Azure

```text
python -m pip install pytest
python -m pytest samples/VoiceLiveSpeechRecognizer/python/test_recognizer.py -q
mvn -f samples/VoiceLiveSpeechRecognizer/java/pom.xml test
```

For the opt-in live smoke test, use the same Azure sign-in and endpoint, set `TURN_DETECTION_STT_LIVE_TEST=1`, and set `TURN_DETECTION_STT_LIVE_WAV` to a WAV of someone saying the synthetic area code “four one five” followed by about one second of silence. Run `python -m pytest samples/VoiceLiveSpeechRecognizer/python/test_live.py -q`. Pass the same WAV to the Java sample to exercise the Java transport.
