"""Transport for the hosted decision over an existing LinkedIn candidate set."""

import json

import httpx

from ..linkedin.backend_client import BackendClient

FIELDS = frozenset({"job_titles", "industries", "locations", "company_locations", "departments"})
_MAX_BODY_BYTES = 32_768
_MAX_CANDIDATES = 64
_TIMEOUT = httpx.Timeout(30.0, read=45.0)


def _fits(value: str, limit: int) -> bool:
    try:
        return bool(value.strip()) and "\x00" not in value and len(value.encode("utf-8")) <= limit
    except UnicodeEncodeError:
        return False


async def select_hosted_candidate_codes(
    client: BackendClient,
    *,
    workspace_id: str,
    field: str,
    label: str,
    icp_name: str,
    candidates: list[dict[str, str]],
) -> list[str]:
    """Return only verified offered codes in their original order.

    The caller owns the captured workspace selection and conservative fallback.
    An oversized offer is rejected as a unit so the caller can consider all
    original validated candidates in that fallback.
    """
    if (
        not client.jwt_token or not _fits(workspace_id, 128) or field not in FIELDS
        or not _fits(label, 240) or not _fits(icp_name, 240)
        or not 1 <= len(candidates) <= _MAX_CANDIDATES
    ):
        return []
    for candidate in candidates:
        if not _fits(candidate["name"], 240) or not _fits(candidate["code"], 128):
            return []

    payload = json.dumps({
        "workspace_id": workspace_id,
        "field": field,
        "label": label,
        "icp_name": icp_name,
        "candidates": candidates,
    }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > _MAX_BODY_BYTES:
        return []

    try:
        response = await client._post(
            f"{client.base_url}/api/v1/icp/candidate-filter",
            headers={**client._headers(), "X-Org-Id": workspace_id},
            content=payload,
            timeout=_TIMEOUT,
        )
        if response.status_code != 200:
            return []
        body = response.json()
    except (httpx.HTTPError, ValueError):
        return []
    if not isinstance(body, dict) or body.get("workspace_id") != workspace_id:
        return []
    codes = body.get("param_codes")
    if not isinstance(codes, list) or len(codes) > _MAX_CANDIDATES or not all(isinstance(code, str) for code in codes):
        return []
    selected = set(codes)
    return [candidate["code"] for candidate in candidates if candidate["code"] in selected]
