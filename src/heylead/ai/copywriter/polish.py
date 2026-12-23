"""The pass that makes a draft obey the house rules before anyone reads it.

The client mirror of heylead-api's ``app/services/copywriter/polish.py``
(22 Sep 2026). The rules table reached every prompt on 21 Sep and the model
ignored it anyway: every comment reply for a week opened "Spot on,". This
reads a finished draft back. Three steps, cheapest first:

1. Regexes find the offences. No model call, so a draft that already obeys
   the rules costs nothing, and that is the common case.
2. One rewrite, asked to fix exactly the offences and change nothing else.
   The channel's rules ride along on the system prompt.
3. What the model would not fix is taken out by hand. A formula opener is a
   prefix and a dash is punctuation; deleting either cannot invent a fact,
   which is the one thing a repair must never do.

The regexes and the repair are the api's, kept in step by hand; only the
model call differs (``LLMClient.generate`` here, ``llm.generate_text`` there).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Mapping

from .greetings import GREETING_OPENER, SIGN_OFF, strip_greeting_opener, strip_sign_off
from .render import rules_for
from .rules import RULES

logger = logging.getLogger(__name__)

# ── what a broken rule looks like in finished text ──

_FORMULA = (
    r"spot[\s-]*on|agreed|absolutely|exactly this|love this|so true|"
    r"great post|great point|well said|this resonates|nothing beats|"
    r"couldn't agree more|could not agree more|congrats on"
)
# The formula, then optionally the reader (a mention token or a first name),
# then the punctuation that ends the throat-clearing. The case-insensitive
# part is the formula alone: a global IGNORECASE lets [A-Z][a-z]+ eat a real
# word ("whoever") as the reader's name.
_TEMPLATE_OPENER = re.compile(
    rf"^\W*(?i:{_FORMULA})\b"
    r"(?:\s*[,!]?\s*(?:\{\{\d+\}\}|[A-Z][a-z]+))?"
    r"\s*[.!,]\s+"
)
# Every message language, Unicode-aware (heylead-api#2560): ai/copywriter/greetings.py.
_SIGN_OFF = SIGN_OFF
_DASH = re.compile(r"[—–―]")
_PLACEHOLDER = re.compile(r"\[[A-Za-z][^\]\n]{0,30}\]")

_CHECKS: dict[str, re.Pattern[str]] = {
    "no-template-openers": _TEMPLATE_OPENER,
    "no-greeting-opener": GREETING_OPENER,
    "no-sign-off": _SIGN_OFF,
    "no-dashes": _DASH,
    "no-placeholders": _PLACEHOLDER,
}

_RULE_BY_ID = {rule.id: rule for rule in RULES}

# The mention token used as a person the reply talks ABOUT: followed by a verb
# or a possessive ("{{0}} highlights", "{{0}}'s point"), or after a word that
# makes it the subject of a comparison ("whereas {{0}}", "as {{0}} says").
# {{0}} is sent as an @mention of the person being replied to, so on 28 Sep
# 2026 "whereas {{0}} highlights the real bottleneck" would have told Osama,
# by tagging him, what Osama highlights (api #1645). A greeting -- "Good
# point, {{0}}." or "{{0}}, exactly." -- is followed by punctuation and passes.
_ABOUT_THEM = re.compile(
    r"\{\{0\}\}(?=\s*(?:['\u2019]|[A-Za-z]))"
    r"|(?i:\b(?:as|like|whereas|while|than|unlike)\s+)\{\{0\}\}"
)

# Checks on how a reply uses its mention token. Not house rules, so not in the
# rules table both repos pin: a rule about token grammar binds only the one
# channel that has the token. id -> (channels, pattern, wording for the rewrite).
_TOKEN_CHECKS: dict[str, tuple[frozenset[str], re.Pattern[str], str]] = {
    "talk-to-them": (
        frozenset({"comment_reply"}),
        _ABOUT_THEM,
        "It talks about the person it replies to. {{0}} is sent as an @mention "
        "of them, so talk to them as \"you\" and use {{0}} only as a greeting, "
        "as in \"Good point, {{0}}.\"",
    ),
}
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Polished:
    """What came back, and what had to be done to it."""

    text: str
    offences: tuple[str, ...] = ()
    repaired: tuple[str, ...] = ()
    refused: str = ""

def offences(draft: str, channel: str, skip_rules: frozenset[str] = frozenset()) -> tuple[str, ...]:
    """The ids of the rules this draft breaks, in the order they are checked.

    Only the rules that bind this channel: a sign-off is an offence in a DM
    and the right thing to write in an email.
    """
    text = draft or ""
    found = []
    for rule_id, pattern in _CHECKS.items():
        rule = _RULE_BY_ID.get(rule_id)
        if rule is None or not rule.binds(channel) or rule_id in skip_rules:
            continue
        if pattern.search(text):
            found.append(rule_id)
    for check_id, (channels, pattern, _wording) in _TOKEN_CHECKS.items():
        if channel in channels and pattern.search(text) and check_id not in skip_rules:
            found.append(check_id)
    return tuple(found)


def normalize_dashes(text: str) -> str:
    """The api's message_guardrails.normalize_dashes: an en dash joining two
    words is a range and keeps a hyphen; every other dash is a clause break
    and becomes a comma."""
    if not text:
        return text
    text = re.sub(r"(?<=\w)–(?=\w)", "-", text)
    text = re.sub(r"\s*[—–―]+\s*", ", ", text)
    text = re.sub(r",(\s*,)+", ",", text)
    text = re.sub(r"^\s*,\s*", "", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text


def repair(draft: str, channel: str, skip_rules: frozenset[str] = frozenset()) -> tuple[str, tuple[str, ...]]:
    """Take out by hand what a rewrite would not take out. Deletion only."""
    text = draft or ""
    done: list[str] = []
    current = offences(text, channel, skip_rules=skip_rules)

    if "no-template-openers" in current:
        stripped = _TEMPLATE_OPENER.sub("", text, count=1).lstrip()
        if stripped and stripped != text:
            text = stripped[0].upper() + stripped[1:]
            done.append("no-template-openers")
            # Recalculate so a revealed greeting is caught (api #10230)
            current = offences(text, channel, skip_rules=skip_rules)

    if "no-greeting-opener" in current:
        stripped = strip_greeting_opener(text)
        if stripped != text:
            text = stripped
            done.append("no-greeting-opener")
    if "no-sign-off" in current:
        text = strip_sign_off(text)
        done.append("no-sign-off")
    if "no-dashes" in current:
        text = normalize_dashes(text)
        done.append("no-dashes")
    if "talk-to-them" in current:
        # The sentences that talk about them go; the rest stays. A reply with
        # nothing else in it is left for the person to fix.
        sentences = _SENTENCE_END.split(text)
        kept = [s for s in sentences if not _ABOUT_THEM.search(s)]
        if kept and len(kept) < len(sentences):
            text = " ".join(kept)
            done.append("talk-to-them")
    return text, tuple(done)


_POLISH_SYSTEM = (
    "You are the last reader of a draft before the person it is written for "
    "sees it. The draft is already about the right thing: your only job is to "
    "make it obey the house rules below.\n\n"
    "Change exactly what breaks a rule and nothing else. Keep every fact, "
    "every name and the meaning of every sentence. Never add a fact, a name, "
    "a number or a claim that is not already in the draft. If the draft is "
    "thin, make it tighter, never fuller.\n\n"
    "Output ONLY the corrected text. No explanation, no quotes, no preamble."
)

_POLISH_PROMPT = """Correct this {channel} draft.

