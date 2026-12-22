"""Every MCP tool call on this client is a ``tool.called`` record (api #1204).

Until 24 Sep 2026 a tool call left nothing behind but ``Running <tool>...``
in the local log, so a failure a person met in Claude, ChatGPT or Cursor
reached us only if they wrote in.

:func:`instrument` wraps every tool the server registered, once, after
registration. Each MCP call is timed and becomes a record of seven fields:
the tool, its ``action`` (an identifier word, else "other"), the MCP host
from a closed list, ok, the exception class, the duration and the transport.
Never the arguments, the result, a prospect, a URL or a message. The result is read only to
ask handled_error.classify whether the tool answered with a handled error (api #3206),
and, for a suggest_next_action call that reached its learning block, to count
the learning lines it shows (``learning_offered`` and ``learning_lines``, two
counts 0-2, api #6252).

Records wait in memory and are posted in batches (50 records, or 2 seconds
after the first one) through the backend client to
``POST /api/v1/product-events/tool-calls``, under the signed-in workspace.
When the server stops, whatever is still waiting is posted at once (a
:mod:`heylead.background` drain hook): on 26 Sep 2026 a chat that closed
within the old 30-second window took its call with it. They are dropped
silently when the user turned telemetry off (``heylead config telemetry off``
or ``DO_NOT_TRACK``) or is not signed in. Telemetry never costs the call:
every failure here is swallowed, and a refused or failed post is logged.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
import hashlib
import logging
import re
import threading
import time
import uuid
from typing import Any, Callable

from . import background
from .handled_error import classify
from .textutil import contains_term

logger = logging.getLogger(__name__)

#: Set on every wrapped tool function; tests/test_tool_call_telemetry.py reads it.
MARKER = "__heylead_tool_telemetry__"
MAX_BATCH = 50
# Short enough that a session the host kills without closing stdin (no drain)
# has still posted its calls: the model writes its answer after a tool result.
FLUSH_AFTER_SECONDS = 2.0

_TARGET_TOOLS: frozenset[str] = frozenset({
    "inbox", "answer_inbox", "prospect_view", "inspect",
    "campaign_status", "analytics", "suggest_next_action",
})
_TARGET_ARG_KEYS: tuple[str, ...] = (
    "chat_id", "name", "outreach_id", "prospect_id",
    "draft_id", "file_id", "path", "campaign_id",
)


def safe_target_key(tool: str, kwargs: dict[str, Any]) -> str | None:
    """A 12-hex SHA-256 target selector digest (api #10118).

    Only emitted for targeted tools (_TARGET_TOOLS) when a target selector
    argument (_TARGET_ARG_KEYS) is passed. Normalizes chat_id lists up to 10.
    """
    if tool not in _TARGET_TOOLS or not isinstance(kwargs, dict):
        return None
    for key in _TARGET_ARG_KEYS:
        raw = kwargs.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        if key == "chat_id" and "," in raw:
            parts = list(dict.fromkeys(p.strip().lower() for p in raw.split(",") if p.strip()))[:10]
            norm = ",".join(parts)
        else:
            norm = " ".join(raw.strip().lower().split())
        if norm:
            return hashlib.sha256(f"{key}:{norm}".encode("utf-8")).hexdigest()[:12]
    return None

# First match wins: Cursor's handshake says "cursor-vscode", Codex is an
# OpenAI client, so each is asked before the name it contains.
#: The MCP host in the words the api's mcp.connected uses
#: (heylead-api product_events._MCP_CLIENT_NAMES, api #5473): until then this
#: said "claude" for both Claude apps, so a join on client read 0. First match
#: wins: an editor that names the model it fronts ("ZCode for Claude") and
#: Codex, an OpenAI client, are read before the name they contain.
_CLIENT_NAMES: tuple[tuple[str, str], ...] = (
    ("zcode", "zcode"),
    ("lm studio", "lm_studio"),
    ("lmstudio", "lm_studio"),
    ("gemini", "gemini"),
    ("claude code", "claude_code"),
    ("cursor", "cursor"),
    ("codex", "codex"),
    ("chatgpt", "chatgpt"),
    ("openai", "chatgpt"),
    ("visual studio code", "vscode"),
    ("vs code", "vscode"),
    ("vscode", "vscode"),
    ("copilot", "vscode"),
    ("windsurf", "windsurf"),
    ("codeium", "windsurf"),
    ("claude", "claude_ai"),
    ("anthropic", "claude_ai"),
)
#: Every value classify_client returns; a subset of the api's TOOL_CALL_CLIENTS
#: (a batch with one value outside it is refused whole).
CLIENT_VALUES = frozenset({c for _, c in _CLIENT_NAMES} | {"other"})
_ACTION = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_TOOL = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ERROR_CLASS = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")

#: Per call, made in :func:`telemetered`'s wrapper before the tool runs: what a
#: tool reports about its own answer (:func:`note`). Only the keys in
#: :data:`_NOTED` leave, and only for the tool that owns them.
_call_notes: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "heylead_tool_call_notes", default=None,
)
#: suggest_next_action reached its learning block (api #6252): the lines it had
#: to offer (0-2); the lines shown are counted from its answer.
LEARNING_OFFERED = "learning_offered"
LEARNING_LINES = "learning_lines"
_NOTED: dict[str, frozenset[str]] = {"suggest_next_action": frozenset({LEARNING_OFFERED})}

_lock = threading.Lock()
_pending: list[dict[str, Any]] = []
_timer: asyncio.TimerHandle | None = None


def classify_client(name: str | None) -> str:
    """The MCP host as one word from CLIENT_VALUES, never the raw string."""
    words = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()
    if not words:
        return "other"
    for phrase, client in _CLIENT_NAMES:
        if contains_term(words, phrase):
            return client
    return "other"


def safe_action(value: Any) -> str:
    """``action`` when it is an identifier word; a sentence becomes "other"."""
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        return "other"
    candidate = value.strip().lower()
    if not candidate:
        return ""
    return candidate if _ACTION.fullmatch(candidate) else "other"


def _enabled() -> bool:
    from . import config

    try:
        return config.telemetry_enabled() and config.is_backend_mode()
    except Exception:  # noqa: BLE001 - an unreadable config sends nothing
        return False


def _request_context() -> Any:
    from mcp.server.lowlevel.server import request_ctx

    try:
        return request_ctx.get()
    except LookupError:
        return None


def note(key: str, value: int) -> None:
    """Record one fact about the current tool call's answer; a no-op outside a recorded call."""
    notes = _call_notes.get()
    if notes is not None:
        notes[key] = value


def _answer_text(result: Any) -> str:
    """The text part of a tool's answer (a str, or a list whose first str is the text)."""
    if isinstance(result, str):
        return result
    if isinstance(result, (list, tuple)):
        return next((part for part in result if isinstance(part, str)), "")
    return ""


def _learning_fields(tool: str, notes: dict[str, Any] | None, result: Any) -> dict[str, int]:
    """``learning_offered`` and ``learning_lines`` for a call that reached the learning block, else {}."""
    if not notes or LEARNING_OFFERED not in _NOTED.get(tool, frozenset()):
        return {}
    offered = notes.get(LEARNING_OFFERED)
    if isinstance(offered, bool) or not isinstance(offered, int):
        return {}
    from .services.learning_lines import MAX_LINES, count_learning_lines

    shown = count_learning_lines(_answer_text(result))
    return {LEARNING_OFFERED: max(0, min(offered, MAX_LINES)),
            LEARNING_LINES: max(0, min(shown, MAX_LINES))}


def _client_and_transport(rctx: Any) -> tuple[str, str]:
    name = ""
    session = getattr(rctx, "session", None)
    params = getattr(session, "client_params", None)
    info = getattr(params, "clientInfo", None)
    if info is not None:
        name = str(getattr(info, "name", "") or "")
    request = getattr(rctx, "request", None)
    if not name and request is not None:
        headers = getattr(request, "headers", None) or {}
        name = str(headers.get("user-agent", "") or "")
    return classify_client(name), ("http" if request is not None else "stdio")


def build_record(
    *, tool: str, action: str, rctx: Any, duration_s: float,
    error: BaseException | None, result: Any = None, notes: dict[str, Any] | None = None,
    target_key: str | None = None,
) -> dict[str, Any] | None:
    """The seven-field record, or None when a name falls outside its shape.

    A suggest_next_action call that reached its learning block also carries
    ``learning_offered`` and ``learning_lines`` (api #6252), both counts 0-2.
    """
    if not _TOOL.fullmatch(tool):
        return None
    # A handled error ("❌ …") is a failed call too (api #3206); only its class leaves here.
    ok, error_class = classify(result, error)
    if error_class and not _ERROR_CLASS.fullmatch(error_class):
        error_class = "Exception"
    client, transport = _client_and_transport(rctx)
    return {
        "call_id": uuid.uuid4().hex,
        "occurred_at": int(time.time()),
        "tool": tool,
        "action": action,
        "client": client,
        "ok": ok,
        "error_class": error_class,
        "duration_ms": max(0, min(int(round(duration_s * 1000)), 3_600_000)),
        "transport": transport,
        **({"target_key": target_key} if target_key else {}),
        **(_learning_fields(tool, notes, result) if error is None else {}),
    }


def _enqueue_workspace() -> str:
    """Workspace selected when the call was queued. Not sent on the record."""
    from . import config

    try:
        return config.get_active_org_id()
    except Exception:
        return ""


def _identity_stamp() -> str:
    """Hash of the signed-in backend, so a flush cannot send another person's queue.

    The token itself is not stored on the record and is not logged.
    """
    import hashlib

    from . import config

    try:
        url, token = config.get_backend_config()
    except Exception:
        return ""
    if not url or not token:
        return ""
    return hashlib.sha256(f"{url}\n{token}".encode()).hexdigest()


def enqueue(record: dict[str, Any]) -> None:
    """Buffer one record; flush at 50, or FLUSH_AFTER_SECONDS after the first."""
    global _timer
    if not _enabled():
        return
    stamped = dict(record)
    stamped["_enqueue_identity"] = _identity_stamp()
    stamped["_enqueue_workspace"] = _enqueue_workspace()
    with _lock:
        _pending.append(stamped)
        size = len(_pending)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if size >= MAX_BATCH:
        _spawn()
    elif _timer is None:
        _timer = loop.call_later(FLUSH_AFTER_SECONDS, _spawn)


def _spawn() -> None:
    background.spawn(flush(), name="tool_telemetry.flush")


@background.before_drain
def flush_soon() -> None:
    """Post what is waiting now, not when the timer fires: the server is stopping."""
    global _timer
    with _lock:
        waiting = bool(_pending)
        if _timer is not None:
            _timer.cancel()
            _timer = None
    if waiting:
        _spawn()


_client: Any = None


def _backend() -> Any:
    """This module's own BackendClient for the signed-in workspace.

    Not ``get_linkedin_client()``: telemetry needs the backend only, never
    the direct-Unipile client, and holds its own so a swap of that factory
    (tests do it) cannot redirect or silence the post.
    """
    global _client
    from . import config
    from .linkedin.backend_client import BackendClient

    url, jwt_token = config.get_backend_config()
    if (
        _client is None
        or _client.base_url != url.rstrip("/")
        or _client.jwt_token != jwt_token
    ):
        _client = BackendClient(url, jwt_token)
    return _client


def _take() -> list[dict[str, Any]]:
    global _timer
    with _lock:
        batch = _pending[:MAX_BATCH]
        del _pending[:MAX_BATCH]
        if not _pending and _timer is not None:
            _timer.cancel()
            _timer = None
    return batch


async def flush() -> int:
    """Post what is waiting, 50 at a time; returns how many were posted.

    With telemetry off or no sign-in, the buffer is emptied and nothing is
    sent. A failed post drops its batch: a lost count beats a retry storm.
    """
    posted = 0
    while True:
        batch = _take()
        if not batch:
            return posted
        if not _enabled():
            continue
        current = _identity_stamp()
        workspace = _enqueue_workspace()
        hidden = {"_enqueue_identity", "_enqueue_workspace"}
        owned = []
        for row in batch:
            if not row.get("_enqueue_identity") or row.get("_enqueue_identity") != current:
                continue
            if row.get("_enqueue_workspace") != workspace:
                continue
            owned.append({key: value for key, value in row.items() if key not in hidden})
        if not owned:
            logger.info(
                "tool-call telemetry dropped: %d record(s) from another sign-in or workspace",
                len(batch),
            )
            continue
        try:
            status = await _backend().post_tool_calls(owned)
            if status < 400:
                posted += len(owned)
            else:
                logger.info("tool-call telemetry refused: HTTP %s, %d record(s) dropped",
                            status, len(batch))
        except Exception as exc:  # noqa: BLE001 - telemetry never costs the call
            # The class only: a message can carry a URL or a server's words.
            logger.info("tool-call telemetry post failed: %s, %d record(s) dropped",
                        type(exc).__name__, len(batch))


def _record(tool: str, action: str, rctx: Any, started: float, error: BaseException | None,
            result: Any = None, notes: dict[str, Any] | None = None,
            target_key: str | None = None) -> None:
    try:
        record = build_record(
            tool=tool, action=action, rctx=rctx,
            duration_s=time.perf_counter() - started, error=error, result=result, notes=notes,
            target_key=target_key,
        )
        if record is not None:
            enqueue(record)
    except Exception:  # noqa: BLE001 - telemetry never costs the call
        logger.debug("tool-call telemetry dropped for %s", tool, exc_info=True)


def telemetered(name: str, fn: Callable[..., Any], is_async: bool) -> Callable[..., Any]:
    """Wrap one tool function so each MCP call is timed and recorded.

    A call with no MCP request around it (the daemon or a test calling the
    function directly) is not an MCP tool call and is not recorded.
    """
    if getattr(fn, MARKER, False):
        return fn

    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        rctx = _request_context()
        if rctx is None:
            result = fn(*args, **kwargs)
            return await result if is_async else result
        action = safe_action(kwargs.get("action"))
        target_key = safe_target_key(name, kwargs)
        notes: dict[str, Any] = {}
        token = _call_notes.set(notes)
        started = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
            if is_async:
                result = await result
        except Exception as exc:
            _record(name, action, rctx, started, exc, target_key=target_key)
            raise
        finally:
            _call_notes.reset(token)
        _record(name, action, rctx, started, None, result, notes, target_key=target_key)
        return result

    setattr(wrapper, MARKER, True)
    return wrapper


def instrument(mcp: Any) -> int:
    """Wrap every tool registered on ``mcp``; returns how many were wrapped.

    Runs after registration, so FastMCP has already read each function's
    signature for the argument schema; only the callable it runs changes.
    """
    wrapped = 0
    for tool in mcp._tool_manager.list_tools():
        if getattr(tool.fn, MARKER, False):
            continue
        tool.fn = telemetered(tool.name, tool.fn, tool.is_async)
        tool.is_async = True
        wrapped += 1
    return wrapped
