"""The one body for a LinkedIn people search (#3024).

The ICP preview built its own dict: no ``category``, and a place name where
discover sends location ids. Unipile refused it, and the preview told the
research agent the same sentence it uses when no seat is connected.

Every people search builds the dict here. A dict literal that sets
``category`` to people, or a dict handed straight to ``search_people``,
is the shape this module replaced.
"""

from __future__ import annotations

import urllib.parse
from typing import Any

SALES_NAV_URL_MAX_LENGTH = 4096


class SalesNavigatorUrlError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def classify_linkedin_search_url(raw: str) -> str:
    """Identify what kind of LinkedIn URL this is, or return 'invalid'."""
    raw = (raw or "").strip()
    try:
        split = urllib.parse.urlsplit(raw)
    except ValueError:
        return "invalid"
    host = (split.hostname or "").lower()
    if host not in ("linkedin.com", "www.linkedin.com"):
        return "invalid"
    path = split.path or ""
    if path.startswith("/sales/search/company") or path.startswith("/sales/lists/company"):
        return "sales_nav_company_search"
    if path.rstrip("/") == "/sales/search/people":
        return "sales_nav_people_search"
    if path.startswith("/sales/lists/"):
        return "sales_nav_lead_list"
    if path.startswith("/search/results/people"):
        return "classic_search_url"
    if path.startswith("/in/") or path.startswith("/sales/lead/"):
        return "profile_url"
    return "invalid"


def is_sales_navigator_people_url(raw: str) -> bool:
    try:
        validate_sales_navigator_people_url(raw)
        return True
    except SalesNavigatorUrlError:
        return False


def is_saved_search_url(raw: str) -> bool:
    if not is_sales_navigator_people_url(raw):
        return False
    try:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(raw).query)
        return "savedSearchId" in query
    except Exception:
        return False


def validate_sales_navigator_people_url(raw: str) -> str:
    """Verify raw is a valid Sales Navigator people search URL; return canonical https."""
    if not raw or not isinstance(raw, str):
        raise SalesNavigatorUrlError("invalid_sales_nav_url", "HeyLead requires a LinkedIn Sales Navigator people search URL.")
    raw = raw.strip()
    if len(raw) > SALES_NAV_URL_MAX_LENGTH:
        raise SalesNavigatorUrlError("invalid_sales_nav_url", f"The URL is too long (max {SALES_NAV_URL_MAX_LENGTH} chars).")

    try:
        split = urllib.parse.urlsplit(raw)
    except ValueError:
        raise SalesNavigatorUrlError("invalid_sales_nav_url", "The URL is not a valid format.")

    scheme = split.scheme.lower()
    if scheme not in ("http", "https"):
         raise SalesNavigatorUrlError("invalid_sales_nav_url", "HeyLead requires an https:// LinkedIn URL.")

    host = (split.hostname or "").lower()
    if host not in ("linkedin.com", "www.linkedin.com"):
         raise SalesNavigatorUrlError("invalid_sales_nav_url", "HeyLead requires a linkedin.com URL.")

    if split.username or split.password:
        raise SalesNavigatorUrlError("invalid_sales_nav_url", "HeyLead URLs cannot contain credentials.")

    canonical_host = "www.linkedin.com"
    path = split.path
    query_str = split.query

    kind = classify_linkedin_search_url(raw)

    if kind == "sales_nav_people_search":
        qs = urllib.parse.parse_qs(query_str)
        if not qs.get("query") and not qs.get("savedSearchId"):
             raise SalesNavigatorUrlError("invalid_sales_nav_url", "HeyLead requires a search query or savedSearchId in the Sales Navigator URL.")
        return urllib.parse.urlunsplit(("https", canonical_host, path, query_str, ""))

    if kind == "sales_nav_lead_list":
        raise SalesNavigatorUrlError("sales_nav_lead_list_url", "HeyLead does not support Sales Navigator Lead Lists yet; use a People Search instead.")
    if kind == "sales_nav_company_search":
        raise SalesNavigatorUrlError("sales_nav_company_search_url", "HeyLead requires a People Search, not a Company Search.")
    if kind == "classic_search_url":
        raise SalesNavigatorUrlError("classic_search_url", "This is a Classic LinkedIn search; HeyLead requires a Sales Navigator search URL.")
    if kind == "profile_url":
        raise SalesNavigatorUrlError("profile_url_not_search", "This is a profile URL; HeyLead requires a Sales Navigator search URL.")

    raise SalesNavigatorUrlError("invalid_sales_nav_url", "HeyLead requires a valid Sales Navigator people search URL.")


def people_body(
    *,
    api: str = "classic",
    category: str = "people",
    limit: int | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """A people-search payload. Empty values are left out (Unipile 400s on them)."""
    if fields.get("url"):
        fields["url"] = validate_sales_navigator_people_url(fields["url"])
        api = "sales_navigator"

    body: dict[str, Any] = {
        "api": api or "classic",
        "category": category or "people",
    }

    if limit is not None:
        body["limit"] = limit
    for key, value in fields.items():
        if value is None or value == "" or value == [] or value == {}:
            continue
        body[key] = value
    return body


# Sales Navigator takes these as {"include": [...]}; Classic takes a list.
# The hosted builder sent lists to both, and every Sales Navigator people
# search answered 400 invalid_parameters (campaign 913e1797, #3024).
_SALES_NAVIGATOR_INCLUDE = ("location", "industry", "role", "function", "seniority")


def for_unipile(payload: dict[str, Any]) -> dict[str, Any]:
    """The body in the shape Unipile's schema for its ``api`` accepts."""
    if not isinstance(payload, dict) or payload.get("api") != "sales_navigator":
        return payload
    body = dict(payload)
    for key in _SALES_NAVIGATOR_INCLUDE:
        value = body.get(key)
        if isinstance(value, (list, tuple)):
            body[key] = {"include": list(value)}
    return body
