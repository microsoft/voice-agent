// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License.
package com.azure.samples.turndetectionstt;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutionException;
import reactor.core.publisher.Mono;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class TurnDetectionProtocolTest {
    private static final String TRANSCRIPTION = "conversation.item.input_audio_transcription.";

    @Test
    void speechSdkEventHandlersReceiveTextAndSender() {
        try (var recognizer = new VoiceLiveSpeechRecognizer(URI.create("https://sample.example"),
                request -> Mono.error(new IllegalStateException("test credential refused")), "gpt-4.1", "en-US", 1000)) {
            var texts = new ArrayList<String>();
            recognizer.recognizing.addEventListener((sender, e) -> texts.add(e.getResult().getText()));
            recognizer.recognized.addEventListener((sender, e) -> {
                assertEquals(recognizer, sender);
                texts.add(e.getResult().getText());
            });
            var protocol = new TurnDetectionProtocol("en-US", 1000, recognizer.eventListener());
            acknowledge(protocol);
            protocol.observe(TurnDetectionProtocol.event(TRANSCRIPTION + "intermediate")
                .put("item_id", "one").put("intermediate", "Hel"));
            protocol.observe(TurnDetectionProtocol.event("input_audio_buffer.committed").put("item_id", "one"));
            protocol.observe(TurnDetectionProtocol.event(TRANSCRIPTION + "completed")
                .put("item_id", "one").put("transcript", "Hello."));
            assertEquals(List.of("Hel", "Hello."), texts);
            recognizer.pushStream.close();
            var inputError = assertThrows(IllegalStateException.class, () -> recognizer.pushStream.write(new byte[2]));
            assertEquals("Audio input stream is closed.", inputError.getMessage());
            var failure = assertThrows(ExecutionException.class, () -> recognizer.startContinuousRecognitionAsync().get());
            assertEquals("test credential refused", failure.getCause().getMessage());
        }
    }

    @Test
    void publishesOnlyTheFinalJoinedTranscript() {
        var partials = new ArrayList<String>();
        var finals = new ArrayList<String>();
        var protocol = new TurnDetectionProtocol("en-US", 1000, new VoiceLiveSpeechRecognizer.Listener() {
            @Override
            public void onRecognizing(VoiceLiveSpeechRecognizer.Transcript result) {
                partials.add(result.text());
            }

            @Override
            public void onRecognized(VoiceLiveSpeechRecognizer.Transcript result) {
                finals.add(result.text());
            }
        });
        acknowledge(protocol);
        protocol.observe(TurnDetectionProtocol.event(TRANSCRIPTION + "intermediate")
            .put("item_id", "first").put("intermediate", "One"));
        protocol.observe(TurnDetectionProtocol.event("input_audio_buffer.committed").put("item_id", "first"));
        protocol.observe(TurnDetectionProtocol.event(TRANSCRIPTION + "completed")
            .put("item_id", "first").put("transcript", ""));
        protocol.observe(TurnDetectionProtocol.event("input_audio_buffer.committed").put("item_id", "second"));
        var finalEvent = TurnDetectionProtocol.event(TRANSCRIPTION + "completed")
            .put("item_id", "second").put("transcript", "One two.");
        protocol.observe(finalEvent);
        protocol.observe(finalEvent);
        assertEquals(List.of("One"), partials);
        assertEquals(List.of("One two."), finals);
    }

    @Test
    void failsIfTheServiceDropsTurnDetection() {
        var protocol = new TurnDetectionProtocol("en-US", 1000, result -> { });
        var update = protocol.update();
        update.withObject("/session/audio/input/turn_detection").remove("end_of_utterance_detection");
        update.put("type", "session.updated");
        assertThrows(VoiceLiveSpeechRecognizer.RecognitionException.class, () -> protocol.observe(update));
    }

    @ParameterizedTest
    @ValueSource(strings = {"speech_started", "committed"})
    void closeRequiresDetectedSpeechToSettle(String boundary) {
        var protocol = new TurnDetectionProtocol("en-US", 1000, result -> { });
        acknowledge(protocol);
        protocol.beginStop(true);
        var empty = TurnDetectionProtocol.event("error");
        empty.putObject("error").put("code", "input_audio_buffer_commit_empty");
        protocol.observe(empty);
        protocol.observe(TurnDetectionProtocol.event("input_audio_buffer." + boundary).put("item_id", "last"));
        var closed = TurnDetectionProtocol.event("session.closed").put("reason", "close_requested");
        assertThrows(VoiceLiveSpeechRecognizer.RecognitionException.class, () -> protocol.observe(closed));
        protocol.observe(TurnDetectionProtocol.event(TRANSCRIPTION + "completed")
            .put("item_id", "last").put("transcript", "Last turn."));
        protocol.observe(closed);
        assertTrue(protocol.closed.isDone());
    }

    @Test
    void usesV1AndRejectsUnexpectedResponses() {
        var protocol = new TurnDetectionProtocol("en-US", 1000, result -> { });
        assertThrows(VoiceLiveSpeechRecognizer.RecognitionException.class,
            () -> protocol.observe(TurnDetectionProtocol.event("response.created")));
        assertEquals("wss://sample.example/voice-live/realtime?api-version=v1&model=gpt-4.1",
            VoiceLiveSpeechRecognizer.websocketUri(URI.create("https://sample.example/"), "gpt-4.1").toString());
        assertThrows(IllegalArgumentException.class,
            () -> VoiceLiveSpeechRecognizer.websocketUri(URI.create("http://sample.example"), "gpt-4.1"));
    }

    private static void acknowledge(TurnDetectionProtocol protocol) {
        protocol.observe(protocol.update().put("type", "session.updated"));
        assertTrue(protocol.ready.isDone());
    }
}
