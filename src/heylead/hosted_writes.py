"""A hosted account's laptop changes nothing on LinkedIn (heylead-api#2318).

Since 5 Oct 2026 (#2120) the laptop of a hosted account runs no scheduler and
sends no first touch. Every other LinkedIn write a laptop tool could reach --
likes, comments, follows, posts, profile edits, message deletes, chat archive
and mark-read, invitation withdrawals -- still went through the api's proxy
from this machine, outside the cloud's opt-ins, Approvals and budgets. The
worst: ``brand_strategy(action="execute")`` posted AI comments at once, past
the brand-engagement opt-in (#2221).

This module is the one place that decides. ``laptop_writes_refused()`` is true
for every hosted account; a tool asks it before it would write, and either
asks the cloud to do the thing (posts, inbox replies, comment replies,
headline and About) or answers with the sentence below that says where it is
done instead. ``ensure_laptop_may_write()`` is the same question as a guard
for the helpers below a tool: it raises in hosted mode, so a path a tool
forgot cannot reach the proxy. Self-hosted installs are untouched.

``.semgrep/a-hosted-laptop-writes-to-linkedin.yaml`` refuses a LinkedIn write
call that is not preceded by one of the two.

The sentences are the designer review's, verbatim, on the outcome issue. Every
dashboard page is built with ``dashboard_links.dashboard_url``.
"""

from __future__ import annotations

from typing import Any

from . import config, constants
from .dashboard_links import dashboard_url


def laptop_writes_refused() -> bool:
    """True when this machine must not write to LinkedIn: a hosted account.

    The same predicate the daemon uses to keep SchedulerEngine off
    (``cloud_sync.local_scheduler_engine_enabled`` is its negation), read
    live from config so a sign-in or sign-out takes effect at once. A hosted
    install whose sign-in lapsed is still hosted (heylead-api#5541).
    """
    return not config.is_self_hosted()


def not_signed_in_reply(outcome: str) -> str:
    """What a chat tool answers on a hosted install with no sign-in token.

    ``outcome`` says what did not happen ("nothing was sent"). The sentence is
    true whether the sign-in lapsed or was never made, and it ends on the one
    step that works there: paste a fresh setup message. Until heylead-api#5541
    such a machine was told its "active campaigns send on their own" and sent
    to tools that need the sign-in. The words are the designer review's on
    that issue (C1, B).

    A machine that was self-hosted (its own Unipile URL or key, no sign-in)
    reads the same sentence and then that self-hosting was removed
    (heylead-api#2320).
    """
    from .device_sign_in import signed_out_now

    if signed_out_now():
        # HeyLead refused this machine's token on purpose (guard 8,
        # heylead-api#8592): say so, never "expired", never LinkedIn.
        return (
            f"This machine was signed out of HeyLead on heylead.dev, so {outcome}. "
            "HeyLead sends from the cloud, never from this machine. "
            f"To use HeyLead here again, {constants.WHERE_TO_COPY}"
        )
    reply = (
        f"You're not signed in to HeyLead on this machine, so {outcome}. "
        "HeyLead sends from the cloud, never from this machine. "
        f"To sign in, {constants.WHERE_TO_COPY}"
    )
    if config.self_hosted_leftover():
        return f"{reply}\n\n{constants.SELF_HOSTING_REMOVED}"
    return reply


def refuse_if_not_signed_in(outcome: str) -> str | None:
    """The not-signed-in reply when this machine has no sign-in token, else None.

    For a tool that would otherwise change something first and reach the
    cloud second: launch and resume answered "is now live" and planned local
    jobs nothing runs, and ``send_email`` sent with a stored Unipile key
    (heylead-api#2320, the four-role review's qa-1-o1 and qa-1-o2; the launch
    half of #5553). ``is_self_hosted()`` is False in production; the suite's
    direct-install tests keep it true until that code is deleted (#5712).
    """
    if config.is_self_hosted():
        return None
    if not config.sign_in_lapsed():
        return None
    return not_signed_in_reply(outcome)


class LaptopWriteRefused(RuntimeError):
    """A LinkedIn write reached a helper on a hosted account's laptop."""


def ensure_laptop_may_write(what: str = "") -> None:
    """Raise LaptopWriteRefused on a hosted account; a no-op self-hosted.

    For helpers below a tool entry that already answered with a sentence: if
    a path gets here anyway, it stops before the HTTP call rather than
    writing through the proxy.
    """
    if laptop_writes_refused():
        raise LaptopWriteRefused(generic_refusal() + (f" ({what})" if what else ""))


def _d(path: str) -> str:
    return dashboard_url(path)


def generic_refusal() -> str:
    """The fallback sentence, the same words the api's 403 uses."""
    return (
        "HeyLead changes LinkedIn only from the cloud now, so nothing was changed; "
        f"do this from your dashboard at {_d('')} (Campaigns, Approvals, Content or Brand)."
    )


