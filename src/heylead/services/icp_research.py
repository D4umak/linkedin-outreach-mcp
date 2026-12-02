"""ICP research agent — preview who persona 1 matches, then keep / revise / hold."""

from __future__ import annotations

import copy
import inspect
import json
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal

from ..ai.agent_loop import LOOP_FAILED_REASON, AgentBudget, AgentResult, run_agent_loop
from . import model_failure
from ..ai.icp_research import ICP_RESEARCH_SYSTEM, build_icp_research_context
from ..ai.icp_schemas import IcpResult, icp_result_from_dict, icp_result_to_json
from ..ai.schemas import ICP_AGENT_STEP
from .agent_commons import async_commons_tools
from .coordinator import after_sibling_loop
from .icp_persona_titles import drop_other_persona_titles, personas_line
from ..constants import (
    ICP_RESEARCH_MAX_STEPS,
    ICP_RESEARCH_MAX_TOKENS,
    ICP_RESEARCH_PREVIEW_LIMIT,
    ICP_RESEARCH_RESULT_CHARS,
    ICP_RESEARCH_TIMEOUT_SECONDS,
    ICP_RESEARCH_VALID_DECISIONS,
)
from ..config import active_org_is_bound, bound_active_org_changed
from ..db.async_bridge import run_db
from ..db.queries import get_icp, get_setting, log_action, update_icp
from ..flags import flag_enabled

logger = logging.getLogger(__name__)

SELL_AUDIENCE_FLOOR = 500
OTHER_AUDIENCE_FLOOR = 100


def _normalize_goal(goal: str | None) -> str:
    g = str(goal or "").strip().lower()
    return g if g in ("sell", "hire", "job_search", "research") else "sell"


def audience_size(raw: dict[str, Any] | None, *, goal: str = "sell", keywords_sent: bool = False) -> dict[str, Any]:
    """(count, basis, too_small, floor) for the search results (api #7218 / #7644)."""
    floor = SELL_AUDIENCE_FLOOR if _normalize_goal(goal) == "sell" else OTHER_AUDIENCE_FLOOR
    raw = raw or {}
    paging = raw.get("paging") or {}
    total = paging.get("total_count")
    if total is None:
        total = raw.get("total_count")  # Support direct injection in tests

    items = raw.get("items") or []
    n = len(items)
    has_cursor = bool(raw.get("cursor") or raw.get("next_cursor") or paging.get("cursor") or paging.get("next_cursor"))

    if total is not None:
        count = int(total)
        if count == 0 and keywords_sent:
            return {"audience_size": 0, "audience_basis": "total", "too_small": None, "floor": floor}
        return {"audience_size": count, "audience_basis": "total", "too_small": count < floor, "floor": floor}

    if has_cursor or n >= 10:
        return {"audience_size": None, "audience_basis": "at_least", "too_small": False, "floor": floor}

    # Whole audience is on the first page and < 10
    if n == 0 and keywords_sent:
        return {"audience_size": 0, "audience_basis": "whole_page", "too_small": None, "floor": floor}
    return {"audience_size": n, "audience_basis": "whole_page", "too_small": n < floor, "floor": floor}


def _audience_size_line(size: dict[str, Any]) -> str:
    n, basis, too_small, floor = size.get("audience_size"), size.get("audience_basis"), size.get("too_small"), size.get("floor", 500)
    noun = "person" if n == 1 else "people"
    if too_small is True:
        return f"First audience group: {n} {noun} on LinkedIn — TOO SMALL (minimum is {floor}; broaden titles, industries, or locations, or hold)."
    if basis == "at_least":
        return "First audience group: at least 1 full page on LinkedIn (exact total not returned)."
    if n is not None:
        return f"First audience group: {n} {noun} on LinkedIn (meets the {floor} minimum)."
    return ""


def _norm_set(val: Any) -> set[str]:
    if isinstance(val, str):
        from .job_titles import split_list_text
        val = split_list_text(val)
    return {str(v).strip().lower() for v in (val or []) if str(v or "").strip()}


