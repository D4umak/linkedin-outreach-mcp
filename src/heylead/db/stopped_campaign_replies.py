"""Hold logic for stopped campaigns (twin of heylead-api stopped_campaign_replies)."""

from __future__ import annotations


def stopped_reason(status: str, *, reason_code: str = "") -> str:
    """The hold's words, which the person reads under "Why HeyLead held it"."""
    if reason_code == "auto_replies_off" or status == "active":
        return ("Auto-replies are off for this campaign, so HeyLead doesn't answer for it. "
                "Nothing has been sent; the reply is yours to answer.")
    return (
        f"The campaign is {status or 'stopped'}, so HeyLead doesn't answer for it. "
        "Nothing has been sent; the reply is yours to answer."
    )
