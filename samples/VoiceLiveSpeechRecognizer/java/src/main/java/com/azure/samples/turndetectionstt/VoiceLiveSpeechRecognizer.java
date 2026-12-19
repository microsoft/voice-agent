// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License.
package com.azure.samples.turndetectionstt;

import com.azure.core.credential.TokenCredential;
import com.azure.core.credential.TokenRequestContext;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Base64;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;
import java.util.function.BiConsumer;

/** One Speech SDK-style recognition session over a direct Voice Live v1 WebSocket. */
public final class VoiceLiveSpeechRecognizer implements AutoCloseable {
    private static final Duration OPERATION_TIMEOUT = Duration.ofSeconds(30); // Bounds setup, writes, and drain.
    private static final int PCM_SAMPLE_BYTES = 2; // Bytes per signed PCM16 mono sample.
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final String TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default";

    /** Text for one wire item; an interim replaces the previous interim for the item. */
    public record Transcript(String itemId, String text) {
        public String getText() { return text; }
    }

    public record RecognitionEvent(Transcript result) {
        public Transcript getResult() { return result; }
    }

    public final class Event<T> {
        private final CopyOnWriteArrayList<BiConsumer<VoiceLiveSpeechRecognizer, T>> handlers =
            new CopyOnWriteArrayList<>();

        public void addEventListener(BiConsumer<VoiceLiveSpeechRecognizer, T> handler) {
            handlers.add(Objects.requireNonNull(handler));
        }

        public void removeEventListener(BiConsumer<VoiceLiveSpeechRecognizer, T> handler) {
            handlers.remove(handler);
        }

        private void emit(T args) {
            handlers.forEach(handler -> handler.accept(VoiceLiveSpeechRecognizer.this, args));
        }
    }

    public final Event<RecognitionEvent> recognizing = new Event<>();
    public final Event<RecognitionEvent> recognized = new Event<>();
    public final Event<Throwable> canceled = new Event<>();
    public final Event<RecognitionException> recognitionFailed = new Event<>();

    public final class PushAudioInputStream implements AutoCloseable {
        private boolean inputClosed;

        public synchronized void write(byte[] pcm) {
            if (inputClosed) {
                throw new IllegalStateException("Audio input stream is closed.");
            }
            VoiceLiveSpeechRecognizer.this.write(pcm);
        }

        @Override
        public synchronized void close() {
            inputClosed = true;
        }
    }

    public final PushAudioInputStream pushStream = new PushAudioInputStream();

    /** Service failure code and the affected item ID, if any. */
    public static final class RecognitionException extends RuntimeException {
        private final String itemId;

        RecognitionException(String code, String itemId) {
            super(code);
            this.itemId = itemId;
        }

        /** Returns the wire item ID, or null for a session error. */
        public String itemId() {
            return itemId;
        }
    }

    /** Callbacks run on the receiver thread; keep them fast and don't call recognizer methods from them. */
    public interface Listener {
        default void onRecognizing(Transcript result) { }
        void onRecognized(Transcript result);
        default void onRecognitionFailed(RecognitionException error) { }
        default void onCanceled(Throwable error) { }
    }

    private final URI uri;
    private final TokenCredential credential;
    private final Listener listener;
    private final TurnDetectionProtocol protocol;
    private final CompletableFuture<Void> failed = new CompletableFuture<>();
    private WebSocket socket;
    private boolean started;
    private boolean running;
    private boolean wroteAudio;
    private volatile boolean closed;
    private final Object lifecycleLock = new Object();
    private CompletableFuture<Void> asyncStart;

    public VoiceLiveSpeechRecognizer(URI endpoint, TokenCredential credential, String model, String language,
        int turnDetectionTimeoutMs) {
        if (model.isBlank() || language.isBlank() || turnDetectionTimeoutMs <= 0) {
            throw new IllegalArgumentException(
                "Specify a cascaded model, language, and positive turn-detection timeout.");
        }
        this.uri = websocketUri(endpoint, model);
        this.credential = credential;
        this.listener = eventListener();
        this.protocol = new TurnDetectionProtocol(language, turnDetectionTimeoutMs, listener);
    }

    /** Creates a recognizer for a cascaded model and a single explicit recognition language. */
    public VoiceLiveSpeechRecognizer(URI endpoint, TokenCredential credential, String model, String language,
        int turnDetectionTimeoutMs, Listener listener) {
        this(endpoint, credential, model, language, turnDetectionTimeoutMs);
        recognizing.addEventListener((source, e) -> listener.onRecognizing(e.getResult()));
        recognized.addEventListener((source, e) -> listener.onRecognized(e.getResult()));
        recognitionFailed.addEventListener((source, error) -> listener.onRecognitionFailed(error));
        canceled.addEventListener((source, error) -> listener.onCanceled(error));
    }

    Listener eventListener() {
        return new Listener() {
            public void onRecognizing(Transcript result) { recognizing.emit(new RecognitionEvent(result)); }
            public void onRecognized(Transcript result) { recognized.emit(new RecognitionEvent(result)); }
            public void onRecognitionFailed(RecognitionException error) { recognitionFailed.emit(error); }
            public void onCanceled(Throwable error) { canceled.emit(error); }
        };
    }

    public CompletableFuture<Void> startContinuousRecognitionAsync() {
        synchronized (lifecycleLock) {
            if (asyncStart != null) {
                return CompletableFuture.failedFuture(new IllegalStateException("A recognizer can be started only once."));
            }
            asyncStart = CompletableFuture.runAsync(this::startContinuousRecognition);
            return asyncStart.copy();
        }
    }

    public CompletableFuture<Void> stopContinuousRecognitionAsync() {
        synchronized (lifecycleLock) {
            return asyncStart == null ? CompletableFuture.runAsync(this::stopContinuousRecognition)
                : asyncStart.thenRunAsync(this::stopContinuousRecognition);
        }
    }

