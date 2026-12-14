"""A sending switch the owner must press on heylead.dev (guard 5, heylead-api#8576).

In enforce the api answers a switch-on (launch, resume, scheduler, always-on,
enable_*) with a 403: ``{"detail", "code": "switch_press_required" (today
"press_required"), "request_id", "held": [{switch, subject_id, to, fields,
request_id}]}``. The client echoes the detail with a press link, rolls the local
change back and HOLDS the switch (persisted; keyed by ``held`` or what the
client knows) so no automatic caller asks again. Only the user's own call asks
again. The client never confirms a press nor re-posts ``to``/``fields``: the
api applies it and the local row follows the cloud. Our words are constants.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from urllib.parse import quote

logger = logging.getLogger(__name__)

SWITCH_CODE = "switch_press_required"
MESSAGE_CODE = "press_required"
PRESS_CODES = frozenset({SWITCH_CODE, MESSAGE_CODE})

#: The owner's press page on heylead.dev and its switch-request query key, in
#: ONE place (slice 2 may still move it): /press?switch_request=<id>&org=<org>.
PRESS_ROUTE = ("press", "switch_request")

#: How long a hold stands: a switch request lives 24 h on the api.
HOLD_TTL_SECONDS = 24 * 3600
SETTING = "switch_press_holds"

# ── Our own words (copywriter pass + four-role review, matched to slice 2's
# words-slice2.md): en-GB, no long dashes, never repeat the api's detail.

#: Follows the api's detail when the api left a request for the owner.
LINK_LINE = "Where it waits on heylead.dev: {link}"
#: Follows the api's detail when no request was left: nothing waits.
NO_REQUEST_LINK_LINE = "Switch it on at heylead.dev: {link}"
#: Follows a message press (``press_required`` on a route that is not a switch).
MESSAGE_LINK_LINE = "It waits for the owner's passkey on heylead.dev: {link}"
#: Follows the api's detail when this machine kept the row as it was.
STAYS_LINE = "{subject} stays {state}."
STAYS_SUBJECT_CAMPAIGN = "Campaign '{name}'"
STAYS_SUBJECT_OTHER = "It"
#: The host took the launch or resume (200) but the workspace's switch-on was
#: refused: true over the active footer, before the api's detail.
LAUNCHED_WAITS_LINE = (
    "Campaign '{name}' is launched. Nothing sends until "
    "\"Switch HeyLead on\" gets the owner's passkey."
)
RESUMED_WAITS_LINE = (
    "Campaign '{name}' is resumed. Nothing sends until "
    "\"Switch HeyLead on\" gets the owner's passkey."
)
#: One line per held switch in show_status and scheduler(action='status'),
#: mirroring the dashboard chip "Waits for the owner's passkey".
HELD_LINE = "{label} waits for the owner's passkey on heylead.dev: {link}"
#: The labels are the dashboard's W6 titles, quoted. A raw switch id is never shown.
SWITCH_LABELS = {
    "scheduler.enabled": "\"Switch HeyLead on\"",
    "scheduler.always_on": "\"Keep HeyLead on\"",
    "campaign.launch": "\"Launch {campaign}\"",
    "campaign.resume": "\"Resume {campaign}\"",
}
CAMPAIGN_SETTING_LABEL = "A setting in Campaign '{name}'"
OTHER_LABEL = "A change"
CAMPAIGN_SWITCHES = frozenset({"campaign.launch", "campaign.resume"})
#: The api detail when a refusal carries none (slice 2's switch.refused.no_request).
FALLBACK_DETAIL = (
    "Not changed: this needs the workspace owner's passkey. "
    "Ask the owner to switch it on at heylead.dev."
)

_STATE_WORDS = {"draft": "a draft", "paused": "paused", "off": "off"}


# ── Reading the refusal ──


def refusal_from_body(status: int | None, body: Any) -> dict | None:
    """The press refusal in a 403 body (top-level ``code``, or nested in ``detail``), or None."""
    if status != 403 or not isinstance(body, dict):
        return None
    source = body
    if body.get("code") not in PRESS_CODES and isinstance(body.get("detail"), dict):
        source = body["detail"]
    code = source.get("code")
    if code not in PRESS_CODES:
        return None
    detail = source.get("detail") if source is not body else body.get("detail")
    if not isinstance(detail, str):
        detail = source.get("message") if isinstance(source.get("message"), str) else ""
    held = source.get("held") if isinstance(source.get("held"), list) else body.get("held")
    request_id = source.get("request_id") or body.get("request_id") or None
    return {
        "code": code,
        "detail": (detail or "").strip() or FALLBACK_DETAIL,
        "request_id": str(request_id) if request_id else None,
        "held": [h for h in (held or []) if isinstance(h, dict)],
        "org": source.get("org") if isinstance(source.get("org"), str) else None,
    }


def refusal_from_response(resp: Any, org: str | None = None) -> dict | None:
    """The press refusal in a response, or None; ``org`` is the workspace that answered."""
    try:
        status = int(getattr(resp, "status_code", 0) or 0)
    except (TypeError, ValueError):
        return None
    if status != 403:
        return None
    try:
        body = resp.json()
    except Exception:
        return None
    refusal = refusal_from_body(status, body)
    if refusal is not None:
        refusal["org"] = _workspace_org() if org is None else str(org)
    return refusal


def encode(refusal: dict) -> str:
    """The refusal as JSON text, so it travels through a ``detail`` string."""
    return json.dumps({
        "code": refusal.get("code") or SWITCH_CODE,
        "detail": refusal.get("detail") or FALLBACK_DETAIL,
        "request_id": refusal.get("request_id"),
        "held": refusal.get("held") or [],
        "org": refusal.get("org"),
    })


def decode(text: Any) -> dict | None:
    """The refusal ``encode`` wrote, or None for any other text."""
    if isinstance(text, dict):
        return refusal_from_body(403, text)
    if not isinstance(text, str) or not text.lstrip().startswith("{"):
        return None
    try:
        body = json.loads(text)
    except (TypeError, ValueError):
        return None
    return refusal_from_body(403, body)


class PressRefusalText(str):
    """Prose that still carries its refusal, so a press is told by structure, not prefix."""

    refusal: dict

    def __new__(cls, text: str, refusal: dict):
        obj = super().__new__(cls, text)
        obj.refusal = refusal
        return obj


def refusal_of(value: Any) -> dict | None:
    """The press refusal a value carries: PressRefusalText, encoded text or a dict."""
    if isinstance(value, PressRefusalText):
        return value.refusal
    return decode(value)


# ── Words ──


def press_link(request_id: str | None = None, org: str | None = None) -> str:
    """heylead.dev's press page for this request, or the org's waiting list."""
    from .dashboard_links import dashboard_url

    if org is None:
        org = _workspace_org()
    path, key = PRESS_ROUTE
    query = []
    if request_id:
        query.append(f"{key}={quote(str(request_id), safe='')}")
    if org:
        query.append(f"org={quote(str(org), safe='')}")
    return dashboard_url(path + ("?" + "&".join(query) if query else ""))


def state_words(state: str) -> str:
    return _STATE_WORDS.get(str(state or "").strip().lower(), str(state or ""))


def link_line(refusal: dict, *, switch_route: bool = True) -> str:
    """The link after the detail: a switch request only on a switch route or switch code."""
    is_switch = switch_route or refusal.get("code") == SWITCH_CODE
    request_id = refusal.get("request_id") if is_switch else None
    link = press_link(request_id, org=refusal.get("org"))
    if request_id:
        return LINK_LINE.format(link=link)
    if is_switch:
        return NO_REQUEST_LINK_LINE.format(link=link)
    return MESSAGE_LINK_LINE.format(link=link)


def refusal_words(
    refusal: dict, state: str = "", name: str = "", *, switch_route: bool = True,
) -> str:
    """The api's detail as written, then (when kept) the stays line, then the link."""
    lines = [str(refusal.get("detail") or FALLBACK_DETAIL)]
    if state:
        subject = STAYS_SUBJECT_CAMPAIGN.format(name=name) if name else STAYS_SUBJECT_OTHER
        lines.append(STAYS_LINE.format(subject=subject, state=state_words(state)))
    lines.append(link_line(refusal, switch_route=switch_route))
    return "\n".join(lines)


