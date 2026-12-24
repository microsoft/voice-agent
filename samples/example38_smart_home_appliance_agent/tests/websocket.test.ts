/** Offline coverage for the ws automatic-pong memory bound (GHSA-37g9-w4hg-h9qr). */
import { once } from "node:events";
import { describe, expect, it, onTestFinished, vi } from "vitest";
import { WebSocket, WebSocketServer } from "ws";

describe("WebSocket automatic pong backpressure", () => {
  it.each(["server", "client"] as const)(
    "bounds pending pongs on the %s while allowing completed writes",
    async (side) => {
      const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
      let client: WebSocket | undefined;
      onTestFinished(async () => {
        client?.terminate();
        for (const socket of server.clients) socket.terminate();
        const closed = once(server, "close");
        server.close();
        await closed;
      });
      await once(server, "listening");
      const address = server.address();
      if (typeof address === "string" || address === null)
        throw new Error("Missing test listener.");
      const connected = new Promise<WebSocket>((resolve) =>
        server.once("connection", resolve),
      );
      client = new WebSocket(`ws://127.0.0.1:${address.port}`);
      await once(client, "open");
      const accepted = await connected;
      const target = side === "server" ? accepted : client;
      const peer = side === "server" ? client : accepted;
      const echoed = once(peer, "pong");
      peer.ping("heartbeat");
      expect((await echoed)[0]).toEqual(Buffer.from("heartbeat"));
      const completed: (() => void)[] = [];
      // Withhold write completions instead of filling real network buffers.
      const pong = vi
        .spyOn(target, "pong")
        .mockImplementation((_data, _mask, callback) => {
          // ws invokes successful completions without the Error required by @types/ws.
          if (callback)
            completed.push(() => Reflect.apply(callback, undefined, []));
        });
      onTestFinished(() => pong.mockRestore());
      const ping = async () => {
        const received = once(target, "ping");
        peer.ping("heartbeat");
        await received;
      };

      for (let index = 0; index < 60; index++) await ping();
      expect(pong).toHaveBeenCalledTimes(60);
      expect(target.readyState).toBe(WebSocket.OPEN);

      completed.shift()!();
      await ping();
      expect(pong).toHaveBeenCalledTimes(61);
      expect(target.readyState).toBe(WebSocket.OPEN);

      const closed = once(target, "close");
      await ping();
      expect(target.readyState).not.toBe(WebSocket.OPEN);
      expect((await closed)[0]).toBe(1006);
      expect(pong).toHaveBeenCalledTimes(61);
    },
  );
});
