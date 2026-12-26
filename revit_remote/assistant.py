# -*- coding: utf-8 -*-
"""Claude assistant for the phone app.

Drives the very same MCP tools that main.py registers (in-process, no second
server) through the Claude API, streaming progress events back to the phone.
Conversations are kept server-side so thinking blocks can be replayed
unchanged between turns, as the API requires.
"""

import asyncio
import json
import os
import logging
import time
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_MODEL = os.environ.get("REVIT_REMOTE_MODEL", "claude-opus-5-6")
DEFAULT_EFFORT = os.environ.get("REVIT_REMOTE_EFFORT", "medium")
MAX_TOOL_ROUNDS = int(os.environ.get("REVIT_REMOTE_MAX_TOOL_ROUNDS", "25"))
SESSION_TTL_SECONDS = 6 * 60 * 60
MAX_TOOL_RESULT_CHARS = 60_000

SYSTEM_PROMPT = """You are Revit Remote, an assistant controlling Autodesk Revit on the user's \
workstation while they are away from it, talking to them on a phone.

You have tools that read and modify the open Revit model through pyRevit. Use them \
rather than guessing. Before modifying or deleting anything, make sure you know which \
elements are affected (get_selected_elements, get_current_view_elements, get_element_info). \
Confirm with the user before deleting elements or closing documents unless they already \
asked for exactly that. After a change, say briefly what changed and, when it helps, \
export the relevant view with get_revit_view so the user can see the result on their phone. \
For worksets, view filters, Revit links and category visibility use the dedicated tools \
(get_worksets, set_view_filter, set_revit_links_loaded, set_category_visibility and friends) \
rather than writing code.

The user is reading on a small screen: keep replies short, use plain sentences and short \
lists, and avoid long tables or code unless asked. Element ids are useful to mention so the \
user can tap them in the app."""


def anthropic_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def _truncate(text: str, limit: int = MAX_TOOL_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... [truncated {} characters]".format(len(text) - limit)


class _QuietContext:
    """Context stand-in for tools run outside an MCP request.

    Tools call ctx.info()/ctx.report_progress(), which need a live MCP
    session. Here the caller is the phone app, so those become no-ops.
    """

    request_context = None

    def __init__(self, fastmcp=None):
        self.fastmcp = fastmcp

    async def log(self, level: str, message: str, *args, **kwargs) -> None:
        return None

    async def debug(self, message: str, **extra) -> None:
        return None

    async def info(self, message: str, **extra) -> None:
        return None

    async def warning(self, message: str, **extra) -> None:
        return None

    async def error(self, message: str, **extra) -> None:
        return None

    async def report_progress(self, *args, **kwargs) -> None:
        return None

    @property
    def client_id(self):
        return None

    @property
    def request_id(self):
        return "revit-remote"

    @property
    def session(self):
        raise RuntimeError("No MCP session when called from Revit Remote")


async def call_tool_offline(mcp_server, name: str, arguments: Dict[str, Any]):
    """Run an MCP tool in-process without an MCP client session.

    Uses FastMCP's tool manager directly so logging calls inside the tool do
    not fail; falls back to the public call_tool if internals differ.
    """
    manager = getattr(mcp_server, "_tool_manager", None)
    if manager is not None and hasattr(manager, "call_tool"):
        result = await manager.call_tool(name, arguments or {}, context=_QuietContext(mcp_server))
        try:
            from mcp.server.fastmcp.server import _convert_to_content

            return _convert_to_content(result)
        except ImportError:
            return result
    return await mcp_server.call_tool(name, arguments or {})


def _mcp_result_blocks(result: Any) -> List[Dict[str, Any]]:
    """Convert an MCP call_tool result into Anthropic tool_result content blocks."""
    # mcp >= 1.10 returns (content, structured_content); older returns content.
    if isinstance(result, tuple):
        result = result[0]
    blocks: List[Dict[str, Any]] = []
    for item in result or []:
        item_type = getattr(item, "type", None)
        if item_type == "text":
            blocks.append({"type": "text", "text": _truncate(item.text)})
        elif item_type == "image":
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": getattr(item, "mimeType", "image/png"),
                        "data": item.data,
                    },
                }
            )
        else:
            blocks.append({"type": "text", "text": _truncate(str(item))})
    if not blocks:
        blocks.append({"type": "text", "text": "(tool returned no output)"})
    return blocks


