// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License.
package com.azure.samples.decisionstt;

import com.azure.identity.DefaultAzureCredentialBuilder;
import java.net.URI;
import java.nio.file.Path;
import java.util.logging.ConsoleHandler;
import java.util.logging.Logger;
import javax.sound.sampled.AudioFormat;
import javax.sound.sampled.AudioInputStream;
import javax.sound.sampled.AudioSystem;

/** Plays a mono PCM16 WAV file into the recognizer at its original speed. */
public final class Sample {
    private static final Logger LOGGER = Logger.getLogger(Sample.class.getName());
    private static final Logger TRANSCRIPTS = Logger.getLogger(Sample.class.getName() + ".transcripts");
    private static final int PCM_BITS = 16; // Signed little-endian sample representation.
    private static final int CHUNK_MS = 100; // Send 100 ms per WebSocket append.
    private static final int DEFAULT_DECISION_TIMEOUT_MS = 1000; // Default wait for continuation.

    private Sample() { }

    /** Runs with a WAV path and optional cascade model, language, Decision timeout, and spoken prompt. */
    public static void main(String[] args) throws Exception {
        String endpoint = System.getenv("AZURE_VOICELIVE_ENDPOINT");
        if (args.length == 0 || endpoint == null || endpoint.isBlank()) {
            throw new IllegalArgumentException(
                "Set AZURE_VOICELIVE_ENDPOINT and supply WAV [model [language [timeout-ms [spoken-prompt]]]].");
        }
        String model = args.length > 1 ? args[1] : "gpt-4.1";
        String language = args.length > 2 ? args[2] : "en-US";
        int timeoutMs = args.length > 3 ? Integer.parseInt(args[3]) : DEFAULT_DECISION_TIMEOUT_MS;
        TRANSCRIPTS.setUseParentHandlers(false); // Transcript output is separate from diagnostic logs.
        TRANSCRIPTS.addHandler(new ConsoleHandler());
        try (var audio = AudioSystem.getAudioInputStream(Path.of(args[0]).toFile());
            var recognizer = new VoiceLiveSpeechRecognizer(URI.create(endpoint),
                new DefaultAzureCredentialBuilder().build(), model, language, timeoutMs, new ConsoleListener())) {
            verifyAudio(audio.getFormat());
            recognizer.startContinuousRecognition();
            if (args.length > 4) {
                recognizer.setLastSpokenPrompt(args[4]);
            }
            stream(audio, recognizer);
            recognizer.stopContinuousRecognition();
        }
    }

    private static void stream(AudioInputStream audio, VoiceLiveSpeechRecognizer recognizer) throws Exception {
        int bytesPerSecond = DecisionProtocol.PCM_RATE * audio.getFormat().getFrameSize();
        int chunkBytes = bytesPerSecond * CHUNK_MS / 1000;
        byte[] pcm;
        while ((pcm = audio.readNBytes(chunkBytes)).length > 0) {
            recognizer.write(pcm);
            Thread.sleep(pcm.length * 1000L / bytesPerSecond);
        }
    }

    private static void verifyAudio(AudioFormat format) {
        if (!AudioFormat.Encoding.PCM_SIGNED.equals(format.getEncoding()) || format.isBigEndian()
            || format.getChannels() != 1 || format.getSampleRate() != DecisionProtocol.PCM_RATE
            || format.getSampleSizeInBits() != PCM_BITS) {
            throw new IllegalArgumentException("Use an uncompressed 16 kHz, mono PCM16 WAV file.");
        }
    }

    private static final class ConsoleListener implements VoiceLiveSpeechRecognizer.Listener {
        @Override
        public void onRecognized(VoiceLiveSpeechRecognizer.Transcript result) {
            TRANSCRIPTS.info(() -> "Recognized: " + result.text());
        }

        @Override
        public void onRecognitionFailed(VoiceLiveSpeechRecognizer.RecognitionException error) {
            LOGGER.severe(() -> "Item " + error.itemId() + ": " + error.getMessage());
        }
    }
}