DRAFT
{draft}

WHAT IT BREAKS
{offences}
{limit}
Return only the corrected draft."""


def _offence_lines(ids: tuple[str, ...], channel: str) -> str:
    lines = []
    for rule_id in ids:
        rule = _RULE_BY_ID.get(rule_id)
        if rule is not None:
            lines.append(f"- {rule.wording(channel)}")
        elif rule_id in _TOKEN_CHECKS:
            lines.append(f"- {_TOKEN_CHECKS[rule_id][2]}")
    return "\n".join(lines) or "- It reads as though a machine wrote it."


async def polish(
    draft: str,
    *,
    channel: str,
    max_chars: int = 0,
    campaign_context: Mapping[str, Any] | None = None,
) -> Polished:
    """The draft, obeying the rules that bind *channel*.

    A draft with no offences is returned untouched and costs no model call.
    A polish that cannot run never loses the draft.
    """
    text = (draft or "").strip()
    if not text:
        return Polished(text="", refused="empty draft")

    from ... import textutil
    opening_style = textutil.resolve_opening_style(campaign_context)
    skip_rules = textutil.skipped_opener_rules(opening_style)

    found = offences(text, channel, skip_rules=skip_rules)
    if not found:
        return Polished(text=text)

    from ..llm import LLMClient

    limit = f"\nStay under {max_chars} characters.\n" if max_chars else ""
    try:
        rewritten = await LLMClient().generate(
            _POLISH_PROMPT.format(
                channel=channel.replace("_", " "),
                draft=text,
                offences=_offence_lines(found, channel),
                limit=limit,
            ),
            system=_POLISH_SYSTEM + "\n\n" + rules_for(channel, skip_rules=skip_rules),
            temperature=0.3,
            max_tokens=1024,
        )
    except Exception as e:  # a polish that cannot run must not lose the draft
        logger.info("polish: rewrite failed on %s (%s); repairing by hand", channel, e)
        rewritten = ""

    candidate = (rewritten or "").strip()
    repaired: tuple[str, ...] = ()
    if candidate and not offences(candidate, channel, skip_rules=skip_rules):
        return Polished(text=candidate, offences=found, repaired=("model",))

    base = candidate if candidate else text
    fixed, repaired = repair(base, channel, skip_rules=skip_rules)
    left = offences(fixed, channel, skip_rules=skip_rules)
    if left:
        logger.info("polish: %s still breaks %s after repair", channel, ", ".join(left))
        return Polished(
            text=fixed, offences=found,
            repaired=("model", *repaired) if candidate else repaired,
            refused=", ".join(left),
        )
    return Polished(
        text=fixed, offences=found,
        repaired=("model", *repaired) if candidate else repaired,
    )


async def read_back(
    text: str,
    *,
    channel: str,
    max_chars: int = 0,
    campaign_context: Mapping[str, Any] | None = None,
) -> str:
    """``polish`` for a generator: the text, with what it broke in the log.

    Advisory: a rule polish could not take out is logged and the text is
    returned. A draft for someone who wrote first goes through
    ``read_back_or_refuse`` instead (heylead-api#3498).
    """
    polished = await polish(text, channel=channel, max_chars=max_chars, campaign_context=campaign_context)
    if polished.offences:
        logger.info(
            "%s draft broke %s; repaired by %s", channel,
            ", ".join(polished.offences), ", ".join(polished.repaired) or "nothing",
        )
    return polished.text


async def read_back_or_refuse(
    text: str,
    *,
    channel: str,
    max_chars: int = 0,
    campaign_context: Mapping[str, Any] | None = None,
) -> tuple[str, str]:
    """``polish``, and the rules it could not fix: ("", rule ids) when one is left.

    The client twin of heylead-api's final check (copy_checks.final, #3498):
    until 20 Oct 2026 the inbound counter-pitch and discovery DM were read back
    with ``read_back``, which returns the text even when ``polished.refused``
    names a rule still broken, so the reply went out with it. An empty draft
    is ("", ""): drafted empty, not a rule refusal.
    """
    if not (text or "").strip():
        return "", ""
    polished = await polish(text, channel=channel, max_chars=max_chars, campaign_context=campaign_context)
    if polished.offences:
        logger.info(
            "%s draft broke %s; repaired by %s", channel,
            ", ".join(polished.offences), ", ".join(polished.repaired) or "nothing",
        )

    from ... import textutil
    opening_style = textutil.resolve_opening_style(campaign_context)
    skip_rules = textutil.skipped_opener_rules(opening_style)
    left = offences(polished.text, channel, skip_rules=skip_rules)
    if polished.refused or left:
        logger.info("%s not sent: final text breaks %s", channel, polished.refused or ", ".join(left))
        return "", polished.refused or ", ".join(left)
    return polished.text, ""


async def keep_to_sources(
    draft: str,
    *,
    sources: tuple[Any, ...],
    channel: str,
    max_chars: int = 0,
    campaign_context: Mapping[str, Any] | None = None,
    about_author: bool = False,
) -> str:
    """*draft* without the claims about its author that *sources* do not hold.

    The client twin of heylead-api's ``copywriter.polish.keep_to_sources``
    (heylead-api#1449). 25 Sep 2026: a post opened "Having spoken with over
    600 CTOs" for an author who never said it. The same three steps as
    polish, cheapest first:

    1. Read the draft for claims (author_claims.find). No model call, so a
       post with no figures, or only figures the author gave, costs nothing.
    2. One rewrite asked to remove exactly those claims and change nothing
       else, through ``llm_router.call_llm`` so it runs on a hosted install
       with no local key too. The rewrite gets the polish pass like any draft.
    3. What the model kept, or swapped for a vaguer claim, goes by hand: the
       sentences carrying it are deleted. Deletion cannot invent a fact.

    ``sources`` is what the author gave: the profile and the topic (and for
    a headline or About, their expertise and audience). ``about_author`` reads
    every line as about the author, for a headline or an About section.
    """
    from . import author_claims

    text = (draft or "").strip()
    if not text:
        return text
    facts = author_claims.known(*sources)
    claims = author_claims.find(text, facts, about_author=about_author)
    if not claims:
        return text

    from .. import llm_router
    from ... import textutil
    opening_style = textutil.resolve_opening_style(campaign_context)
    skip_rules = textutil.skipped_opener_rules(opening_style)

    figures = ", ".join(f'"{c.figure}"' for c in claims)
    try:
        rewritten = await llm_router.call_llm(
            author_claims.rewrite_prompt(text, claims, channel, max_chars),
            system=author_claims.REWRITE_SYSTEM + "\n\n" + rules_for(channel, skip_rules=skip_rules),
            temperature=0.2,
            max_tokens=2048,
        )
    except Exception as e:  # a rewrite that cannot run must not keep the claim
        logger.info("claims: rewrite failed on %s (%s); removing by hand", channel, e)
        rewritten = ""

    candidate = (rewritten or "").strip()
    if candidate:
        candidate = (await polish(candidate, channel=channel, max_chars=max_chars, campaign_context=campaign_context)).text
    if candidate and not author_claims.find(candidate, facts, about_author=about_author):
        logger.info(
            "claims: %s draft claimed %s, which nobody gave; removed by the model",
            channel, figures,
        )
        return candidate

    # The model kept a claim, reworded it into a vaguer one, or did not
    # answer. Take the sentences out of the better of the two texts.
    kept = author_claims.drop(candidate or text, facts, about_author=about_author)
    logger.info(
        "claims: %s draft claimed %s, which nobody gave; removed by hand%s",
        channel, figures, "" if kept else ", and nothing was left",
    )
    return kept
