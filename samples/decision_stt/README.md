# Speech recognition with Decision turn detection

Stream audio to Voice Live and receive Speech SDK-style recognition callbacks. Azure Speech supplies the transcript, and `microsoft-decision-1` can hold a conversational turn through a mid-sentence pause. The sample does not create a Foundry agent, request a conversational model response, or synthesize audio.

This is not a drop-in replacement for `SpeechRecognizer`. It uses a direct Voice Live `v1` session with a cascaded text model and `create_response: false`. `intent=transcription` does not support this turn detector. Use a resource that supports both the selected cascaded model and `microsoft-decision-1`; the adapter validates the session before sending audio. See the [Voice Live overview](https://learn.microsoft.com/azure/ai-services/speech-service/voice-live).

## Run the samples

Sign in with `az login` and set `AZURE_VOICELIVE_ENDPOINT` to the Voice Live resource origin, such as `https://<resource>.services.ai.azure.com`. Both samples accept a 16 kHz, mono, signed PCM16 WAV, stream it at its original speed, and print finalized turns. Leave about one second of silence at the end so the server can detect when speech stops. Use synthetic audio when testing transcripts you don't want in your terminal history.

**Python 3.12+** uses the Azure Voice Live SDK. From the repository root, in an activated virtual environment:

```text
python -m pip install -r samples/decision_stt/python/requirements.txt
python -m samples.decision_stt.python.sample speech.wav --interim
```

**Java 17+** uses the Azure Identity SDK and the JDK WebSocket client. The Java Voice Live SDK 1.1.1 does not select `v1` or expose the raw payloads for the v1-only interim and close events, so the Java adapter uses the same wire contract directly.

```text
mvn -f samples/decision_stt/java/pom.xml compile exec:java -Dexec.mainClass=com.azure.samples.decisionstt.Sample -Dexec.args="speech.wav"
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
python -m pytest samples/decision_stt/python/test_recognizer.py -q
mvn -f samples/decision_stt/java/pom.xml test
```

For the opt-in live smoke test, use the same Azure sign-in and endpoint, set `DECISION_STT_LIVE_TEST=1`, and set `DECISION_STT_LIVE_WAV` to a WAV of someone saying the synthetic area code “four one five” followed by about one second of silence. Run `python -m pytest samples/decision_stt/python/test_live.py -q`. Pass the same WAV to the Java sample to exercise the Java transport.
