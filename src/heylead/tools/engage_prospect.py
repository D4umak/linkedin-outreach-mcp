"""Tool: engage_prospect — Comment on, react to, or follow a prospect on LinkedIn.

Core engagement loop (refused in hosted mode):
A hosted account's laptop changes nothing on LinkedIn (heylead-api#2318):
campaign warm-up in the cloud likes, comments and follows instead.
"""

from __future__ import annotations

from ..hosted_writes import engage_prospect_refused, laptop_writes_refused


async def run_engage_prospect(
    campaign_id: str = "",
    outreach_id: str = "",
    action: str = "auto",
) -> str:
    """Engage with a prospect's LinkedIn post (refused)."""
    return engage_prospect_refused()
