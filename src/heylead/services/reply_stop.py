"""What a prospect's latest message forces the reply lane to do.

The reply agent used to be asked again for a message it had already
skipped, and a "stop" or a question only the owner can answer still
reached the sender. This is the check that runs before either of those.
"""

from __future__ import annotations

import re

from heylead.textutil import contains_term

# They asked us to stop. Nothing more is sent, and the thread is closed.
_STOP = (
    "unsubscribe",
    "opt out",
    "opt-out",
    "do not contact",
    "don't contact",
    "do not message",
    "don't message",
    "stop messaging",
    "stop contacting",
    "stop emailing",
    "stop writing",
    "remove me",
    "take me off",
    "leave me alone",
    "never contact",
    "please stop",
    "stop the ai",
    "stop sending",
    "stop spamming",
    "wrong chat",
    "wrong person",
    # Ukrainian / Russian stop phrases
    "не пишіть",
    "не пиши",
    "відпишіть",
    "не пишите",
    "отпишите",
    "прекратите писать",
    "припиніть писати",
)

# A clear no. One acknowledgement, and no new question.
_NO = (
    "not interested",
    "no thanks",
    "no thank you",
    "no, thanks",
    "no, thank you",
    "not for me",
    "not for us",
    "not a fit",
    "not a good fit",
    "we're good",
    "we are good",
    "i'm good",
    "i am good",
    "all set",
    "no need",
    "pass for now",
    "pass on this",
    "i'll pass",
    "we'll pass",
    "hard pass",
    "other priorities",
    "not looking",
    # Ukrainian / Russian decline phrases
    "не цікавить",
    "не зацікавлений",
    "не зацікавлена",
    "інші пріоритети",
    "інших пріоритетів",
    "не интересует",
    "не заинтересован",
    "не заинтересована",
    "другие приоритеты",
    "других приоритетов",
)

# Only the owner can answer. The lane holds the thread and tells them.

_EMAIL = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.IGNORECASE)

# Positive continuation phrases that override soft declines or channel redirects.
_POSITIVE_CONTINUATION = (
    r"happy to (?:chat|talk|connect|meet)\b",
    r"glad to (?:chat|talk|connect|meet)\b",
    r"love to (?:chat|talk|connect|meet)\b",
    r"open to (?:chat|talk|connect|meet)\b",
    r"free to (?:chat|talk|connect|meet)\b",
    r"let's (?:chat|talk|connect|meet|schedule)\b",
    r"(?:call|ping|reach|email|text) me\b",
    r"(?:book|schedule|grab a) (?:time|call|chat|meeting)\b",
    r"(?:monday|tuesday|wednesday|thursday|friday|tomorrow|next week)\b",
    # Ukrainian / Russian positive continuations
    r"давайте (?:поспілкуємось|поговоримо|созвонимся)\b",
    r"наберіть мене\b",
    r"позвоните мне\b",
)
_POSITIVE_CONTINUATION_RE = re.compile("|".join(_POSITIVE_CONTINUATION), re.IGNORECASE)

_NEGATION = r"(?:do not|don't|please don't|please do not|never|won't|can't|cannot|no need to|не треба|не потрібно|не нужно|не надо|не переставайте)"
_STOP_VERB = r"(?:stop|unsubscribe|remove me|take me off|opt out|відписуват\w*|отписыват\w*|писат\w*)"
_NEGATED_STOP_RE = re.compile(rf"{_NEGATION}\s+{_STOP_VERB}", re.IGNORECASE)

_STOP_BY_RE = re.compile(r"(?:please\s+)?stop\s+by\b", re.IGNORECASE)

_THIRD_PARTY_RE = re.compile(
    r"(?:do not|don't|please don't|please do not)\s+(?:contact|message|email|write(?:\s+to)?|reach\s+out\s+to)\s+(?:my|our|the)\s+(?:assistant|colleague|team|support|office)\b",
    re.IGNORECASE,
)