def refusal_text(refusal: dict, state: str = "", name: str = "") -> PressRefusalText:
    return PressRefusalText(refusal_words(refusal, state, name), refusal)


# ── Holds ── The GATE has no clock (only the user's call or a cloud "on"
# clears it); the shown LINE lives 24 h, like a switch request on the api.


def _workspace_org() -> str:
    from . import config

    try:
        return str(config.get_active_org_id() or "").strip()
    except Exception:
        return ""


def _ws(org: str | None = None) -> str:
    return (_workspace_org() if org is None else str(org)) or "default"


def campaign_key(campaign_id: str) -> str:
    return f"campaign_on:{campaign_id}"


def flag_key(campaign_id: str) -> str:
    return f"flag:{campaign_id}"


def scheduler_key(org: str | None = None) -> str:
    return f"scheduler:{_ws(org)}"


def always_on_key(org: str | None = None) -> str:
    return f"always_on:{_ws(org)}"


def hold_key(switch: str, subject_id: str = "", org: str | None = None) -> str:
    """What the client knows a switch by. Org-scoped switches key on their workspace."""
    switch = str(switch or "")
    if switch in CAMPAIGN_SWITCHES:
        return campaign_key(subject_id)
    if switch.startswith("campaign."):
        return flag_key(subject_id)
    if switch == "scheduler.enabled":
        return scheduler_key(org)
    if switch == "scheduler.always_on":
        return always_on_key(org)
    return f"{switch}:{_ws(org)}"