# ── Refused actions ──


def engage_prospect_refused() -> str:
    return (
        "Nothing was changed on LinkedIn. HeyLead warms people up from the cloud as "
        "part of a campaign, so likes, comments and follows happen there. Switch on "
        f"warm-up on the campaign's page at {_d('campaigns')}."
    )


def brand_engagement_refused() -> str:
    return (
        "Nothing was posted. HeyLead comments from the cloud once you switch on "
        f"engagement on {_d('brand')}, and every comment waits in {_d('approvals')} "
        "until you approve it."
    )


def brand_post_in_cloud() -> str:
    """brand_strategy execute on a post action: the cloud runs the plan."""
    return (
        "Nothing was posted from here. HeyLead runs your brand plan from the cloud, "
        f"and its posts are in {_d('content/posts')}."
    )


def profile_visuals_refused() -> str:
    """Photo, cover, link, photo_enhance and makeover."""
    return (
        "Nothing was changed on your profile. HeyLead no longer edits your photo, "
        "cover or links. Change them on LinkedIn directly. Your headline and About "
        f"section can still be changed on {_d('brand')}."
    )


def profile_field_refused() -> str:
    """A profile field other than headline and About (education, skills...)."""
    return (
        "Nothing was changed on your profile. Change it on LinkedIn directly. Your "
        f"headline and About section can still be changed on {_d('brand')}."
    )


def headline_test_refused() -> str:
    return (
        "Nothing was changed on your profile. Headline tests no longer run. "
        f"Generate and apply a headline on {_d('brand')}."
    )


def restore_profile_refused() -> str:
    return (
        "Nothing was changed on your profile. HeyLead no longer puts fields back. "
        "To restore your headline or About section, apply the earlier text on "
        f"{_d('brand')}. Anything else, change on LinkedIn directly."
    )


def backfill_sending_refused() -> str:
    return (
        "Nothing was sent. HeyLead no longer messages people from your past inbox. "
        "For anyone worth writing to, add them to a campaign at "
        f"{_d('campaigns')} and it writes to them from the cloud."
    )


def message_delete_refused() -> str:
    return (
        "Nothing was deleted. HeyLead no longer deletes LinkedIn messages. "
        "Delete it in LinkedIn itself."
    )


def chat_archive_skipped() -> str:
    """prospect close: closed here, the LinkedIn chat is left alone."""
    return (
        "Closed in HeyLead. The LinkedIn conversation stays in your inbox. "
        "Archive it in LinkedIn if you want it out of sight."
    )


MARK_READ_SKIPPED = "Conversations stay unread on LinkedIn."


# ── create_post, done by the cloud ──


def post_published() -> str:
    return f"Posted to LinkedIn from the cloud. It is in {_d('content/posts')}."


def post_held() -> str:
    return (
        f"Saved as a draft in {_d('content/posts')}. Your posts need approval before "
        "they go out, so open it there and press Publish. Nothing is on LinkedIn yet."
    )


def post_published_without_photo() -> str:
    return (
        "Posted without the photo, which could not be added. Add photos in "
        f"{_d('content/photos')}."
    )


def post_photo_not_added() -> str:
    """Held draft whose photo could not be attached."""
    return f"The photo could not be added. Add photos in {_d('content/photos')}."


def post_no_seat() -> str:
    return (
        "Nothing was posted. This workspace has no LinkedIn account connected. "
        f"Connect one at {_d('settings/accounts')}."
    )


def post_publish_failed() -> str:
    return (
        "Nothing was posted. LinkedIn did not accept the post. It is saved as a draft "
        f"in {_d('content/posts')}, so try Publish there again in a few minutes."
    )


def post_text_not_kept() -> str:
    """create_post(text=...): the draft did not read back with those words."""
    return (
        "Nothing was posted. The draft did not keep your exact words, so it was "
        f"not published. Check it in {_d('content/posts')}."
    )


def post_photo_not_kept() -> str:
    """create_post(text=...): the draft's picture is not the one asked for."""
    return (
        "Nothing was posted. The draft does not carry the photo you chose, so it "
        f"was not published. Check it in {_d('content/posts')}."
    )


# create_post(text=..., video=...) (heylead-api#3272).


def post_published_with_video() -> str:
    return f"Posted to LinkedIn from the cloud, with your video. It is in {_d('content/posts')}."


def post_held_with_video() -> str:
    return (
        f"Saved as a draft in {_d('content/posts')}, with your video. Your posts need "
        "approval before they go out, so open it there and press Publish. Nothing is "
        "on LinkedIn yet."
    )