_CHANNEL_REDIRECT_RE = re.compile(
    r"(?:stop|don't|do not)\s+(?:messaging|contacting|emailing|writing)(?:\s+me)?\s+(?:here|on\s+linkedin|by\s+email)\b",
    re.IGNORECASE,
)

_PAST_TENSE_RE = re.compile(
    r"(?:was|were|wasn't|weren't|had not been|hadn't been|used to (?:not )?be|formerly)\s+(?:not\s+)?(?:really\s+|very\s+)?interested\b|"
    r"(?:had|used to have)\s+other\s+priorities\b|"
    r"(?:був|була|були|был|была|были)\s+не\s+(?:зацікавлен\w*|заинтересован\w*)|"
    r"(?:раніше\s+не\s+цікавил\w*|раньше\s+не\s+интересовал\w*)|"
    r"\bif\s+(?:i'm|i am|we're|we are|you're|you are)?\s*not\s+interested\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    """Normalize quotes, dashes and Cyrillic nuances before matching."""
    text = (text or "").lower()
    # Normalize smart quotes and apostrophes
    text = text.replace("’", "'").replace("‘", "'").replace("ʼ", "'").replace("`", "'")
    # Normalize Unicode dashes
    text = text.replace("‑", "-").replace("‐", "-").replace("–", "-").replace("—", "-")
    # Normalise Cyrillic ё
    text = text.replace("ё", "е")
    return text


def asked_to_stop(text: str) -> bool:
    """True when their message is a stop or opt-out request."""
    norm = _normalize(text)
    # Strip negated/idiomatic/contextual non-stops
    stripped = _NEGATED_STOP_RE.sub(" ", norm)
    stripped = _STOP_BY_RE.sub(" ", stripped)
    stripped = _THIRD_PARTY_RE.sub(" ", stripped)

    # Channel redirect needs positive continuation to be ignored
    has_positive = bool(_POSITIVE_CONTINUATION_RE.search(norm))
    if has_positive:
        stripped = _CHANNEL_REDIRECT_RE.sub(" ", stripped)

    # Check remaining text for stop phrases
    if any(contains_term(stripped, term) for term in _STOP):
        # If a positive continuation is present, we only stop on hard opt-outs
        if has_positive:
            hard_opt_outs = ("unsubscribe", "remove me", "take me off", "leave me alone", "never contact", "відпишіть", "отпишите")
            return any(contains_term(stripped, term) for term in hard_opt_outs)

        # "stop" by itself or in a sentence might be caught by contains_term,
        # but we only want to trigger it if it's the intended meaning.
        # Check if a phrase other than bare "stop" matched.
        if any(contains_term(stripped, t) for t in _STOP if t != "stop"):
            return True

        # If ONLY "stop" matched, it must be the whole message (bare "stop")
        return _folded(stripped) in ("stop", "стоп")

    # Bare "stop" or "стоп" is a stop only without positive context
    return not has_positive and _folded(stripped) in ("stop", "стоп")


def clear_no(text: str) -> bool:
    """True when they declined and the lane should close, not ask again."""
    norm = _normalize(text)

    # Strip idiomatic "no thanks needed"
    stripped = re.sub(r"no\s+thank(?:s|s\s+you|\s+you)\s+(?:needed|necessary|required)\b", " ", norm)
    # Strip past-tense or counterfactual mentions
    stripped = _PAST_TENSE_RE.sub(" ", stripped)

    # Strip channel-scoped redirects if positive continuation present
    has_positive = bool(_POSITIVE_CONTINUATION_RE.search(norm))
    if has_positive:
        stripped = re.sub(r"not interested in (?:email|cold calls|calls|demos|webinars|newsletters)\b", " ", stripped)
        # With active positive continuation, we don't treat it as a decline
        return False

    return any(contains_term(stripped, term) for term in _NO)


def _folded(text: str) -> str:
    return " ".join((text or "").lower().replace("!", " ").replace(".", " ").replace(",", " ").split())