def _is_broadening(record: dict[str, Any], patch: dict[str, Any]) -> bool:
    """True when the patch only adds to include lists and does not add to exclude lists (api #7218 / #7644)."""
    try:
        data = json.loads(record.get("icp_json") or "{}")
    except Exception:
        data = {}
    icps = data.get("icps") or []
    current_p1 = icps[0] if icps and isinstance(icps[0], dict) else {}

    # Check exclusions first: any new exclusion is narrowing.
    for key in ("titles_exclude", "locations_exclude", "industries_exclude"):
        if key in patch:
            field, _side = _PATCH_MAP[key]
            new_vals = _norm_set(patch[key])
            old_vals = _norm_set((current_p1.get(field) or {}).get("exclude"))
            if new_vals - old_vals:
                return False

    # Check inclusions: must not drop any and must add at least one.
    has_added = False
    for key in ("titles_include", "locations_include", "industries_include"):
        if key in patch:
            field, _side = _PATCH_MAP[key]
            new_vals = _norm_set(patch[key])
            old_vals = _norm_set((current_p1.get(field) or {}).get("include"))
            if old_vals - new_vals:
                return False
            if new_vals - old_vals:
                has_added = True

    return has_added


PreviewFn = Callable[[], str | Awaitable[str]]
EnrichFn = Callable[[IcpResult], Any]

_PATCH_MAP = {
    "titles_include": ("job_titles", "include"),
    "titles_exclude": ("job_titles", "exclude"),
    "locations_include": ("locations", "include"),
    "locations_exclude": ("locations", "exclude"),
    "industries_include": ("industries", "include"),
    "industries_exclude": ("industries", "exclude"),
}


@dataclass
class IcpResearchOutcome:
    decision: str
    reason: str = ""
    applied: bool = False
    summary: str = ""
    result: IcpResult | None = None
    hold_kind: str = ""


def icp_research_mode(config: dict[str, Any] | None) -> Literal["off", "observe", "act"]:
    """Settings / config → off | observe | act. Unset defaults to act."""
    cfg = config or {}
    raw_mode = cfg.get("icp_research_mode")
    if isinstance(raw_mode, str) and raw_mode.strip():
        text = raw_mode.strip().lower()
        if text in {"off", "observe", "act"}:
            return text  # type: ignore[return-value]
        if text in {"on", "true", "yes", "1"}:
            return "act"
        if text in {"false", "no", "0"}:
            return "off"
    if "enable_icp_research_agent" in cfg and cfg.get("enable_icp_research_agent") not in (None, ""):
        return "act" if flag_enabled(cfg, "enable_icp_research_agent", default=False) else "off"
    return "act"


#: Fields whose LinkedIn names carry commas ("London, England, United Kingdom"): a comma-joined
#: string cannot say where one value ends (api #6507, the hosted twin in heylead-api icp_research).
_COMMA_NAMED_FIELDS = frozenset({"locations", "industries"})


def _rejoin(pieces: list[str], known: list[str]) -> list[str] | None:
    """Pieces of a comma-split string joined back into values the list already holds; None when one cannot be."""
    canon = {v.casefold(): v for v in known}
    out: list[str] = []
    i = 0
    while i < len(pieces):
        for j in range(len(pieces), i, -1):
            hit = canon.get(", ".join(pieces[i:j]).casefold())
            if hit is not None:
                out.append(hit)
                i = j
                break
        else:
            return None
    return out


