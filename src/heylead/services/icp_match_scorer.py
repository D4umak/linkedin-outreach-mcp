"""ICP match scoring and composite lead scoring for campaign prioritization.

Replaces the old data-completeness heuristic with actual ICP attribute
matching across 6 dimensions: title, industry, seniority, company size,
location, and keyword overlap.

Also provides a unified composite lead score that combines ICP match,
revenue estimate, signal score, engagement history, and historical
segment performance into a single 0-1 priority score.

No LLM calls — all heuristic-based for speed and consistency.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from ..constants import MIN_FIT_SCORE_THRESHOLD
from ..db.async_bridge import run_db

from ..textutil import STOPWORDS, contains_term
from .profile_signals import role_hit
from .seniority import (
    DECISION_MAKER_LEVELS,
    infer_seniority_level,
    normalize_seniority_list,
    states_seniority,
)
from .revenue_estimator import (
    extract_headcount,
    extract_industry,
    parse_json_field,
)

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# ICP Match Score Weights
# ──────────────────────────────────────────────

ICP_WEIGHT_TITLE = 0.30
ICP_WEIGHT_INDUSTRY = 0.20
ICP_WEIGHT_SENIORITY = 0.15
ICP_WEIGHT_COMPANY_SIZE = 0.15
ICP_WEIGHT_LOCATION = 0.10
ICP_WEIGHT_KEYWORDS = 0.10

# Neutral scores for unknown/missing data (don't penalize, don't reward)
UNKNOWN_SCORE = 0.3
LOCATION_UNKNOWN_SCORE = 0.5

# Same three names as the hosted pre-fetch deferral (heylead-api#8027).
# A headline-only seniority miss or title-only cap on these intents waits
# for a profile; the sparse signal row is not that profile.
PREFETCH_DEFER_INTENTS = frozenset({
    "buying_signal", "pain_point", "competitor_eval",
})
_PREFETCH_KEYWORD_LIST = 12
_PREFETCH_KEYWORD_SATURATION = 3

# An industry the ICP asks for and the contact does not show. The same value
# as a stated industry that misses: not knowing is not "partly matches".
# 5 Oct 2026: unknown scored UNKNOWN_SCORE, and that 0.06 was part of what
# carried a law firm's Managing Partner over the hosted floor
# (heylead-api#2149).
INDUSTRY_MISS_SCORE = 0.1

# A title alone is not a fit (Denys, 5 Oct 2026, heylead-api#2149). When the
# ICP names industries or keywords, a row with no industry or keyword hit
# besides the title is capped here, one hundredth under the lowest floor
# either product applies (MIN_FIT_SCORE_THRESHOLD locally; the cloud's
# DEFAULT_MIN_FIT_SCORE is 0.5). The same rule, with the same constant, is
# heylead-api app/services/fit_rules.py; keep the two alike.
TITLE_ONLY_FIT_CAP = round(MIN_FIT_SCORE_THRESHOLD - 0.01, 2)

# A word of an industry label needs this many characters to stand as
# evidence on its own ("tech", "space" do; "and", "of" are stopwords anyway).
_EVIDENCE_WORD_MIN_CHARS = 4

# Cap when the ICP names a product (AISP, open banking, …) and the contact
# text has none of those terms. Title+seniority alone used to score ~0.3–0.6
# and clear both SIGNAL_ICP_MATCH_THRESHOLD and the send gate.
PRODUCT_KEYWORD_VETO_CAP = 0.20

_ROLE_KEYWORD_NOISE = {
    "chief executive officer",
    "founder",
    "co-founder",
    "co founder",
    "managing director",
    "ceo",
    "cto",
    "cfo",
    "coo",
    "cmo",
    "director",
    "head of business development",
    "chief commercial officer",
    "director of partnerships",
    "business development lead",
    "chief technology officer",
}
_NATIONALITY_KEYWORD_NOISE = {
    "ukraine",
    "ukrainian",
    "uk",
    "united kingdom",
    "britain",
    "british",
}

# ──────────────────────────────────────────────
# Composite Lead Score Weights
# ──────────────────────────────────────────────

COMPOSITE_WEIGHT_ICP_MATCH = 0.30
COMPOSITE_WEIGHT_REVENUE = 0.25
COMPOSITE_WEIGHT_SIGNAL = 0.20
COMPOSITE_WEIGHT_ENGAGEMENT = 0.15
COMPOSITE_WEIGHT_SEGMENT = 0.10

# Revenue normalization cap ($100K ACV = 1.0)
REVENUE_NORM_CAP = 100_000


# ──────────────────────────────────────────────
# ICP Match Scoring
# ──────────────────────────────────────────────

def compute_icp_match(
    contact: dict[str, Any],
    campaign_icp_json: str | dict | None = None,
    *,
    prefetch: bool = False,
    intent: str | None = None,
    _icp: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score a contact against the campaign ICP (0.0-1.0).

    Args:
        contact: Contact dict with title, company, location, profile_json, analysis_json.
        campaign_icp_json: Campaign ICP as JSON string or parsed dict.
        prefetch: Sparse signal row, before a LinkedIn profile exists.
        intent: Classifier intent. Verified buying intents defer a
            headline-only seniority miss and the title-only cap.

    Returns:
        {"icp_match_score": float, "breakdown": {dimension: score}}.
    """
    candidates = _scoring_icps(campaign_icp_json) if _icp is None else [_icp]
    if _icp is None and len(candidates) > 1:
        scored = [
            compute_icp_match(
                contact, campaign_icp_json,
                prefetch=prefetch, intent=intent, _icp=one,
            )
            for one in candidates
        ]
        index = max(range(len(scored)), key=lambda i: float(scored[i]["icp_match_score"]))
        result = scored[index]
        if result["icp_provenance"]["state"] == "scored":
            result["icp_provenance"]["candidate_count"] = len(candidates)
            result["icp_provenance"]["winner"]["index"] = index
        return result
    icp = candidates[0] if candidates else None
    if not icp:
        # No ICP data — return neutral score
        return {"icp_match_score": UNKNOWN_SCORE, "breakdown": {},
                "icp_provenance": {"v": 1, "state": "unscored",
                                   "reason": "no_segments", "candidate_count": 0}}

    title_score = _score_title_match(contact.get("title", ""), icp, contact)
    industry_score = _score_industry_match(contact, icp, campaign_icp_json)
    seniority_score = _score_seniority_match(contact.get("title", ""), icp)
    size_score = _score_company_size(contact, icp, campaign_icp_json)
    location_score = _score_location_match(contact, icp)
    keyword_score = _score_keyword_overlap(contact, icp, prefetch=prefetch)

    breakdown = {
        "title": title_score,
        "industry": industry_score,
        "seniority": seniority_score,
        "company_size": size_score,
        "location": location_score,
        "keywords": keyword_score,
    }

    # A stated level the ICP does not ask for is a hard miss for the whole
    # prospect, not 0.15 of lost weight — the same rule the backend applies in
    # `app/services/icp_match.py` and in `_score_discovery_prospect`. Two
    # definitions of one thing is how a Senior Engineer kept clearing the fit
    # gate on title and keyword overlap while the ICP named only CXOs
    # (9 Sep 2026). `_score_seniority_match` returns 0.0 only when the
    # title *states* a level: unknown titles score UNKNOWN_SCORE and pass.
    defer_headline = prefetch and str(intent or "") in PREFETCH_DEFER_INTENTS
    seniority_miss = (
        seniority_score == 0.0
        and _states_seniority(contact.get("title", "") or "")
        and not defer_headline
    )
    omit_location = prefetch and not _stated_location(contact)
    weights = {
        "title": ICP_WEIGHT_TITLE,
        "industry": ICP_WEIGHT_INDUSTRY,
        "seniority": ICP_WEIGHT_SENIORITY,
        "company_size": ICP_WEIGHT_COMPANY_SIZE,
        "location": ICP_WEIGHT_LOCATION,
        "keywords": ICP_WEIGHT_KEYWORDS,
    }
    if omit_location:
        weights.pop("location")
        breakdown.pop("location", None)
    if defer_headline and seniority_score == 0.0 and _states_seniority(contact.get("title", "") or ""):
        # The level is not judged from the headline. Leave it out of the
        # pre-fetch denominator; the profile check still applies it.
        weights.pop("seniority")
        breakdown.pop("seniority", None)
    total = sum(weights.values())
    raw = sum(weights[name] * breakdown[name] for name in weights) / total

    icp_match = round(max(0.0, min(1.0, raw)), 4)
    vetoed = _product_keyword_veto_applies(contact, icp)
    if vetoed:
        icp_match = min(icp_match, PRODUCT_KEYWORD_VETO_CAP)
        breakdown["product_keywords"] = 0.0
    # A title alone is not a fit: with the ICP naming industries or keywords
    # and none of them anywhere about the person, the title's 0.30 plus the
    # unknown-data defaults cleared the hosted floor (0.6193 for a law firm's
    # Managing Partner against a deep-tech VC persona, 5 Oct 2026).
    if defer_headline:
        title_only = False
    else:
        icp_match, title_only = apply_title_only_cap(
            icp_match,
            _fit_evidence_text(contact),
            industries=_get_include_exclude(icp, "industries")[0],
            keywords=[str(k) for k in (icp.get("keywords") or []) if k]
            if isinstance(icp.get("keywords"), list) else [],
            titles=_get_include_exclude(icp, "job_titles")[0],
        )
    if seniority_miss:
        # `weighted_score` is the six-dimension average; `icp_match_score` is
        # the intake answer. Callers that decide whether to *enrol* read the
        # score and get a hard 0.0 — the same rule the backend applies in
        # `icp_match.py` and `_score_discovery_prospect`, because losing 0.15
        # of seniority weight was not enough to stop title and keyword overlap
        # carrying an individual contributor over the fit floor. Callers that
        # decide whether to *close* a conversation already under way read
        # `weighted_score` instead: an intake rule is not grounds to hang up on
        # someone (see `ai/targeting_recheck._heuristic_recheck`).
        result: dict[str, Any] = {
            "icp_match_score": 0.0,
            "weighted_score": icp_match,
            "breakdown": breakdown,
            "seniority_miss": True,
        }
    else:
        result = {"icp_match_score": icp_match, "breakdown": breakdown}
    if title_only:
        result["title_only"] = True
    raw_name = icp.get("name")
    name = raw_name.strip()[:120] if isinstance(raw_name, str) else ""
    if name.casefold() in {"", "unknown", "unclassified", "not recorded"}:
        name = ""
    result["icp_provenance"] = {
        "v": 1, "state": "scored", "candidate_count": 1,
        "winner": {"name": name, "index": 0, "score": float(result["icp_match_score"])}}
    return result


