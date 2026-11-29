"""Tool 3: generate_and_send — Generate a personalized message and send (or queue for review).

Core outreach loop (refused in hosted mode):
A hosted account's laptop sends nothing itself (heylead-api#2318):
active campaigns send from the cloud instead.
"""

from __future__ import annotations


def try_claim_outreach(outreach_id: str, statuses_sql: str) -> tuple[str, int]:
    """Atomically claim an outreach for sending (CAS on status).

    Returns (original_status, rowcount) — rowcount 0 means another job holds it.
    """
    from ..db.schema import get_db as _get_db_lock
    lock_db = _get_db_lock()
    orig_row = lock_db.execute("SELECT status FROM outreaches WHERE id = ?", (outreach_id,)).fetchone()
    orig_status = orig_row["status"] if orig_row else "pending"
    # Bump updated_at: recovery passes treat a stale-updated_at 'sending' row
    # as stuck — without this, a fresh claim looks hours old immediately.
    count = lock_db.execute(
        f"UPDATE outreaches SET status = 'sending', updated_at = strftime('%s','now') "
        f"WHERE id = ? AND status IN {statuses_sql}",
        (outreach_id,),
    ).rowcount
    lock_db.commit()
    lock_db.close()
    return orig_status, count


def _build_campaign_context(campaign_config: dict, icp_data: dict) -> dict:
    """The thin context dict handed to the generators.

    Must carry campaign_intent and campaign_type: historically it dropped
    every config field, which silently reverted all intent routing to the
    sell default (the job_search seam was dead in the live path for the
    same reason).
    """
    return {
        "target_description": campaign_config.get("target_description", ""),
        "relevance_hook": icp_data.get("relevance_hook", ""),
        "campaign_intent": campaign_config.get("campaign_intent", ""),
        "campaign_type": campaign_config.get("campaign_type", ""),
        "from_email": campaign_config.get("from_email", ""),
        # The campaign's chosen language (heylead-api#2560); "" when never set.
        # Every local writer resolves it through services/language.py.
        "message_language": campaign_config.get("message_language", "") or "",
    }


def _resolve_dm_provider_id(prospect: dict, prospect_data: dict) -> str:
    """The classic member id a DM can be addressed to, or "" if there is none.

    `send_new_message` addresses the member, so a public slug will not do —
    only an ACoAA… id. The miniProfileUrn carried in some stored LinkedIn URLs
    is the one other place the id hides (same fallback as send_followup.py).

    One function, called from two points: once before Step 3 so an
    unaddressable prospect costs no LLM spend, and once at the send itself.
    Kept shared rather than duplicated because the early check is only safe
    while it refuses exactly the rows the late one refuses.
    """
    provider_id = prospect_data.get("provider_id", "") or ""
    if provider_id.startswith("ACo"):
        return provider_id

    url = prospect.get("linkedin_url") or prospect_data.get("linkedin_url") or ""
    if url:
        from urllib.parse import parse_qs, unquote, urlparse

        qs = parse_qs(urlparse(url).query)
        urn = unquote(qs.get("miniProfileUrn", [""])[0])
        if urn:
            extracted = urn.split(":")[-1]
            if extracted.startswith("ACo"):
                return extracted
    return ""


async def run_generate_and_send(
    campaign_id: str = "",
    force_channel: str = "",
    target_outreach_id: str = "",
) -> str:
    """Generate and send (or queue) a personalized LinkedIn message.

    The local outreach pipeline is removed (heylead-api#2318). HeyLead sends
    from the cloud for hosted accounts, and the desktop engine that ran this
    code is gone (heylead-api#2320).
    """
    from .organization import HOSTED_SEND_BLOCKED, refuse_if_hosted_send

    return await refuse_if_hosted_send() or HOSTED_SEND_BLOCKED