def patch_lists(patch: dict[str, Any], data: dict[str, Any] | None = None) -> dict[str, list[str]]:
    """Each changed field of a revise patch as the whole values it sets (api #6507).

    A JSON list is taken as given. A plain string is split on commas; for locations and industries the
    pieces must join back into values the field already holds, else the field is left unchanged.
    """
    from .job_titles import clean_titles

    icps = (data or {}).get("icps") or []
    persona = icps[0] if icps and isinstance(icps[0], dict) else {}
    out: dict[str, list[str]] = {}
    for key, (field, _side) in _PATCH_MAP.items():
        raw = (patch or {}).get(key)
        values: list[str] | None
        if isinstance(raw, list):
            values = [str(v).strip() for v in raw if str(v or "").strip()]
        else:
            text = str(raw or "").strip()
            if not text:
                continue
            loaded: Any = None
            if text.startswith("["):
                try:
                    loaded = json.loads(text)
                except ValueError:
                    loaded = None
            if isinstance(loaded, list):
                values = [str(v).strip() for v in loaded if str(v or "").strip()]
            else:
                from .job_titles import split_list_text
                values = split_list_text(text)
                if field in _COMMA_NAMED_FIELDS and len(values) > 1:
                    bucket = persona.get(field) if isinstance(persona.get(field), dict) else {}
                    known = [str(v) for v in (bucket.get("include") or []) + (bucket.get("exclude") or [])]
                    values = _rejoin(values, known)
        if field == "job_titles":
            values = clean_titles(values)
        seen: set[str] = set()
        kept = [v for v in values or [] if not (v.casefold() in seen or seen.add(v.casefold()))]
        if kept:
            out[key] = kept
    return out