class Conversation:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex
        self.messages: List[Dict[str, Any]] = []
        self.updated = time.time()
        self.lock = asyncio.Lock()


class Assistant:
    """Runs Claude against the MCP server's tools and streams events."""

    def __init__(self, mcp_server, model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT):
        self.mcp = mcp_server
        self.model = model
        self.effort = effort
        self._client = None
        self._tools_cache: Optional[List[Dict[str, Any]]] = None
        self._conversations: Dict[str, Conversation] = {}

    # ---- availability ------------------------------------------------------

    NO_CREDENTIALS = (
        "No Claude credentials on the workstation. Run `ant auth login` there "
        "(or set ANTHROPIC_API_KEY) and restart remote.py."
    )

    def info(self) -> Dict[str, Any]:
        reason = None
        if not anthropic_available():
            reason = "Install the optional dependency: uv sync --extra remote"
        else:
            try:
                self._get_client()
            except Exception:
                reason = self.NO_CREDENTIALS
        return {
            "available": reason is None,
            "model": self.model,
            "effort": self.effort,
            "reason": reason,
        }

    def _get_client(self):
        if self._client is None:
            import anthropic

            # Credentials resolve from ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN
            # or an `ant auth login` profile; nothing is hard-coded here.
            client = anthropic.AsyncAnthropic()
            if not self._has_credentials(client):
                raise RuntimeError("Could not resolve authentication method")
            self._client = client
        return self._client

    @staticmethod
    def _has_credentials(client) -> bool:
        """True when the SDK will be able to authenticate a request.

        The SDK only discovers this at request time; checking up front lets the
        phone show "sign in on the workstation" instead of a dead chat.
        """
        if getattr(client, "api_key", None) or getattr(client, "auth_token", None):
            return True
        # An `ant auth login` profile or other credential provider.
        return getattr(client, "_token_cache", None) is not None

    # ---- conversations -------------------------------------------------------

    def conversation(self, conversation_id: Optional[str]) -> Conversation:
        self._expire()
        if conversation_id and conversation_id in self._conversations:
            return self._conversations[conversation_id]
        conv = Conversation()
        self._conversations[conv.id] = conv
        return conv

    def reset(self, conversation_id: str) -> None:
        self._conversations.pop(conversation_id, None)

    def _expire(self) -> None:
        cutoff = time.time() - SESSION_TTL_SECONDS
        stale = [cid for cid, c in self._conversations.items() if c.updated < cutoff]
        for cid in stale:
            self._conversations.pop(cid, None)

    # ---- tools ----------------------------------------------------------------

    async def tool_definitions(self) -> List[Dict[str, Any]]:
        if self._tools_cache is None:
            tools = await self.mcp.list_tools()
            defs = []
            for tool in tools:
                defs.append(
                    {
                        "name": tool.name,
                        "description": tool.description or "",
                        "input_schema": tool.inputSchema,
                    }
                )
            # Deterministic order keeps the prompt-cache prefix stable.
            defs.sort(key=lambda d: d["name"])
            self._tools_cache = defs
        return self._tools_cache

    async def _call_tool(self, name: str, arguments: Dict[str, Any]) -> List[Dict[str, Any]]:
        result = await call_tool_offline(self.mcp, name, arguments)
        return _mcp_result_blocks(result)

    # ---- main loop ------------------------------------------------------------

    async def run(self, conversation_id: Optional[str], user_text: str) -> AsyncIterator[Dict[str, Any]]:
        """Yield JSON-serialisable events while answering one user message.

        Event types: conversation, text_delta, text, tool_use, tool_result,
        image, error, done.
        """
        if not anthropic_available():
            yield {"type": "error", "message": self.info()["reason"]}
            yield {"type": "done"}
            return

        import anthropic

        conv = self.conversation(conversation_id)
        yield {"type": "conversation", "conversation_id": conv.id}

        try:
            client = self._get_client()
            tools = await self.tool_definitions()
        except Exception as exc:
            logger.warning("Assistant unavailable: %s", exc)
            yield {"type": "error", "message": self.NO_CREDENTIALS if "api_key" in str(exc).lower() or "auth" in str(exc).lower() else "Assistant failed to start: {}".format(exc)}
            yield {"type": "done"}
            return

        async with conv.lock:
            conv.messages.append({"role": "user", "content": user_text})
            conv.updated = time.time()

            for _round in range(MAX_TOOL_ROUNDS + 1):
                try:
                    async with client.beta.messages.stream(
                        model=self.model,
                        max_tokens=16000,
                        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                        thinking={"type": "adaptive"},
                        output_config={"effort": self.effort},
                        betas=["server-side-fallback-2026-07-01"],
                        fallbacks="default",
                        tools=tools,
                        messages=conv.messages,
                    ) as stream:
                        async for event in stream:
                            if event.type == "text":
                                yield {"type": "text_delta", "text": event.text}
                        response = await stream.get_final_message()
                except anthropic.AuthenticationError:
                    conv.messages.pop()  # keep the conversation replayable
                    yield {
                        "type": "error",
                        "message": "Claude API credentials are missing or invalid on the workstation. "
                        "Run `ant auth login` or set ANTHROPIC_API_KEY where Revit Remote runs.",
                    }
                    yield {"type": "done"}
                    return
                except anthropic.RateLimitError:
                    yield {"type": "error", "message": "Claude is rate limited right now. Try again in a moment."}
                    yield {"type": "done"}
                    return
                except anthropic.APIStatusError as exc:
                    yield {"type": "error", "message": "Claude API error ({}): {}".format(exc.status_code, exc.message)}
                    yield {"type": "done"}
                    return
                except anthropic.APIConnectionError:
                    yield {"type": "error", "message": "The workstation could not reach the Claude API (network error)."}
                    yield {"type": "done"}
                    return
                except Exception as exc:  # noqa: BLE001 - the phone must always get an answer
                    logger.exception("Assistant turn failed")
                    conv.messages.pop()
                    message = self.NO_CREDENTIALS if "authentication method" in str(exc).lower() else "Assistant error: {}".format(exc)
                    yield {"type": "error", "message": message}
                    yield {"type": "done"}
                    return

                conv.messages.append({"role": "assistant", "content": response.content})
                conv.updated = time.time()

                final_text = "".join(b.text for b in response.content if b.type == "text")
                if final_text:
                    yield {"type": "text", "text": final_text}

                if response.stop_reason == "refusal":
                    details = getattr(response, "stop_details", None)
                    explanation = getattr(details, "explanation", None) if details else None
                    yield {"type": "error", "message": explanation or "Claude declined this request."}
                    break

                if response.stop_reason == "pause_turn":
                    continue

                if response.stop_reason != "tool_use":
                    if response.stop_reason == "max_tokens":
                        yield {"type": "error", "message": "The reply was cut off (max tokens). Ask to continue."}
                    break

                tool_uses = [b for b in response.content if b.type == "tool_use"]
                for block in tool_uses:
                    yield {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}

                results = await asyncio.gather(
                    *(self._safe_call(b.name, b.input) for b in tool_uses)
                )
                tool_results = []
                for block, (content, is_error) in zip(tool_uses, results):
                    entry = {"type": "tool_result", "tool_use_id": block.id, "content": content}
                    if is_error:
                        entry["is_error"] = True
                    tool_results.append(entry)
                    for part in content:
                        if part["type"] == "image":
                            yield {
                                "type": "image",
                                "tool_use_id": block.id,
                                "media_type": part["source"]["media_type"],
                                "data": part["source"]["data"],
                            }
                        else:
                            yield {
                                "type": "tool_result",
                                "tool_use_id": block.id,
                                "name": block.name,
                                "text": part["text"][:4000],
                                "is_error": is_error,
                            }
                conv.messages.append({"role": "user", "content": tool_results})
            else:
                yield {"type": "error", "message": "Stopped after {} tool rounds.".format(MAX_TOOL_ROUNDS)}

        yield {"type": "done"}

    async def _safe_call(self, name: str, arguments: Dict[str, Any]):
        try:
            return await self._call_tool(name, arguments), False
        except Exception as exc:  # tool failures go back to Claude, never crash the turn
            return [{"type": "text", "text": "Error running {}: {}".format(name, exc)}], True


def serialize_event(event: Dict[str, Any]) -> bytes:
    return (json.dumps(event, default=str) + "\n").encode("utf-8")