    static URI websocketUri(URI endpoint, String model) {
        String scheme = endpoint.getScheme();
        if (!("https".equalsIgnoreCase(scheme) || "wss".equalsIgnoreCase(scheme)) || endpoint.getHost() == null
            || endpoint.getUserInfo() != null || endpoint.getQuery() != null || endpoint.getFragment() != null
            || !(endpoint.getPath().isEmpty() || endpoint.getPath().equals("/"))) {
            throw new IllegalArgumentException("Use an HTTPS/WSS Voice Live resource origin.");
        }
        String encodedModel = URLEncoder.encode(model, StandardCharsets.UTF_8);
        return URI.create("wss://" + endpoint.getRawAuthority() + "/voice-live/realtime?api-version=v1&model="
            + encodedModel);
    }

    /** Opens the session and verifies the effective configuration before accepting audio. */
    public synchronized void startContinuousRecognition() {
        if (started || closed) {
            throw new IllegalStateException("A recognizer can be started only once.");
        }
        started = true;
        try {
            var token = credential.getToken(new TokenRequestContext().addScopes(TOKEN_SCOPE)).block(OPERATION_TIMEOUT);
            if (token == null) {
                throw new IllegalStateException("Azure Identity did not return an access token.");
            }
            socket = HttpClient.newHttpClient().newWebSocketBuilder().connectTimeout(OPERATION_TIMEOUT)
                .header("Authorization", "Bearer " + token.getToken()).buildAsync(uri, new Receiver())
                .orTimeout(OPERATION_TIMEOUT.toMillis(), TimeUnit.MILLISECONDS).join();
            await(protocol.ready);
            running = true;
        } finally {
            if (!running) {
                close();
            }
        }
    }

    /** Sends one sample-aligned chunk of headerless PCM16. Call returns when the send has completed. */
    public synchronized void write(byte[] pcm) {
        requireRunning();
        if (pcm.length == 0 || pcm.length % PCM_SAMPLE_BYTES != 0) {
            throw new IllegalArgumentException("Supply a nonempty, sample-aligned mono PCM16 chunk.");
        }
        send(TurnDetectionProtocol.event("input_audio_buffer.append")
            .put("audio", Base64.getEncoder().encodeToString(pcm)));
        wroteAudio = true;
    }

    /** Records what the user heard and waits for acknowledgment before the next audio write. */
    public synchronized void setLastSpokenPrompt(String text) {
        requireRunning();
        if (text.isBlank()) {
            throw new IllegalArgumentException("The spoken prompt must not be blank.");
        }
        String itemId = "item_" + UUID.randomUUID().toString().replace("-", "");
        var event = TurnDetectionProtocol.event("conversation.item.create");
        event.putObject("item").put("id", itemId).put("type", "message").put("role", "assistant")
            .putArray("content").addObject().put("type", "output_text").put("text", text);
        try {
            var acknowledgment = protocol.expectPrompt(itemId);
            send(event);
            await(acknowledgment);
        } finally {
            protocol.clearPrompt();
        }
    }

    /** Attempts a final audio commit, then drains recognition callbacks through protocol close. */
    public synchronized void stopContinuousRecognition() {
        try {
            requireRunning();
            running = false;
            protocol.beginStop(wroteAudio);
            if (wroteAudio) {
                send(TurnDetectionProtocol.event("input_audio_buffer.commit"));
            }
            send(TurnDetectionProtocol.event("session.close"));
            await(protocol.closed);
        } finally {
            close();
        }
    }

    /** Releases the socket; call stop first to drain rather than abort. */
    @Override
    public synchronized void close() {
        closed = true;
        running = false;
        if (socket != null && !socket.isOutputClosed()) {
            socket.abort();
        }
    }

    private void requireRunning() {
        if (failed.isDone()) {
            failed.join();
        }
        if (!running) {
            throw new IllegalStateException("Recognition is not running.");
        }
    }

    private void send(ObjectNode event) {
        await(socket.sendText(event.toString(), true));
    }

    private void await(CompletableFuture<?> completion) {
        CompletableFuture.anyOf(completion, failed)
            .orTimeout(OPERATION_TIMEOUT.toMillis(), TimeUnit.MILLISECONDS).join();
        if (failed.isDone()) {
            failed.join();
        }
    }

    private void fail(WebSocket connection, Throwable error) {
        if (closed || protocol.closed.isDone() || failed.isDone()) {
            return;
        }
        try {
            listener.onCanceled(error);
        } finally {
            failed.completeExceptionally(error);
            connection.abort();
        }
    }

    private final class Receiver implements WebSocket.Listener {
        private final StringBuilder message = new StringBuilder();

        @Override
        public CompletionStage<?> onText(WebSocket connection, CharSequence fragment, boolean last) {
            message.append(fragment);
            if (!last) {
                connection.request(1);
                return null;
            }
            try {
                var event = JSON.readTree(message.toString());
                if ("session.created".equals(event.path("type").asText())) {
                    return connection.sendText(protocol.update().toString(), true).whenComplete((ignored, error) -> {
                        if (error == null) {
                            connection.request(1);
                        } else {
                            fail(connection, error);
                        }
                    });
                }
                protocol.observe(event);
                connection.request(1);
            } catch (IOException | RuntimeException error) {
                fail(connection, error);
            } finally {
                message.setLength(0);
            }
            return null;
        }

        @Override
        public CompletionStage<?> onClose(WebSocket connection, int status, String reason) {
            fail(connection, new RecognitionException("connection_ended_before_session_closed", null));
            return null;
        }

        @Override
        public void onError(WebSocket connection, Throwable error) {
            fail(connection, error);
        }
    }
}