def post_video_not_kept() -> str:
    """The draft does not read back with exactly that video and no picture.
    No api route deletes a post, so the unscheduled draft stays behind."""
    return (
        "Nothing was posted. The draft does not carry the video you chose, so it was "
        f"not published. It is saved in {_d('content/posts')} without it; add the video "
        "there or delete the draft before you press Publish."
    )


def post_video_too_large() -> str:
    """The api answered 413 to the upload."""
    return (
        "Nothing was posted. That video is larger than 25 MB. Export it smaller "
        "(720p or 1080p MP4 is plenty for LinkedIn) and try again."
    )


def post_video_wrong_type() -> str:
    """The api answered 415: the file is not an MP4 it accepts."""
    return (
        "Nothing was posted. That file is not a video LinkedIn accepts here. "
        "Export it as MP4 and try again."
    )


def post_may_be_live() -> str:
    """A publish call errored or answered 5xx. The api may still have sent
    it, so this never suggests trying again (heylead-api#3272)."""
    return (
        "Nothing more was sent. The post may already be on LinkedIn: LinkedIn took "
        "longer than expected to answer. The dashboard may show it as failed, so check "
        "LinkedIn itself before you send it again."
    )


# The words say nothing about video, so a video post uses the same answer.
post_video_may_be_live = post_may_be_live


def post_photo_and_video() -> str:
    return (
        "Nothing was posted. A LinkedIn post carries a photo or a video, not both. "
        "Pass `image` or `video`."
    )


def post_video_needs_text() -> str:
    return (
        "Nothing was posted. A video post needs the words you approved. Pass them as "
        "`text` (30 to 3,000 characters) together with `video`."
    )


def post_still_drafting() -> str:
    """The cloud saved the post but has not written its words yet."""
    return (
        "Nothing was posted yet. HeyLead is still writing the draft; it will be in "
        f"{_d('content/posts')}, where you can press Publish once it is ready."
    )


# ── answer_inbox reply, done by the cloud ──


def reply_sent(first_name: str) -> str:
    """"Message sent to Dana." -- or "Message sent." when the reply went by
    chat id and the api named nobody (it fills ``recipient`` only for a
    reply found by name)."""
    return f"Message sent to {first_name}." if first_name else "Message sent."


def reply_sending_paused() -> str:
    return (
        "Nothing was sent. Sending is paused for this workspace. Turn it back on in "
        f"{_d('settings/sending')}, then ask again."
    )


def reply_no_seat() -> str:
    return f"Nothing was sent. Connect LinkedIn at {_d('settings/accounts')} first."


REPLY_LINKEDIN_REFUSED = (
    "Nothing was sent. LinkedIn did not accept the message. Try again in a few "
    "minutes. If it fails again, the person may have left LinkedIn or removed you."
)
REPLY_CHAT_GONE = "Nothing was sent. That conversation no longer exists on LinkedIn."
REPLY_EMPTY = "Please provide `text` — the message to send."


def reply_name_not_found(name: str) -> str:
    return (
        f"Nothing was sent. No conversation with {name or 'that person'} was found. "
        "Check the name with inbox(action='list'), or pass chat_id."
    )


# ── send_message reply/followup, done by the cloud (heylead-api #3279) ──
#
# The dashboard has no box to send a one-off message, so none of these send
# the user there: they name the inbox route, which does send.

SEND_MESSAGE_NEEDS_TEXT = (
    "Nothing was sent. From here a reply goes out with the words you give it: "
    "pass text='...' with the message."
)


def send_message_no_outreach(outreach_id: str) -> str:
    which = f"Outreach {outreach_id} is not on this machine" if outreach_id else "No outreach_id was given"
    return (
        f"Nothing was sent. {which}. Find the conversation with inbox(action='list'), "
        "then answer_inbox(action='reply', chat_id='...', text='...')."
    )


def send_message_no_chat(name: str) -> str:
    if name:
        return (
            f"Nothing was sent. This outreach has no LinkedIn conversation on record. If you "
            f"have one with {name}, use answer_inbox(action='reply', name='{name}', text='...'), "
            "or find its chat_id with inbox(action='list')."
        )
    return send_message_no_outreach("")


# ── a send the cloud holds for the owner's yes (heylead-api #8272, send_yes) ──
#
# The cloud answers needs_yes when a send asked from a chat app waits for the owner's yes.
# Nothing was sent; asking again stores nothing new. The words name no place: where the
# owner says yes ships in a later outcome (heylead-api #8301). Copy approved by Denys,
# 29 Nov 2026 (heylead-api#8272 comment 7252873543). ``{within}`` is "within N minutes"
# from the time left, or "soon" when the cloud did not say.

