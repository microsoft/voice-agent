// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License.
package com.azure.samples.turndetectionstt;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.logging.Logger;

final class TurnDetectionProtocol {
    static final int PCM_RATE = 16000; // Sample rate negotiated for mono PCM16.
    private static final Logger LOGGER = Logger.getLogger(TurnDetectionProtocol.class.getName());
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final String EOU_MODEL = "microsoft-decision-1";
    private static final String STT_MODEL = "azure-speech-streaming";
    private static final String VAD_TYPE = "azure_semantic_vad";
    private static final String TRANSCRIPTION = "conversation.item.input_audio_transcription.";

    final CompletableFuture<Void> ready = new CompletableFuture<>();
    final CompletableFuture<Void> closed = new CompletableFuture<>();
    private final VoiceLiveSpeechRecognizer.Listener listener;
    private final String language;
    private final int turnDetectionTimeoutMs;
    private final Set<String> pending = new HashSet<>();
    private volatile boolean stopping;
    private boolean allowEmptyCommit;
    private volatile Prompt prompt;

    private record Prompt(String id, CompletableFuture<Void> acknowledged) { }

    TurnDetectionProtocol(String language, int turnDetectionTimeoutMs, VoiceLiveSpeechRecognizer.Listener listener) {
        this.language = language;
        this.turnDetectionTimeoutMs = turnDetectionTimeoutMs;
        this.listener = listener;
    }

    static ObjectNode event(String type) {
        return JSON.createObjectNode().put("type", type);
    }

    ObjectNode update() {
        ObjectNode update = event("session.update");
        ObjectNode session = update.putObject("session").put("type", "realtime");
        session.putArray("output_modalities").add("text");
        ObjectNode input = session.putObject("audio").putObject("input");
        input.putObject("format").put("type", "audio/pcm").put("rate", PCM_RATE);
        input.putObject("transcription").put("model", STT_MODEL).put("language", language);
        var vad = input.putObject("turn_detection").put("type", VAD_TYPE)
            .put("create_response", false).put("interrupt_response", false);
        vad.putObject("end_of_utterance_detection").put("model", EOU_MODEL).put("timeout_ms", turnDetectionTimeoutMs);
        return update;
    }

    void beginStop(boolean commit) {
        allowEmptyCommit = commit;
        stopping = true;
    }

    CompletableFuture<Void> expectPrompt(String itemId) {
        var acknowledged = new CompletableFuture<Void>();
        prompt = new Prompt(itemId, acknowledged);
        return acknowledged;
    }

    void clearPrompt() {
        prompt = null;
    }

    void observe(JsonNode event) {
        String kind = event.required("type").asText();
        LOGGER.fine(() -> "Voice Live event: " + kind);
        if (kind.startsWith("response.")) {
            throw failure("unexpected_response_in_stt_session");
        }
        switch (kind) {
            case "error" -> observeError(event);
            case "session.updated" -> {
                if (!ready.isDone()) {
                    verify(event.required("session"));
                    ready.complete(null);
                }
            }
            case "session.closed" -> {
                if (!stopping || !event.path("reason").asText().equals("close_requested") || !pending.isEmpty()) {
                    LOGGER.severe(() -> "Voice Live closed without a complete recognition drain ("
                        + pending.size() + " unsettled items).");
                    throw failure("recognition_drain_incomplete");
                }
                closed.complete(null);
            }
            default -> observeItem(kind, event);
        }
    }

    private void observeError(JsonNode event) {
        String code = event.path("error").path("code").asText("unknown_service_error");
        if (stopping && allowEmptyCommit && code.equals("input_audio_buffer_commit_empty")) {
            allowEmptyCommit = false;
            return;
        }
        throw failure(code);
    }

    private void verify(JsonNode session) {
        JsonNode input = session.path("audio").path("input");
        JsonNode vad = input.path("turn_detection");
        JsonNode eou = vad.path("end_of_utterance_detection");
        JsonNode modalities = session.path("output_modalities");
        if (!session.path("type").asText().equals("realtime") || modalities.size() != 1
            || !modalities.path(0).asText().equals("text") || session.hasNonNull("greeting")
            || !input.path("format").path("type").asText().equals("audio/pcm")
            || input.path("format").path("rate").asInt() != PCM_RATE
            || input.path("channels").asInt(1) != 1
            || !input.path("transcription").path("model").asText().equals(STT_MODEL)
            || !vad.path("type").asText().equals(VAD_TYPE) || !vad.path("create_response").isBoolean()
            || vad.path("create_response").asBoolean() || !eou.path("model").asText().equals(EOU_MODEL)
            || eou.path("timeout_ms").asInt() != turnDetectionTimeoutMs || eou.hasNonNull("assistant_backchannel")) {
            throw failure("turn_detection_configuration_not_acknowledged");
        }
    }

    private void observeItem(String kind, JsonNode event) {
        switch (kind) {
            case "conversation.item.created", "conversation.item.added", "conversation.item.done" -> {
                Prompt expected = prompt;
                if (expected != null && expected.id().equals(event.path("item").path("id").asText())) {
                    expected.acknowledged().complete(null);
                }
            }
            case "input_audio_buffer.speech_started", "input_audio_buffer.committed" ->
                pending.add(event.required("item_id").asText());
            case TRANSCRIPTION + "intermediate" ->
                listener.onRecognizing(transcript(event, "intermediate"));
            case TRANSCRIPTION + "completed" -> {
                var result = transcript(event, "transcript");
                if (pending.remove(result.itemId()) && !result.text().isBlank()) {
                    listener.onRecognized(result);
                }
            }
            case TRANSCRIPTION + "failed" -> {
                String itemId = event.required("item_id").asText();
                pending.remove(itemId);
                listener.onRecognitionFailed(new VoiceLiveSpeechRecognizer.RecognitionException(
                    event.path("error").path("code").asText("transcription_failed"), itemId));
            }
            default -> { /* Other events don't affect recognition. */ }
        }
    }

    private static VoiceLiveSpeechRecognizer.Transcript transcript(JsonNode event, String field) {
        return new VoiceLiveSpeechRecognizer.Transcript(event.required("item_id").asText(),
            event.required(field).asText());
    }

    private static VoiceLiveSpeechRecognizer.RecognitionException failure(String code) {
        return new VoiceLiveSpeechRecognizer.RecognitionException(code, null);
    }
}