def apply_persona_patch(data: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Apply a revise patch's lists to persona 1. Empty values leave the field (``patch_lists``)."""
    out = copy.deepcopy(data)
    icps = out.get("icps") or []
    if not icps or not isinstance(icps[0], dict):
        return out
    persona = icps[0]
    changed = False
    for key, values in patch_lists(patch, data).items():
        field, side = _PATCH_MAP[key]
        bucket = persona.get(field)
        if not isinstance(bucket, dict):
            bucket = {"include": [], "exclude": []}
            persona[field] = bucket
        bucket[side] = values
        changed = True
    if changed:
        persona["linkedin_enriched_params"] = None
    return out


def _workspace_changed_result() -> IcpResearchOutcome:
    return IcpResearchOutcome(decision="keep", reason="workspace changed")


async def maybe_run_icp_research(
    icp_id: str,
    target_description: str = "",
    goal: str = "sell",
    *,
    config: dict[str, Any] | None = None,
    call_llm_fn: Any = None,
    preview_fn: PreviewFn | None = None,
    enrich_fn: EnrichFn | None = None,
) -> IcpResearchOutcome:
    """Run the short loop against a saved ICP. Failure → keep, never raise to generate_icp."""
    try:
        cfg = config if config is not None else await _load_config()
        mode = icp_research_mode(cfg)
        if mode == "off":
            return IcpResearchOutcome(decision="keep", reason="agent off")

        record = await run_db(get_icp, icp_id)
        if not record:
            return IcpResearchOutcome(decision="keep", reason="icp missing", summary="keep — ICP not found")

        data = _icp_data(record)
        # heylead-api #7218: goal and target from the saved ICP when the caller did not pass them.
        if not target_description:
            target_description = str(data.get("summary") or "")
        if goal == "sell":
            goal = str(data.get("campaign_goal") or "sell")
        context = build_icp_research_context(
            target_description=target_description or record.get("target_desc") or "",
            icp_name=record.get("name") or "",
            data=data,
        )
        run: dict[str, Any] = {}
        tools = _build_tools(icp_id, record, preview_fn, run, goal=goal)
        tools.update(async_commons_tools(agent="icp_research", campaign_id=""))
        budget = AgentBudget(
            max_steps=ICP_RESEARCH_MAX_STEPS,
            max_tokens=ICP_RESEARCH_MAX_TOKENS,
            timeout_seconds=float(ICP_RESEARCH_TIMEOUT_SECONDS),
            result_chars=ICP_RESEARCH_RESULT_CHARS,
        )
        if bound_active_org_changed():
            return _workspace_changed_result()
        result = await run_agent_loop(
            system=ICP_RESEARCH_SYSTEM,
            context=context,
            tools=tools,
            schema=ICP_AGENT_STEP,
            budget=budget,
            call_llm_fn=call_llm_fn,
            valid_decisions=ICP_RESEARCH_VALID_DECISIONS,
        )
        if bound_active_org_changed():
            return _workspace_changed_result()
        if result.failure:
            # Not a keep (heylead-api#3390): the ICP stays, nothing is scored, no sibling is woken.
            await model_failure.loop_failed(actor="icp_research", failure=result.failure, detail=result.error)
            return IcpResearchOutcome(decision=model_failure.NOT_FINISHED, reason=LOOP_FAILED_REASON,
                                      summary="not finished — ICP unchanged")
        if run.get("search_did_not_run"):
            # The people search raised, so whatever the model answered is not a judgement of
            # the target (heylead-api#6039): no hold, nothing applied, no sibling woken. The
            # target is checked again the next time it is generated or saved.
            await run_db(
                log_action, "icp_research_decision",
                result=model_failure.NOT_FINISHED,
                details={
                    "icp_id": icp_id,
                    "decision": model_failure.NOT_FINISHED,
                    "mode": mode,
                    "preview": "unfinished",
                    "reason": PREVIEW_DID_NOT_RUN,
                },
            )
            return IcpResearchOutcome(decision=model_failure.NOT_FINISHED, reason=PREVIEW_DID_NOT_RUN,
                                      summary="not finished — the people search did not run; ICP unchanged")
        # Before anything reads the decision (heylead-api#7290): titles another persona already carries.
        result, persona_info = drop_other_persona_titles(data, result)
        outcome = await _apply_decision(
            icp_id, result, mode=mode, enrich_fn=enrich_fn, run=run, goal=goal,
            persona_info=persona_info,
        )
        if bound_active_org_changed():
            return outcome
        await after_sibling_loop(
            agent="icp_research",
            campaign_id="",
            decision=outcome.decision,
            reason=outcome.reason,
            config=cfg,
            **({"workspace_changed": bound_active_org_changed} if active_org_is_bound() else {}),
        )
        return outcome
    except Exception as e:
        if bound_active_org_changed():
            return _workspace_changed_result()
        logger.warning("ICP research agent failed: %s", e)
        await model_failure.loop_failed(actor="icp_research", failure=model_failure.EXCEPTION, detail=str(e))
        return IcpResearchOutcome(
            decision=model_failure.NOT_FINISHED,
            reason=LOOP_FAILED_REASON,
            summary="not finished — ICP unchanged",
        )


async def _load_config() -> dict[str, Any]:
    return {
        "icp_research_mode": await run_db(get_setting, "icp_research_mode", "") or "",
        "enable_icp_research_agent": await run_db(get_setting, "enable_icp_research_agent", "") or "",
    }


#: The reason of a run whose preview search raised (heylead-api#6039).
PREVIEW_DID_NOT_RUN = "The people search did not run, so the target was not checked."


def _build_tools(
    icp_id: str,
    record: dict[str, Any],
    preview_fn: PreviewFn | None,
    run: dict[str, Any] | None = None,
    goal: str = "sell",
) -> dict[str, Callable[..., Any]]:
    """The run's tools. ``run`` is told when the preview's search raised (``search_did_not_run``)."""
    used = {"preview": False}

    async def read_icp() -> str:
        return _format_saved_icp(record)

    async def read_filters() -> str:
        return _format_filters(record)

    async def preview_search() -> str:
        if used["preview"]:
            return "preview_search already used this run"
        used["preview"] = True
        if preview_fn is not None:
            raw = preview_fn()
            if inspect.isawaitable(raw):
                raw = await raw
            return str(raw)
        return await _default_preview(icp_id, run=run, goal=goal)

    return {
        "read_icp": read_icp,
        "read_filters": read_filters,
        "preview_search": preview_search,
    }


def _icp_data(record: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(record.get("icp_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _format_saved_icp(record: dict[str, Any]) -> str:
    """Every persona's titles first (heylead-api#7290), then the target and name, then as much JSON as fits.

    The loop cuts a tool result at ICP_RESEARCH_RESULT_CHARS; the JSON is cut (saying so) to what is left, so that
    cut never falls and the Personas line is never the part dropped.
    """
    target = record.get("target_desc") or ""
    head = f"{personas_line(_icp_data(record))}\ntarget: {target}\nname: {record.get('name') or ''}\nicp: "
    blob = record.get("icp_json") or ""
    if not blob:
        return head + "(none)"
    from .result_cut import cut

    # Cut through result_cut, so a cut JSON says so (heylead-api #1630).
    return head + cut(blob, max(ICP_RESEARCH_RESULT_CHARS - len(head), 0))


def _format_filters(record: dict[str, Any]) -> str:
    from ..services.icp_search import SALES_NAV_ONLY_FILTERS, build_segment_query
    from ..tools.create_campaign import _icp_result_to_legacy

    try:
        result = icp_result_from_dict(json.loads(record.get("icp_json") or "{}"))
    except Exception as e:
        return f"filters unreadable: {e}"
    if not result.icps:
        return "no personas"
    persona = result.icps[0]
    target = record.get("target_desc") or result.summary or ""
    legacy = _icp_result_to_legacy(result, target)
    segments = legacy.get("segments") or []
    segment = segments[0] if segments else {}
    keywords, filters = build_segment_query(segment, use_sales_nav=True)
    classic_kw, classic_filters = build_segment_query(segment, use_sales_nav=False)
    dropped = [name for name in SALES_NAV_ONLY_FILTERS if name in filters and name not in classic_filters]
    titles = persona.job_titles
    locations = persona.locations
    industries = persona.industries
    unsent: list[str] = []
    if industries.include and "industry_codes" not in filters:
        unsent.append("no industry filter (industries only become search keywords when persona 1 has no keywords)")
    if titles.exclude or locations.exclude or industries.exclude:
        unsent.append("exclusions only steer the send check")

    parts = [
        f"titles include: {', '.join(titles.include or [])}",
        f"titles exclude: {', '.join(titles.exclude or [])}",
        f"locations include: {', '.join(locations.include or [])}",
        f"locations exclude: {', '.join(locations.exclude or [])}",
        f"industries include: {', '.join(industries.include or [])}",
        f"industries exclude: {', '.join(industries.exclude or [])}",
        f"keywords: {keywords or classic_kw or '(none)'}",
        f"classic drops: {', '.join(dropped) or '(none)'}",
    ]
    if unsent:
        parts.append(f"not sent to LinkedIn search: {'; '.join(unsent)}")
    return "\n".join(parts)


async def _default_preview(icp_id: str, *, run: dict[str, Any] | None = None, goal: str = "sell") -> str:
    """One page of persona-1 matches. Never creates campaign/contact/outreach rows.

    A search that raised (no client, or LinkedIn refused or timed out) marks ``run``: the
    run then judges nothing (heylead-api#6039). A target with nothing to search, or no
    account, is still the model's to judge from the filters."""
    from ..linkedin import UnipileError, get_account_id, get_linkedin_client
    from ..services.icp_search import build_segment_query, page_size, resolve_icp_record
    from ..tools.create_campaign import _icp_result_to_legacy

    record = await run_db(resolve_icp_record, icp_id)
    if not record:
        if run is not None:
            run["record"] = {"status": "not_found"}
        return "preview failed: ICP not found"
    try:
        result = icp_result_from_dict(json.loads(record["icp_json"]))
    except Exception as e:
        if run is not None:
            run["record"] = {"status": "unreadable"}
        return f"preview failed: {e}"
    if not result.icps:
        if run is not None:
            run["record"] = {"status": "no_personas"}
        return "preview failed: no personas"
    target = record.get("target_desc") or result.summary or ""
    legacy = _icp_result_to_legacy(result, target)
    segments = legacy.get("segments") or []
    if not segments:
        if run is not None:
            run["record"] = {"status": "no_segment"}
        return "preview failed: no search segment"
    account_id = await run_db(get_account_id)
    if not account_id:
        if run is not None:
            run["record"] = {"status": "no_seat"}
        return "preview failed: no LinkedIn account"
    try:
        client = get_linkedin_client()
    except UnipileError as e:
        if run is not None:
            run["search_did_not_run"] = True
            run["record"] = {"status": "client_failed"}
        return f"preview failed: {e}"

    search_acct_id = account_id
    use_sales_nav = False
    try:
        from ..services.search_account_resolver import resolve_search_account
        search_acct_id, use_sales_nav = await resolve_search_account(
            client=client, sending_account_id=account_id,
        )
    except Exception as e:
        logger.debug("ICP research search-account resolve failed: %s", e)

    if bound_active_org_changed():
        await client.close()
        return "preview skipped: workspace changed"
    keywords, filters = build_segment_query(segments[0], use_sales_nav)
    if not keywords and not filters:
        if run is not None:
            run["record"] = {"status": "nothing_to_search"}
        return "preview failed: empty query"
    override = search_acct_id if search_acct_id != account_id else None
    try:
        profiles_list, next_cursor = await client.search_people(
            account_id=search_acct_id,
            keywords=keywords,
            count=page_size(use_sales_nav),
            use_sales_navigator=use_sales_nav,
            search_account_id=override,
            raise_on_error=True,
            **filters,
        )
        profiles = list(profiles_list)
        if run is not None:
            run["client"] = client
            run["profiles_count"] = len(profiles)
            run["keywords"] = keywords
            raw_meta = {
                "items": profiles,
                "paging": getattr(client, "last_search_paging", {}),
                "cursor": next_cursor,
            }
            # Support test injection of total_count on the raw dict
            if getattr(client, "last_total_count", None) is not None:
                raw_meta["total_count"] = client.last_total_count

            keywords_sent = bool(str(keywords or "").strip())
            size = audience_size(raw_meta, goal=goal, keywords_sent=keywords_sent)
            run["record"] = {
                "status": "ok",
                "results": len(profiles),
                "people": size.get("audience_size"),
                "audience_basis": size.get("audience_basis"),
                "audience_people": size.get("audience_size"),
                "too_small": size.get("too_small"),
                "threshold": size.get("floor"),
            }
            size_line = _audience_size_line(size)
    except Exception as e:
        if run is not None:
            run["search_did_not_run"] = True
            run["record"] = {"status": "search_failed"}
        return f"preview failed: {e}"

    lines = []
    for i, profile in enumerate(profiles[:ICP_RESEARCH_PREVIEW_LIMIT], 1):
        name = profile.get("name") or "Unknown"
        title = profile.get("title") or profile.get("headline") or ""
        company = profile.get("company") or ""
        if company and title:
            lines.append(f"{i}. {name} — {title} at {company}")
        elif title:
            lines.append(f"{i}. {name} — {title}")
        else:
            lines.append(f"{i}. {name}")

    output = "\n".join(lines) if lines else "0 profiles matched persona 1 filters."
    if run is not None and "size_line" in locals():
        output = f"{size_line}\n{output}"
    return output


async def _apply_decision(
    icp_id: str,
    result: AgentResult,
    *,
    mode: str,
    enrich_fn: EnrichFn | None,
    run: dict[str, Any] | None = None,
    goal: str = "sell",
    persona_info: dict[str, Any] | None = None,
) -> IcpResearchOutcome:
    decision = result.decision if result.decision in {"keep", "revise", "hold"} else "keep"
    reason = result.reason or ("research could not decide" if result.decision == "none" else "")
    model_decision = decision

    # heylead-api #7218 / #7644: size guard
    hold_kind = ""
    preview = (run or {}).get("record")
    too_small = bool(preview and preview.get("too_small") is True)
    if too_small and mode == "act":
        narrowing = decision == "revise" and not _is_broadening(await run_db(get_icp, icp_id), result.extras)
        if decision == "keep" or narrowing:
            decision = "hold"
            hold_kind = "too_small"
            floor = preview.get("threshold") or (SELL_AUDIENCE_FLOOR if _normalize_goal(goal) == "sell" else OTHER_AUDIENCE_FLOOR)
            size_n = preview.get("audience_people")
            goal_label = _normalize_goal(goal)
            noun = "person" if size_n == 1 else "people"

            if isinstance(size_n, int):
                found = "the search found nobody" if size_n == 0 else f"{size_n:,} {noun} in all"
                # Deterministic copy from plan.md Step 5
                reason = f"This first audience group is too small ({found} on LinkedIn; minimum is {floor} for a {goal_label} campaign). Broaden the titles, industries, or locations before launching, or confirm you want to run on this small group."
            else:
                reason = f"This first audience group is below the {floor}-person minimum for a {goal_label} campaign. Broaden the titles, industries, or locations before launching."

            if narrowing:
                # not_broadening was used in previous versions but review says always set too_small
                # and just update the reason.
                reason = f"The audience is too small, and the proposed change narrows it further. {reason}"

    for step in result.steps:
        if bound_active_org_changed():
            return _workspace_changed_result()
        await run_db(
            log_action, "icp_research_step",
            result=str(step.get("action") or ""),
            details=step,
        )
    if bound_active_org_changed():
        return _workspace_changed_result()
    await run_db(
        log_action, "icp_research_decision",
        result=decision,
        details={
            # Keyed by ICP so the hold can be found again (heylead-api#5380).
            "icp_id": icp_id,
            "decision": decision,
            "reason": reason,
            "mode": mode,
            "exhausted": result.exhausted,
            "patch": result.extras,
            "model_decision": model_decision,
            "hold_kind": hold_kind,
            "preview": preview,
            # What the model asked beside what is applied, and every persona's titles (heylead-api#7290).
            **(persona_info or {}),
        },
    )

    if bound_active_org_changed():
        return _workspace_changed_result()
    applied = False
    updated: IcpResult | None = None
    if decision == "revise" and mode == "act":
        updated = await _persist_revise(icp_id, result.extras, enrich_fn)
        applied = True
        summary = f"revised — {reason}" if reason else "revised"
    elif decision == "revise":
        summary = f"revise recommended (observe) — {reason}" if reason else "revise recommended (observe)"
    elif decision == "hold":
        # A hold is a record launch, resume and refill read, not a summary
        # line (heylead-api#5380): until the owner answers, nothing starts.
        from .icp_hold import held_reply_summary, record_icp_hold

        await record_icp_hold(
            icp_id, reason=reason, mode=mode,
            **({"workspace_changed": bound_active_org_changed} if active_org_is_bound() else {}),
            **({"kind": hold_kind} if hold_kind else {}),
        )
        if bound_active_org_changed():
            return _workspace_changed_result()
        if mode == "act":
            summary = held_reply_summary(reason)
        else:
            summary = f"hold — {reason}" if reason else "hold"
    else:
        summary = f"keep — {reason}" if reason else "keep"

    return IcpResearchOutcome(
        decision=decision,
        reason=reason,
        applied=applied,
        summary=summary,
        result=updated,
        hold_kind=hold_kind,
    )


async def _persist_revise(
    icp_id: str,
    extras: dict[str, str],
    enrich_fn: EnrichFn | None,
) -> IcpResult:
    record = await run_db(get_icp, icp_id)
    if not record:
        raise ValueError("ICP not found")
    data = json.loads(record.get("icp_json") or "{}")
    patched = apply_persona_patch(data, extras)
    result = icp_result_from_dict(patched)
    if enrich_fn is not None:
        maybe = enrich_fn(result)
        if inspect.isawaitable(maybe):
            await maybe
    else:
        try:
            from ..ai.icp_generator_v2 import _enrich_result
            await _enrich_result(result)
        except Exception as e:
            logger.debug("ICP research enrich failed: %s", e)
    def save_revision_in_workspace():
        if bound_active_org_changed():
            raise ValueError("The selected workspace changed during ICP research")
        return update_icp(icp_id, icp_json=icp_result_to_json(result))

    await run_db(save_revision_in_workspace)
    return result