REPLY_WAITS_FOR_YES = (
    "Not sent yet. It waits for your yes. If you do not confirm it {within}, it is dropped and "
    "nothing is sent. Do not ask again: a second ask does not send it sooner."
)
COMMENT_WAITS_FOR_YES = (
    "This reply is not sent yet. It waits for your yes. If you do not confirm it {within}, it is "
    "dropped and nothing is sent. Do not ask again: a second ask does not send it sooner."
)
POST_WAITS_FOR_YES = (
    "Not published yet. The post waits for your yes. If you do not confirm it {within}, it is "
    "dropped and nothing is published. Do not ask again: a second ask does not publish it sooner."
)


def _within(expires_at: Any = None, now: float | None = None) -> str:
    """'within 1 minute', 'within N minutes', hours from 120 minutes; 'soon' with no time."""
    import time

    try:
        left = float(expires_at) - (time.time() if now is None else now)
    except (TypeError, ValueError):
        return "soon"
    if left <= 0:
        return "soon"
    minutes = max(1, int((left + 59) // 60))
    if minutes >= 120:
        return f"within {minutes // 60} hours"
    return "within 1 minute" if minutes == 1 else f"within {minutes} minutes"


def waits_for_yes(template: str, expires_at: Any = None, now: float | None = None) -> str:
    return template.format(within=_within(expires_at, now))


# The cloud's words for a request already confirmed (heylead-api send_yes.ALREADY_CONFIRMED_TEXT),
# used only if its 409 ever comes without a detail.
ALREADY_CONFIRMED = "This request was already confirmed. It was not sent a second time."
_NEEDS_YES, _ALREADY_CONFIRMED = "needs_yes", "already_confirmed"


def held_send(status: int, body: Any) -> str | None:
    """"needs_yes" or "already_confirmed" when the cloud held this send, else None (heylead-api #8575).

    Two shapes: a 409 ``{"detail", "code", "send_request_id", "expires_at"}`` from every held
    route, and ``POST /inbox/reply``'s 200 ``{"sent": false, "reason": "needs_yes", "expires_at"}``.
    Every client caller reads a hold through this, so none prints it as a failure.
    """
    if not isinstance(body, dict):
        return None
    if status == 409 and body.get("code") in (_NEEDS_YES, _ALREADY_CONFIRMED):
        return str(body["code"])
    if status == 200 and body.get("sent") is False and body.get("reason") == _NEEDS_YES:
        return _NEEDS_YES
    return None


def held_send_words(body: dict[str, Any], waiting: str, now: float | None = None) -> str:
    """What the person reads for a held send: the cloud's ``detail`` when it gave one.

    The cloud words it by the workspace's mode, so it wins. ``waiting`` (one of the
    *_WAITS_FOR_YES templates) is for an answer with no detail: today only /inbox/reply's 200.
    """
    detail = body.get("detail")
    if isinstance(detail, str) and detail.strip():
        return detail.strip()
    if body.get("code") == _ALREADY_CONFIRMED:
        return ALREADY_CONFIRMED
    return waits_for_yes(waiting, body.get("expires_at"), now)


# ── a held send from the daemon's side (heylead-api #9045) ──
#
# A self-hosted daemon's scheduled sends go through the proxy, which holds them in a workspace
# that needs the owner's yes. A hold is a wait, not a failure: no retry, no failure count, no
# backoff, and the next tick does not ask again while the request lives. The cloud stores
# nothing new for a second ask, so this memory is per process and a restart only asks once more.

_HOLD_FALLBACK_SECONDS = 600
_holds: dict[str, float] = {}


def remember_hold(key: str, expires_at: Any = None, now: float | None = None) -> None:
    import time

    clock = time.time() if now is None else now
    try:
        until = float(expires_at)
    except (TypeError, ValueError):
        until = clock + _HOLD_FALLBACK_SECONDS
    _holds[key] = until if until > clock else clock + _HOLD_FALLBACK_SECONDS


def hold_alive(key: str, now: float | None = None) -> bool:
    """True while a send held for ``key`` still waits for the owner's yes."""
    import time

    until = _holds.get(key)
    if until is None:
        return False
    if until <= (time.time() if now is None else now):
        _holds.pop(key, None)
        return False
    return True


def held_in(result: Any) -> str | None:
    """The hold code a BackendClient send result carries (``"held"``), else None."""
    if isinstance(result, dict) and result.get("held") in (_NEEDS_YES, _ALREADY_CONFIRMED):
        return str(result["held"])
    return None


def reply_failed(detail: str = "") -> str:
    detail = (detail or "").strip()
    return f"Nothing was sent. {detail}" if detail else "Nothing was sent. Try again in a few minutes."


# ── Headline and About, done by the cloud ──

HEADLINE_APPLIED = "Your headline is updated on LinkedIn."
ABOUT_APPLIED = "Your About section is updated on LinkedIn."


def profile_text_failed() -> str:
    return (
        "Nothing was changed on your profile. LinkedIn did not confirm the update. "
        f"Check your profile, then try again from {_d('brand')}."
    )