def _all(setting: str = SETTING) -> dict[str, dict]:
    from .db import queries

    stored = queries.get_setting(setting, {}) or {}
    return stored if isinstance(stored, dict) else {}


def _save(holds: dict[str, dict], setting: str = SETTING) -> None:
    from .db import queries

    queries.save_setting(setting, holds)


def get_hold(key: str) -> dict | None:
    """The standing hold under this key, or None. No clock: see above."""
    hold = _all().get(key)
    return dict(hold) if isinstance(hold, dict) else None


def is_held(key: str) -> bool:
    return get_hold(key) is not None


def clear(key: str) -> bool:
    """Drop a hold. True when one was there."""
    holds = _all()
    if key not in holds:
        return False
    holds.pop(key)
    _save(holds)
    return True


def shown_holds(org: str | None = None) -> list[dict]:
    """The holds to show: this workspace's, younger than 24 h, oldest first."""
    now = time.time()
    ws = _ws(org)
    return sorted(
        (
            h for h in _all().values()
            if isinstance(h, dict)
            and float(h.get("expires_at") or 0) > now
            and (str(h.get("org_id") or "") or "default") == ws
        ),
        key=lambda h: float(h.get("at") or 0),
    )


def _put(entries: list[dict], org: str | None) -> list[str]:
    now = time.time()
    holds = _all()
    org_id = _workspace_org() if org is None else str(org)
    keys = []
    for entry in entries:
        key = hold_key(entry.get("switch") or "", str(entry.get("subject_id") or ""), org_id)
        before = holds.get(key) if isinstance(holds.get(key), dict) else {}
        holds[key] = {
            "key": key,
            "switch": str(entry.get("switch") or ""),
            "subject_id": str(entry.get("subject_id") or ""),
            "org_id": org_id,
            # A later answer that carries less never wipes what an earlier one said.
            "request_id": entry.get("request_id") or before.get("request_id") or None,
            "detail": str(entry.get("detail") or "") or str(before.get("detail") or ""),
            "at": now,
            "expires_at": now + HOLD_TTL_SECONDS,
        }
        keys.append(key)
    _save(holds)
    return keys