def signal_icp_scores(
    contact: dict[str, Any],
    campaign_icp_json: str | dict | None,
    *,
    intent: str | None = None,
) -> tuple[float, float]:
    """(gate, enrolment) for one signal.

    The gate may defer a headline seniority miss so a profile can be read.
    Enrolment is the strict score: a deferred pre-fetch number is not a fit
    (heylead-api#8027).
    """
    gate = compute_icp_match(
        contact, campaign_icp_json, prefetch=True, intent=intent,
    )
    enrolled = compute_icp_match(
        contact, campaign_icp_json, prefetch=False, intent=intent,
    )
    return float(gate["icp_match_score"]), float(enrolled["icp_match_score"])


# ──────────────────────────────────────────────
# Composite Lead Score
# ──────────────────────────────────────────────

def compute_composite_lead_score(
    contact: dict[str, Any],
    campaign_icp_json: str | dict | None = None,
    patterns: list[dict[str, Any]] | None = None,
) -> float:
    """Unified 0-1 composite score combining all available signals.

    Components (weights sum to 1.0):
    - ICP Match (0.30): How well prospect matches campaign ICP
    - Revenue Estimate (0.25): Normalized estimated_revenue
    - Signal Score (0.20): From signal_accounts composite_score
    - Engagement Score (0.15): Behavioral engagement history
    - Segment Performance (0.10): Historical conversion for matching segment

    Args:
        contact: Contact dict (must include id, title, company, linkedin_id, etc.)
        campaign_icp_json: Campaign ICP JSON.
        patterns: Strategy patterns for segment performance lookup.

    Returns:
        Composite score 0.0-1.0.
    """
    # 1. ICP Match
    icp_result = compute_icp_match(contact, campaign_icp_json)
    icp_score = icp_result["icp_match_score"]

    # 2. Revenue (normalized to 0-1)
    revenue_raw = contact.get("estimated_revenue", 0) or 0
    revenue_score = min(revenue_raw / REVENUE_NORM_CAP, 1.0) if revenue_raw > 0 else 0.0

    # 3. Signal Score
    signal_score = _get_signal_score(contact.get("linkedin_id", ""))

    # 4. Engagement Score
    engagement_score = _compute_engagement_score(
        contact.get("id", ""),
        contact.get("linkedin_id", ""),
    )

    # 5. Segment Performance
    segment_score = _get_segment_performance_score(contact, patterns)

    composite = (
        COMPOSITE_WEIGHT_ICP_MATCH * icp_score
        + COMPOSITE_WEIGHT_REVENUE * revenue_score
        + COMPOSITE_WEIGHT_SIGNAL * signal_score
        + COMPOSITE_WEIGHT_ENGAGEMENT * engagement_score
        + COMPOSITE_WEIGHT_SEGMENT * segment_score
    )

    return round(max(0.0, min(1.0, composite)), 4)


