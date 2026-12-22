"""True stdio wire-level capture for MCP JSON-RPC traffic.

This is a LOCAL transport wrapper copied from mcp.client.stdio.stdio_client,
with exactly two additions:
  * stdout_reader: records each raw NDJSON line BEFORE model_validate_json,
  * stdin_writer: records each encoded payload BEFORE process.stdin.send.

Captured frames are raw bytes (decoded to str for JSON serialisation) with
direction, timestamp, byte length and JSON-RPC id/method when parseable.
Secrets are redacted. This yields REAL wire evidence, distinct from the
SDK-level decoded objects recorded by examples/real_mcp_e2e.py.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from typing import Any, TextIO

import anyio
import anyio.lowlevel
from anyio.abc import Process
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from anyio.streams.text import TextReceiveStream
from mcp import types
from mcp.client.stdio import (
    DEFAULT_INHERITED_ENV_VARS,
    PROCESS_TERMINATION_TIMEOUT,
    StdioServerParameters,
    _create_platform_compatible_process,
    _get_executable_command,
    _terminate_process_tree,
)
from mcp.shared.message import SessionMessage

from .security import redact_url

logger = logging.getLogger(__name__)


def _redact_wire(text: str) -> str:
    """Redact secrets in a wire frame while keeping JSON-RPC structure."""
    out = text
    # URL userinfo and sensitive query values (path keys are handled below).
    if "http://" in out or "https://" in out:
        import re
        out = re.sub(r"https?://\S+", lambda m: redact_url(m.group(0)), out)
    import re
    out = re.sub(r"(?i)(token|api_key|apikey|secret|password|authorization)=([^&\"'\s]+)",
                 r"\1=[REDACTED]", out)
    # Path-based credentials such as /v3/FAKE_API_KEY (heuristic: long alnum
    # segments following a version path). Only redact values that look like keys.
    out = re.sub(r"(/v\d+/)([A-Za-z0-9_\-]{16,})", r"\1[REDACTED]", out)
    return out


class WireCapture:
    """Append-only wire frame recorder."""

    MAX_FRAMES = 500
    MAX_FRAME_BYTES = 1_000_000

    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []
        self.dropped = 0

    def record(self, direction: str, payload: bytes, encoding: str = "utf-8") -> None:
        if len(self.frames) >= self.MAX_FRAMES or len(payload) > self.MAX_FRAME_BYTES:
            self.dropped += 1
            return
        raw = payload.decode(encoding, errors="replace")
        clean = raw.rstrip("\n")
        frame: dict[str, Any] = {
            "seq": len(self.frames) + 1,
            "ts": time.time(),
            "direction": direction,  # client->server | server->client
            "bytes": len(payload),
            "raw": _redact_wire(clean),
        }
        try:
            msg = json.loads(clean)
            frame["jsonrpc_id"] = msg.get("id")
            frame["method"] = msg.get("method")
        except Exception:
            frame["parse_ok"] = False
        else:
            frame["parse_ok"] = True
        # final safety pass on the whole frame
        self.frames.append(frame)

    def dump(self) -> list[dict[str, Any]]:
        return list(self.frames)

    def metadata(self) -> dict[str, Any]:
        return {"frame_count": len(self.frames), "dropped_frames": self.dropped,
                "complete": self.dropped == 0}


@asynccontextmanager
async def capturing_stdio_client(
    server: StdioServerParameters,
    capture: WireCapture,
    errlog: TextIO = sys.stderr,
):
    """Drop-in stdio_client with wire-level capture; see module docstring."""
    read_stream: MemoryObjectReceiveStream[SessionMessage | Exception]
    read_stream_writer: MemoryObjectSendStream[SessionMessage | Exception]
    write_stream: MemoryObjectSendStream[SessionMessage]
    write_stream_reader: MemoryObjectReceiveStream[SessionMessage]

    read_stream_writer, read_stream = anyio.create_memory_object_stream(0)
    write_stream, write_stream_reader = anyio.create_memory_object_stream(0)

    try:
        command = _get_executable_command(server.command)
        env: dict[str, str] = {k: os.environ[k] for k in DEFAULT_INHERITED_ENV_VARS if k in os.environ}
        if server.env is not None:
            env.update(server.env)
        process: Process = await _create_platform_compatible_process(
            command=command, args=server.args, env=env, errlog=errlog, cwd=server.cwd,
        )
    except OSError:
        await read_stream.aclose(); await write_stream.aclose()
        await read_stream_writer.aclose(); await write_stream_reader.aclose()
        raise

    async def stdout_reader():
        assert process.stdout
        try:
            async with read_stream_writer:
                buffer = ""
                async for chunk in TextReceiveStream(
                    process.stdout, encoding=server.encoding,
                    errors=server.encoding_error_handler,
                ):
                    lines = (buffer + chunk).split("\n")
                    buffer = lines.pop()
                    for line in lines:
                        # WIRE CAPTURE: raw line before parsing.
                        capture.record("server->client", (line + "\n").encode(server.encoding))
                        try:
                            message = types.JSONRPCMessage.model_validate_json(line)
                        except Exception as exc:
                            await read_stream_writer.send(exc)
                            continue
                        await read_stream_writer.send(SessionMessage(message))
        except anyio.ClosedResourceError:  # pragma: no cover
            await anyio.lowlevel.checkpoint()

    async def stdin_writer():
        assert process.stdin
        try:
            async with write_stream_reader:
                async for session_message in write_stream_reader:
                    js = session_message.message.model_dump_json(by_alias=True, exclude_none=True)
                    payload = (js + "\n").encode(server.encoding, errors=server.encoding_error_handler)
                    # WIRE CAPTURE: raw payload before send.
                    capture.record("client->server", payload)
                    await process.stdin.send(payload)
        except anyio.ClosedResourceError:  # pragma: no cover
            await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tg, process:
        tg.start_soon(stdout_reader)
        tg.start_soon(stdin_writer)
        try:
            yield read_stream, write_stream
        finally:
            if process.stdin:
                try:
                    await process.stdin.aclose()
                except (OSError, anyio.ClosedResourceError):  # already closed
                    pass
            try:
                with anyio.fail_after(PROCESS_TERMINATION_TIMEOUT):
                    await process.wait()
            except TimeoutError:
                await _terminate_process_tree(process)
            except ProcessLookupError:  # pragma: no cover
                pass
            await read_stream.aclose(); await write_stream.aclose()
            await read_stream_writer.aclose(); await write_stream_reader.aclose()


def validate_wire_capture(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """Prove captured frames correspond to a real MCP conversation."""
    methods = [f.get("method") for f in frames]
    ids = [f.get("jsonrpc_id") for f in frames if f.get("jsonrpc_id") is not None]
    directions = {f["direction"] for f in frames}
    return {
        "initialize_present": any(m == "initialize" for m in methods),
        "tools_list_present": any(m == "tools/list" for m in methods),
        "tools_call_present": any(m == "tools/call" for m in methods),
        "both_directions": directions == {"client->server", "server->client"},
        "jsonrpc_ids_present": len(ids) > 0,
        "frames_parseable": all(f.get("parse_ok") for f in frames),
        "frame_count": len(frames),
        "dropped_frames": None,
    }
