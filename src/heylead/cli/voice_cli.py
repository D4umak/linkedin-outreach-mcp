"""Private channel-voice enrollment via standard input."""

import argparse
import sys

import httpx

from ..config import get_backend_config
from ..services.cloud_sync import _headers

CHANNELS = ("linkedin", "email", "telegram")
MAX_GUIDE_CHARS = 4000


def main(args: list[str], *, transport=None) -> int:
    parser = argparse.ArgumentParser(
        prog="heylead voice",
        description="Save a private writing guide from standard input, check status, or remove it.",
    )
    parser.add_argument("action", choices=("save", "status", "remove"))
    parser.add_argument("channel", choices=CHANNELS)
    options = parser.parse_args(args)
    url, token = get_backend_config()
    if not token:
        print("Sign in with the sending account to manage its voice.", file=sys.stderr)
        return 1
    headers = _headers()
    guide = None
    if options.action == "save":
        if sys.stdin.isatty():
            print("Pass a private voice guide on standard input.", file=sys.stderr)
            return 2
        try:
            submitted = sys.stdin.read(MAX_GUIDE_CHARS + 1)
            guide = submitted.strip()
            guide.encode("utf-8")
        except (UnicodeError, OSError):
            print("Couldn’t read a UTF-8 voice guide from standard input.", file=sys.stderr)
            return 2
        if not guide or len(submitted) > MAX_GUIDE_CHARS or "\x00" in guide:
            print(f"Submit a voice guide of 1 to {MAX_GUIDE_CHARS} characters.", file=sys.stderr)
            return 2
        headers["Content-Type"] = "text/plain; charset=utf-8"
    method = {"save": "PUT", "status": "GET", "remove": "DELETE"}[options.action]
    try:
        with httpx.Client(transport=transport, timeout=30.0) as client:
            response = client.request(
                method, f"{url.rstrip('/')}/api/v1/sender-voice/{options.channel}",
                headers=headers, content=guide,
            )
        if not response.is_success:
            print("Voice request failed. Check your account connection and access.", file=sys.stderr)
            return 1
        saved = response.json()["saved"]
        if not isinstance(saved, bool):
            raise ValueError("Invalid voice status")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        print("Couldn’t confirm the request. Check this account’s voice status.", file=sys.stderr)
        return 1
    print(f"{options.channel.capitalize()} voice {'saved' if saved else 'not saved'} for this account.")
    return 0