# ──────────────────────────────────────────────
# Backfill
# ──────────────────────────────────────────────

# ──────────────────────────────────────────────
# ICP Match — Dimension Scorers
# ──────────────────────────────────────────────

def _stated_location(contact: dict[str, Any]) -> str:
    """A place the row itself carries. Empty on a signal before profile fetch."""
    location = str(contact.get("location") or "").strip()
    if location:
        return location
    profile = parse_json_field(contact.get("profile_json"))
    if isinstance(profile, dict):
        return str(profile.get("location") or "").strip()
    return ""


def _shell_omits_targeting(icp: dict[str, Any]) -> bool:
    """True when this persona has no titles and no locations of its own."""
    titles, _ = _get_include_exclude(icp, "job_titles")
    locations, _ = _get_include_exclude(icp, "locations")
    return not titles and not locations


def _load_icp_data(campaign_icp_json: str | dict | None) -> dict[str, Any] | None:
    if not campaign_icp_json:
        return None
    if isinstance(campaign_icp_json, str):
        try:
            data = json.loads(campaign_icp_json)
        except (json.JSONDecodeError, TypeError):
            return None
    else:
        data = campaign_icp_json
    return data if isinstance(data, dict) else None


def _with_shell_keywords(icp: dict[str, Any], shell: dict[str, Any] | None) -> dict[str, Any]:
    """Keep a sparse shell's root keywords when the segment is the targeting."""
    if not shell or not isinstance(shell.get("keywords"), list):
        return icp
    extra = [k for k in shell["keywords"] if k]
    if not extra:
        return icp
    merged = dict(icp)
    keywords = list(merged.get("keywords") or [])
    for keyword in extra:
        if keyword not in keywords:
            keywords.append(keyword)
    merged["keywords"] = keywords
    return merged


def _scoring_icps(campaign_icp_json: str | dict | None) -> list[dict[str, Any]]:
    """Every persona or segment this score should consider. Best score wins.

    A dual ``icps[]`` + ``segments[]`` campaign used to return ``icps[0]``
    and drop ``segments[]``. The shell omits titles and locations; the
    segments hold them (#8027). A segments-only campaign is scored across
    every segment, not ``segments[0]`` alone.
    """
    data = _load_icp_data(campaign_icp_json)
    if not data:
        return []
    segments = [s for s in (data.get("segments") or []) if isinstance(s, dict)]
    icps = data.get("icps") or []
    dict_icps = [p for p in icps if isinstance(p, dict)] if isinstance(icps, list) else []
    shell = dict_icps[0] if dict_icps else None
    segment_icps = [_with_shell_keywords(_segment_to_icp(seg), shell) for seg in segments]
    if segment_icps:
        non_sparse = [p for p in dict_icps if not _shell_omits_targeting(p)]
        return [*non_sparse, *segment_icps]
    if dict_icps:
        return dict_icps
    return segment_icps


def _parse_first_icp(campaign_icp_json: str | dict | None) -> dict[str, Any] | None:
    """Parse the first ICP from campaign ICP JSON.

    Handles two formats:
    - Modern: {"icps": [{"job_titles": {"include": [...]}, ...}]}
    - Legacy: {"segments": [{"titles": [...], "keywords": "...", ...}]}
    """
    if not campaign_icp_json:
        return None

    if isinstance(campaign_icp_json, str):
        try:
            data = json.loads(campaign_icp_json)
        except (json.JSONDecodeError, TypeError):
            return None
    else:
        data = campaign_icp_json

    if isinstance(data, dict):
        # Modern format: icps[]
        icps = data.get("icps", [])
        if isinstance(icps, list) and icps:
            first = icps[0]
            if not isinstance(first, dict):
                return None
            segments = [s for s in (data.get("segments") or []) if isinstance(s, dict)]
            if segments and _shell_omits_targeting(first):
                return _fill_omitted_segment_criteria(first, segments)
            return first

        # Legacy format: segments[] — convert to ICP dict
        segments = data.get("segments", [])
        if isinstance(segments, list) and segments:
            seg = segments[0]
            if isinstance(seg, dict):
                return _segment_to_icp(seg)

    return None


