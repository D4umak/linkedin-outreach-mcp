"""A machine HeyLead signed out: how the client knows, and what it says (guard 8, heylead-api#8592).

Since api slice 2a (#9087) a token whose device, or whole account, was signed
out on heylead.dev (the device list, or "sign out everywhere") gets HTTP 401
with ``{"detail": "Token revoked", "code": "signed_out"}`` on REST and on
/mcp. Before this module every client 401 handler read that answer as an
expired token, and some as a disconnected LinkedIn account; neither is true,
and refreshing or reconnecting LinkedIn fixes nothing.

What this module owns:

- ``is_signed_out_response``: the one test of that answer. Only HTTP 401 with
  ``code == "signed_out"`` in a JSON object body. A 503 ``code: try_again``
  (the server could not check the sign-in yet) is a retry and never matches;
  neither does a plain 401 (expired or invalid token, today's words) or a 403.
- ``note_signed_out`` / ``token_signed_out``: a sha256 fingerprint of the
  refused token, kept in a file under the HeyLead home because the daemon and
  the MCP server are separate processes. A new token has a new fingerprint,
  so pasting a fresh setup message clears the state on its own.
  ``config.sign_in_lapsed()`` is the one reader that every not-signed-in
  surface already goes through.
- ``SignedOutError``: what ``BackendClient`` raises, through an httpx response
  hook installed in its ``__init__``, instead of the per-site "JWT expired"
  words. It subclasses ``UnipileAuthError`` so every existing ``except`` keeps
  catching it.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import platform
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote
from pathlib import Path
from typing import Any

import httpx

from . import constants
from .linkedin.unipile import UnipileAuthError

logger = logging.getLogger(__name__)

SIGNED_OUT_CODE = "signed_out"
STATE_FILE = "signed_out.json"

# The short reason config.sign_in_lapsed() returns; sign_in_lapsed_line puts
# it in brackets after "HeyLead is not signed in on this machine".
SIGNED_OUT_REASON = "this machine was signed out of HeyLead on heylead.dev"

# The words a tool answers with. Never LinkedIn, never "expired": the token
# is fine, HeyLead refused this machine, and only a new sign-in helps.
SIGNED_OUT_MESSAGE = (
    "This machine was signed out of HeyLead on heylead.dev, so HeyLead does "
    "nothing here until you sign in again. Trying again won't help. "
    f"To sign in, {constants.WHERE_TO_COPY}"
)


class SignedOutError(UnipileAuthError):
    """The backend answered 401 ``code: signed_out``: this machine was signed out."""

    def __init__(self, message: str = "") -> None:
        super().__init__(message or SIGNED_OUT_MESSAGE)


def _body_code(resp: httpx.Response) -> str:
    try:
        body = json.loads(resp.content or b"")
    except (ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(body, dict):
        return ""
    code = body.get("code")
    return code if isinstance(code, str) else ""


def is_signed_out_response(resp: httpx.Response) -> bool:
    """True only for HTTP 401 whose JSON object body says ``code: signed_out``.

    The body must already be read (``await resp.aread()`` in async code).
    """
    return resp.status_code == 401 and _body_code(resp) == SIGNED_OUT_CODE


def _fingerprint(jwt: str) -> str:
    return hashlib.sha256(jwt.encode("utf-8")).hexdigest()


def _state_path() -> Path:
    from .config import _heylead_home

    return _heylead_home() / STATE_FILE


def bearer_of(request: httpx.Request) -> str:
    """The token a request carried, "" without a Bearer header.

    The note fingerprints this token, never the one stored now: a late 401
    for the old token must not mark a freshly pasted one as signed out.
    """
    auth = request.headers.get("authorization", "")
    if auth[:7].lower() != "bearer ":
        return ""
    return auth[7:].strip()


def note_signed_out(jwt: str) -> None:
    """Remember that the backend signed out the machine holding ``jwt``."""
    if not jwt:
        return
    path = _state_path()
    data = {"fingerprint": _fingerprint(jwt), "at": int(time.time())}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".signed_out.")
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except OSError:
        logger.warning("Could not record that this machine was signed out", exc_info=True)


def token_signed_out(jwt: str) -> bool:
    """True when the backend signed out the machine holding exactly this token.

    A missing or unreadable state file reads as not signed out.
    """
    if not jwt:
        return False
    try:
        data: Any = json.loads(_state_path().read_text())
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("fingerprint") == _fingerprint(jwt)


def signed_out_now() -> bool:
    """True when the stored sign-in token is one the backend signed out."""
    from .config import get_backend_config

    _url, jwt = get_backend_config()
    return token_signed_out(jwt)


def note_if_signed_out(resp: httpx.Response) -> bool:
    """Record the refused token when ``resp`` (already read) is a signed_out 401."""
    if not is_signed_out_response(resp):
        return False
    note_signed_out(bearer_of(resp.request))
    return True


async def raise_if_signed_out(resp: httpx.Response) -> None:
    """httpx response hook: note the token and raise SignedOutError on a signed_out 401.

    Anything but a 401 passes untouched and unread, a 503 ``try_again``
    included: that one is a retry, never a sign-out.
    """
    if resp.status_code != 401:
        return
    await resp.aread()
    if note_if_signed_out(resp):
        logger.warning("HeyLead signed this machine out (401 signed_out)")
        raise SignedOutError()


EVENT_HOOKS: dict[str, list[Any]] = {"response": [raise_if_signed_out]}


# ── The machine's name, for the dashboard's device list (#8592 criterion 8) ──

DEVICE_NAME_HEADER = "X-HeyLead-Device-Name"


def _machine_name() -> str:
    """The name a person gave this machine ("Denys’s MacBook Pro"), "" if none.

    macOS keeps it as the ComputerName; ``platform.node()`` is the host name
    elsewhere, and the fallback when scutil cannot answer.
    """
    if sys.platform == "darwin":
        try:
            out = subprocess.run(
                ["scutil", "--get", "ComputerName"],
                capture_output=True, text=True, timeout=2, check=False,
            )
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.node().strip()


@functools.lru_cache(maxsize=1)
def device_name_header_value() -> str:
    """The machine's name, percent-encoded UTF-8 for the header, "" when unknown.

    Encoded because a macOS name carries non-ASCII (a curly apostrophe) and
    a raw non-ASCII header value makes httpx raise. The server decodes it,
    strips control characters, caps it and stores it once per token. Never
    log it: it is a person's name.
    """
    return quote(_machine_name(), safe="")