def remember(refusal: dict, switch: str, subject_id: str = "") -> list[str]:
    """Hold what a press refusal refused: one hold per ``held`` entry, else
    the caller's own switch and subject. Returns the keys held."""
    held = refusal.get("held") or []
    detail = refusal.get("detail") or ""
    if held:
        entries = [
            {
                "switch": h.get("switch") or switch,
                "subject_id": h.get("subject_id") or subject_id,
                "request_id": h.get("request_id") or refusal.get("request_id"),
                "detail": detail,
            }
            for h in held
        ]
    else:
        entries = [{
            "switch": switch, "subject_id": subject_id,
            "request_id": refusal.get("request_id"), "detail": detail,
        }]
    keys = _put(entries, refusal.get("org"))
    logger.info("Switch held until the owner presses on heylead.dev: %s", ", ".join(keys))
    return keys


def remember_held_switches(items: Any, org: str | None = None) -> list[str]:
    """Hold what a sync 200 says waits for a press (``held_switches``)."""
    entries = [
        {"switch": i.get("switch"), "subject_id": i.get("subject_id"), "request_id": i.get("request_id")}
        for i in (items if isinstance(items, list) else [])
        if isinstance(i, dict) and i.get("switch")
    ]
    if not entries:
        return []
    keys = _put(entries, org)
    logger.info("The cloud holds %d switch(es) for the owner's press: %s", len(keys), ", ".join(keys))
    return keys


def _campaign_name(campaign_id: str) -> str:
    try:
        from .db import queries

        row = queries.get_campaign(campaign_id)
    except Exception:
        row = None
    return str((row or {}).get("name") or campaign_id)


def label_for(switch: str, subject_id: str = "") -> str:
    """The W6 title of a switch, quoted; never the raw switch id."""
    switch = str(switch or "")
    if switch in SWITCH_LABELS:
        return SWITCH_LABELS[switch].format(campaign=_campaign_name(subject_id))
    if switch.startswith("campaign."):
        return CAMPAIGN_SETTING_LABEL.format(name=_campaign_name(subject_id))
    return OTHER_LABEL


def held_lines() -> list[str]:
    """One line per shown hold of this workspace, each with its press link."""
    lines = []
    link = press_link(None)
    for hold in shown_holds():
        label = label_for(str(hold.get("switch") or ""), str(hold.get("subject_id") or ""))
        lines.append(HELD_LINE.format(label=label, link=link))
    return lines


# ── Values rolled back by a press: marked with no clock, and no push sends
# them (an old value would undo the owner's press) until the user sets them.

ROLLED_BACK_SETTING = "switch_press_rolled_back"


def mark_rolled_back(key: str, fields: list[str] | set[str]) -> None:
    marks = _all(ROLLED_BACK_SETTING)
    current = set((marks.get(key) or {}).get("fields") or [])
    marks[key] = {"fields": sorted(current | set(fields)), "at": time.time()}
    _save(marks, ROLLED_BACK_SETTING)


def clear_rolled_back(key: str, fields: list[str] | set[str] | None = None) -> None:
    """The user set these fields themselves: their values may go up again."""
    marks = _all(ROLLED_BACK_SETTING)
    if key not in marks:
        return
    left = set() if fields is None else set((marks[key] or {}).get("fields") or []) - set(fields)
    if left:
        marks[key] = {**marks[key], "fields": sorted(left)}
    else:
        marks.pop(key)
    _save(marks, ROLLED_BACK_SETTING)


def rolled_back_fields(key: str) -> set[str]:
    return set((_all(ROLLED_BACK_SETTING).get(key) or {}).get("fields") or [])


def config_without_rolled_back(campaign_id: str, config_json: str) -> str:
    """A campaign's config_json for a push, without the values a press rolled back."""
    fields = rolled_back_fields(flag_key(campaign_id))
    if not fields:
        return config_json
    try:
        cfg = json.loads(config_json)
    except (TypeError, ValueError):
        return config_json
    if not isinstance(cfg, dict):
        return config_json
    for field in fields:
        cfg.pop(field, None)
    return json.dumps(cfg)
