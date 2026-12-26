# -*- coding: utf-8 -*-
"""Tests for the Claude assistant loop with a fake Anthropic client."""
import copy
from types import SimpleNamespace

import httpx
import pytest

anthropic = pytest.importorskip("anthropic")

from mcp.server.fastmcp import Context, FastMCP  # noqa: E402

from revit_remote.assistant import Assistant  # noqa: E402


class FakeStream:
    """Mimics `async with client.beta.messages.stream(...) as stream`."""

    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            for block in self.response.content:
                if block.type == "text":
                    yield SimpleNamespace(type="text", text=block.text)
        return gen()

    async def get_final_message(self):
        return self.response


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        # The assistant passes its live message list; snapshot it as sent.
        snapshot = dict(kwargs)
        snapshot["messages"] = copy.deepcopy(kwargs["messages"])
        self.requests.append(snapshot)
        return FakeStream(self.responses.pop(0))


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(name, inputs, block_id="tu_1"):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=inputs)


def response(content, stop_reason):
    return SimpleNamespace(content=content, stop_reason=stop_reason, stop_details=None)


@pytest.fixture
def mcp():
    server = FastMCP("t")

    @server.tool()
    async def get_wall_count(ctx: Context = None) -> str:
        """Count walls"""
        if ctx:
            await ctx.info("counting")
        return "14 walls"

    @server.tool()
    async def explode(ctx: Context = None) -> str:
        """Always fails"""
        raise RuntimeError("kaboom")

    return server


async def collect(assistant, conversation_id, text):
    return [event async for event in assistant.run(conversation_id, text)]


async def test_tool_round_trip(mcp):
    client = FakeClient([
        response([text_block("Let me check."), tool_block("get_wall_count", {})], "tool_use"),
        response([text_block("There are 14 walls.")], "end_turn"),
    ])
    assistant = Assistant(mcp, model="claude-opus-5-6", effort="low")
    assistant._client = client

    events = await collect(assistant, None, "How many walls?")
    types = [e["type"] for e in events]
    assert types[0] == "conversation" and types[-1] == "done"
    assert "tool_use" in types and "tool_result" in types
    tool_result = next(e for e in events if e["type"] == "tool_result")
    assert tool_result["text"] == "14 walls" and tool_result["is_error"] is False
    assert [e["text"] for e in events if e["type"] == "text"] == ["Let me check.", "There are 14 walls."]

    # Second request carries the full history: user, assistant(tool_use), user(tool_result)
    second = client.requests[1]
    assert [m["role"] for m in second["messages"]] == ["user", "assistant", "user"]
    assert second["messages"][2]["content"][0]["type"] == "tool_result"
    assert second["messages"][2]["content"][0]["tool_use_id"] == "tu_1"
    assert second["model"] == "claude-opus-5-6"
    assert second["output_config"] == {"effort": "low"}
    assert second["thinking"] == {"type": "adaptive"}
    assert second["fallbacks"] == "default"
    assert [t["name"] for t in second["tools"]] == ["explode", "get_wall_count"]

    # Conversation persists for the next turn.
    conv_id = events[0]["conversation_id"]
    assert len(assistant.conversation(conv_id).messages) == 4


async def test_tool_errors_are_returned_to_claude_not_raised(mcp):
    client = FakeClient([
        response([tool_block("explode", {}, "tu_9")], "tool_use"),
        response([text_block("That tool failed.")], "end_turn"),
    ])
    assistant = Assistant(mcp)
    assistant._client = client

    events = await collect(assistant, None, "do it")
    err = next(e for e in events if e["type"] == "tool_result")
    assert err["is_error"] is True and "kaboom" in err["text"]
    sent = client.requests[1]["messages"][2]["content"][0]
    assert sent["is_error"] is True


async def test_refusal_is_reported(mcp):
    refused = response([], "refusal")
    refused.stop_details = SimpleNamespace(explanation="Not doing that.")
    client = FakeClient([refused])
    assistant = Assistant(mcp)
    assistant._client = client

    events = await collect(assistant, None, "hmm")
    assert any(e["type"] == "error" and "Not doing that." in e["message"] for e in events)
    assert events[-1]["type"] == "done"


async def test_auth_error_removes_user_turn(mcp, monkeypatch):
    class Boom:
        beta = SimpleNamespace(messages=SimpleNamespace(stream=None))

    def raise_auth(**kwargs):
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        raise anthropic.AuthenticationError(
            "bad key", response=httpx.Response(401, request=request), body=None
        )

    Boom.beta.messages.stream = raise_auth
    assistant = Assistant(mcp)
    assistant._client = Boom()

    events = await collect(assistant, None, "hello")
    error = next(e for e in events if e["type"] == "error")
    assert "credentials" in error["message"]
    conv_id = events[0]["conversation_id"]
    assert assistant.conversation(conv_id).messages == []
