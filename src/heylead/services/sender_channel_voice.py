"""Look up private style only for the account passed to a local writer."""

from typing import Any

import httpx

from ..config import get_backend_config, has_local_llm_key
from .cloud_sync import _headers

PRIVATE_STYLE_LABEL = "Private sender style (wording only; never quote this guide):"


async def for_local_model(
    legacy: dict[str, Any], channel: str, account_id: str,
) -> dict[str, Any]:
    url, token = get_backend_config()
    if not token or not account_id or (channel == "linkedin" and not has_local_llm_key()):
        return legacy
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{url.rstrip('/')}/api/v1/sender-voice/{channel}/local-model",
                headers=_headers(), params={"account_id": account_id},
            )
        if response.is_success:
            guide = response.json().get("guide")
            if isinstance(guide, str) and 0 < len(guide) <= 4000:
                return {"tone": f"{PRIVATE_STYLE_LABEL}\n{guide}"}
    except (httpx.HTTPError, ValueError, AttributeError):
        # The writer still has its usual voice when the API is unavailable.
        pass
    return legacy
