"""Offline tests: no Azure, microphone or network access."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiohttp
from aiohttp import WSMessage, WSMsgType
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "knowledge"))

import mcp_server  # noqa: E402
import power_utility as pu  # noqa: E402
import server  # noqa: E402
import setup_agent  # noqa: E402
import voice_bridge  # noqa: E402

URL = "https://example-mcp.contoso.test/mcp"
ENDPOINT = "https://example.services.ai.azure.com/api/projects/demo"
CANTONESE = set("嘅咩喺唔冇係咗㗎呀啦嗰嚟睇搵咁仲淨點邊幾攞")
TRADITIONAL_ONLY = set("這個電賬會後為時與單際額費於從")
SIMPLIFIED_ONLY = set("这个电账会后为时与单际额费于从")


class ContentTests(unittest.TestCase):
    def test_faq_is_complete_and_uses_the_script_of_each_language(self):
        for topic, row in mcp_server.FAQ.items():
            self.assertEqual(set(row), {"zh-HK", "zh-CN", "en"}, topic)
            for locale, entry in row.items():
                self.assertTrue(all(entry[key].strip() for key in ("title", "scope", "summary")), topic)
            # Mandarin content in Traditional characters would be voiced in Cantonese, and vice versa.
            self.assertFalse(set(json.dumps(row["zh-CN"], ensure_ascii=False)) & TRADITIONAL_ONLY, topic)
            self.assertFalse(set(json.dumps(row["zh-HK"], ensure_ascii=False)) & SIMPLIFIED_ONLY, topic)

    def test_questions_link_to_known_topics_and_every_cantonese_caller_line_sounds_cantonese(self):
        ids = set(server.QUESTIONS)
        self.assertTrue(set(server.CATALOG["home"]) <= ids)
        for question in server.CATALOG["questions"]:
            self.assertIn(question["topic"], mcp_server.FAQ)
            self.assertTrue(set(question["next"]) <= ids - {question["id"]})
            for field in ("title", "text"):
                self.assertEqual(set(question[field]), set(server.LOCALES))
            self.assertTrue(set(question["text"]["zh-HK"]) & CANTONESE, question["id"])
            self.assertFalse(set(question["text"]["zh-CN"]) & TRADITIONAL_ONLY, question["id"])

    def test_instructions_pin_one_preamble_per_language(self):
        for preamble in ("等我幫你睇下先。", "好的，我帮你查一下。", "Let me check that for you."):
            self.assertIn(preamble, pu.INSTRUCTIONS)
        self.assertNotIn("等我查下", pu.INSTRUCTIONS)
        self.assertIn("spoken_language", pu.INSTRUCTIONS)


class DefinitionTests(unittest.TestCase):
    def test_definition_has_multilingual_voice_without_locale_and_optional_connection(self):
        value = pu.definition(URL, "faq-connection")
        output = value["audio"]["output"]
        self.assertEqual((value["model"], output["voice"], output["voice_type"]), (pu.MODEL, pu.VOICE, "azure-standard"))
        self.assertNotIn("voice_locale", json.dumps(value))
        self.assertEqual(value["tools"][0]["project_connection_id"], "faq-connection")
        self.assertEqual(value["tools"][0]["allowed_tools"], ["lookup_faq"])
        self.assertNotIn("project_connection_id", pu.definition(URL)["tools"][0])
        self.assertNotEqual(pu.fingerprint(value), pu.fingerprint(pu.definition(URL.replace("example", "other"), "faq-connection")))

    def test_readback_allows_service_defaults_but_rejects_locale_and_changes(self):
        expected = pu.definition(URL, "faq-connection")
        saved = json.loads(json.dumps(expected))
        saved["audio"]["input"]["turn_detection"]["threshold"] = 0.5
        saved["tools"][0]["headers"] = None
        pu.check_definition(saved, expected)
        for change in (
            lambda d: d["audio"]["output"].update(voice_locale="zh-HK"),
            lambda d: d.update(instructions="Different."),
            lambda d: d["tools"].append({"type": "mcp"}),
            lambda d: d.update(model="gpt-realtime"),
        ):
            changed = json.loads(json.dumps(saved))
            change(changed)
            with self.assertRaises(ValueError):
                pu.check_definition(changed, expected)

    def test_voice_url_pins_the_saved_version(self):
        url = server.voice_url(ENDPOINT, {"agent_name": "harbour-power-demo-0123456789ab", "agent_version": "7"})
        self.assertTrue(url.startswith("wss://example.services.ai.azure.com/api/projects/demo/agents/harbour-power-demo-"))
        self.assertIn("x-agent-version-override=7", url)

    def test_urls_and_names_are_validated(self):
        for bad in ("http://x.test/mcp", "https://localhost/mcp", "https://x.test/api", "https://x.test/mcp?key=1"):
            with self.assertRaises(ValueError):
                pu.mcp_url(bad)
        with self.assertRaises(ValueError):
            pu.connection_name("bad name")
        with self.assertRaises(ValueError):
            pu.project_endpoint("https://example.openai.azure.com/api/projects/demo")


class KnowledgeServerTests(unittest.TestCase):
    def test_lookup_returns_the_requested_language_with_reply_instruction_first(self):
        result = mcp_server.lookup("moving", "Mandarin")
        self.assertEqual(next(iter(result)), "reply_in")
        self.assertIn("Simplified", result["reply_in"])
        self.assertEqual(result["title"], mcp_server.FAQ["moving"]["zh-CN"]["title"])
        self.assertEqual(mcp_server.lookup("moving", "Cantonese")["summary"], mcp_server.FAQ["moving"]["zh-HK"]["summary"])

    def test_key_is_required_unless_anonymous_access_is_explicit(self):
        with mock.patch.dict(os.environ, {"MCP_KEY": "", "MCP_ALLOWED_HOSTS": ""}):
            with self.assertRaises(ValueError):
                mcp_server.settings(8000, False)
            self.assertIsNone(mcp_server.settings(8000, True)[0])
        with mock.patch.dict(os.environ, {"MCP_KEY": "short"}), self.assertRaises(ValueError):
            mcp_server.settings(8000, False)
        with mock.patch.dict(os.environ, {"MCP_KEY": "k" * 32, "MCP_ALLOWED_HOSTS": "faq.contoso.test"}):
            self.assertIn("faq.contoso.test:443", mcp_server.settings(8000, False)[1])

    def test_http_tool_call_requires_the_key_header(self):
        from starlette.testclient import TestClient as HttpClient

        key = "k" * 40
        app = mcp_server.create_app(key, ["127.0.0.1:8000"])
        headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "lookup_faq", "arguments": {"topic": "outage", "spoken_language": "English"}}}
        with HttpClient(app, base_url="http://127.0.0.1:8000") as client:
            self.assertEqual(client.get("/healthz").status_code, 200)
            self.assertEqual(client.post("/mcp", json=call, headers=headers).status_code, 401)
            response = client.post("/mcp", json=call, headers={**headers, "x-mcp-key": key})
        result = json.loads(response.json()["result"]["content"][0]["text"])
        self.assertEqual(result["title"], "Power cuts")


class FakeAgents:
    def __init__(self, saved=None):
        self.saved, self.calls = saved, []

    async def create_version(self, name, value, description):
        self.calls.append(("create", name))
        self.value = value
        return str(len([c for c in self.calls if c[0] == "create"]))

    async def get_definition(self, name, version):
        self.calls.append(("get", name, version))
        return self.saved if self.saved is not None else self.value

    async def enable(self, name):
        self.calls.append(("enable", name))

    async def token(self):
        return "token"


class SetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_setup_persists_name_first_resumes_and_publishes_new_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bindings.local.json"
            data = setup_agent.start_bindings(path, ENDPOINT)
            self.assertEqual(pu.read_bindings(path, ENDPOINT)["agent_name"], data["agent_name"])
            # A failed readback leaves the planned name for a retry.
            bad = pu.definition(URL)
            bad["audio"]["output"]["voice_locale"] = "zh-HK"
            with self.assertRaises(ValueError):
                await setup_agent.publish(FakeAgents(bad), path, data, pu.definition(URL))
            self.assertEqual(setup_agent.start_bindings(path, ENDPOINT), data)
            agents = FakeAgents()
            with contextlib.redirect_stdout(io.StringIO()):
                await setup_agent.publish(agents, path, data, pu.definition(URL))
            saved = pu.load_bindings(path, ENDPOINT, pu.definition(URL))
            self.assertEqual((saved["agent_name"], saved["agent_version"]), (data["agent_name"], "1"))
            self.assertEqual([c[0] for c in agents.calls], ["create", "get", "enable"])
            with self.assertRaises(ValueError):
                pu.load_bindings(path, ENDPOINT, pu.definition(URL, "new-connection"))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                await setup_agent.publish(agents, path, saved, pu.definition(URL, "new-connection"))
            self.assertIn("new version", output.getvalue())
            self.assertEqual(pu.read_bindings(path, ENDPOINT)["agent_name"], data["agent_name"])

    def test_plan_makes_no_azure_request(self):
        environment = {"AZURE_AI_PROJECT_ENDPOINT": ENDPOINT, "POWER_MCP_URL": URL, "POWER_MCP_CONNECTION": "faq"}
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, environment), \
                mock.patch.object(pu.FoundryAgents, "request", side_effect=AssertionError("network")), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            setup_agent.print_plan(Path(directory) / "bindings.local.json")
        self.assertIn("create and enable", output.getvalue())
        self.assertIn("No Azure request made", output.getvalue())


def message(event):
    return WSMessage(WSMsgType.TEXT, json.dumps(event), None)


class FakeUpstream:
    def __init__(self):
        self.frames, self.sent = asyncio.Queue(), []

    async def feed(self, event):
        await self.frames.put(message(event))

    async def receive(self):
        return await self.frames.get()

    async def send_json(self, value):
        self.sent.append(value)


class FakeBrowser:
    def __init__(self):
        self.frames, self.sent = asyncio.Queue(), []

    async def send_json(self, value):
        self.sent.append(value)

    def __aiter__(self):
        return self

    async def __anext__(self):
        frame = await self.frames.get()
        if frame is None:
            raise StopAsyncIteration
        return frame


async def until(predicate, timeout=2):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


def session(**changes):
    value = {
        "id": "sess", "model": pu.MODEL,
        "audio": {
            "input": {"format": {"type": "audio/pcm", "rate": 24000},
                      "turn_detection": {"type": "server_vad", "create_response": True,
                                         "interrupt_response": True, "auto_truncate": True}},
            "output": {"format": {"type": "audio/pcm", "rate": 24000}, "voice": pu.VOICE, "voice_type": "azure-standard"},
        },
    }
    value["audio"]["output"].update(changes)
    return {"type": "session.updated", "session": value}


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.upstream, self.browser = FakeUpstream(), FakeBrowser()

    async def test_handshake_waits_for_the_knowledge_tool_and_rejects_a_fixed_locale(self):
        task = asyncio.create_task(voice_bridge.handshake(self.upstream))
        await self.upstream.feed(session())
        await self.upstream.feed({"type": "conversation.item.added", "item": {
            "id": "tools", "type": "mcp_list_tools", "server_label": pu.SERVER_LABEL}})
        await asyncio.sleep(0.01)
        self.assertFalse(task.done())
        await self.upstream.feed({"type": "mcp_list_tools.completed", "item_id": "tools"})
        self.assertEqual(await task, "sess")
        await self.upstream.feed(session(voice_locale="zh-HK"))
        with self.assertRaises(ValueError):
            await voice_bridge.handshake(self.upstream)
        await self.upstream.feed({"type": "mcp_list_tools.failed", "item_id": "tools"})
        with self.assertRaises(ConnectionError):
            await voice_bridge.handshake(self.upstream)

    async def start(self):
        self.task = asyncio.create_task(voice_bridge.run(self.browser, self.upstream))

    async def asyncTearDown(self):
        if hasattr(self, "task"):
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def turn(self, key):
        await self.upstream.feed({"type": "input_audio_buffer.speech_started", "item_id": key})
        await self.upstream.feed({"type": "input_audio_buffer.committed", "item_id": key})
        await self.upstream.feed({"type": "response.created", "response": {"id": key}})

    async def test_mcp_response_done_is_not_the_end_of_the_turn(self):
        await self.start()
        await self.turn("r1")
        item = {"id": "call", "type": "mcp_call", "server_label": pu.SERVER_LABEL, "name": pu.TOOL_NAME}
        await self.upstream.feed({"type": "response.output_item.added", "response_id": "r1", "item": item})
        await self.upstream.feed({"type": "response.output_audio.delta", "response_id": "r1", "item_id": "pre", "delta": "AAAA"})
        await self.upstream.feed({"type": "response.done", "response": {
            "id": "r1", "status": "completed", "output": [{"type": "message"}, item]}})
        await self.upstream.feed({"type": "response.mcp_call.completed", "item_id": "call"})
        done = {**item, "arguments": json.dumps({"topic": "outage", "spoken_language": "Mandarin"}),
                "output": json.dumps(mcp_server.lookup("outage", "Mandarin"), ensure_ascii=False)}
        await self.upstream.feed({"type": "response.output_item.done", "response_id": "r1", "item": done})
        await self.upstream.feed({"type": "response.created", "response": {"id": "r2"}})
        await self.upstream.feed({"type": "response.output_audio.delta", "response_id": "r2", "item_id": "a", "delta": "BBBB"})
        await self.upstream.feed({"type": "response.done", "response": {"id": "r2", "status": "completed", "output": []}})
        await until(lambda: any(e["type"] == "turn_done" for e in self.browser.sent))
        kinds = [e["type"] for e in self.browser.sent]
        self.assertEqual(kinds, ["speech_started", "committed", "audio", "knowledge", "audio", "turn_done"])
        self.assertEqual(self.browser.sent[3]["title"], "停电")
        self.assertEqual(self.browser.sent[3]["language"], "Mandarin")
        self.assertFalse(self.upstream.sent)

    async def test_replacement_cancels_the_reply_and_clears_uncommitted_audio(self):
        await self.start()
        await self.turn("r1")
        await until(lambda: self.browser.sent)
        await self.browser.frames.put(WSMessage(WSMsgType.BINARY, b"\0\0" * 10, None))
        await self.browser.frames.put(message({"type": "replace_input"}))
        await until(lambda: len(self.upstream.sent) == 3)
        kinds = [event["type"] for event in self.upstream.sent]
        self.assertEqual(kinds, ["input_audio_buffer.append", "response.cancel", "input_audio_buffer.clear"])
        await self.upstream.feed({"type": "response.done", "response": {"id": "r1", "status": "cancelled", "output": []}})
        await self.browser.frames.put(message({"type": "interrupt"}))
        with self.assertRaises(ValueError):
            await self.task

    async def test_question_clicked_before_the_previous_audio_was_committed_is_answered(self):
        await self.start()
        # Sample A starts; the user clicks sample B before the Agent commits A.
        await self.upstream.feed({"type": "input_audio_buffer.speech_started", "item_id": "a"})
        await until(lambda: self.browser.sent)
        await self.browser.frames.put(message({"type": "replace_input"}))
        await until(lambda: self.upstream.sent)
        self.assertEqual([e["type"] for e in self.upstream.sent], ["input_audio_buffer.clear"])
        # Observed live: after a mid-utterance clear the Agent answers B with no new
        # speech_started or committed event. The response must still become a new turn.
        await self.upstream.feed({"type": "response.created", "response": {"id": "r2"}})
        await self.upstream.feed({"type": "response.output_audio.delta", "response_id": "r2", "item_id": "x", "delta": "AAAA"})
        await self.upstream.feed({"type": "response.done", "response": {"id": "r2", "status": "completed", "output": []}})
        await until(lambda: any(e["type"] == "turn_done" for e in self.browser.sent))
        self.assertEqual([(e["type"], e["turn"]) for e in self.browser.sent], [
            ("speech_started", 1), ("speech_started", 2), ("committed", 2), ("audio", 2), ("turn_done", 2)])

    async def test_recoverable_errors_continue_and_failed_replies_do_not_end_the_call(self):
        await self.start()
        await self.upstream.feed({"type": "error", "error": {"code": "response_cancel_not_active"}})
        await self.turn("r1")
        await self.upstream.feed({"type": "response.done", "response": {"id": "r1", "status": "failed", "output": []}})
        await until(lambda: any(e["type"] == "turn_failed" for e in self.browser.sent))
        await self.upstream.feed({"type": "error", "error": {"code": "server_error"}})
        with self.assertRaises(ValueError):
            await self.task


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def client(self, **settings):
        self.settings = server.Settings(demo=True, **settings)
        self.http = TestClient(TestServer(server.create_app(self.settings), host="127.0.0.1"))
        await self.http.start_server()
        self.settings.port = self.http.port
        self.origin = f"http://127.0.0.1:{self.http.port}"
        return self.http

    async def asyncTearDown(self):
        await self.http.close()

    async def test_loopback_host_origin_and_asset_allowlist(self):
        client = await self.client()
        self.assertEqual((await client.get("/")).status, 200)
        self.assertEqual((await client.get("/", headers={"Host": "attacker.test"})).status, 403)
        self.assertEqual((await client.get("/api/config", headers={"Origin": "https://attacker.test"})).status, 403)
        self.assertEqual((await client.get("/assets/../server.py")).status, 404)
        self.assertEqual((await client.get("/question-audio/zh-HK/unknown.wav")).status, 404)
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await client.ws_connect("/api/voice")

    async def test_offline_preview_answers_from_the_faq_in_the_chosen_language(self):
        client = await self.client()
        config = await (await client.get("/api/config")).json()
        self.assertEqual(config["mode"], "demo")
        async with client.ws_connect("/api/voice", headers={"Origin": self.origin}) as socket:
            self.assertEqual((await socket.receive_json())["type"], "ready")
            await socket.send_json({"type": "ask", "question": "deposit", "locale": "zh-CN"})
            events = []
            while not events or events[-1]["type"] != "turn_done":
                events.append(await socket.receive_json())
        self.assertEqual(events[1]["title"], mcp_server.FAQ["deposit"]["zh-CN"]["title"])
        text = "".join(event["delta"] for event in events if event["type"] == "caption")
        self.assertEqual(text, mcp_server.FAQ["deposit"]["zh-CN"]["summary"])


if __name__ == "__main__":
    unittest.main()