def _fill_omitted_segment_criteria(
    shell: dict[str, Any], segments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Copy segment titles and locations onto a shell that omitted them.

    Keywords from the segments are unioned in as well: the shell's short
    root list is not the search list (#8027). Seniority stays per segment
    inside ``compute_icp_match`` so one segment's exclude cannot zero another.
    """
    merged = dict(shell)
    converted = [_segment_to_icp(seg) for seg in segments]

    def _union(field: str) -> list[str]:
        values: list[str] = []
        for icp in converted:
            include, _exclude = _get_include_exclude(icp, field)
            for value in include:
                if value not in values:
                    values.append(value)
        return values

    titles = _union("job_titles")
    if titles:
        merged["job_titles"] = {"include": titles, "exclude": []}
    locations = _union("locations")
    if locations:
        merged["locations"] = {"include": locations, "exclude": []}
    industries, _ = _get_include_exclude(merged, "industries")
    if not industries:
        found = _union("industries")
        if found:
            merged["industries"] = {"include": found, "exclude": []}
    keywords = list(merged.get("keywords") or []) if isinstance(merged.get("keywords"), list) else []
    for icp in converted:
        for keyword in icp.get("keywords") or []:
            if keyword and keyword not in keywords:
                keywords.append(keyword)
    if keywords:
        merged["keywords"] = keywords
    return merged


def _segment_to_icp(seg: dict[str, Any]) -> dict[str, Any]:
    """Convert a legacy segment dict to ICP dict format.

    Segment format: {"titles": [...], "industries": [...], "seniority": [...],
                     "locations": [...], "keywords": "comma,separated",
                     "company_headcount": {"min": N, "max": N}}
    ICP format: {"job_titles": {"include": [...]}, "industries": {"include": [...]}, ...}
    """
    titles = seg.get("titles", [])
    industries = seg.get("industries", [])
    locations = seg.get("locations", [])
    seniority = seg.get("seniority", [])

    # Keywords: segment stores as comma-separated string, ICP as list
    keywords_raw = seg.get("keywords", "")
    if isinstance(keywords_raw, str):
        from . import job_titles
        keywords = job_titles.split_list_text(keywords_raw)
    elif isinstance(keywords_raw, list):
        keywords = keywords_raw
    else:
        keywords = []

    return {
        "name": seg.get("name"),
        "job_titles": {"include": titles, "exclude": []},
        "industries": {"include": industries, "exclude": []},
        "seniority": {"include": seniority, "exclude": []},
        "locations": {"include": locations, "exclude": []},
        "company_headcount": seg.get("company_headcount") or {},
        "keywords": keywords,
    }


def _get_include_exclude(icp: dict, field: str) -> tuple[list[str], list[str]]:
    """Extract include/exclude lists from an ICP field (LinkedinSearchParam format)."""
    val = icp.get(field)
    if isinstance(val, dict):
        include = [s.lower().strip() for s in val.get("include", []) if s]
        exclude = [s.lower().strip() for s in val.get("exclude", []) if s]
        return include, exclude
    if isinstance(val, list):
        return [s.lower().strip() for s in val if s], []
    return [], []


_PRODUCT_LEADER_CANONICAL = (
    "head of product", "product director", "chief product officer", "cpo",
)
_PRODUCT_LEADER_SYNONYMS = (
    "head of product",
    "product director",
    "vp of product",
    "vice president of product",
    "ai product leader",
    "chief product officer",
    "cpo",
)


def _expand_product_leader_terms(include: list[str]) -> list[str]:
    """VP / AI Product Leader match a Head of Product ICP. Marketing does not."""
    joined = " ".join(include)
    if any(canon in joined for canon in _PRODUCT_LEADER_CANONICAL):
        return list(dict.fromkeys([*include, *_PRODUCT_LEADER_SYNONYMS]))
    return include


_EVIDENCE_KEYS = ("title", "headline", "company", "industry", "summary", "about", "content")


def _evidence_text(contact: dict[str, Any] | None) -> str:
    """Title, headline, company, industry, summary and about of a contact and
    its profile_json: heylead-api fit_rules.prospect_evidence_text, the text
    the #5751 rule reads for the segment's role."""
    if not contact:
        return ""
    parts = [str(contact.get(k) or "") for k in _EVIDENCE_KEYS]
    raw = contact.get("profile_json")
    profile: Any = raw
    if isinstance(raw, str):
        try:
            profile = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, TypeError):
            profile = {}
    if isinstance(profile, dict):
        parts.extend(str(profile.get(k) or "") for k in _EVIDENCE_KEYS)
    return " ".join(p for p in parts if p)


def _score_title_match(title: str, icp: dict, contact: dict[str, Any] | None = None) -> float:
    """Score title match against ICP job_titles (0.0-1.0)."""
    if not title:
        return UNKNOWN_SCORE

    title_lower = title.lower().strip()
    include, exclude = _get_include_exclude(icp, "job_titles")
    marketingish = (
        "marketing" in title_lower or "business development" in title_lower
    )
    if marketingish:
        blocked = set(_PRODUCT_LEADER_CANONICAL) | set(_PRODUCT_LEADER_SYNONYMS)
        include = [t for t in include if t not in blocked]
        if not include:
            return 0.1
    else:
        include = _expand_product_leader_terms(include)
        if "product leader" in title_lower:
            title_lower = title_lower.replace("product leader", "head of product")

    # Exclude check first — disqualify immediately. Whole-word, or an
    # exclude of "cto" would disqualify every Director on LinkedIn. Through
    # the shared title matcher, so an exclude of "CTO" also excludes the
    # "Chief Technology Officer" who is the same person.
    if role_hit(title_lower, exclude):
        return 0.0

    if not include:
        return UNKNOWN_SCORE

    # Exact match (full title contains a full include term).
    # Substring matching scored "SAP SuccessFactors Employee Central" and
    # "Executive Director for Children and Education" as perfect CTO matches
    # — both contain the letters "cto" — and both cleared the send gate.
    # And through the shared title matcher, not an exact phrase: an ICP that
    # names "Chief Technology Officer" must meet the "CTO" a headline says
    # (profile_signals.role_hit, tests/test_one_title_matcher.py).
    if role_hit(title_lower, include):
        # A generic title ("Founder") alone, in an ICP that also names a role
        # ("Principal Coach"), with nothing about the person naming it, is a
        # level, not the role: no title credit, not even word overlap
        # (heylead-api #5751; generic_titles, the same file as the backend's).
        from .generic_titles import generic_only_title_hit
        from .icp_vocabulary import is_investor_segment

        # The headline is in the evidence text, so a role named there counts.
        if generic_only_title_hit(
            title_lower, include, evidence=_evidence_text(contact),
            investor=is_investor_segment({"titles": include}),
        ):
            return 0.1
        return 1.0

    # Partial word overlap: check individual words from include terms. An ICP
    # that asks for owners (and for no "Product Owner" kind of role) never
    # meets the words of a role owner: "Business Process Owner" shares
    # "business" and "owner" with "Business Owner" and is neither
    # (heylead-api #5470).
    from .seniority import mentions_owner, names_role_owner, without_role_owners

    if any(mentions_owner(t) for t in include) and not any(
        names_role_owner(t) for t in include
    ):
        title_lower = without_role_owners(title_lower)
    title_words = set(title_lower.split())
    best_overlap = 0.0
    for term in include:
        term_words = set(term.split())
        if not term_words:
            continue
        overlap = len(title_words & term_words) / len(term_words)
        best_overlap = max(best_overlap, overlap)

    if best_overlap >= 0.5:
        return 0.3 + (best_overlap * 0.4)  # 0.5 overlap → 0.5, 1.0 overlap → 0.7

    return 0.1  # Title exists but no match


def _phrases_overlap(a: str, b: str) -> bool:
    """Either phrase contains the other as whole words.

    Industry and location values are compared in both directions ("software"
    vs "software development", "berlin" vs "berlin, germany"), but a raw
    substring test in either direction is the 6 Sep 2026 title bug again:
    "it" inside "hospitality", "uk" inside "Ukraine", "us" inside "Russia".
    """
    return contains_term(a, b) or contains_term(b, a)


def _score_industry_match(
    contact: dict[str, Any],
    icp: dict,
    campaign_icp_json: str | dict | None = None,
) -> float:
    """Score industry match against ICP industries (0.0-1.0).

    `campaign_icp_json` is kept for callers; the contact's industry is read
    without the ICP fallback `extract_industry` offers, as `_score_company_size`
    already does: scoring against the ICP, not filling gaps from it. With the
    fallback, a contact stating no industry read as the ICP's own first
    industry and scored a perfect match against it.
    """
    del campaign_icp_json
    include, exclude = _get_include_exclude(icp, "industries")

    industry = extract_industry(contact, None)
    if not industry:
        # The ICP asks for an industry and the person shows none: a miss,
        # not "partly matches" (heylead-api#2149). With no industry asked
        # for there is nothing to compare, and that stays neutral.
        return INDUSTRY_MISS_SCORE if include else UNKNOWN_SCORE

    # Exclude check
    for term in exclude:
        if _phrases_overlap(industry, term):
            return 0.0

    if not include:
        return UNKNOWN_SCORE

    # Exact match
    for term in include:
        if term == industry or _phrases_overlap(industry, term):
            return 1.0

    # No match
    return INDUSTRY_MISS_SCORE


def _states_seniority(title: str) -> bool:
    """True when the title actually names a level, rather than being guessed."""
    return states_seniority(title)


def _score_seniority_match(title: str, icp: dict) -> float:
    """Score seniority match against ICP seniority (0.0-1.0).

    A stated level that the ICP excludes — or that sits outside a non-empty
    include list — is a hard miss (0.0), not a distant rung on the ladder.
    9 Sep 2026 asked for decision makers; an SDR scoring 0.2 for
    seniority still cleared the fit gate on title and keywords alone.
    """
    if not title:
        return UNKNOWN_SCORE

    # infer_seniority falls back to "manager" for a title that states no level
    # at all, and that guess used to score a perfect 1.0 against any ICP asking
    # for managers — 0.15 of free weight for every unreadable title, which is
    # what carried "SAP SuccessFactors Employee Central" over the fit gate.
    # Ahead of the exclude checks: neither can read a level that is not there.
    seniority = infer_seniority_level(title)
    if seniority is None:
        return UNKNOWN_SCORE

    # The ICP is written by an LLM told to emit LinkedIn's vocabulary
    # ("vice_president", "entry_level"); the ladder below is keyed on the
    # canonical one. Without this normalisation a VP-targeted ICP matched
    # nobody at all.
    raw_include, raw_exclude = _get_include_exclude(icp, "seniority")
    include = normalize_seniority_list(raw_include)
    exclude = normalize_seniority_list(raw_exclude)

    if seniority in exclude:
        return 0.0

    if not include:
        return UNKNOWN_SCORE

    if seniority in include:
        return 1.0

    # Stated, and not one of the levels this ICP asks for. That is a miss, and
    # the caller records it as `seniority_miss` — being two rungs from a CXO
    # does not make a Senior Engineer a decision maker.
    return 0.0


def seniority_verdict(title: str, icp: dict) -> dict[str, Any]:
    """Explain the seniority judgement for one title. Used by `icp preview`."""
    level = infer_seniority_level(title)
    include = normalize_seniority_list(_get_include_exclude(icp, "seniority")[0])
    exclude = normalize_seniority_list(_get_include_exclude(icp, "seniority")[1])
    score = _score_seniority_match(title or "", icp)
    if not include and not exclude:
        explain = "persona sets no seniority"
    elif level is None:
        explain = "title states no level — passes as unknown"
    elif level in exclude:
        explain = f"{level} is excluded"
    elif include and level not in include:
        explain = f"{level} is not in {', '.join(include)}"
    else:
        explain = f"{level} matches"
    return {
        "level": level,
        "score": score,
        "keep": score > 0.0,
        "decision_maker": level in DECISION_MAKER_LEVELS if level else False,
        "explain": explain,
    }


def _score_company_size(
    contact: dict[str, Any],
    icp: dict,
    campaign_icp_json: str | dict | None = None,
) -> float:
    """Score company size match against ICP headcount range (0.0-1.0)."""
    parsed_icp = None
    if isinstance(campaign_icp_json, str):
        try:
            parsed_icp = json.loads(campaign_icp_json)
        except (json.JSONDecodeError, TypeError):
            pass
    elif isinstance(campaign_icp_json, dict):
        parsed_icp = campaign_icp_json

    # Don't use ICP fallback for headcount — we're scoring against ICP, not filling gaps
    headcount = extract_headcount(contact, None)

    hc_range = icp.get("company_headcount", {})
    if not isinstance(hc_range, dict):
        return UNKNOWN_SCORE

    icp_min = hc_range.get("min") or 0
    icp_max = hc_range.get("max") or 0

    if not icp_min and not icp_max:
        return UNKNOWN_SCORE  # ICP doesn't specify headcount

    if headcount is None:
        return UNKNOWN_SCORE  # Can't determine headcount

    # Within range → perfect match
    effective_max = icp_max or (icp_min * 10)  # No max means open-ended
    if icp_min <= headcount <= effective_max:
        return 1.0

    # Within 2x range → partial match
    extended_min = max(1, icp_min // 2)
    extended_max = effective_max * 2
    if extended_min <= headcount <= extended_max:
        return 0.5

    # Way out of range
    return 0.1


def _score_location_match(contact: dict[str, Any], icp: dict) -> float:
    """Score location match against ICP locations (0.0-1.0)."""
    location = (contact.get("location") or "").lower().strip()
    if not location:
        # Try profile_json
        profile = parse_json_field(contact.get("profile_json"))
        if profile:
            location = (profile.get("location", "") or "").lower().strip()

    include, exclude = _get_include_exclude(icp, "locations")

    if not location:
        return LOCATION_UNKNOWN_SCORE

    # Exclude check
    for term in exclude:
        if _phrases_overlap(location, term):
            return 0.0

    if not include:
        return LOCATION_UNKNOWN_SCORE

    # Match
    for term in include:
        if _phrases_overlap(location, term):
            return 1.0

    return 0.2  # Has location but doesn't match


def _contact_keyword_text(contact: dict[str, Any]) -> str:
    """Title, company, headline, about, and researched analysis — one haystack."""
    parts = [
        contact.get("title", ""),
        contact.get("company", ""),
        contact.get("headline", ""),
        contact.get("content", ""),
        contact.get("research_summary", ""),
    ]
    profile = parse_json_field(contact.get("profile_json"))
    if profile:
        parts.append(profile.get("headline", "") or "")
        parts.append(profile.get("summary", "") or "")
    analysis = parse_json_field(contact.get("analysis_json"))
    if analysis:
        parts.append(analysis.get("summary", "") or "")
        pains = analysis.get("pain_points") or []
        if isinstance(pains, list):
            parts.extend(str(p) for p in pains)
        tone = analysis.get("tone") or {}
        if isinstance(tone, dict):
            jargon = tone.get("industry_jargon") or []
            if isinstance(jargon, list):
                parts.extend(str(j) for j in jargon)
    return " ".join(p for p in parts if p).lower()


_PRECISION_PRODUCT_STEMS = (
    "open banking",
    "aisp",
    "pisp",
    "psd2",
    "psd agent",
    "fca agent",
    "agent model",
    "payment initiation",
    "account information",
    "idvt",
    "diatf",
    "idsp",
    "right to work",
    "evisa",
)


def _is_precision_product_keyword(kw: str) -> bool:
    """True for license/product tokens, not LinkedIn search-topic words.

    'fintech' / 'payments' / 'platform engineering' are search bait and
    will not appear on every matching VP. AISP / open banking will.
    """
    return any(stem in kw for stem in _PRECISION_PRODUCT_STEMS)


def _distinctive_keywords(icp: dict) -> list[str]:
    """High-precision product keywords only — leftover search terms are ignored."""
    keywords = icp.get("keywords") or []
    if not isinstance(keywords, list):
        return []
    titles, _ = _get_include_exclude(icp, "job_titles")
    industries, _ = _get_include_exclude(icp, "industries")
    noise = set(titles) | set(industries) | _ROLE_KEYWORD_NOISE | _NATIONALITY_KEYWORD_NOISE
    out: list[str] = []
    for raw in keywords:
        kw = str(raw or "").lower().strip()
        if (
            kw
            and kw not in noise
            and len(kw) >= 3
            and _is_precision_product_keyword(kw)
        ):
            out.append(kw)
    return out


def _product_keyword_veto_applies(contact: dict[str, Any], icp: dict) -> bool:
    product = _distinctive_keywords(icp)
    if not product:
        return False
    text = _contact_keyword_text(contact)
    return not any(kw in text for kw in product)


def precision_stems_from_text(text: str) -> list[str]:
    """Precision product stems mentioned in a keywords/description blob."""
    blob = (text or "").lower()
    return [stem for stem in _PRECISION_PRODUCT_STEMS if stem in blob]


def prospect_mentions_precision_stems(
    prospect: dict[str, Any], stems: list[str],
) -> bool:
    haystack = " ".join(
        str(prospect.get(key) or "")
        for key in ("title", "company", "headline")
    ).lower()
    return any(stem in haystack for stem in stems)


def _score_keyword_overlap(
    contact: dict[str, Any], icp: dict, *, prefetch: bool = False,
) -> float:
    """Score keyword overlap between contact text and ICP keywords (0.0-1.0)."""
    keywords = icp.get("keywords", [])
    if not keywords or not isinstance(keywords, list):
        return UNKNOWN_SCORE

    text = _contact_keyword_text(contact)
    if not text:
        return UNKNOWN_SCORE

    # Whole-word, or "ai" matches inside "retail" and "email" and every
    # contact with those words in their haystack scores keyword overlap.
    matches = sum(1 for kw in keywords if contains_term(text, kw.lower()))
    if not matches:
        return 0.0
    if prefetch and len(keywords) > _PREFETCH_KEYWORD_LIST:
        return min(1.0, matches / _PREFETCH_KEYWORD_SATURATION)
    return min(1.0, matches / max(len(keywords), 1))


# ──────────────────────────────────────────────
# A title alone is not a fit
# ──────────────────────────────────────────────
#
# One rule, stated here and mirrored word for word in heylead-api
# app/services/fit_rules.py: when the ICP names industries or keywords, a row
# needs at least one industry or keyword hit besides the title, from its
# title, headline, company name or profile industry, to clear the floor.
# Without one the score is capped at TITLE_ONLY_FIT_CAP and the caller records
# `title_only`.

def _fit_evidence_text(contact: dict[str, Any]) -> str:
    """Title, company, headline, about, analysis and the profile's industry."""
    return " ".join(
        part for part in (
            _contact_keyword_text(contact),
            extract_industry(contact, None),
        ) if part
    )


def _evidence_words(term: str) -> set[str]:
    return {w for w in re.findall(r"[0-9a-z]+", term.lower()) if w not in STOPWORDS}


# The words of a job title that say the role or the function, not the
# industry (#2415). What is left of an ICP title once these are gone is its
# industry qualifier: "hotel" of "Hotel Owner", "real estate" of "Real Estate
# Investor", "fintech" of "Fintech CTO". "Head of Engineering", "VP Sales"
# and "Director of Asset Management" leave nothing: a function is not an
# industry, and a title made only of role and function stays a title alone
# (#2149; the 423 Heads of Engineering held in 74bf9205 on 8 Oct 2026).
_ROLE_WORDS = frozenset({
    "owner", "owners", "co", "founder", "founders", "cofounder", "partner", "partners",
    "managing", "principal", "principals", "president", "vice", "vp", "svp", "evp",
    "chief", "officer", "head", "director", "directors", "manager", "managers", "lead",
    "leader", "leaders", "senior", "sr", "junior", "jr", "staff", "executive", "executives",
    "ceo", "cto", "cfo", "coo", "cio", "ciso", "cmo", "cro", "cpo", "investor", "investors",
    "board", "member", "advisor", "adviser", "consultant", "specialist", "associate",
    "assistant", "analyst", "general", "global", "regional", "group", "team", "operator",
    "entrepreneur", "engineer", "architect", "developer", "administrator", "coordinator",
    "operating", "limited", "non", "fund", "funds", "seed", "startup", "corporate",
    "capitalist", "venture", "angel", "general", "independent", "interim", "fractional",
})
_FUNCTION_WORDS = frozenset({
    "engineering", "technology", "technical", "information", "security", "product",
    "products", "sales", "marketing", "operations", "finance", "financial", "data", "ai",
    "software", "people", "hr", "human", "resources", "legal", "growth", "business",
    "development", "revenue", "customer", "success", "design", "it", "quality",
    "research", "strategy", "digital", "transformation", "platform", "infrastructure",
    "asset", "management", "investment", "investments", "acquisition", "acquisitions",
    "procurement", "purchasing", "supply", "chain", "communications", "partnerships",
    "innovation", "analytics", "commercial", "compliance", "risk", "audit", "accounting",
    "talent", "recruiting", "programs", "program", "projects", "project", "services",
})


def title_industry_terms(titles: list[str], vocabulary: list[str]) -> list[str]:
    """The industry qualifier of each ICP title that the segment's own
    *vocabulary* (its keywords and industries) also names, in title order,
    without duplicates.

    A qualifier is what a title says once its role words, function words and
    stopwords are gone, kept as one phrase ("real estate"). It counts only
    when every word of it is a word of the segment's keywords or industries:
    "hotel" of "Hotel Owner" beside the keyword "boutique hotel", not
    "operating" of "Chief Operating Officer" beside "regulated fintech". So a
    title never makes a requirement the segment did not make, and a segment
    that names neither keywords nor industries still asks for nothing.
    """
    known = {w for v in vocabulary for w in re.findall(r"[0-9a-z]+", str(v or "").lower())}
    out: list[str] = []
    for title in titles:
        words = [w for w in re.findall(r"[0-9a-z]+", str(title or "").lower())
                 if w not in STOPWORDS and w not in _ROLE_WORDS and w not in _FUNCTION_WORDS
                 and not w.isdigit()]
        phrase = " ".join(words)
        if (len(phrase.replace(" ", "")) >= 3 and words and all(w in known for w in words)
                and phrase not in out):
            out.append(phrase)
    return out


def fit_evidence_terms(
    industries: list[str], keywords: list[str], titles: list[str],
) -> list[str]:
    """What can stand as evidence beside the title: each keyword as a phrase,
    and each industry as a phrase or any of its words.

    Industries are LinkedIn's category labels ("Venture Capital", "Aviation
    and Aerospace"); nobody writes them out in a headline, but "3one4
    Capital" and "Elev8 Venture Partners" say the industry in one word.
    Keywords are the ICP's own phrases and match as phrases. A keyword that
    is one of the titles ("Managing Partner" is both, in the campaign that
    found this), and an industry word that is in a title ("investment" of
    "Investment Director"), is the title match again and is dropped. A
    title's own industry qualifier ("hotel" of "Hotel Owner",
    title_industry_terms) is evidence (#2415).
    """
    title_words = {w for t in titles for w in _evidence_words(t)}
    title_list = [t for t in titles if t and t.strip()]
    terms: list[str] = []
    kept_keywords: list[str] = []
    for raw in keywords:
        kw = str(raw or "").lower().strip()
        if not kw:
            continue
        # The shared title matcher, so "Chief Technology Officer" in the
        # keywords is recognised as the "CTO" of the titles.
        if title_list and role_hit(kw, title_list):
            continue
        terms.append(kw)
        kept_keywords.append(kw)
    for raw in industries:
        label = str(raw or "").lower().strip()
        if not label:
            continue
        terms.append(label)
        terms.extend(
            w for w in sorted(_evidence_words(label))
            if len(w) >= _EVIDENCE_WORD_MIN_CHARS and w not in title_words
        )
    # A title's industry qualifier is not the title match again: "hotel" of
    # "Hotel Owner" says which industry, "owner" says the role (#2415).
    # Only the keywords kept above: a keyword that repeats a title ("Limited
    # Partner") must not vouch for that title's own words (qa review, #2415).
    terms.extend(title_industry_terms(title_list, [*kept_keywords, *industries]))
    return list(dict.fromkeys(terms))


def fit_evidence_terms_for(campaign_icp_json: str | dict | None) -> list[str]:
    """The evidence terms compute_icp_match looks for, for this campaign's ICP.

    The no-fit reply of create_campaign names these, so it says what this
    ICP asks for instead of a fixed example (heylead-api#2524).
    """
    icp = _parse_first_icp(campaign_icp_json)
    if not icp:
        return []
    keywords = icp.get("keywords")
    return fit_evidence_terms(
        _get_include_exclude(icp, "industries")[0],
        [str(k) for k in keywords if k] if isinstance(keywords, list) else [],
        _get_include_exclude(icp, "job_titles")[0],
    )


def has_fit_evidence(text: str, terms: list[str]) -> bool:
    """True when any evidence term occurs in *text* as whole words."""
    haystack = (text or "").lower()
    return any(contains_term(haystack, term) for term in terms)


def apply_title_only_cap(
    score: float,
    text: str,
    *,
    industries: list[str],
    keywords: list[str],
    titles: list[str],
) -> tuple[float, bool]:
    """(score, title_only): the fit capped under the floor when the ICP names
    industries or keywords and *text* carries none of them.

    A segment that names neither has nothing to ask for beyond the title and
    is left alone. `title_only` is True only when the cap lowered the score:
    a row already under it was not held by this rule.
    """
    terms = fit_evidence_terms(industries, keywords, titles)
    if not terms or has_fit_evidence(text, terms):
        return score, False
    if score <= TITLE_ONLY_FIT_CAP:
        return score, False
    return TITLE_ONLY_FIT_CAP, True


# ──────────────────────────────────────────────
# Composite Score — Sub-Components
# ──────────────────────────────────────────────

def _get_signal_score(linkedin_id: str) -> float:
    """Look up composite signal score for a prospect."""
    if not linkedin_id:
        return 0.0

    try:
        from ..db.signal_queries import get_signal_account
        account = get_signal_account(linkedin_id)
        if account:
            return account.get("composite_score", 0.0) or 0.0
    except Exception:
        logger.debug("Could not look up signal score for %s", linkedin_id)
    return 0.0


def _compute_engagement_score(contact_id: str, linkedin_id: str) -> float:
    """Compute engagement score from behavioral history (0.0-1.0).

    Considers:
    - Profile views from prospect (from signals table)
    - Comments on our posts (from signals table)
    - Post reactions on our content (from signals table)
    - Our engagement with their content (from engagements table)

    Uses freshness decay and best-signal-as-baseline pattern.
    """
    if not contact_id and not linkedin_id:
        return 0.0

    now = int(time.time())
    scored_types: dict[str, float] = {}

    # Check signals table for prospect-initiated engagement
    if linkedin_id:
        try:
            from ..db.signal_queries import list_signals
            signals = list_signals(linkedin_id=linkedin_id, limit=20)
            for sig in signals:
                sig_type = sig.get("signal_type", "")
                detected_at = sig.get("detected_at", 0) or sig.get("created_at", 0) or 0

                # Apply freshness decay
                decay = _simple_freshness_decay(detected_at, now)

                # Score by signal type
                type_score = 0.0
                if sig_type == "profile_view":
                    type_score = 0.30 * decay
                elif sig_type == "commenter_match":
                    type_score = 0.30 * decay
                elif sig_type == "post_engagement":
                    type_score = 0.20 * decay

                if type_score > scored_types.get(sig_type, 0):
                    scored_types[sig_type] = type_score
        except Exception:
            logger.debug("Could not fetch signals for engagement score")

    # Check engagements table for our engagement with their content
    if contact_id:
        try:
            from ..db.schema import get_db
            db = get_db()
            rows = db.execute("""
                SELECT e.action_type, e.created_at
                FROM engagements e
                JOIN outreaches o ON e.outreach_id = o.id
                WHERE o.contact_id = ? AND e.status = 'sent'
                ORDER BY e.created_at DESC
                LIMIT 10
            """, (contact_id,)).fetchall()
            db.close()

            if rows:
                # Our engagement counts for a smaller amount (reciprocity signal)
                best_our_engagement = 0.0
                for row in rows:
                    detected_at = row["created_at"] or 0
                    decay = _simple_freshness_decay(detected_at, now)
                    best_our_engagement = max(best_our_engagement, 0.10 * decay)
                if best_our_engagement > scored_types.get("our_engagement", 0):
                    scored_types["our_engagement"] = best_our_engagement
        except Exception:
            logger.debug("Could not fetch engagements for engagement score")

    if not scored_types:
        return 0.0

    # Best-signal-as-baseline with diminishing stacking (same pattern as signal_scorer)
    sorted_scores = sorted(scored_types.values(), reverse=True)
    baseline = sorted_scores[0] / 0.30 * 0.80  # Normalize baseline to ~0.80
    baseline = min(baseline, 0.80)

    additional = sum(s * 0.5 for s in sorted_scores[1:])
    return min(1.0, round(baseline + additional, 4))


def _get_segment_performance_score(
    contact: dict[str, Any],
    patterns: list[dict[str, Any]] | None,
) -> float:
    """Score based on historical segment performance (0.0-1.0).

    Looks up matching patterns by title+company against strategy_patterns
    to find historical acceptance/conversion rates for similar prospects.
    """
    if not patterns:
        return 0.5  # Neutral on cold start

    title = (contact.get("title", "") or "").lower()
    company = (contact.get("company", "") or "").lower()

    if not title and not company:
        return 0.5

    best_score = 0.0
    for pattern in patterns:
        pattern_key = (pattern.get("pattern_key", "") or "").lower()
        if not pattern_key:
            continue

        # Check if contact matches pattern key (title+company format)
        parts = pattern_key.split("+")
        matched = any(
            (contains_term(title, part.strip())
             or contains_term(company, part.strip()))
            for part in parts
            if part.strip()
        )
        if not matched:
            continue

        # Score = acceptance_rate × confidence × sample_size_factor
        confidence = pattern.get("confidence", 0.5) or 0.5
        sample_size = pattern.get("sample_size", 0) or 0
        sample_factor = min(1.0, sample_size / 50)

        # Try to extract acceptance rate from details
        details = pattern.get("details_json")
        if isinstance(details, str):
            try:
                details = json.loads(details)
            except (json.JSONDecodeError, TypeError):
                details = {}
        elif not isinstance(details, dict):
            details = {}

        acceptance = details.get("acceptance_rate", 0) or 0
        if isinstance(acceptance, str):
            try:
                acceptance = float(acceptance.rstrip("%")) / 100
            except (ValueError, TypeError):
                acceptance = 0

        score = acceptance * confidence * sample_factor
        best_score = max(best_score, score)

    return best_score if best_score > 0 else 0.5


def _simple_freshness_decay(detected_at: int, now: int) -> float:
    """Simple freshness decay matching signal_scorer's curve."""
    if not detected_at:
        return 0.1

    age_days = max(0, (now - detected_at) / 86400)

    decay_curve = [
        (1, 1.0),
        (3, 0.85),
        (7, 0.65),
        (14, 0.40),
        (30, 0.20),
    ]

    for threshold_days, multiplier in decay_curve:
        if age_days <= threshold_days:
            return multiplier

    return 0.1
