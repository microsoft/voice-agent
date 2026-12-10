// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License.
package com.azure.samples.decisionstt;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class DecisionProtocolTest {
    private static final String TRANSCRIPTION = "conversation.item.input_audio_transcription.";

    @Test
    void publishesOnlyTheFinalJoinedTranscript() {
        var partials = new ArrayList<String>();
        var finals = new ArrayList<String>();
        var protocol = new DecisionProtocol("en-US", 1000, new VoiceLiveSpeechRecognizer.Listener() {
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
        protocol.observe(DecisionProtocol.event(TRANSCRIPTION + "intermediate")
            .put("item_id", "first").put("intermediate", "One"));
        protocol.observe(DecisionProtocol.event("input_audio_buffer.committed").put("item_id", "first"));
        protocol.observe(DecisionProtocol.event(TRANSCRIPTION + "completed")
            .put("item_id", "first").put("transcript", ""));
        protocol.observe(DecisionProtocol.event("input_audio_buffer.committed").put("item_id", "second"));
        var finalEvent = DecisionProtocol.event(TRANSCRIPTION + "completed")
            .put("item_id", "second").put("transcript", "One two.");
        protocol.observe(finalEvent);
        protocol.observe(finalEvent);
        assertEquals(List.of("One"), partials);
        assertEquals(List.of("One two."), finals);
    }

    @Test
    void failsIfTheServiceDropsDecision() {
        var protocol = new DecisionProtocol("en-US", 1000, result -> { });
        var update = protocol.update();
        update.withObject("/session/audio/input/turn_detection").remove("end_of_utterance_detection");
        update.put("type", "session.updated");
        assertThrows(VoiceLiveSpeechRecognizer.RecognitionException.class, () -> protocol.observe(update));
    }

    @ParameterizedTest
    @ValueSource(strings = {"speech_started", "committed"})
    void closeRequiresDetectedSpeechToSettle(String boundary) {
        var protocol = new DecisionProtocol("en-US", 1000, result -> { });
        acknowledge(protocol);
        protocol.beginStop(true);
        var empty = DecisionProtocol.event("error");
        empty.putObject("error").put("code", "input_audio_buffer_commit_empty");
        protocol.observe(empty);
        protocol.observe(DecisionProtocol.event("input_audio_buffer." + boundary).put("item_id", "last"));
        var closed = DecisionProtocol.event("session.closed").put("reason", "close_requested");
        assertThrows(VoiceLiveSpeechRecognizer.RecognitionException.class, () -> protocol.observe(closed));
        protocol.observe(DecisionProtocol.event(TRANSCRIPTION + "completed")
            .put("item_id", "last").put("transcript", "Last turn."));
        protocol.observe(closed);
        assertTrue(protocol.closed.isDone());
    }

    @Test
    void usesV1AndRejectsUnexpectedResponses() {
        var protocol = new DecisionProtocol("en-US", 1000, result -> { });
        assertThrows(VoiceLiveSpeechRecognizer.RecognitionException.class,
            () -> protocol.observe(DecisionProtocol.event("response.created")));
        assertEquals("wss://sample.example/voice-live/realtime?api-version=v1&model=gpt-4.1",
            VoiceLiveSpeechRecognizer.websocketUri(URI.create("https://sample.example/"), "gpt-4.1").toString());
        assertThrows(IllegalArgumentException.class,
            () -> VoiceLiveSpeechRecognizer.websocketUri(URI.create("http://sample.example"), "gpt-4.1"));
    }

    private static void acknowledge(DecisionProtocol protocol) {
        protocol.observe(protocol.update().put("type", "session.updated"));
        assertTrue(protocol.ready.isDone());
    }
}
