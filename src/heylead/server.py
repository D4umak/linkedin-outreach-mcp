"""HeyLead MCP Server — the heart of the product.

Registers all MCP tools and runs via stdio or streamable-http transport.

Install (local stdio):
    uv tool install heylead

Usage (Claude Code):
    claude mcp add heylead -- heylead

Usage (Cursor): add an MCP server with command `heylead`.

Remote alternative (hosted endpoint, nothing runs locally):
    claude mcp add --transport http heylead https://heylead.dev/mcp
"""

from __future__ import annotations

import anyio
import asyncio
import logging
import signal
import sys
import os
import select
from typing import Optional, AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import ToolAnnotations

import os as _os

from . import __version__, background, config, facts, tool_profiles, tool_telemetry
from .logging_setup import setup_logging
from .ops_log import run_traced


def _err_text(exc: BaseException) -> str:
    return str(exc).strip() or type(exc).__name__


# ──────────────────────────────────────────────
# Changelog (exposed via heylead://changelog resource)
# ──────────────────────────────────────────────

_CHANGELOG = """\
# HeyLead Changelog

## v0.10.567 (2026-12-24)
- Fix: remove shadowed imports and duplicate config write (#10286)
- Fix: address review findings for invite_note_template in client
- New: implement invite_note_template in heylead client
- Fix: restore full_name default, keep render_invite_note_template, and align template limit test
- how to run the Olnevi UX review kit, its limits and where the evidence stays (api #10298)
- New: the Olnevi page probe reads a hint's own opacity and leaves out what is not on the screen (api #10298)
- Fix: remove stale test exemption and add missing invite template test
- Fix: restore tool-reference parity and fix test fallout
- New: the Olnevi walker waits for a setup button, retakes a spoiled screen, and can plant faults (api #10298)
- New: Olnevi UX review kit, language, readability and wording scripts (api #10298)
- New: the Olnevi walker passes the setup screens itself (api #10298)
- New: Olnevi UX review kit, walker and safe press (api #10298)
- Fix: restore DEFAULT_GREETING fallback in first_name
- New: implement invite_note_template campaign setting

## v0.10.566 (2026-12-23)
- Fix: wire Sales Navigator search URL in run_create_campaign and add tests
- Revert "fix: address reviewer requirements for rule skipping in copywriter render"
- Fix: address reviewer requirements for rule skipping in copywriter render
- Fix: keep Sales Nav search helpers in dead code audit
- New: support Sales Navigator search URLs in MCP tools

## v0.10.565 (2026-12-23)
- The daily gateway check trusts the pilot space's own certificate by its fingerprint (api #10051)
- Fix: update first_name test expectations for all-caps normalization (#10230)
- Fix: run company word block before parenthetical stripping (#10230)
- New: port 12-step name extraction and opening primitives (#10230)

## v0.10.564 (2026-12-23)
- trigger CI: refresh OID for PR gate re-check
- New: support search_url in people search
- The gateway check reads only the VM's own markers, on both issues (api #10051 AC14)
- The gateway check tells a missed day later, once, and a live space that lost its set-up (api #10051 AC14)
- Judge the pilot space's day after its last allowed try (api #10051 AC14)
- Fix: keep the required steps when the Olnevi package lane's passed list is cut to 20

## v0.10.563 (2026-12-22)
- Fix: hand the Olnevi package unit its script, folder and home view as a plain runner has them
- update tool-reference.json for multi-chat inbox read
- Pin the Olnevi dependency archive for bb #194's lock c9d6ca58 (api #9041)
- Fix: the sweep skips a case issue that carries devflow (D4umak/heylead-api#10120)
- Fix: update tests for target_key and multi-chat inbox read
- Fix: stop false-positive friction on sequential triage
- Fix: stop false-positive friction on sequential triage
- Fix: give the Olnevi probe Electron its ICU data and V8 snapshots
- Fix: verify installed Electron in Olnevi package checks

## v0.10.562 (2026-12-21)
- Fix: restore offline Git and Company inputs for Olnevi checks
- Fix: Only append next-step guidance on non-empty search results (#10100)
- Align Step 5 runtime with current Olnevi host
- Align Step 5 Olnevi inputs with the current host lock
- Add the Olnevi Linux dependency archive for lock 6c99de4b (#9757)
- Fix: Add next-step guidance to search results (#10100)
- Pin Olnevi inputs for Step 5 Desk revision

## v0.10.561 (2026-12-21)
- Fix: slices._rows strips reboot NUL padding too (api #9790, qa-8-o1)
- Fix: hands-off proof reads the trailing week and NUL-padded idle lines (api #9790)
- New: Publish all three Free outreach limits in plugin listings (#10083)
- Pin Desk 81136f02 inputs for Olnevi S2 checks (api #9547)
- Pin the Olnevi Linux dependency archive for bb #163 lock c113d4c7
- New: proofs-only env file for the gateway status token (#10051)
- New: daily judge of the pilot space's gateway status (#10051 AC14)

## v0.10.560 (2026-12-19)
- Fix heylead#7805: Refine sentiment classification and clean up dead code
- Fix #7805: Mirrored review fixes for reply stop and sentiment matching
- Fix heylead#7805: Mirrored context-aware reply stop and decline matching
- Fix heylead#7805: Mirrored context-aware reply stop and decline matching

## v0.10.559 (2026-12-19)
- Fix #8745: Remove obsolete BackendClient profile proxies and Vulture exceptions
- Fix: parity for manual recovery logic (#9906)
- Fix: lockstep standing reader recovery for manual recovery (#9906)
- Fix: clear standing failed checks on manual proof + metric met (#9906)
- Fix: parity for manual recovery logic (#9906)
- update PR body for 9906
- Fix: mirror manual recovery logic in briefing readers (#9906)
- Fix: a detached copy finishes only on a PR it built; tighter keep tests (api #10013)
- New: prune finished codex and Developer copies (api #10013)

## v0.10.558 (2026-12-18)
- New: forward outreach_id and support manual booking #7676
- heylead-dev is provisioned with 500GB, as resized on 18 Dec (api #9720)
- The process test runs everywhere the suite runs: Linux (api #9720)
- Incident note and test string fix (api #9720)
- heylead-dev prunes idle task copies hourly and checks free space before each run (api #9720)
- New: orphan check lists merged slices whose next step nobody owns (api #9967)
- Fix: a hand hold (queue:held) survives a re-added merge-ready (api #9592)
- olnevi reporter: Electron, Bun and zip as pinned inputs for the ci-checks lane (api #9757)
- Fix: orphan check reads every reviewed outcome, not only decided ones (api #9957)
- New: list decided outcomes with no next owner (api #9957)
- The spent mark checks its number is a pull request before it writes (api #9909, api #4484)
- Read every page of the compare for the own-diff id (api #9909)
- A paid-run yes covers one run on a bb PR while its own diff is unchanged (api #9909)
- audit of HeyLead naming in Olnevi and the three naming rules (api #9832)
- Fix: stub ensure_proxy in the 8998 driver so it never waits for a real proxy (#9815)
- Fix: wake again on a second activation or park of one head (#9797)
- Fix: decode gcloud stdout with replace and keep receipts on log errors (#9783)
- Fix: read the Outcome: line through outcome_ref (api #9745)
- Fix: retain the reviewed Olnevi release archive while bb #71 is queued (api #9724)
- Fix: the re-read names its own id, is posted once, and counts chained suffixes (#9663)
- Fix: a runner line without a command no longer raises and passes (#9683)
- Fix: each session gets its own trace file (#9653)
- Fix: a closing keyword on a missing issue names the reference, not an outage (#9693)
- Fix: classify a PR by its branch diff before body mentions (api #9607)
- Fix: an unreadable reading is re-read by code or goes to engineering, never Denys (#9663)
- Fix: VM test Postgres for api suites, keep its shared memory (#9597)
- Fix: one judgment for readable k/n and guardrail-first readings (#9664)
- Fix: ci-checks lane keeps each failed task's output (api #9649)
- Fix: a VM-runner push is checked in the runner's repo, split outside quotes (#9683)
- incident note for unserved-base PRs (api #9680, #9696)
- Fix: count only PRs into the queue's one base (api #9696)
- Fix: say when a PR targets a base the queue does not serve; stall counts only base_of (api #9680, #9696)
- distinguish Olnevi on macOS and iOS from the HeyLead outreach plugin (api #9700)
- Keep the release archive verifiable when the shared cache root moves ahead
- Include the Studio lock after the process map ahead of it in the queue
- Select reviewed Olnevi dependency archives by lock so stacked heads keep working (api #9691)
- Pin the Linux dependency archive for Studio CSV and SMTP (api #9691)
- Fix: a bb reporter mark a hard kill left behind no longer holds the slot (api #9621)
- Fix: a twin pair in flight keeps both mains green (api #9633)
- New: case-pm block spec and impact_contract write offer the T0 timing keys (api #9620)
- Fix: record-t0 re-posts the contract and moves pending readings to T0 + 7/14 (api #9619)
- Fix: the runner survives a reinstall mid-run (api #9617)
- Fix: readers keep only the first-rows stage; parity test without noqa (api #9441)
- Fix: ship only the first-rows stage; drop the prod-proof lock (#9441)
- Fix: retire a proven repeat check; first-rows is stage 0 in the readers (api #9441)
- Fix: each bb turn gets the whole bound, waiting PRs take turns, the shepherd wakes again (api #9592)
- Fix: a T0-gated reading's prompt counts from the floor, not the merge (api #9596)
- Fix: a heylead-bb PR waiting on a paid-run yes yields the slot (api #9592)
- Fix: keep T0 keys in the impact contract and read no metric before T0 (api #9596)
- Fix: every project hook runs the session's own copy through one launcher (api #9598)
- Fix: proof_queue reads heylead_ro's whole grant list, ro_tables.d included (api #9129)
- Night fixer: finish the fix
- Fix: the hand-off hook runs the session's own copy, not the stale main checkout's (api #8513)
- olnevi inputs: re-pin Desk inputs to abb36872 for the release candidate (api #9119)
- Fix: the VM worktree moves to the Mac's commit on every run (api #9560)

## v0.10.557 (2026-12-14)
- Fix: a connections-only campaign reads only the owner's connections (api #9456)
- Fix: prod_read brings its own psycopg2 through uv (api #9460)

## v0.10.556 (2026-12-14)
- consolidate tests and trim comments under the queue's size cap (api #8576)
- Fix: message press link line names the owner's passkey (api #8576)
- switch press review round (api #8576)
- Fix: press words before token catches, launched/resumed-but-waits line, held flagged rows reported (api #8576 review)
- Fix: a press is not a token error; pushes skip rolled-back values; off is never held (api #8576 review)
- Fix: gate with no clock, per-workspace holds, rollback marks, W6 labels (api #8576 review)
- Fix: copy pass on the link, held and label lines (api #8576)
- switch press refusal in the client (api #8576)
- Fix: launch, resume, always-on and enable_* roll back on a press refusal; status shows held switches (api #8576)
- Fix: a press 403 is held, never an expired token or a retry (api #8576)
- New: read, word and hold a switch press refusal (api #8576)
- Fix: a not-yet never borrows another check's Slice-1 table (api #9294 qa-1-o1)
- Fix: the briefing counts a Slice-1 not-yet as a recovery (api #9294)
- Fix: close gate reads proof runs as the sweep does (api #9152)
- Fix: chained retry suffix stripping and stage-recovery (api #9152)
- New: proof_queue --repeat weekly (api #9105)
- Fix: ci-checks lane names the two steps a worker cannot run; read every turbo failed task (api #9364)
- Fix: PRs listed from /pulls are recorded as PRs, so bb's wake can comment without Issues read (api #8971)
- New: the pnpm 12 wrapper turns off its install-before-run on the offline worker (api #9278)
- heylead-bb's one paid run, the tip's inherited run and the bb wake (api #8971)
- New: a heylead-bb PR is labelled first and paid for once, on the run-owed wake (api #8971)
- New: wake chats on heylead-bb PRs and ask for the one paid run once the queue made it active at 0 behind (api #8971)
- New: heylead-bb waits for its one paid run with no deadline; the tip inherits its same-tree parent's run (api #8971)
- New: one helper says which pnpm tools.tar carries; 12.26.0 runs its native binary (api #9278)
- Fix: check the reporter's gcloud sign-in before a worker; name the delete command (api #9334)
- New: 5200-parks-bounded reads GitHub and the night records on its own (api #5200)
- state only the measured ci-checks timings (api #9219)
- proofs: a not-yet run's re-check is read from the issue, not its text (api #9170)
- New: ci-checks lane flow tests, column-0 markers, stopped-run title, timing doc (api #9219)
- name the third lane in the reporter's docstring (api #9219)
- New: the Olnevi reporter runs the fork's ci-checks.sh as a third lane (api #9219)
- New: Olnevi check names each failed test and its failure message (api #9169)
- Refresh Desk inputs for the Olnevi 0.50.6 candidate (desk 7fe3e66)
- Fix: block a push git would send to main; pre-push backstop (api #8188)
- Fix: the park notice checks its issue's kind before writing (api #6938, api #4484)
- Keep the replaced inputs, one --install flag, report a bare tip first (api #9066 review)
- One command rebuilds Olnevi Desk inputs after a pin bump; pr_wait names owed checks (api #9066)
- Fix: stuck rows past the free-turn bound are skipped, not the tick; a park is said once per slot (api #6938)
- Fix: a seat is a session started; a verified fail stays finished after close (api #6938)
- New: include active workspaces and capacity floor in invite order reading

## v0.10.555 (2026-12-09)
- Fix: a held brand post is asked once while its request lives and is not read as a refused image (api #9045 review round 2)
- Fix: a held send reads as the cloud's words, not 'waits: <words>'; held follows and reactions are not Issues (api #9045 review round 1)
- Fix: a send the proxy holds for the owner's yes reads as a wait and is not a daemon failure (api #9045)
- incident note for the lost reporter upload (#9057)
- Fix: Olnevi reporter keeps gcloud's error and rides out an IAP outage (#9057)
- Refresh Desk inputs for Olnevi 0.50.5 candidate (desk 9996ff5)

## v0.10.554 (2026-12-08)
- New: every client caller shows the cloud's words for a held send (#8575)
- Fix: Olnevi reporter refreshes its checks token for every call (#9026)
- Pin the frozen input for the namespaced Olnevi runtime
- Fix record_phase cost snapshot refresh and WATCH_EMPTY guard
- Update judge logic for early agreement and add semgrep guard
- Harden devflow runner against zero-byte JSON phase files
- Include heylead-desk in agreement sampler and allow early agreement
- Pin the frozen Olnevi agent runtime dependencies
- Harden devflow runner against zero-byte JSON phase files
- Refresh Desk inputs for the Olnevi release tip
- Olnevi queue: no incident and no bypass alert for heylead-bb (api #8952)
- Olnevi queue: a heylead-bb token for the olnevi job alone (api #8952)
- Olnevi reporter: name the pnpm wrapper so tools.tar cannot replace it (api #8766)

## v0.10.553 (2026-12-04)
- Fix: implement gone_chats in check_replies and revert unrelated 8526 changes (#8884)
- Fix: one check's failed checkout no longer stops the tick (api #6938)
- Fix: call get_account_id via run_db on the event loop (api #8884)
- Fix: implement bounded persistent blocklist for gone chats (api #8884)
- Fix: attach trusted prose notes to checks (#8733)
- Verify claim cache calls per queued repository
- Run BB suites against the pinned Desk runtime bundle
- Integrate the dormant Olnevi queue with delivery guards
- Serialize Olnevi lanes across sealed worker inputs
- Stage pinned offline inputs for Olnevi server tests
- Add isolated Olnevi Linux verification gates
- Fix: support auto-replies-off and sentiment priority (api #8526)

## v0.10.552 (2026-12-03)
- remove unused profile proxies (#8716)

## v0.10.551 (2026-12-02)
- Fix: use typed hosted ICP candidate decisions

## v0.10.550 (2026-12-02)
- Fix: preserve hosted ICP targeting data across workspace changes
- Fix: retain hosted ICP receipts through ambiguous saves and mirror failures
- Fix: reuse the canonical hosted standalone result

## v0.10.549 (2026-12-02)
- Fix: validate hosted cards and trace both entry points
- Fix: move hosted distillation to typed campaign preview

## v0.10.548 (2026-12-02)
- Checkpoint private voice CLI and client writers for #8631

## v0.10.547 (2026-12-02)
- Fix: retain the selected persona in client prospect fit

## v0.10.546 (2026-12-02)
- Fix: cut a ready client release before reporting
- Fix: keep unreadable experiment readings from passing
- Fix: wake only opted-in dreamapp-web PRs; DreamApp's own PRs get no comments (api #8549)
- New: dreamapp-web under the merge queue and the shepherd (api #8549)
- wip(shepherd): serve dreamapp-web with its owner's token, master base, no CI; night fixer skips it (api #8549)
- wip(queue): dreamapp-web under the merge queue: master base, no CI (api #8549)
- Fix: count public_release.py's GitHub calls and run it from scripts/ (api #8396)
- New: public releases made through the API, not the public repo's Actions (api #8396)
- Revert "feat(release): public releases made through the API, not the public repo's Actions (api #8396)"
- New: public releases made through the API, not the public repo's Actions (api #8396)

## v0.10.545 (2026-11-30)
- Fix: synchronize job title cleaning logic with api (api #8358)
- New: home_reading_8339.py, the reader of api #8339's metric (slice 2)
- Fix: sanitize ICP job titles on save and sync (api #8358)
- a queue or shepherd addition is done only on a hands-off merge (api #8330)
- Fix: name a green opted-in PR left unlabelled; pr_wait exits after 3 h with no wake (api #8330)
- Fix: serve heylead-desk, guard the repo lists against the merge queue's (api #8330)

## v0.10.544 (2026-11-29)
- New: site_skin_reading.py, the only reader of #8332's metric (api #8332)
- the stamp's run number is heylead-ci's own and does not resolve (api #8336)
- Fix: desk stamp links heylead's run; docs say nothing enforces desk merges (api #8330, review of 7a07499d)
- desk queue commit pushed to main (api #8330, #8188)
- New: heylead-desk merges through the queue (api #8330)
- New: a chat send the cloud holds reads as waiting for a yes (heylead-api#8272)

## v0.10.543 (2026-11-29)
- Fix: address review items for generate_send removal (#6459)
- Fix: minimal gutting of local outreach pipeline

## v0.10.542 (2026-11-29)
- Fix: address review findings for #6459 (Finding 1-5)
- Fix: stub out outreach implementation (Finding 1)
- Fix: delete obsolete test file (Finding 5)
- Fix: clear obsolete test files (Finding 5)
- Fix: complete Slice 2/3 fix pass for engage_prospect
- Fix: sync design classification and shared hooks
- Fix: disable local LinkedIn writes (Slice 2)
- Fix: sync design classification and shared hooks
- Fix: sync design classification and shared hooks
- Fix: sync design classification logic and shared hooks
- Fix: address false positives in UI design invariant
- New: heylead-ci runs the checks of heylead-desk (api #8282)
- Fix: address review findings for api #6459 (heylead #1956)
- Fix: address false positives in UI design invariant
- Fix: inline _wire and MP4 into test_create_post_publish_once.py after test_create_post_video.py was removed
- add PR body file for Slice 1
- remove unreachable local publishing and profile editing code
- Fix: mirror outcome_source_gate requirement for incident class labels
- Fix: keep redirected clock probes outside the entire checkout
- Fix: reject redirected probe roots inside source trees
- Fix: isolate clock probe sources from concurrent readers

## v0.10.541 (2026-11-28)
- Keep provider_id_repair.py unchanged from main (api #7677)
- Address review findings for post intent derivation and multi-persona ICP scoring (api #7677)
- Night fixer: finish the fix
- Expand buying signal derivation and include content in ICP evidence (api #7677)
- Fix: two release requests in one millisecond are two files (api #8192)
- wip(ci): no workflow stays on GitHub Actions: publish.yml is disabled there (api #8192)
- wip(ci): three texts said a second upload fails; it passes over what PyPI has (api #8192)
- wip(ci): a release missing from PyPI after 2 hours is said once; a low budget names the waiting tag (api #8192)
- not-yet line in the owed-proofs form (api #7015)
- wip(ci): a request file ci cannot remove never stops the poll; no alert while a re-run is scheduled (api #8192)
- wip(ci): test helper (api #8192)
- wip(ci): review fixes: repeatable upload, cut-off releases retried (api #8192)
- wip(ci): alert on a failed publish run, docs (api #8192)
- wip(ci): heylead-ci publishes a client release itself (api #8192)
- Fix: a timed-out session no longer holds the queue
- Fix: do not skip an unread check that is already next
- Fix: keep a seat for a proof that has never run

## v0.10.540 (2026-11-27)
- Fix: keep the chrome helper in the process group that gets killed (#8027)
- Fix: evict cancelled queued jobs from PriorityPool immediately (#8064)
- Fix: enrol desktop signals on the strict ICP score (#8027)
- Standardize first-name extraction across repositories
- Port audience size guard to client icp_research (api #7644)
- Fix record_icp_hold mock in ICP research tests (api #7644)
- Reconcile audience_size logic and action logging with API implementation
- Port audience size guard to client (#7644)
- Fix shepherd isolation and case discovery (api #7366)
- Fix shepherd live comment target and proven.py CASE discovery (api #7366)

## v0.10.539 (2026-11-26)
- Fix: score every segment when icps[] is a sparse shell (#8027)
- Fix: wait while a required check is still queued (#8020)
- Fix: mark the channel with a tiny icon (#7747)
- New: show a channel tag on each card (#7747)
- Fix: leave an unfinished draft alone when judging it ready (#8005)
- New: keep the merge queue moving through the day (#8005)
- New: label a Telegram card and name a Telegram refusal (#7747)
- Fix: keep a long quote from covering the message (#7747)
- Fix: close the window from the panel and name Tweak (#7747)
- Fix: keep the message when a tweak writes nothing (#7747)
- New: deterministic pre-gate condition (#7122)

## v0.10.538 (2026-11-25)
- Fix: drop unused client persona_priors after merge
- Fix: name the company in Spanish, French, German and Portuguese (#7082)
- Fix: close the extract schema and call the filter (#7082)
- Fix: persona confidence follows the brief
- Fix: write the filtered list back to the ICP; one word-list file in both repos (#7082)
- Fix: Kira stores cited brands, never buyers or dictionary words (D4umak/heylead-api#7082)

## v0.10.537 (2026-11-24)
- New: HeyLead Bar inbox with sidebar in Liquid Glass (#7747)
- Fix: floating panel presses a button on the first click and activates the app (heylead #1908)
- Fix: floating panel shows its HeyLead heading once (#7747)
- Fix: HeyLead Bar opens with Ctrl+Opt+H when the menu bar hides its icon (#7747)
- Fix: the report reply states the pace the backend keeps (api #7804)
- Fix: keep the first card in the paste's language and price

## v0.10.536 (2026-11-24)
- move the oldest case-designer line (#4315) to the archive, section back to 15
- Fix: drop unused is_callout from the client floor (#7762)
- Fix: the reply tool defers a call-out with an explicit stop to the decline path
- Fix: a prospect who calls our messages AI is held for you, not answered (#7762)
- Fix: draft orphaned slot PRs the night fixer left or that conflict; its commits are not movement (#5618)
- #6740 F1 line says what the review did write
- #6740 F1, an idea row with no action showed the editor's hint

## v0.10.535 (2026-11-24)
- Fix: a sign-in-path change gets a guardrail, a page-job check and a QA case (api #7748)
- post intent rows from a phrase anywhere in a post (heylead-api#7217)
- Fix: derive a post intent row only from the post's LLM reading (heylead-api#7217)

## v0.10.534 (2026-11-23)
- New: the pace sentence states each HeyLead plan and LinkedIn account, built at call time (heylead-api#7686)
- Fix: record the stored row's timestamp for a decided skip (heylead-api#7094)
- incident note for the reply-agent skip loop (heylead-api#7094)
- Fix: a decided reply-agent skip is remembered per message (heylead-api#7094)
- Fix: follow-up writer and polish offer only the card's ask (client mirror)

## v0.10.533 (2026-11-22)
- Fix test_format_filters_discloses_unsent_industries_and_exclusions by removing incomplete comments
- Fix: a contract baseline stays inside the 14-day window
- Fix: state the dated Free pace (#7449)
- Fix: keep flat merge_queue import and look-ahead admission order (#5686)
- Fix: print when the first invitation goes out (#7551)
- Fix: companion change for #7216
- Fix: retry a time-limit kill once before it fails the check (#5686)

## v0.10.532 (2026-11-22)
- Fix: a contract baseline stays inside the 14-day window
- Fix: state the dated Free pace (#7449)

## v0.10.531 (2026-11-20)
- New: upgrade gemini reasoning tier default to gemini-4-argon (#7441)

## v0.10.530 (2026-11-20)
- Fix: Luca keeps only the filters a brief asked for (client)

## v0.10.529 (2026-11-20)
- Fix: restore is_backend_mode in read paths and revert unrelated edits (#5553)
- Fix: fix undefined config in scheduler_status.py (#5553)
- Fix: replace is_backend_mode with unified predicates (#5553)
- Fix: fix campaign_report config access and scheduler_status imports
- Fix linting errors and shadow variables
- Fix campaign_report notice and resume message assertion
- Prevent mutation tools from executing when sign-in has lapsed (#5553)

## v0.10.528 (2026-11-20)
- Fix PR review findings for #6793: test expectation and semgrep rule parity
- Fix: update pattern in main checkout #6793 Co-Authored-By: Claude Code <noreply@anthropic.com>
- Fix: deduplicate removals and fix semgrep patterns #6793 Co-Authored-By: Claude Code <noreply@anthropic.com>
- Fix: use split_list_text in patch_lists #6793 Co-Authored-By: Claude Code <noreply@anthropic.com>
- Strip headcount fragments from ICP job titles #6793
- Strip headcount fragments from ICP job titles #6793

## v0.10.527 (2026-11-20)
- Fix: no replan on an acceptance whose leftover is only the first DM (heylead-api#7123)
- Fix: review round 1 — outreaches and follow-up days counted
- Fix: tool replies count in words, never "campaign(s)"
- case-qa lesson from #6812 UI QA F1 (ban list, not a rule)
- devflow stops ended with no next step (api #7015 PR 2)
- carry the every-message copywriter rule in heylead-copywriter (#7067)
- Fix: #6596 proof reads every SEO agent page in sitemap-pages.xml, the demo panel by its element
- devflow stops looped instead of waiting (api #7015); park helper renamed

## v0.10.526 (2026-11-19)
- self-hosted thread trigger cited ungated (api #6896)
- Fix: self-hosted replies and follow-ups get the gated thread trigger, never the cached signal (api #6896)
- New: cap the needs-you lines at 10 and check the api's routed verdicts (#6999)
- New: the morning line on after-release checks, each fail with its owner (#6999)
- wip(thread-trigger): client helper ported from api #6846, gate on the outreach's signal row (api #6896)

## v0.10.525 (2026-11-19)
- New: Pro is sold on reaching new people only; the plan limits stated once (#6596)
- Fix: the follow-up cap line never names Pro, and a semgrep rule guards the shape (#6596)

## v0.10.524 (2026-11-18)
- Fix: the owner's words for a list that is not searched match heylead-api, in four states (api #6820)
- Fix: keep reading an older ICP's top level beside its segments (api #6820)
- Fix: keyword watchlists hold topic terms, never pain-point fragments (api #6820)
- #6806: the floor test names the claims reader without reading as a queue test
- Fix: the hand-off hook reads an advisor turn as one context (#6833)
- #6806: the shepherd's run reads a merged PR's files from its own hub, once a run, and only in the three repositories
- WIP #6806: proof floor ignores docs-only and tests-only merges (saved from the stopped chat, unreviewed)

## v0.10.523 (2026-11-18)
- Fix: use non-colliding mock value in brand progress test
- Fix: the anchor report runs through heylead.background.spawn
- #6576 F1 caught-ignored, dark tile paint (now #6763)
- signals.action_taken comment names what the activator writes (#6744)
- #6702 UI QA F1, designer named the resync only for a new version
- New: weekly ChatGPT fetch reading from Cloudflare on heylead-ci (#6734)
- New: the assistant reports the free run's Pro link as shown (fire-and-forget POST)
- brand §8 says one picture family; drop stale Planned notes (heylead-api#6576 designer-4-1)
- the site rule for product tiles, in the same words in all three docs (heylead-api#6576)
- proofs: the homepage reading tests only at its two looks, on the days before each (api #6719)
- proofs: weekly reading of the homepage A/B test (api #6719)
- keep the designer section at 15 lines; index #6554 F1
- #6554 UI QA F1, designer missed the tap-target size

## v0.10.522 (2026-11-17)
- S2 promise, voice from posts and opt-in own messages (heylead-api#6554)
- keep the designer lessons at 15 lines; index the new line as no-case
- review lesson for UI QA round 1 F1
- lessons keyed to F1, oldest designer line archived, index entries
- review lessons from UI QA round 1 (F1, F2, F4 missed)
- Fix: refusal speaks to the run, not to a person changing the question (api #6532)
- Fix: a repeat check's run cannot schedule a copy of it (api #6532)
- Fix: open the narrow popup under a fresh name and check its width (#6542)

## v0.10.521 (2026-11-16)
- the signal optimiser goes; the guard covers all six (#6252, PR 6)

## v0.10.520 (2026-11-16)
- Fix: a PR on its way counts as coming before its label; lone PRs record the gather (#6652 review)
- New: gather green PRs briefly before a batch (#6652)
- New: the client's rank SQL is built from the api's weights and steps (#6006)

## v0.10.519 (2026-11-16)
- the campaign optimiser and spawner go (#6252, PR 5b)
- Fix: the free-run reading reads staff from the snapshot and stops when unknown (#6313)

## v0.10.518 (2026-11-16)
- the strategy engine and pattern detector go (#6252, PR 5a)
- name every file the illustration guard already allows to mention an image
- say which raw pictures the illustration guard allows
- place the connect tile only where it is shown
- match the illustration rule to the tiles on screen
- record the launch-tile illustration style

## v0.10.517 (2026-11-14)
- Fix: keep the profile redirect test on a real member id
- Fix: validate passing proof and active controller freshness
- Fix: require delivery proof before nonmetric outcome closure (#6465)
- Fix: ingest signal and inbox authors into shared store

## v0.10.516 (2026-11-14)
- Name the draft archive separately from analysis storage
- Fix: validate hosted plans in the cloud and archive legacy drafts (#6293)

## v0.10.515 (2026-11-14)
- cut the nine laptop-engine seams
- Fix: derive intake lane mappings from the API
- Fix: deliver draft validation to its waiting builder

## v0.10.514 (2026-11-13)
- Fix: the daemon's no-chat memory is the person's and survives a cut sweep (#6215)

## v0.10.513 (2026-11-13)
- Fix: clean headline splitting and provider ID classification
- New: clean headline splitting and companion tests (#6001)

## v0.10.512 (2026-11-13)
- retire the Free 7-day review trial in the client's words

## v0.10.511 (2026-11-12)
- S13 fix notices: words, then the map binding, then the prod-proof; how to stop and unbind
- Fix: the Mac planner measures the plan weekly target against plan posts only (heylead-api#6285)

## v0.10.510 (2026-11-12)
- New: the client retriever never returns a targeting card unasked; stage mirrors gain target (#6251)
- wip(kb): ship the 15 target cards and NOTICES.md, byte-identical to heylead-api (#6251)
- joint self-review of the five phase plans (heylead-api#5957)
- joint review of the phase plans and one build prompt per phase (heylead-api#5957)
- Phase 6 build plan, targeting cards for the ICP generator, sourced outside priors, and the client's learning read (heylead-api#5957)
- Phase 5 build plan, kept cases, the judge calibration, a capped offline prompt search and the prompt arm (heylead-api#5957)
- Phase 4 build plan, reply moves, stage and meetings in the ledger, and the next-step rule (heylead-api#5957)
- Phase 3 build plan, lessons counted by code from the results ledger (heylead-api#5957)
- agents learn from results — shared rules and the Phase 2 build plan (heylead-api#5957)
- what the reviews of api #5599 missed on the first-run demo player (F2, F3)
- Fix: wip-queued comes off when no queue entry waits behind it (#5383)
- the plan's status line says what is live on 12 Nov (heylead-api#5957)
- F5's lesson for case-qa; the oldest designer line moves to the archive
- review lesson for the editor that opened below the screen
- agents learn from results — review and implementation plan (heylead-api#5957)

## v0.10.509 (2026-11-11)
- Fix: the invite order reading dates a workspace's start from an invitation with no due time (#6004)
- the measured lengths of the PM's definition and report (api #6045)
- Fix: a round is refused when its comment does not hold the ids its marker names (api #6045)
- Fix: a research run whose people search raised judges nothing and stores no hold
- New: weekly reading of ranked against holdout acceptance (#6004)

## v0.10.508 (2026-11-11)
- New: the picker's lane and order read Pedro's contract by its metric and its real author; classifier twin pair
- New: rung.py and impact_contract.py twins: activation events are activity, a metric name's rung (of_metric), the share target rule
- New: print the api's free-run line above the upgrade line (api #5890)
- New: hosted Free runs until the 2nd hot lead, in every listing (api #5890)

## v0.10.507 (2026-11-11)
- Fix: keep the review-mode invitation sentence on one line in the copywriter skill (#5340)
- New: client words say a never-chose hosted workspace sends without review

## v0.10.506 (2026-11-11)
- New: self-hosting is removed. HeyLead runs only in the cloud: a machine with its own Unipile key and no sign-in no longer sends, any sends still queued on it are cancelled (no data is deleted, the key stays), and signing in is the way on. Versions that could self-host are no longer supported

## v0.10.505 (2026-11-10)
- Fix: a failed brand analysis is never stored, shown or pushed (api #5838)
- New: a line of up to ten goes as one batch (#5879)
- New: the batch size follows the line (#5879)
- wip: batching switch no longer leaks between tests
- wip: dashboard queue batches (#5878)

## v0.10.504 (2026-11-10)
- Release version bump

## v0.10.503 (2026-11-10)
- Fix: heylead-ci never starts a run for a head the PR has moved past
- Fix: heylead-ci confirms a PR's head before it runs or cancels anything (WIP: guard, incident, suite)
- Fix: check the dates before the campaigns, so the summary names the true reason
- Fix: withdraw only an invitation that dates from its HeyLead row, in an active campaign
- Start CI again on a new head (test (3.10) timing flake, D4umak/heylead-api#5664)
- incident note for the local engine's hand-sent withdrawals
- Fix: the local engine withdraws only invitations HeyLead sent, where the campaign allows it
- Fix: the shepherd reads reviews through the queue's trusted-author filter
- New: one command runs a branch's tests on the VM from any chat (api #5620)

## v0.10.502 (2026-11-10)
- Fix: a provider 5xx on the follow warm-up is a skip, not a retry (#5293)

## v0.10.501 (2026-11-09)
- Start CI again on a new head (night fixer)
- Revert "fix: drift test tolerates an open twin on any outcome if the file matches origin/main"
- Fix: drift test tolerates an open twin on any outcome if the file matches origin/main
- New: edit_campaign names a chosen day the workspace window blocks
- Fix: a held ICP stops launch, resume and refill until the owner answers

## v0.10.500 (2026-11-09)
- Fix: the local plan claims the voice only when it exists (heylead-api#5429)
- Fix: a live_seats reading reads the route's live_seats key, as its baseline does

## v0.10.499 (2026-11-09)
- New: last-action words for the first-send voice wait (api #5379)
- Fix: a hotfix/incident label is an exemption beside a contract too, as in the api and weekly.py
- Fix: an exemption outcome gets no model-word reading, whatever Measured by names
- archive the oldest designer line to stay at 15
- the active campaign page #5378's review missed (F1)
- Fix: synchronize hook files and tests across repos #4167
- Fix: synchronize hook files and tests across repos #4167
- Fix: ruff and logic fixes for cross-repo parity #4167 Co-Authored-By: Claude Code <noreply@anthropic.com>
- Fix: ruff and logic fixes for cross-repo parity #4167 Co-Authored-By: Claude Code <noreply@anthropic.com>
- Fix: restore #3903 size warning ref and condense wip_gate imports
- Fix: unify hook path resolution and branch-aware testing
- Fix: unify hook path resolution and branch-aware testing
- Fix: unify hook path resolution and branch-aware testing
- New: unify PR gates across three repos (#4167)

## v0.10.498 (2026-11-08)
- Fix: remove committed .venv-local, restore ATTENDEE_NO_CHAT_TTL_SECONDS, and align cursor test (#4712)
- Fix: remove no-chat TTL and filter before slice to prevent sweep starvation (#4712)
- guard: fix client semgrep rule fixtures for no-chat pre-slice filtering
- Fix: satisfy semgrep and fix client NameError
- Fix: restore from corruption and re-apply no_chat fixes
- Fix: satisfy semgrep no-chat-pre-slice-filtering rule
- Fix: satisfy semgrep no-chat-pre-slice-filtering rule
- Fix: satisfy semgrep no-chat-pre-slice-filtering rule
- Fix: rewrite no_chat filtering to satisfy semgrep rule
- Fix: remove no-chat TTL and filter before slice to prevent sweep starvation (#4712)

## v0.10.497 (2026-11-08)
- Fix: take wip-queued off an outcome a PR now serves (#5383)
- Fix: every Popen fake serves subprocess.run as a context manager (api #5397)
- Fix: apply reviewer feedback on hold-reply wording (api #4522)
- Fix: standardize long_reply contraction in held_note (api #4522)
- Fix: synchronize held_note logic and suppress redundant held lines (api #4522)
- Fix: standardize client wording and fix undefined name (api #4522)
- Fix: unify hold-reply wording (#4522)
- Fix: unify hold-reply wording (#4522)

## v0.10.496 (2026-11-07)
- Fix: clean up client workspace booking link inheritance and scope
- Fix: fix undefined name 'status' in campaign_control tool
- Fix: import Mapping for type hints
- Fix: pass state to followup and reply pipelines
- Fix: workspace booking link inheritance and stopped hold visibility
- Fix workspace booking link inheritance and stop incorrect state passing (client)
- the reading's bar, not a prorated target (api #5374)
- impact contracts in devflow.md, delivery.md; incident note; semgrep guard (api #5374)
- implementation plan for impact contracts slices 1-2 (api #5374)
- impact-contract design for devflow outcomes (api #5374)
- Fix: case-pm keeps the worked-example rule; contract markers checked like the review ones (api #5374)
- New: the PM's round carries the impact contract block (api #5374)
- the reading's bar, not a prorated target (api #5374)
- impact contracts in devflow.md, delivery.md; incident note; semgrep guard (api #5374)
- Fix: the hold's contract read trusts the body by its author (api #5374)
- Fix: the model cannot shrink the bar; holds re-decide from the contract (api #5374)
- Fix: a reading covers the days since the merge and says so (api #5374)
- New: a not-met reading is its own hold (api #5374)
- New: the day-7/14 readings carry the contract and decide met from the numbers (api #5374, AC4)
- New: review_post renders the PM's contract block; review_markers validates contract markers (api #5374)
- implementation plan for impact contracts slices 1-2 (api #5374)
- impact-contract design for devflow outcomes (api #5374)
- Fix: scope test-timer-without-cancel semgrep rule to tests and .semgrep
- Fix: serial client suite isolation #4481
- Fix: serial suite isolation across the client suite #4481
- Fix: propagate state for workspace booking link inheritance Co-Authored-By: Claude Code <noreply@anthropic.com>
- Fix: propagate state for workspace booking link inheritance Co-Authored-By: Claude Code <noreply@anthropic.com>
- Fix: propagate state for workspace booking link inheritance
- Fix: update designer form validation in review_markers.py
- Fix: commit local parity/CI fixes before merge
- Fix: restore parity for Claude hooks and update booking links logic
- Fix: pass candidate state to offered_link and booking_context in heylead repo
- New: workspace booking link inheritance parity (#3411)

## v0.10.495 (2026-11-07)
- Fix: show LLM key hint on voice failure with local LLM key

## v0.10.494 (2026-11-06)
- Fix: client twin of review round 1
- wip(api #5290): client twin of the language-in-its-own-country planner fix

## v0.10.493 (2026-11-06)
- Fix: edit_campaign names the field, its count and the limit

## v0.10.492 (2026-11-05)
- Fix: owner took over / handed back read as words (heylead-api#5197)

## v0.10.491 (2026-11-04)
- Fix: handle text_body in message_text (#1536)
- Fix: only the designer's marker is checked for a form (#5069)
- Slack noise and agent autonomy, six tickets for the flow (heylead-api#5203)
- move the oldest case-designer line to the archive (15-line cap)
- the #5184 F2 note, read on each surface (heylead-api#5184)
- Pedro owns the backlog: north-star lane, hold-clearing rights, triage

## v0.10.490 (2026-11-02)
- copy: replies that could mean two things get one question, not a hold (api #5093)
- case-qa names the shortest window a 'stays inside the window' criterion holds at (api #5092)

## v0.10.489 (2026-11-02)
- Fix: mock client close as AsyncMock (#5038)
- remove temporary PR body file (#5038)
- Fix: address review comments and mirror semgrep rules (#5038)
- Fix: address review comments and mirror semgrep rules (#5038)
- Fix: discovery DMs from invitations ask for purpose without pitching (#5038)

## v0.10.488 (2026-11-01)
- Fix: the pause copy says 24 sending hours, the rule's real threshold (#4347)
- New: campaign plan says invitations pause for unreviewed openers (#4347)
- review lesson from #4924 UI QA F1 (case-designer, missed)
- Fix: apply review changes for invites paused for backlogged approvals (#4347)
- Fix: set icon-512.png in manifests and fix plugin/icon.svg rect (#4935)
- New: pause connection invitations for unreviewed opening messages (#4347)

## v0.10.487 (2026-11-01)
- Fix: unresolved_profile skip words match the api (heylead-api#4924 parity)
- New: Kofi's own booking sends in Last Action, parity with the api (heylead-api#4924)
- Fix: revert fixture and remove false slice match (#4880)
- FirstTouch form sent, Salesforge skipped (#4914)
- Fix: compact tests and fixtures to fit PR size limit (#4887)
- Smithery dropped (#4914)
- Smithery closed to new listings (#4914)
- AI directories status 1 Nov (mails sent, Show HN final) (#4914)
- Fix: enforce D1 metric verification before outcome closure (#4887)
- Fix: allow read-only office ticket chips in safeclick (#4335)
- record #4256 UI QA F1 missed lesson under case-qa (#4332)
- Fix: route classifier outcome parsing through outcome_ref (#4889)
- Fix: cap devflow/harness merge share and classify harness work by paths (#4889)
- Fix: isolate model phases and release locks early to prevent deploy starvation (#4879)
- Fix: move st_mtime access out of main and fix test fixture imports (#4880)
- Fix: tighten PR gate event extraction (mirror heylead-api#4913)
- Fix: isolate environment in test_devflow_now_4105.py
- Fix: run cooldown and gated dispatcher pause (#4880)
- Fix: run cooldown and gated dispatcher pause (#4880)
- Fix: updated health readers and prompts for heylead-ci cutover (#4892)
- New: schedule readings at each merge, patrol completed closes, daily catch-up (api #4887)
- New: close gate, completion deferral and devflow proof keep to the reading rule (api #4887)
- New: metric_reading.py, the one rule for closing on a met reading (api #4887)
- move oldest designer lesson to the archive (section cap 15)
- record AI directory submissions and links for api #4914
- review lesson for #4883 UI QA F1 (confirm focus)
- AI directories submission package for api #4914
- Fix: ensure refresh_venv.sh doesn't fail if venv-ci directory exists
- Fix: correct semgrep test fixture for pinned-tools-test-dev-only
- Fix: enforce pinned venv versions and add sync script (#4445)

## v0.10.486 (2026-10-31)
- Fix: align generate_send fetchers with run_db signature and isolate DM test campaign (#4410)
- Fix: extract generate_send fetchers to module level (#4410)
- Fix: address review findings for invite priority ranking (#4410)
- Fix: record strict_due proof runs and keep ticketless runner from clobbering last.json (#4359)
- Fix: client-side invite priority ranking parity (#4410)
- Fix: flag 3D office speech bubbles covered by open drawer (#4360)
- New: enforce designer review form declaration
- record #4315 F1 lesson on case-designer (heylead-api#4455)
- Fix: read dated GitHub searches past the 1,000 cap (api #4015)
- New: enforce designer form declaration in review gate (#4388)
- New: claim wait wakes the waiter (api #4488)
- Fix: use broad pattern-not for f-string with prefix
- Fix: fix syntax in claim-wait marker rule
- New: wake waiting sessions and surface details on merge-queue claim waits (#4488)
- Fix: remove mock_semgrep and use real binary in push gate tests
- Fix: mock semgrep in push gate tests to avoid failing open on missing tool

## v0.10.485 (2026-10-30)
- Fix: use skipped_by_label in pick.py and restore tests
- Fix: allow case issues with devflow label in picker (#4640)
- Outcome #4641: A/B decision parity and opener acceptance evaluation
- Outcome #4539: Address reviewer findings for review lessons
- remove #4539 lesson from live file
- move #4539 lesson to archive
- add designer miss for held reply note (#4539)

## v0.10.484 (2026-10-30)
- note hosted HTTP MCP command in nurture_email.py (#4496)
- Fix: recommend uv tool install heylead and remove dead help branch (#4496)
- Fix: shim claims v2 at import and restore test clocks (#4489)
- Fix: fix merge queue shim and mock state (#4489)
- Fix: orchestrator and status support for claims bypass (#4489)
- New: support claims bypass notifications and status (api #4489)

## v0.10.483 (2026-10-30)
- Fix: address review changes for MCP sigint hang (#4473)
- Fix: remove duplicate imports in server.py
- Fix: MCP stdio server hang on SIGINT (#4473)
- New: refuse feat PRs without a feature-contract section (#4790)
- New: refuse bare outcome creates and sweep missing source:* (#4784)

## v0.10.482 (2026-10-28)
- Remove unused verdict set that resembles a label declaration
- Use explicit passing results throughout development proof reporting
- Fix: name the autonomy renderer so it is not the inbox helper
- New: inspect effective agent autonomy (#4626)
- #4568 UI QA missed P2s (F1, F4 qa; F5 designer)

## v0.10.481 (2026-10-28)
- Fix: a bare /check-runs is the create endpoint, not a list read (#4234)
- Fix: rate-limit throttling and subprocess unification (#4234)
- Fix: an optional schema field keeps OpenAI strict mode, as nullable
- Fix: bound heylead-ci poll steps, log waits, decouple 20s cron tick (#4234)
- Fix: scrub GITHUB_* from PR gate test fixtures (api #4213)

## v0.10.480 (2026-10-28)
- Fix: every comment and close checks the number is an issue first (api #4484, #4552)
- the client closer acted by default and swallowed the reply (api #4564)
- guard(closer): semgrep rules: no book_meeting in the client closer; unset mode never reads act (api #4564)
- New: inspect and help say the closer defaults to observe and never sends an invite (api #4564)
- wip(closer): client closer never books; observe default; their-words grounding; code-written lines (api #4564)
- Fix: delivery tests answer with GitHub payloads recorded from production (api #4485)
- Fix: every write on a GitHub number checks its kind first (api #4484)
- Fix: an unreadable API read or /moved call is a logged line, not a crash (api #4552)
- New: Enzo's VM filer files each product stall once and proves it moved in code (api #4552)
- Fix: ETag sweep never deletes the answer it just kept under a clock that runs ahead (api #4431)

## v0.10.479 (2026-10-27)
- Fix: remember no messages for invited and connected rows only (api #4374 review r1)
- P0 posts at 07:30 and is switched by the funnel_watch_mode key (api #4482)
- P0 runs on the api tick, Denys's decision (#4458)
- designer checks an email at 375 px (api #4463)
- #4307 UI QA F1/F2, a held reply hidden by the screens its email links to
- Fix: the local reply sweep remembers a person with no messages (api #4374)
- shepherd+devflow: every hold names an owner and a deadline, and goes up a level when it passes (api #3954)
- Fix: align budget watchdog tests with resume and price scaling behavior (#4102)
- Scale --max-budget-usd for Flash list prices and enforce outcome cap (#4102)

## v0.10.478 (2026-10-27)
- Fix: keep a bytecode cache when the host forbids __pycache__ (api #4472)
- funnel report in its own DM, Denys's decision (#4458)
- funnel P1 first stage S4, Denys's decision (#4458)
- funnel north-star target, Denys's decision (#4458)
- funnel agent lives on heylead-ci, Denys's decision (#4458)
- funnel agent plan, P0 missed-run fixtures per PM decision (#4458)
- funnel agent plan, §4.1 matches the stall table (#4458)
- funnel agent plan, round-two fixes (#4458)
- funnel agent plan, round-one review fixes (#4458)
- existing-user funnel agent, a daily review that keeps every connected account bringing leads

## v0.10.477 (2026-10-27)
- Fix: the merge queue's batch PR passes the PR gates and holds no WIP slot (api #4411)
- the draft result's launch sentence (api #4301)
- New: a draft's result names the sentence the person says to launch

## v0.10.476 (2026-10-27)
- Fix: the queue skip of stop, archive and delete records its reason (api #4311)
- Fix: "business hours off" no longer promises weekend sends (#4316)
- Fix: add --final to claude_spend.py and update docs (#4085)
- New: add --final flag to claude_spend.py (#4085)

## v0.10.475 (2026-10-27)
- Fix: normalize schemas for OpenAI; enforce strictness in heylead client (#4125)
- #4174 UI QA round 1 missed findings F1-F3
- Fix: a refused token in CI still says GitHub authentication failed and names GH_TOKEN (api #4281)
- Fix: update semgrep pattern and paths for ledger prune (#4101)
- Fix: a PR opened with -R for another repo is judged on that repo's PR (api #4062)
- Fix: a gate step that cannot read GitHub retries, says why, and heylead-ci runs it once more (api #4281)
- shepherd: name a green PR nobody will label (no Shepherd: auto) after 2 h (api #4289)
- #4254 UI QA round 1 missed P2s (F1, F2 designer; F3 pm)
- Fix: only worker jobs get the real office live folder (api #4174)
- Fix: implement idempotent ledger repair with id pinning (#4101)
- Fix: the design backfill trusts heylead-ci[bot] like heylead-api does, so it never redraws its own design (api #4256)
- Fix: test runs never write the real live folder (api #4174)
- Fix: the design backfill runs case-designer from the repo and stops on an agent error (api #4256)
- review lessons: #4227 F1, the walks after the replay were its backlog (designer, caught-ignored)
- ui-qa: the click gate allows the office replay's 'Skip to now' on heylead.dev/office only (api #4227 QA round 1, C4)
- New: a prototype:html design review carries its html; design backfill (api #4256)
- proofs: live read accepts the shepherd's backticked sha (api #4225)
- proofs: the hands-off week's check, with a floor and idle hours (api #4225)

## v0.10.474 (2026-10-26)
- Feat: a chat draft's result names the sentence the person says to launch, per draft state; no launch sentence beside a no-brief or 0-prospect draft (api #4301)
- Fix: semgrep guard for silent empty competitor defaults (#3400)
- Fix: repos from repos.BUILT, the queue's live line as a decorator so tick keeps its passes (api #4174)
- wip(live): five more live-write tests and the live-sender semgrep guard draft (api #4174)
- wip(live): agreement sampler and its tests, VM units (api #4174; unfinished, saved on the token wind-down)
- New: every background worker says what it runs now (api #4174, WIP)
- wip(kira): competitor defaults never stored as a silent empty (api #3400; Codex WIP, unfinished)
- Fix: judge the dashboard live from Vercel's commit status, not /deployments (#4175)
- Merge queue quiet hours end at 07:30 London, as the api's (api #4211)
- Fix: a deploy-blocked alarm is born with its class label (#4169)
- Fix: move test annotations to their own lines
- Fix: synchronize hooks and revert heading regression
- Fix: only pass repo to GitHub.call when not None (#4066)
- Fix: harden PR, outcome, and WIP gates against bypasses
- New: lift needs-review cross-repo from heylead-api outcomes
- Fix: hold PRs that edit approved public copy text (#4054)
- Fix: transcript-verified approval for needs-denys removal
- Fix: transcript-verified approval for needs-denys removal (#4040)
- Fix: follow every merged PR naming an outcome to live, backfill history; status.py proof floor is the last merge (heylead-api#4175)
- Fix: resolve semgrep failures and revert unrelated changes (#4035)
- Fix: address review feedback, restore VM config, and fix regression test (heylead-api#4035)
- Fix: remove duplicates and restore permissions in scripts/devflow/ (heylead-api#4035)

## v0.10.473 (2026-10-25)
- #4034 is the same shape as #3524 (heylead-api#4149)
- Fix: re-run PR gates on edited and ready_for_review (heylead-api#3840)
- case-designer checks every side of a moved element (heylead-api#4157)
- Fix: fix semgrep rule and fixture for tool-http-call-misses-httperror
- Fix: name spacing, Unipile HTTP status/type, and network errors on approve (#3607)
- New: unify PR gates and implement 6-step token fallback
- New: mirror hardened hooks and floor_guard from api

## v0.10.472 (2026-10-25)
- Fix: compute relative day label from UTC calendar dates
- #4123 round-1 classing for case-designer (F1 caught-ignored, F2 missed)
- Fix: keep main's readiness on live issues, refuse at write time (heylead-api#3843)
- New: proof checks, the owed-proofs runner and the night report run seven days a week (heylead-api#4142)
- Fix: mirror marker logic from heylead-api (#3843)
- New: implement review marker script and validation #3843

## v0.10.471 (2026-10-25)
- Fix: a Gemini answer is every non-thought text part (heylead-api#4118)
- a public badge's reason is checked against the board beside it (#4122)
- Fix: the PR gate reads a line starting #1234 as text, not a heading (#4095)
- Fix: Claude Code spend lands on the ticket its chat built (#3886)
- Fix: the Claude Code spend upload runs hourly on the Mac (#4063)
- Fix: the scan closes EOF) and hyphenated heredocs, reads pipes to a shell, $'..' and $((..)) (#3756 review round 2)
- Fix: the shell scan keeps commands the shell runs gated (#3756 review)
- Fix: a finished review lifts needs-review by itself (#4052)
- Fix: prod_events.py reads its key through prod_read's account choice (api #4038)
- Fix: prod_read.py reads the secret as an account that may (api #4038)
- correct the evidence: the hold was never clicked off
- Fix: Denys's recorded copy approval lifts the copy hold (heylead-api #4044)
- Fix: a needs-denys hold wakes a waiting chat (#3903)
- devflow could not build a page outcome (#3988)
- Fix: prod_events counts reads /analytics/events, the route the api serves (api #3957)
- Fix: Denys approves a PR's public copy once, not again after every queue update (#3968)
- Fix: merge_gate blocks only a real push to main or gh pr merge (#3959)
- Fix: update digest expectation and incident doc (#3847)
- Fix: PR gates fire only on real PR-create command (#3756)
- move CLI to denys_asks.py and rename commands
- Fix: a hold a person clears is a hold that wakes the chat, not a silent wait (#3903)
- New: structured denys-ask markers and daily digest (#3847)
- New: implement review:light tier for non-sensitive paths
- Fix: repo-level context hand-off hook with 450k escalation (#3841)
- Use one explicit clock in the live-lock TTL regression (#3807)
- Cover terminal result parsing and marker deduplication (#3807)
- Complete devflow terminal facts, capacity and approval pin enforcement (#3807)
- Fix: a cloud session can read SEO pace and arrivals
- Fix: a cloud session reads production events over HTTPS (api #3831)
- case-qa: readers follow a moved rule; fixed-time jobs checked against executor gates (heylead-api#3829)
- case-analyst and case-pm: a reading that waits on a person says when and what it reads if nobody acts (heylead-api#3830)
- New: one Slack post a day of the PRs that wait only on Denys's review (api #3824)
- Office O1: devflow and Claude Code spend upload to heylead-api (api #3813)
- merge queue: hold a PR that approves public office copy; guard needs-denys (#3814)
- Fix: refuse free-text outcome and top-level finding status in validate() (#3635)

## v0.10.470 (2026-10-21)
- Fix: reopen the installed generation after taking its lock
- Fix: enforce initial review holds in model GitHub calls
- Fix: keep privileged bootstrap changes outside runtime admission
- Fix: pause on install errors and use portable runtime locks
- Fix: replace runtime files atomically during deployment
- Fix: include phase retries in runtime lock coverage
- Fix: keep the persistent proxy outside the phase lock
- partner-followup: capture clock once and add grace to relative labels
- Fix: preserve repository identity in claim file checks
- Fix: skip outcomes held by a live claim in pick.py (#3662)
- Fix: serialize shared timer authentication refreshes
- Fix: restore credit-funded devflow and proof runners
- New: the night's main_blocked_hours in stats, and the PostgreSQL log no longer buries FAILURES
- New: a red main at night is the night fixer's too: re-run a flake, or open a hotfix

## v0.10.469 (2026-10-21)
- New: batches are quiet too — port heylead-api #3692 into the one copy (api #3730)
- Fix: do not quote prod-proof marker in shepherd merged_event checklist
- Fix: a waiter's heartbeat changes its comment, so a chat waiting over 20 min still reads as live
- the night fixer reads parks and live waiters through the shepherd
- merge queue: a repair of CI or the queue goes first, merges on a blocked main without hotfix (api #3715)
- New: WIP_LIMIT_STEPS, a dated step-down for the WIP limit (#3731)
- Fix: install merge_batch.py beside merge_queue.py, which imports it now (api #3730)
- Fix: status.py reads a proof by its first line; the shepherd's live comment no longer quotes the marker
- New: a PR whose chat waits on it (#3727 waiter, state waiting) stays the chat's
- New: nightfix seed runs the done-when's cases with the real session; report via slack-bot-token
- New: the night fixer: parked PRs fixed on heylead-ci 22:00-07:00 London, within bounds
- wip(#3730): one copy of the merge queue — batches + claims gate move here, per-repo switches, tests read heylead-api's files
- Fix: a wake run that cannot read a repository exits 1
- move the WIP section clear of #3727's insert point (#3731)
- New: WIP gate, at most 6 build chats with open PRs (#3731)
- New: the shepherd wakes a chat on park, conflict, red check or merge; pr_wait.py replaces polling
- New: a merge no longer waits for a deploy in flight (D4umak/heylead-api#3710)
- Fix: a heylead-ci run closed skipped/superseded is not a verdict (#3702)
- Fix: every queue:* label keeps the shepherd away (queue:bisect, api #3684)
- New: the PR shepherd labels green PRs, follows merges to live, cuts the client release; status.py answers 'did we finish?'
- New: record happy-path markers in PR body instead of comments (#3683)
- the claim command runs main's claims.py from any worktree (api #3659)

## v0.10.468 (2026-10-20)
- Fix: our own CI server and devflow lines stay out of the changelog
- Fix: no voice from zero posts, never the "Could not analyze" default, a failed read is not zero posts
- one session owns an outcome and its proof (heylead-api#3587)
- Fix: any heylead-ci cancelled/timed_out/stale check waits, not only a restart title (heylead-api#3566)
- Fix: hosted chat Off reaches the workspace whatever the local mode, and never says off on failure
- Fix: a heylead-ci restart-cancel waits for the next run, never parks (heylead-api#3566)
- Fix: Off words say nothing is read; hosted chat Off switches the workspace
- Fix: Off plans and runs no inbound pass on a self-hosted engine (heylead-api#3545)
- New: a STOP holds until what the planner read changes (heylead-api#3482 H1)
- Fix: local comment writers check claims against the sender's profile
- New: upload finding codes to the api for Pedro (heylead-api#3494)
- New: stop at the PR when a devflow diff changes what users see (api #3481)

## v0.10.467 (2026-10-20)
- one session owns an outcome and its proof (heylead-api#3587)
- Fix: hosted chat Off reaches the workspace whatever the local mode, and never says off on failure
- Fix: Off words say nothing is read; hosted chat Off switches the workspace
- Fix: Off plans and runs no inbound pass on a self-hosted engine (heylead-api#3545)
- New: a STOP holds until what the planner read changes (heylead-api#3482 H1)
- Fix: local comment writers check claims against the sender's profile
- New: upload finding codes to the api for Pedro (heylead-api#3494)
- New: stop at the PR when a devflow diff changes what users see (api #3481)

## v0.10.466 (2026-10-19)
- Fix: a failed agent loop run is recorded as a failure, never as the agent's decision
- devflow picks by Pedro's RICE score; a needs-review outcome stops at the PR (#3440)

## v0.10.465 (2026-10-19)
- Fix: the daemon reads replies and invitations before it sends
- Fix: a failed intent lookup no longer borrows the previous prospect's compound intent (api #3412)
- devflow: skip outcomes whose PR merged or whose plan stopped; wait out a failed preflight (#3292)
- Fix: do not look up a company by its display name
- devflow hand-off body (#3292)
- devflow on the cloud credits, state and owed steps (#3292)
- devflow: leave case-labelled outcomes to the case-loop sweep (#3292)
- devflow: resume a phase that stops before its required ending; phase command reruns review/fix (#3292)
- devflow: focused local tests (CI runs the suite), no Closes keyword, reviewer waits for CI (#3292)

## v0.10.464 (2026-10-18)
- Fix: up to N follow-ups means N after the opener (#1444)

## v0.10.463 (2026-10-17)
- New: run on Gemini via Vertex on the credits; Claude-on-Vertex is Marketplace, not credit-covered (#3292)
- New: autonomous plan/build/review runner on the credits (#3292)
- Fix: a local send marks a person replied only from a message after our first touch (api #3188)
- create_post: an expired sign-in on the video routes is raised (heylead-api#3272)
- create_post: the local log after a cloud publish is best effort (heylead-api#3272)
- create_post: every cloud publish is one call; an error or 5xx may be live (heylead-api#3272)
- Fix: a hosted send_message reply sends through the cloud
- Fix: keep location_zone byte-identical to heylead-api's (#3027)
- create_post: a gateway 5xx on a video publish may be live (heylead-api#3272)
- server: create_post takes video as its last parameter; docs rows (heylead-api#3272)
- create_post: publish approved words with a video from the cloud (heylead-api#3272)
- backend_client: put and read back a Content post's video, per-call timeouts (heylead-api#3272)
- post_media: load an mp4 for a post, up to the api's 25 MiB (heylead-api#3272)
- Fix: one country-first location reader, shared with heylead-api (#3027)
- review lesson for UI QA F3, a banner drawn for one seat status

## v0.10.462 (2026-10-16)
- New: send the approved text with the create (#3231)
- Regenerate docs/tool-reference.json for the telegram tool (#3213)
- Fix: a tool's handled error counts as a failed call (api #3206)
- telegram tool: read the workspace's Telegram chats, queue and approve messages (#3213)
- New: name the owner's file email in Last action (api #3128)

## v0.10.461 (2026-10-16)
- New: publish the user's exact approved text and photo (#3160)

## v0.10.460 (2026-10-16)
- Security: the mcp floor is 1.30.0 (GHSA-84m7-p3x7-pcfv, StreamableHTTP session accumulation)

## v0.10.459 (2026-10-16)
- Fix: a file name stays one line; open_file step outside the fence (#3077)
- New: the reviewer loop closes (#3096)

## v0.10.458 (2026-10-15)
- Fix: fence prospect text as data in every client prompt and the inbox read (#3086)
- New: open_file saves the files a person sent, to read them (#3077)

## v0.10.457 (2026-10-15)
- Fix: a bare link preview reads as its link in both clients (#3077)
- Fix: a file-only LinkedIn message reads as its file (#3077)

## v0.10.456 (2026-10-15)
- Fix: reject boolean message timestamps (#2998)
- Fix: bound relative timestamps and guard every log level (#2998)
- Fix: preserve valid replies after malformed chat timestamps (#2998)

## v0.10.455 (2026-10-15)
- Fix: keep unclaimed jobs pending while they wait

## v0.10.454 (2026-10-14)
- #3011 final state in the agentic hand-off
- programme status and hand-off, 13 Oct (api #3014)
- S8 plan status and hand-off, 13 Oct (#2836)
- agents, A3, named agents and send-check scoring, 13 Oct 2026 (api #3013)
- agentic framework hand-off of 13 Oct and the A3 spec's status (api #2793)
- Fix: the spent-lookups read tolerates a client built without its constructor (#3006)
- Rowan O1 inbound plan (api #3014)
- Fix: a refusal that holds for the day is not retried, and the inbox says why names are missing (#3006)
- A3-D4 data plan, enrolled signals name their outreach and strangers' replies are stamped (api #2998)
- Fix: a skip by hand reads 'Skipped by you' (#2922)
- named agents, Why? button and measure block (api #2946)

## v0.10.453 (2026-10-13)
- #3011 final state in the agentic hand-off
- S8 plan status and hand-off, 13 Oct (#2836)
- agents, A3, named agents and send-check scoring, 13 Oct 2026 (api #3013)
- agentic framework hand-off of 13 Oct and the A3 spec's status (api #2793)
- Fix: the spent-lookups read tolerates a client built without its constructor (#3006)
- Rowan O1 inbound plan (api #3014)
- Fix: a refusal that holds for the day is not retried, and the inbox says why names are missing (#3006)
- A3-D4 data plan, enrolled signals name their outreach and strangers' replies are stamped (api #2998)
- named agents, Why? button and measure block (api #2946)

## v0.10.452 (2026-10-13)
- Fix: client logs and raises carry ids, never a prospect's name or words (#2964)
- A3-D3 data plan, posts keep who drafted them and their day-7 reading (api #2969)

## v0.10.451 (2026-10-13)
- Fix: skipped rows, blocked sends and the comment cap in the api's words (#2922 QA r1 F4)

## v0.10.450 (2026-10-13)
- Fix: a draft-only workspace is told its draft is ready to launch, not to create one (#2928)
- New: one wording for an invitation and an acceptance (#2918)

## v0.10.449 (2026-10-13)
- Fix: Last Action says each code the api's way, and a LinkedIn pause reads in words in the logs (#2922)
- Fix: the QA report's print returns when the PDF is written and leaves no Chrome behind (#2889)
- S3, S4, S5, S7 plan (api #2928, #2929)
- a new production rule is two new files in heylead-api (#2919)

## v0.10.448 (2026-10-12)
- Fix: a QA report counts when Chrome wrote the PDF, even if Chrome crashes on exit (#2889)
- A3 spec amendment, internal agents may pool counts across workspaces (api #2879)
- A3-D5 internal agents plan with the verdict revisions (api #2879)
- the three QA roles told apart (api #2883)
- Fix: a PR parked because Vercel was late comes back when Vercel reports (#2875)
- polish: log published-count failures (#2794)
- New: hosted accounts read published-post counts from the API (#2794)

## v0.10.447 (2026-10-12)
- S8 campaign health plan (H1, H2) + the CSM spec and O0/O1 plan it builds on (api #2836)
- Fix: the click gate refuses every dashboard write, not a hand list of verbs (#2827)
- New: show_status and suggest_next_action say the CSM's next step (api #2736)

## v0.10.446 (2026-10-12)
- Fix: text a person typed reaches HubSpot notes and partner emails escaped (#2825)
- A3-D2 targeting plan with the verdict revisions (api #2815)
- Fix: a run starts through qa_report.py init, one live run per outcome (api #2819)
- Fix: the sweep skips an issue the api labelled case:resolved

## v0.10.445 (2026-10-12)
- A3-D1 revisions after the case verdicts (api #2797)
- A3-D1 implementation plan, the message writers read their past results (api #2793)
- A3, every agent reads its own domain's past results (api #2793)
- New: an ICP title matches when the person's title holds its words in order (#2737)
- Fix: a region list is not an identity (#2729)
- Fix: a LinkedIn link wrapper is never stored as a person's title (api #2723)
- A1-a plan corrected from execution review: refusals back off, observe keeps the outage contract (D4umak/heylead-api#2688)
- A1-a implementation plan, a model step that fails refuses (D4umak/heylead-api#2688)
- A1 guardrails evidence pack, 14 sites read at api 4233ec1ce (D4umak/heylead-api#2683)

## v0.10.444 (2026-10-10)
- Fix: an answer found on LinkedIn reads 'Answered outside HeyLead' (api #2364 QA F4)
- eval replay switched on; #2682 folded into A1 (D4umak/heylead-api#2673)
- the 10 Oct review of every declaration, and what it changed (D4umak/heylead-api#2673)
- the agentic framework spec records A0 as built (D4umak/heylead-api#2673)
- A0 implementation plan, every agent registered with its audit score
- every agent on the six blocks, and a product team on every task
- Fix: a day key reads the clock once (#2666)
- Fix: a claim binds hot files for 6 hours, not 48 (#2667)
- New: a push to a merged PR's branch is stopped before it is lost (heylead-api#2662)
- a case reads Shipped on a first-line prod-proof after the merge (heylead-api#2653)
- the SEO manager programme as built (D4umak/heylead-api#2613)
- SEO manager on an agent framework, design of 9 Oct 2026

## v0.10.443 (2026-10-09)
- Fix: the daily counter and per-account ledger add in one SQL statement (#2612)
- New: the plan names the email the owner gets when a held message waits (#2497)

## v0.10.442 (2026-10-09)
- a criterion names where it is measured before merge; small-change track; QA every state (heylead-api#2603)
- New: no greeting opener and no sign-off in any message language (#2560)
- Fix: the sign-in link says it needs the LinkedIn password (#2587)
- render before ship, a dashboard change is measured before its PR
- New: a campaign writes in the language its owner chose — client (#2560)

## v0.10.441 (2026-10-09)
- Fix: a held send's row names what became of its draft (api #2364)

## v0.10.440 (2026-10-09)
- Fix: 'completed' is stopped for good too — archive_campaign writes it (#2524)

## v0.10.439 (2026-10-09)
- Fix: an archived campaign gives back the people it never contacted; the no-fit reply names this campaign (#2524)
- the sweep takes a user's idea first and skips twice-abandoned and finished cases (#2464)
- Fix: the click gate reads 'Send check' as the agent's name, not a send (api #2401 QA r2)
- the token-free sweep takes over a claim older than 6 h
- Fix: the client never sends a reply claiming an invite it did not send (#2453)

## v0.10.438 (2026-10-08)
- Fix: a title that names the industry is evidence (api #2415)

## v0.10.437 (2026-10-08)
- Fix: a reply sent by chat id says 'Message sent.' when the api names nobody (api #2318)
- Fix: a hosted account's laptop changes nothing on LinkedIn (api #2318)

## v0.10.436 (2026-10-08)
- Fix: a failed check on a send path skips, never sends (api #2390)

## v0.10.435 (2026-10-07)
- Fix: one word of a campaign's own brief is not evidence (api #2371)

## v0.10.434 (2026-10-07)
- New: Free includes one connected account of either kind (api #2372)

## v0.10.433 (2026-10-07)
- New: Pro is priced per connected account, a LinkedIn seat or an email mailbox (api #2366)

## v0.10.432 (2026-10-07)
- Fix: a property investor is not a venture investor (api #2348)

## v0.10.431 (2026-10-07)
- Fix: auto-replies off is described as what it does; a held reply shows what they wrote (api #2330)
- New: hosted tools print the api's upgrade line after the first reply; quota refusals read one facts line (api #2328)
- after the first reply, the two upgrades with the user's own numbers (api #2328)
- Fix: run_weekly.sh sends weekly.py's output, tracebacks included, to the weekly log
- New: the weekly visibility panel runs as a Cloud Run job (api #2290)

## v0.10.430 (2026-10-06)
- Fix: an Offer card edit says when it happened, so the server keeps the newer copy (heylead-api#2256)
- Fix: name the invitee through sent_invitations, never the invitation id (api #2257)
- New: brand engagement is off until the user turns it on (api #2221)
- New: a fix PR names its production invariant (#2214)
- the case analyst reads the product-event ledger through the staff routes (#2212)
- New: an outcome names its events, and pr_gate refuses a code PR without ## Events (#2210)
- Fix: investor vocabulary only for a partner brief about investors (#2156)
- what an agent does without asking, and what still needs Denys (#2216)
- New: own-post likes and comments are behavioural signals, as on the api (heylead-api#2203)

## v0.10.429 (2026-10-05)
- Fix: client twin of #2171: the first DM after a note waits a day; rewrites see the thread

## v0.10.428 (2026-10-05)
- Fix: a search result LinkedIn does not name is never enrolled (D4umak/heylead-api#2164)

## v0.10.427 (2026-10-05)
- New: an investor ICP carries investor vocabulary (D4umak/heylead-api#2156)
- Fix: a line that quotes a person's text ends on a whole word, part 1 (#2136)
- Fix: a keyword that names a title is dropped through the shared title matcher
- Fix: a title alone is not a fit — a row needs industry or keyword evidence to clear the floor (#2149)
- Fix: a landed message is recognised whatever line breaks it got (#2142)
- Fix: a line that quotes a person's text ends on a whole word (#2136)

## v0.10.426 (2026-10-05)
- Fix: a prospect nobody has written to cannot be closed as won, and close needs an outcome (#2122)
- Fix: a contact's company stops where the headline's self-description begins (#2128)
- Fix: a hosted account never sends, plans, spawns or alerts from the laptop (#2120)
- Fix: a late or skipped run is flagged by the gap between runs (#2108)
- Fix: a failed engine or a missing week is said out loud (#2108)
- Fix: keep the guard's phrase out of the helper's comment
- Fix: strip the withdrawn AI sentence from past sent text before any prompt (heylead-api#1766)

## v0.10.425 (2026-09-30)
- Fix: a key or token left in the fallback secrets file is found when the keychain is in use, and moved into the keychain (#2061)

## v0.10.424 (2026-09-30)
- Fix: API keys and the login token now live in the OS keychain (or an owner-only file when there is none), never in the plaintext config file. Existing installs move them over on first start, and nothing is removed from the file until the keychain reads it back (#2061)
- New: `heylead config get <setting>`, `heylead api get /api/v1/...` (keys masked), `heylead secrets status`, `heylead secrets set <name>` and `heylead secrets clean` (#2061)
- Fix: a locked or hung keychain never stops sending: one short wait, then the fallback for five minutes (#2061)
- Fix: the login token is only ever sent to heylead.dev (#2061)

## v0.10.423 (2026-09-30)
- New: every campaign carries an Offer card: what changes for the person you write to, in plain words, and one question. create_campaign writes it from your paste and shows it; launch confirms it; edit_campaign(offer_outcome=..., offer_ask=..., offer_confirm='on') edits and confirms it (#1993)
- New: first messages on a campaign wait until its Offer card is confirmed; invitations, replies and follow-ups keep going (#1993)
- Fix: a first message no longer says what you build, run or lead, and names no product the reader never used; replies may say it once (#1993)
- Fix: no tool message says HeyLead sends 24/7 (#2025)

## v0.10.422 (2026-09-30)
- Fix: stop listing X posting until it works (#1399)
- Fix: a skipped outreach carries a reason, never the bare word "skipped"

## v0.10.421 (2026-09-29)
- the copy gate allows 'works in ChatGPT' and 'works in claude.ai' as proven (#1123)
- Fix: the rest of the audit: no closes-deals, full quota lines, six goals in the plugin and create_campaign (#1399)
- Fix: every public file says what HeyLead is: no SDR workflow, no sales rep, no 24/7 (#1399)
- Fix: every OFFSET page sorts by a unique key, so pages never overlap (#1926)

## v0.10.420 (2026-09-29)
- Fix: every contact is exported, and statuses read as the dashboard says them (#1926)

## v0.10.419 (2026-09-29)
- Fix: the listing links terms, docs and support, and none ends in a full stop (#1514)

## v0.10.418 (2026-09-29)
- New: the listing carries an icon and a privacy policy URL (#1514)

## v0.10.417 (2026-09-29)
- Fix: a prospect's name links their profile, not the search card's tail (#1898)
- Fix: the waiting people are one list, and a match reads in plain words (#1863)
- Fix: sign-in names the server Claude Code lists, and warns against two HeyLead connections (#1514)
- Fix: no tool line is cut mid-word; a held reason reads whole (#1862)

## v0.10.416 (2026-09-29)
- Fix: the hosted status counts hot leads as the Overview tile does (#1831)
- Fix: a count and its noun agree; never '1 prospects' (#1894)
- Fix: every scripted QA click goes through a gate that refuses state changes (#1505)
- Fix: a first-event stamp is the event's time, never the write's
- Fix: a prospect file cannot plant a formula, blow up the reader or read a local file (#1685)
- Fix: seniority and function read as words, not codes
- the verdict sweep closes notes whose check ran, or can never run
- Fix: every CI job has room for a throttled runner, and a cancelled main is re-run
- Fix: the Invite step states a pace a user can plan by (client twin)

## v0.10.415 (2026-09-28)
- Fix: the skills stop promising an AI sentence on the first message

## v0.10.414 (2026-09-28)
- Fix: time to reply runs from our message to their reply
- client twin of the paused-campaign discovery DM
- Fix: client twin — a discovery DM goes out only while a campaign is active
- Fix: a first message no longer ends with an AI-disclosure sign-off nobody agreed to (#1766)

## v0.10.413 (2026-09-28)
- Fix: a placeholder is never stored as a person's name (#1715)
- Fix: the probe reports a <main> that scrolls sideways (#1753)

## v0.10.412 (2026-09-28)
- Fix: a replied lead is never offered a follow-up
- Fix: a cut result ends at a line (#1630, client twin of the UI QA F1 fix)
- Fix: a paused or archived campaign's plan says it is not running (client twin)

## v0.10.411 (2026-09-28)
- Fix: reply mode reads the thread under our comment
- Fix: the local judge's Who buys follows the titles (api #1636 twin)
- Fix: a tool result cut for an agent says it was cut (#1630)

## v0.10.410 (2026-09-28)
- a production proof is a marked comment on the outcome issue
- Fix: no dependency floor allows a version with a known vulnerability
- Fix: a signal never lifts a contact past the fit floor (#1661)
- Fix: the strategy note replaces itself instead of piling into campaign_preferences
- Fix: a reply talks to the person it answers, not about them
- Fix: mirror the rules table with help and icp; refuse a channel literal the table does not list
- Fix: every stranger tier goes through stranger_admission (#1590 QA on the build r1)
- Fix: names are stored as plain text and auto names end on a whole word
- Fix: netcheck reports requests that were in flight and sees past 250 entries
- Fix: reconnect lines open the accounts page, not sign-in (#1622)
- Fix: no production write as Denys that he did not ask for
- New: a stranger needs a reason in the client too (#1590)

## v0.10.409 (2026-09-28)
- Fix: the probe reports the theme the page chose
- Fix: the local judge counts the titles that decide (api #1605 twin)
- New: the loop checks the network, links and console; the receiver names its run; rounds merge in parts

## v0.10.408 (2026-09-27)
- New: the launch plan named a closing sentence on the first message (reversed in v0.10.410, never agreed)
- Removed: the unused voice-memo code and its send paths; every message is text

## v0.10.407 (2026-09-27)
- New: the UI QA loop tests narrow widths itself, in a popup window
- Fix: a citation is a whole-word mention, never a substring
- Fix: the client keeps the level a brief asked for when it re-applies seniority
- the daemon upgrade retries while PyPI's index catches up
- Fix: no test run can touch the developer's real HeyLead home
- the client's release steps work as written, end to end

## v0.10.406 (2026-09-27)
- Fix: a new-chat DM sent through the hosted proxy keeps its chat id
- Fix: the report's cover never claims more than its case table

## v0.10.405 (2026-09-27)
- Fix: a tool call in a chat that closes at once still reaches the workspace
- Fix: read every page of a commit's checks, so a quiet main never reads as undeployed

## v0.10.404 (2026-09-27)
- New: HeyLead installs into Claude as one plugin, the hosted connector plus seven skills
- New: voice memos are off for everyone: text only in every tool, the planner and the senders
- New: the first message a person receives from a self-hosted campaign says an AI assistant helped send it

## v0.10.403 (2026-09-26)
- Fix: progress for a plan that came from the cloud
- Fix: the status line counts lookups against the cap, and calls apart
- a step says whether you act, even with an empty note
- the application matches production and the current submission rules

## v0.10.402 (2026-09-25)
- Fix: the campaign plan says follow-ups are off when they are, lists only the warm-up touches that are on, and no longer promises to leave existing connections alone when the campaign includes them (#1414)
- Fix: show_status and scheduler diagnostics quote the follow-up count the plan quotes (the tier-capped setting, or off), and a stored "off" switch shows as disabled (#1414)
- Fix: the local scheduler, send_followup and suggest_next_action keep a campaign to its follow-up count: its own setting under the tier ceiling (Free 2), none when follow-ups are off (#1414)
- Fix: on a hosted account, campaign delete and archive ask the workspace first, read the campaign back, and say plainly when the workspace still has it; retry_failed and repair_queue say they have no hosted route instead of changing only this computer's copy (#1415)
- Fix: a job-search first message never claims the company is hiring without a hiring signal, never reuses persona words, and asks a hiring manager for a short call (#1416)
- Fix: our message is told by is_sender first in the reply dedup and the inbox
- Fix: a post claims nothing about the author that the author did not give
- Fix: keep the brand plan per workspace and name it on the push
- Fix: a neutral example name in the self-filter docstring and test
- Fix: research what the user sells, for a sale only; a cleared list stays cleared

## v0.10.401 (2026-09-25)
- Fix: directories stop advertising voice memos and a sales-only SDR
- New: a queued PR hears what would park it before its turn
- Fix: keep the restatement rule on one line
- New: the session names a user idea's stage in notes the user can read
- New: a won close records its deal value; crm_sync pulls closed-won deals from HubSpot
- Fix: the flush holds its own BackendClient instead of the swappable linkedin factory
- New: every MCP tool call on the client is a tool.called record, batched to the workspace

## v0.10.400 (2026-09-25)
- the decision ledger lands at SCHEMA_VERSION 16
- Fix: skip Sales Navigator fields on a Premium search seat
- Fix: a refused backend unlink is reported and changes nothing locally
- New: the local campaign agents read the numbers, and each decision is scored
- New: every message row knows its prompt, version, model and variant; an A/B winner passes a test
- New: hosted show_status and signals read the cloud's learning loops (#1211)

## v0.10.399 (2026-09-25)
- Fix: a job-search ICP never targets the role the user wants; the title goes to every persona's exclude list (#1338)
- Fix: 'unsafe for your account' is not a safe claim
- Fix: a job-search ICP never targets the role the sender wants (#1338)
- New: the warning pattern fails the warning, not the pace sentence
- New: the session waits for the claim ack in the foreground; the tool's footer is expected
- Fix: a chat the seat can never reach ends the reply instead of being retried or read as success
- mark the backlog rows that are live
- plan index and the umbrella outcome #1294
- slice 4 plan, the case loop's progress as stages
- slice 3 plan, the dashboard widget
- slice 2 plan, the evaluator, the user_idea case and questions
- Fix: an archived campaign's replies leave the local list; handoffs and paused stay
- slice 1 plan, intake, store, routes and caps
- the idea widget design
- Fix: logs on a hosted workspace read the cloud's event log
- Fix: the release commit regenerates and stages the tool reference

## v0.10.398 (2026-09-24)
- Fix: the follow-up step lists only the follow-ups the cap lets fire
- New: the model is told not to call the pace safe or unsafe
- Fix: Pro no longer claims a five-account cap the product does not have

## v0.10.397 (2026-09-24)
- New: a campaign carries its goal: create_campaign, edit_campaign, generate_icp and icp(goal_match) take goal= (sell, job_search, hire, partner, buy, research); the ICP and the fit check follow it, and every listing names the six goals (#1153).
- New: a session without an api token records its receipts as issue comments
- Fix: the api's default base is the Cloud Run host
- Fix: its comments name no deploy that does not exist, and a bypass skips only the queue
- New: accept and reply steps quote the founder cohort; launch names the first-week checkpoint
- guard(goal): fail an ICP or fit call without goal=; incident note; changelog (#1153)
- Fix: the plan's warning check loads the guard by path; the tool reference names the plan action
- New: the skill works where gh is not installed
- one use-case source names the six goals in every listing (#1153)
- Fix: observe mode does not let you answer by hand
- New: the backend client sends goal and goal_key (#1153)
- New: create_campaign, edit_campaign, generate_icp and icp take goal (#1153)
- wip(plan): campaign plan twin, plan in create/launch, monitor read-only, inspect waiting
- New: local ICP and fit prompts follow the goal; sell unchanged (#1153)
- name the push by its function, not its path
- New: the goal table, twin of the api's; research is an intent (#1153)
- New: the report and profile viewers name people as links too
- New: every found person is a link with a reason
- implementation plans for the campaign goal, one per repo (#1153)
- Fix: keep setup_profile in the visible head of the instructions
- design for a campaign that carries its goal from the first field
- New: export the tool reference the site's docs render
- the dashboard's main is protected by its own ruleset, not github_protection.py
- every agent document states the pace as a feature
- New: the instructions state the pace and how to talk about it
- New: the queue serves heylead-dashboard; a blocked-main alert names its repository
- pace is a feature (Outcome 1)
- Fix: a timeout is proven by an event, not a stopwatch (client twin)
- what happens after launch — design for the new-user frictions of 24 Sep
- Fix: clawhub keeps its tool count next to the definition sentence
- New: every listing carries the facts from one module
- Fix: a stamp is checked between two clock readings (client twin)

## v0.10.396 (2026-09-24)
- Fix: the client's size cap skips docs/, as the api's does
- Fix: the orchestrator reads the api from origin/main and hands roles the excerpts
- the curl line on one line; a second exit 2 is owed
- Fix: the skill names both repos' merge paths, keeps evidence links through the privacy gate, and handles every case_api exit code
- New: a PR that names a case carries its Case section
- New: the skill: evidence, JTBD, result, three rounds, prototype, then the fixing rules
- Fix: the deliverable fence is four backticks so inner fences survive; id role token; Dissent re-sends result
- Fix: roles answer in one parseable JSON block plus a deliverable; question ids; privacy sentence asserted verbatim
- New: four read-only roles that argue in the AskUserQuestion shape
- Fix: fold in review — network errors, non-JSON bodies, optional httpx
- New: the one script that reads, claims, moves and receipts a case
- case loop, four slices: board, skill and roles, cloud trigger, outcome read-back
- case loop design: one board, a ✅ trigger, four roles, prototype before code
- New: a park alert names the PR's branch, so its owner is known
- Fix: stamp the head and the merge commit with the merge-queue status (api twin)
- Fix: the mirror job exports the tag's tree with main's tooling
- Fix: a pending handoff keeps its reason after the prospect writes again
- New: the mirror job pushes over a deploy key; the public repo releases itself

## v0.10.395 (2026-09-24)
- New: the polish pass reads back warm-up comments and inbound DMs
- New: the public repository follows every release on its own
- New: one open PR per product outcome, enforced by outcome_gate
- New: post parked PRs and merges that bypassed the queue to Slack
- Fix: who sent a message is is_sender first, our id only as a fallback
- Fix: hold only a live campaign, and only on campaign-level evidence
- the skipped-run fix is verified in production; the shape came from #461
- Fix: a skipped run cannot take the waiting slot; the group sits on the job
- Fix: signal_sent_at lives in timeutil, so async code may call it
- Fix: a signal keeps the send time, and its message is stored at it
- Fix: re-run cancelled CI at the run's path, with the token that may
- Fix: comment mining records the date of the post a comment sits under

## v0.10.394 (2026-09-23)
- Fix: CISO and CIO read as the titles they abbreviate
- the gone-chat fix is verified in production
- the id decode is proven for activity ids only
- Fix: a signal citing a LinkedIn post carries the post's date, and activation declines a stale or undatable one
- Fix: one title matcher, so the client reads "CTO" as Chief Technology Officer

## v0.10.393 (2026-09-23)
- Fix: a handoff stays in view until a person acts (client twin)
- Fix: stop at the first refusal; guard tests carry controls
- Fix: the gate refuses a reply the coordinator hold would refuse
- Fix: the chat-404 rule sees bare and tuple handlers, and only the try that holds the read
- Fix: forget a stored chat id that 404s, on the reply lanes too
- the gone chat was swallowed at the source, not only one layer up
- Fix: a gone chat reaches the code that decides what it means
- Fix: read the head from the ref, not from the pull request
- the provider-id fix is verified in production
- Fix: Verify chat existence before generating reply
- Fix: a cancelled shard is not a verdict
- Fix: install the versions this repo names, not the newest

## v0.10.392 (2026-09-22)
- Fix: a stored provider id is read from both places it lives
- Fix: a stored booking link is the same action as one in their message
- Fix: a phone number or their own link is an action, not a wait
- Fix: a lost head race on update is retried, not parked
- Fix: the client reads the same rules table as the cloud
- Fix: a quiet or unfinished agent does not freeze a campaign
- Merge the queue's branch update
- Fix: the cross-repo digest is over source bytes, not the AST
- Fix: stand aside instead of holding the conversation

## v0.10.391 (2026-09-21)
- Fix: the verdict reads the configured checks, not a default bound to the api's
- Fix: every prompt renders the whole voice signature through one renderer
- record the Slack surface split (#heylead-reports vs HeyLead Agent DM) (#425)
- New: open claims and the files of open fix PRs reach the model
- backlog reflects #426, v0.10.390 and heylead-dashboard #120
- brand foundation, landing copy, design system and backlog for the heylead.dev redesign
- what it would take to tell recipients an AI wrote the first message

## v0.10.390 (2026-09-21)
- Fix: the monthly ICP cap no longer stops a hosted account
- say which approval mode is on, and draft the Connectors Directory application

## v0.10.389 (2026-09-20)
- Changed: HeyLead now serves 22 tools by default instead of 47. Brand and
  content, signals, profile editing, bulk import, CRM sync, email, the shared
  network pool, knowledge, partner tracking and the local repository agent are
  served only when the client is started with HEYLEAD_TOOLS=all in its
  environment. Nothing was renamed or removed: set the variable and you have
  exactly what you had before. A shorter list costs the model less context on
  every turn, which is why this is the default.
- Correction to the v0.10.388 note below: it named two tools, inbox_read and
  contacts_read, that do not exist. The twelve tools added in that release are
  named here instead.

## v0.10.388 (2026-09-20)
- New: reading and changing are separate tools, so a client can look without
  being able to send. Twelve tools were added and none renamed or removed:
  accounts, answer_inbox, brand_progress, campaign_status, partners,
  prospect_view, restore_profile, scheduler_status, tune_signals,
  update_contact, update_knowledge and update_network. Every name you already
  use still works, and an action asked of the wrong half says where it moved.

## v0.10.387 (2026-09-20)
- Fix: a refused push still pulls the cloud statuses down (#417)
- record the four decisions (build, two scopes, approval default, Team org)
- merge main
- design for OAuth, the read/write tool split and approval mode

## v0.10.386 (2026-09-20)
- Change: check_replies now says in its description what it records — it marks an invitation accepted, moves an outreach to replied, stores the messages and sets opted-out when someone asks not to be contacted — so your AI client knows it changes things, and that it never sends
- Change: edit_campaign's description says that empty fields keep their current value, what each group of settings is for, and that it edits settings only: it sends nothing and adds no prospects

## v0.10.385 (2026-09-20)
- New: seed a campaign from named people, with no search
- the push gate is verified in production (#408)

## v0.10.384 (2026-09-19)
- Fix: the laptop does not bulk-push into a cloud-owned workspace (#403)

## v0.10.383 (2026-09-19)
- Fix: the inbox tool told your AI client it only reads, although replying and approving a drafted reply send a LinkedIn message. A client that runs read-only tools without asking could send without your say-so. It is now marked as sending, and its description says which actions only read

## v0.10.382 (2026-09-19)
- Fix: the edit_campaign description now says the default sending window (weekdays 08:00-22:00) is in your own timezone, and London only when your timezone is unknown. It said London for everyone, which has not been true since 19 Sep

## v0.10.381 (2026-09-19)
- public docs stop advertising voice memos, which are off by default and unused
- README, SKILL and clawhub state what Stripe charges and what the code limits

## v0.10.380 (2026-09-19)
- Change: campaigns send only in business hours unless you switch that off: Monday to Friday, 08:00-22:00 in your own timezone when your workspace has not set a window. show_status now names only a campaign that switched business hours off, and the create_campaign / edit_campaign docs say it is on by default

## v0.10.379 (2026-09-19)
- Fix: check_replies no longer says a declined outreach is closed when it is not. HeyLead's cloud answers a "no" with a short, polite close and then closes the outreach; the reply line now says so
- Fix: Needs attention lists a declined reply whose closing message could not be sent ("Declined, closing reply unsent") or that is held for you ("Declined, held for you"), and an unanswered engaged reply, as the dashboard already does
- Fix: asking HeyLead to reply to someone who said no no longer marks them opted out (which stopped all future contact); the cloud sends the polite close instead
- Change: in show_conversation, the reply move HeyLead chose for its own message shows as "[our move: ...]"

## v0.10.378 (2026-09-18)
- Removed an unused LinkedIn webhook path. Replies and accepted invitations were already detected only by check_replies, so nothing changes in behaviour.

## v0.10.377 (2026-09-18)
- Fix: on hosted accounts, show_status, suggest_next_action and the daily digest now show the daily and weekly invitation limits your HeyLead backend actually enforces for your LinkedIn seat, instead of a number built into this client (it could read "0/80 today" on a seat stopped at 20)

## v0.10.376 (2026-09-18)
- Change: new campaigns start with voice memos off (voice_mode='text_only'). Pass voice_mode='mixed' to turn them on for a campaign. Existing campaigns keep their setting

## v0.10.375 (2026-09-18)
- New: every tool tells your AI client whether it only reads or can act, so a client can ask before anything is sent, published or deleted; six tools are read-only (show_status, analytics, inspect, suggest_next_action, icp, inbox)
- New: HeyLead's description to your AI now covers every job it does, not only sales: recruiting, user-interview and research recruitment, job search, investor and partner outreach, vendor scouting, event invitations and posts. It also says which message sets are complete: selling and buying are; recruiting and partner outreach share the selling templates, so give those a clear project_brief
- Fix: docs no longer advertise copilot mode, which was removed; a campaign stays a draft until you launch it
- Fix: `heylead://capabilities` reports the real number of tools
- The PyPI source package now contains only the package itself

## v0.10.374 (2026-09-17)
- Setup now names the selected workspace and explains which LinkedIn seat sends.
- Hosted setup points to campaign launch and identifies the client to the dashboard.

## v0.10.373 (2026-09-16)
- Fix: a setup message copied inside one of your HeyLead workspaces now signs HeyLead into THAT workspace, so it works with that workspace's own LinkedIn seat instead of your default workspace's; setup says which workspace it landed in, and says so too when it could not find out (heylead-api #601)
- Fix: when the workspace HeyLead is using is no longer available — you left it, or it was deleted — the error now names the way out (`organization(action='list')`, then switch) instead of repeating "Organization not found" on every call
- Fix: `organization(action='create')` only switches you to the new workspace when it actually got one back, instead of clearing your current workspace and reporting a switch that did not happen

## v0.10.372 (2026-09-15)
- Fix: every LinkedIn tier shares one invitation ceiling — 20 a day, against the hosted 100 a week. Sales Navigator buys search depth and InMail, not a bigger invitation allowance: a real SN seat was refused by LinkedIn at 336 invitations over a rolling week.

## v0.10.371 (2026-09-15)
- Fix: the laptop no longer pushes cloud-owned outreach funnel state.
- Fix: a newer cloud decision can correct a stale locally closed outcome, while opt-outs remain terminal.

## v0.10.370 (2026-09-14)
- Fix: the objection cards behind reply handling carry short, concrete hooks drawn from the buyer profile instead of abstract phrasing; measured on replies, they beat sending no card (heylead-api #577)

## v0.10.369 (2026-09-14)
- Fix: a prospect's job title is read the way LinkedIn writes it -- a headline of roles, slogans and employers -- so "Vice President of Engineering" reaches the CTO card instead of the founder's, "Director, Product Management" reaches the product card, and a past role or a "founders office" no longer borrows a buyer's card (heylead-api #574)

## v0.10.368 (2026-09-14)
- Fix: signal activation, inbound handling, live threads and referrals pick a campaign with one matcher. A signal with no ICP overlap can only fall back to a campaign that has an ICP, and a campaign with discovery off or limited to existing connections is never a target on any path (#361)

## v0.10.367 (2026-09-14)
- Fix: buyer titles written with "of" ("VP of Engineering", "VP of Product", "Director of Marketing") and twenty-one more real decision-maker titles (Chief Commercial Officer, Head of Growth, Head of HR, Chief Technical Officer, Chief Transformation Officer, ...) now match their buyer-role card; a quarter of contacted prospects had been getting none (heylead-api #567)

## v0.10.366 (2026-09-14)
- Fix: the buyer-role cards behind ICP generation and goal matching carry their original short, concrete messaging hooks again (for example "benchmark comparisons", "ROI clarity"). The rebuilt v2 wording had been abstract consultant phrasing; measured on invitations, the concrete hooks beat sending no card at all (heylead-api #558)

## v0.10.365 (2026-09-14)
- Release version bump: the same code as v0.10.364, cut by two sessions a minute apart. The changes are listed under v0.10.364

## v0.10.364 (2026-09-14)
- Fix: HeyLead no longer records a message as sent when it was not. A follow-up that could not go out — no LinkedIn connected, the campaign missing, no email address for the prospect — was counted as outreach in your daily plan and your dashboards. It now shows as not sent, and is planned again. A DM whose delivery LinkedIn could not confirm now retries on the next tick, which is what its message always promised (#354)
- Fix: when booking a meeting fails because HeyLead has no access to your calendar, you get the link that grants it instead of a generic failure. `create_calendar_event` was defined twice and the older version won (#356)
- Fix: title and keyword matching compares whole terms, so "CTO" no longer matches inside "director" and the nineteen remaining substring matchers stop pulling in people who do not fit (#356)

## v0.10.363 (2026-09-14)
- Change: HeyLead sends from the cloud only. `generate_and_send` and `send_message` (followup, reply, voice, inmail) no longer send from your machine when the cloud owns sending — your campaigns send on their own, and `campaign(action='launch')` starts a deliberate send. `send_message(action='delete')` still works, so you can still undo a message you just sent (#350)

## v0.10.362 (2026-09-14)
- Change: the sales-methodology knowledge base is rebuilt from 22 sales and copywriting books. 383 technique cards, each one principle in its own words with a chapter citation, and 68 buyer-role cards covering 17 roles across four stages. ICP generation and goal matching read the new cards (#352, heylead-api #491)
- Fix: the 20 objection cards were empty, so a negative reply got no help from the knowledge base. They now carry real angles drawn from the linked techniques (#352)
- Fix: an invented "+15-30%" impact figure no longer appears on any card (#352)
- Fix: when a reply is recognised as a particular objection, HeyLead now answers that objection. It used to pick whichever technique shared the most words with the reply, so a price objection could be answered with something else entirely (#352)

## v0.10.361 (2026-09-14)
- Fix: `scheduler(action="report", hours=24)` now actually sets a daily report interval. It reported success and left the stored interval unchanged, because 24 — the default for the shared `hours` argument — was being used to mean "no interval given", and 24 is itself a valid interval (#351)

## v0.10.360 (2026-09-14)
- New: `knowledge` tool (hosted accounts): list, add, remove, refresh or search the sources that ground generated messages: your website, campaign briefs, uploads and anonymised reply-winning messages. HeyLead now has 35 tools (#327)
- Change: hosted invites, DMs, follow-ups, InMails, emails and replies are drafted from evidence retrieved from that knowledge, and a name the evidence grounds is no longer treated as invented (heylead-api #359, #360, #370, #371, #385)

## v0.10.359 (2026-09-13)
- Fix: when HeyLead refuses a LinkedIn action for the active workspace, you now see the server's reason (e.g. this workspace has no LinkedIn of its own, or your role cannot send) instead of "No LinkedIn account connected." (#349)

## v0.10.358 (2026-09-13)
- New: set a weekly meetings target per campaign with `edit_campaign(weekly_meeting_target=N)`; the daily report reads it as that campaign's Key Result, and 0 means no goal this week (#345)
- Fix: invite notes and DMs written in Chinese, Japanese or Thai are no longer refused as unreadable — those scripts do not put spaces between words (#348)
- Fix: the first message in a LinkedIn thread is written as an intro rather than a follow-up, and outgoing text keeps real spaces so it wraps on mobile (#344)

## v0.10.357 (2026-09-12)
- Fix: a first-time self-hosted LinkedIn connect no longer offers Unipile's cookie login, and a reconnect after a dead session keeps it (#341)
- Change: new campaigns follow up on days 1, 3, 7, 14 (#340)
- Fix: sync no longer stands down for a campaign the host omitted (#339)

## v0.10.356 (2026-09-11)
- New: status replies (show_status, campaign, analytics report, suggest_next_action) end with a link to the matching heylead.dev/dashboard page
- New: on hosted accounts those replies attach a PNG snapshot card of the dashboard state as a second content block
- New: `"dashboard_snapshots": false` in ~/.heylead/config.json keeps the link and drops the snapshot image
- Change: requires mcp>=1.10 (structured_output=False for tools that return an image)
- New: link status replies to the dashboard and attach snapshot cards (#337)
- Fix: ignore invite notes in the 24h conversation gap (#336)

## v0.10.355 (2026-09-11)
- Fix: first-run setup names the real buttons and the dashboard's Chat client setup message, and every setup message promises about 2 minutes (#331)
- Fix: a JWT pasted for another service can no longer replace a working HeyLead setup; a new token is checked before it is stored, and switching accounts drops the old workspace (#331)
- Fix: show_status tells a never-connected workspace to connect LinkedIn instead of saying its session expired (#331)
- Fix: MCP clients see HeyLead's own version, and docs state the real tool count, install command, privacy split and launch semantics (#331)
- Fix: trust the hosted LinkedIn composer on tier redetect (#332)
- New: exclude competitor employers from campaign outreach (#334)
- New: inspect can review a hosted campaign-stall watch (#335)

## v0.10.354 (2026-09-11)
- Fix: Sales Navigator and Premium use their own invite pace
- Fix: require campaign_id to clear a coordinator hold
- New: proxy hosted journal and clear coordinator holds

## v0.10.353 (2026-09-11)
- Fix: normalise the action before the viewer gate

## v0.10.352 (2026-09-11)
- New: skip existing connections by default; a founder is always a decision maker

## v0.10.351 (2026-09-10)
- Fix: send Unipile's Sales Navigator seniority names, not our keys

## v0.10.350 (2026-09-10)
- Fix: read a workspace seat's identity from its accounts entry, never /users/me

## v0.10.349 (2026-09-10)
- Fix: an ICP or campaign speaks as the workspace's seat, not the laptop
- Fix: a scoped conventional prefix renders as a Fix/New bullet

## v0.10.348 (2026-09-10)
- Fix: real reference titles, persona aliases, one seniority vocabulary

## v0.10.347 (2026-09-10)
- The published tree no longer ships live-campaign names, emails, or LinkedIn slugs in tests and comments
- Fix: a hosted pause can unpark because last_attempt_error now reaches the cloud (#320)

## v0.10.346 (2026-09-10)
- Fix: the PyPI-rollback reinstall hint uses this checkout, not a hardcoded path
- The published tree no longer ships internal audit notes or client identifiers

## v0.10.345 (2026-09-10)
- Fix: leaving observe resumes campaigns in the cloud; a failed cloud
  call names a command that actually retries it (#319)

## v0.10.344 (2026-09-10)
- New: brand_strategy(action="set_photo_library", focus="<folder>") lets
  brand-calendar posts attach the photo from your own folder that fits the
  post. Personal and family photos are never used, the previous post's photo
  is skipped, and any miss (including a photo LinkedIn rejects) posts text
  only. Local posting only: cloud-published brand posts stay text only (#318)
- Fix: local campaign copies follow pauses and archives made in the cloud, so
  the periodic push no longer resends "active" for them (#317)
- Fix: status shows the hosted weekly cap, free-tier caps, pause wording,
  campaign defaults and migrations as they really are (#316)
- Fix: partner reminders send body_html to the hosted proxy (#315)

## v0.10.343 (2026-09-10)
- New: create_campaign and edit_campaign take campaign_type — outbound or
  job_search (#306)
- New: the goal ↔ ICP judge runs where campaigns are made (#312)
- Fix: a job-search campaign never books a meeting, auto-replies, enrols a
  referral, or takes an inbound reply (#313)
- Fix: BackendClient keeps a relation's connection date (#311)

## v0.10.342 (2026-09-10)
- New: replies to comments on your own posts are drafted for you and wait
  in the inbox. inbox(action='comment_drafts') shows them as LinkedIn will
  render them; approve_draft sends one (optionally edited), discard_draft
  throws one away. Nothing is sent without approval (#309)

## v0.10.341 (2026-09-10)
- fix(replies): 14-day auto-book window, and advance revisit by threads asked (#310)

## v0.10.340 (2026-09-10)
- fix(agents): book only a prospect's slot, and close the leftover review holes (#307)
- Exclude existing 1st-degree connections (client) (#283)
- KB port + goal↔ICP match (client) — task 07 (#281)
- fix(agents): unknown reshares are not own voice, and a hold actually stops work (#305)

## v0.10.339 (2026-09-09)
- New: in-process agents default to act. Unset campaign flags apply
  decisions; edit_campaign(...="observe") persists the mode so clearing
  keys does not turn an agent back on (#304)
- New: product() can patch this HeyLead git checkout and open a PR.
  Cloud workers and uvx installs without .git refuse. Never from the
  send path (#304)
- Fix: commons notes write through the async DB bridge, so
  write_commons persists on the event loop (#304)

## v0.10.338 (2026-09-09)
- New: a reply to a comment now threads under the comment it answers, and can
  @mention the person so LinkedIn notifies them. Every reply used to land as a
  new top-level comment, and a name in the text was just text (#303)
- Fix: a freshly started server no longer fails on the first tool that needs
  the LinkedIn account. The account id was read on the event loop, which the
  database layer refuses; it cached after one success, so the error landed on
  whichever call happened to be first. 67 call sites, plus a check that stops
  the pattern returning (#295, #299, #300)
- Fix: every reply path uses the whole thread (#264)
- Fix: observe is log-only, and a failed book is a hold (#302)
- Fix: switch the cloud off before local sending starts (#273)
- New: one seniority vocabulary, enforced in scoring and the Classic filter (#274)
- New: Skip vs Stop — structured reasons and real terminal statuses (#278)

## v0.10.337 (2026-09-09)
- Fix: create_post no longer fails on a freshly started server. It read the
  account id on the asyncio event loop, which the database layer refuses, and
  the read caches after it succeeds once — so the error only appeared when
  create_post was the first thing in a process to want the account, which is
  exactly what a just-restarted MCP server is (#295)
- Fix: reply detection now reaches threads that scrolled off the recent inbox
  page; each sweep asks LinkedIn directly for a rotating slice of 15 open rows
  not on the page (#296)

## v0.10.336 (2026-09-09)
- Fix: a prospect deleted on this machine now leaves the hosted store too.
  The backend has accepted deleted_outreach_ids on the sync push since
  August and the client never sent the field, so a prospect the sendable-queue
  repair removed here stayed alive in the cloud and the very next pull put the
  row back — 577 hosted outreaches against 50 local. Each deletion now records
  a tombstone, the ids travel in their own trailing chunk on the next full
  sync, and until that push lands the pull refuses to re-adopt them, so a
  deleted prospect cannot return in the window between the two (#276)
- Fix: the post writer sounds like you again. A reshare is now recognised
  wherever a post is fetched and kept out of voice analysis, so someone
  else's words no longer shape your voice signature; drafts are judged as
  posts against that real signature; and the writer is shown your own posts
  as examples. no_go is also read as whole terms instead of being split on
  commas (#286)
- New: attach an image to a post (#289)

## v0.10.335 (2026-09-09)
- New: brand_strategy(action="set_summary", focus="...") sets the About
  section to exactly the text you pass, the way set_headline does for the
  headline. execute and makeover write model-generated copy, so a summary
  you had already written could not be applied from HeyLead at all. Only
  surrounding whitespace is trimmed, so paragraph breaks survive, and text
  over the 2600-character LinkedIn limit is refused rather than clipped.
  Both actions now share one write path (#282)

## v0.10.334 (2026-09-09)
- New: after each sibling loop a coordinator upserts a digest and
  beat. inspect(action='commons') shows it; act can persist a
  campaign hold. edit_campaign(enable_coordinator_agent=on).
  Never sends LinkedIn (#279)

## v0.10.333 (2026-09-09)
- New: in-process agents leave an inspectable commons — a heartbeat after
  every loop, and one short note per run for the next tick.
  inspect(action='commons') shows beats, live notes, and who went dark
  (#275)

## v0.10.332 (2026-09-09)
- New: brand_strategy(action="set_headline", focus="...") sets the LinkedIn
  headline to exactly the text you pass. execute and makeover both write a
  model-generated headline, and the headline A/B test is off, so a headline
  you had already decided on could not be applied from HeyLead at all. The
  write goes through the normal profile-change path, so it is logged and
  restorable with profile(action="restore"), and it is refused over the
  220-character LinkedIn limit instead of being silently clipped (#263)

## v0.10.331 (2026-09-09)
- New: edit_campaign can turn the reply, strategist, and closer agents
  to act, off, or observe. Hosts no longer have to invent those kwargs
  (#272)

## v0.10.330 (2026-09-09)
- New: inspect(action='jobs') lists pending scheduler jobs and recent
  gated-job refusals, and explains observe / cloud ownership when the
  queue is empty (#271)

## v0.10.329 (2026-09-09)
- New: host docs now tell Cursor/Claude/OpenClaw to call inspect()
  before sending when someone asks who is held, and to reply through
  send_message rather than inventing act-flag kwargs. OpenClaw
  quickstart uses target_description (#270)

## v0.10.328 (2026-09-09)
- New: inspect() is a read-only digest of operator holds, today's
  strategist replans, hot-lead closer decisions, and recent reply skips
  (#269)

## v0.10.327 (2026-09-09)
- New: a book-only hot-lead closer can place a Google Calendar meeting
  after a book intent or calendar sentiment, and only when the attendee
  email and an ISO start time are already in the thread. Observe holds so
  the auto-reply does not also fire; act with enable_hot_lead_closer=on
  (#268)

## v0.10.326 (2026-09-09)
- New: a signal-interrupt strategist replan can rewrite leftover daily-plan
  actions after a buying signal, invite acceptance, or first reply. Morning
  actions that already ran stay on the ledger. Observe is the default; act
  with enable_strategist_replan_agent=on. One replan per outreach per day
  (#267)

## v0.10.325 (2026-09-09)
- New: a short-loop reply exception agent can hold an ambiguous campaign
  reply for a human instead of auto-sending. Observe is the default; act
  with enable_reply_agent=on. Operator replies still skip the agent (#265)
- New: after generate_icp saves, a research loop previews who persona 1
  matches and can keep, recommend, or apply a titles/locations/industries
  patch. Observe is the default; act with enable_icp_research_agent=on.
  Failure keeps the saved ICP. No campaign or outreach rows (#266)

## v0.10.324 (2026-09-09)
- Fix: a message deleted locally now leaves the hosted store too. The
  backend has accepted deleted_message_ids on the sync push since the
  phantom-reply repair, but the client never sent the field, so a row marked
  deleted here kept riding up as a live message and stayed on every hosted
  timeline and counter. Deleted rows now travel as deleted_message_ids in
  their own trailing chunk (#259)

## v0.10.323 (2026-09-08)
- Fix: the cloud pull mints a local row for a dashboard-born campaign with a
  blank ICP (the campaign list carries no ICP body), and the next push sent
  that blank to the backend, which wrote it over the campaign's real ICP,
  settings and context. Every hosted discover/refill for the campaign then
  failed with "Campaign has no valid ICP JSON" and the invite queue starved.
  Blank icp_json/config_json/context_json are no longer sent; twin of
  heylead-api #212 (#258)

## v0.10.322 (2026-09-08)
- Fix: after an invitation sent WITH a note, the local scheduler's first
  message is now follow-up #1 over the thread the note opened, not a second
  cold opener. LinkedIn delivers the note as the thread's first message on
  acceptance, so the opener prompt re-introduced the sender and re-pitched
  the same hook. The follow-up tool's one-day gap no longer counts the note
  as a message, so the first follow-up goes out on acceptance. Without a
  note nothing changes; twin of heylead-api #209 (#257)

## v0.10.321 (2026-09-08)
- Fix: the cloud pull saved every hosted message under a fresh local id, and
  the next push handed that copy back to the backend as a new message, which
  stored it as a second "dm" row with no chat. One invite note and one real
  DM read as four "dm sent" on the dashboard, and the DMs counter read 128
  against 5 real sends (264 echo rows in one workspace, 183 of them invite
  notes re-typed as DMs). Pulled messages now keep the hosted id, the hosted
  send time, and the invite-note format; the push carries the format the
  backend has always looked for (#256)
- Fix: ICP scoring matched industry, location, keyword and pattern terms as
  substrings — "it" inside "hospitality", "uk" inside Ukraine, "us" inside
  Russia — so the include and exclude lists both fired on the wrong people.
  All four matchers now use whole-word matching, as titles and seniority
  already did (#255)

## v0.10.320 (2026-09-08)
- Fix: campaigns created in the cloud now appear on this machine. The pull
  carries no campaigns and refused every row whose campaign was not already
  local, so a cloud-born campaign could never materialise and its rows were
  re-fetched and re-discarded on every pull — 82% of the payload on the live
  install, including an actively sending campaign. Active and paused
  campaigns are now adopted; archived ones are still refused, so a deleted
  campaign is never resurrected
- Fix: a pull that drops rows says so, next to the sync freshness lines,
  instead of counting them into a debug log nobody reads
- Fix: "Pull failed: " with no message. httpx raises timeouts with no args,
  so the one fact about the failure was missing; the exception class is now
  named

## v0.10.319 (2026-09-07)
- Fix: resume tool text now quotes the cloud's 409 reason. The daemon already
  logged why an archived campaign could not resume; the model still saw
  "Could not sync". A refused resume now prints "The cloud refused: {detail}"
  so the next action is unarchive, not another resume

## v0.10.318 (2026-09-07)
- Fix: the website tools act on the workspace you have selected, not your
  default one. `signals(action='website_setup')` and
  `signals(action='website_stats')` built their own request without the
  workspace header, so with a second workspace selected they read and wrote
  the default workspace's tracking snippet and stats. Setup now also prints
  the excluded paths the service reports, and a viewer who may not run setup
  is shown the existing embed code instead of an error
- Fix: when the cloud refuses a campaign action, the daemon log now says why.
  The service now declines to resume an archived campaign ("unarchive it
  first"); before, that arrived as a bare "failed: 409" indistinguishable
  from any other failure, and it took the service's own request log to tell
  a refused resume from an accepted one

## v0.10.317 (2026-09-07)
- Fix: a daily invitation limit of zero can no longer spread from one day to
  the next. v0.10.316 stopped it being written, but each new day copies the
  previous day's limit, so a zero already stored seeded today, and today would
  have seeded tomorrow — it outlived the fix that stopped producing it. A
  stored zero is now ignored when the day rolls over; a real limit still
  carries forward untouched

## v0.10.316 (2026-09-07)
- Fix: the invitation limit on the dashboard is the one the scheduler keeps.
  It showed a fixed 30 that belonged to no account — a Premium seat is allowed
  50 — so the health score treated 28 invitations as nearly a full day, marked
  the account orange and advised slowing down when it was a little over half
  way. The same number is now read from the account's own allowance
- Fix: "Invitations sent today: 3/0". When the service does not state a daily
  limit it sends nothing at all, and that emptiness was stored as a limit of
  zero and then carried forward each day, so the figure never recovered on its
  own. A missing limit now leaves the last real one in place
- Fix: "what's next?" and the dashboard no longer disagree about the
  acceptance rate. One divided today's acceptances by today's invitations,
  which compares two different groups of people — an invitation accepted today
  was sent days ago — so it read 0% beside a real 24%
- Fix: the permanent "Stats drift — numbers may be inaccurate" warning is
  gone. It compared every invitation ever sent against counters that reset
  each month, so the two could only agree in an account's first month. A
  permanent warning is worse than none, because it teaches you to skip
  warnings. It now compares figures describing the same window, and stays
  quiet rather than guessing when the service cannot supply them

## v0.10.315 (2026-09-07)
- Fix: a brand post that published successfully is no longer reported as
  failed. The tool posted to LinkedIn, logged it, marked the action complete,
  and then crashed on the next line — and because the crash was caught by the
  handler below, it returned "Post generated but publish failed" with the
  draft attached. Anyone who followed that advice and pasted the draft in
  posted the same thing twice, and the "N of M actions completed" progress
  read as stalled while the posts were going out fine
- Fix: a prospect who asks to stop is marked opted-out again. The reply
  handler crashed before it could record the status, so the outreach stayed
  open with nothing showing they had asked. The same crash also skipped the
  status update after an ordinary reply, so recent conversations could sit at
  a stale stage. It only struck from the second reply onward in a thread,
  which is why it looked intermittent

## v0.10.314 (2026-09-06)
- Fix: the dashboard stopped answering from a stale local copy while the
  service was healthy. show_status read the daily invitation limit with a
  default that only applies when the field is missing, but the service sends
  it as an explicit null, so the null reached the health score and crashed it.
  The crash was caught by a broad handler that treats any failure as "backend
  unreachable", so every run silently fell back to the local mirror and
  labelled it "(cached)" — hiding the Needs attention list and Hot Leads
  entirely, and reporting campaign counts from the local copy instead of the
  service
- Fix: the acceptance rate is cumulative again rather than today-over-today.
  It divided invitations accepted today by invitations sent today, which
  compares two unrelated groups — an invitation accepted today was sent days
  ago, and one sent today cannot have been accepted yet. A workspace with 23
  of 95 invitations accepted read 0%, scored 2/25 on health, and was told to
  improve its targeting underneath a real 24%. It now pools the lifetime
  figures the campaign rows already carry, and a quiet day no longer erases
  the rate

## v0.10.313 (2026-09-06)
- Merge pull request #235 from D4umak/claude/campaign-prospect-auto-population-51b834
- Merge pull request #234 from D4umak/claude/hot-leads-format-3626h-95ea96
- Fix: a campaign is topped up whenever its queue runs below target, instead of
  only when it is completely empty. The old rule waited a full day for a single
  search page while the sender emptied the queue in an afternoon, so the deepest
  stock it could ever hold was zero. Set `target_queue_size` on a campaign to
  ask for a deeper bench than the default 50
- Fix: a job title now has to match whole words. "cto" is a substring of
  "successfa(cto)rs" and of "dire(cto)r", so every Director on LinkedIn scored a
  perfect CTO title match and cleared the fit gate — one campaign enrolled 29 SAP
  consultants and a film producer that way. An unreadable title also no longer
  counts as a perfect seniority match
- Fix: a search that has run out of results is retried after a week rather than
  switched off for the life of the campaign — nobody who joined or changed job
  afterwards could previously be found, however empty the queue got
- New: you can now clear a lead off the Needs attention list.
  `prospect(action="dismiss", outreach_id="…")` records it as lost, which also
  takes it out of the Hot Leads count. It asks once before doing anything and
  names who it is about, since a lost outcome counts against the campaign's
  conversion rate. There was previously no way to do this at all: answering the
  person or closing the outreach by hand were the only exits, and on a hosted
  account neither worked — the lead is not in the local database, so every
  attempt came back "Outreach not found". The list now also prints each lead's
  id, which is what you need in order to act on any of them
- Fix: a long wait now reads "unanswered 151d" rather than "unanswered 3626h".
  The Overview strip and the alert email both counted in bare hours with no
  rollover, so anyone left unanswered for months showed a four-digit number that
  took arithmetic to read
- Fix: the suggestions no longer tell you to run commands that do not exist.
  Eleven of them named close_outreach, skip_prospect, reply_to_prospect and
  send_followup — none of which are callable — so following HeyLead's own
  advice returned "unknown tool"

## v0.10.312 (2026-09-06)
- Merge pull request #233 from D4umak/claude/activate-signals-service-f2e68e
- Fix: an anonymous profile viewer's label is no longer treated as an identity.
  LinkedIn labels rather than names them ("Someone at ExampleBank"), and
  normalize_public_slug lower-cased that into a slug, so it reached
  signals.linkedin_id and the hosted backend built `/in/Someone at ExampleBank`
  from it — a URL with spaces — then truncated it to a contact id that merged
  two different people into one row. Such views are no longer recorded as
  signals, which is what the no-sendable-id rule always intended

## v0.10.311 (2026-09-06)
- Merge pull request #232 from D4umak/claude/prospect-outreach-stop-flow-27b1f5
- Fix: a stop made in the admin panel now reaches this client — a dashboard
  Skip or opt-out was previously ignored on pull, so the planner kept the
  prospect queued and the next push argued it back at the cloud

## v0.10.310 (2026-09-06)
- Merge pull request #231 from D4umak/feat/prospect-timezone-and-attribution-window
- New: per-prospect timezone windows and a dedicated reply-attribution window

## v0.10.309 (2026-09-06)
- Merge pull request #230 from D4umak/fix/daemon-help-and-tz-default
- Fix: help flags never start a daemon; timezone falls back to the machine's zone, not UTC

## v0.10.308 (2026-09-06)
- Merge pull request #229 from D4umak/fix/strategist-planner-audit
- Fix: strategist planner audit — attribution, voice memos, local-time windows, per-campaign feedback

## v0.10.307 (2026-09-05)
- New: Versioned Outreach Sync, Phase 2 — the pull applies the cloud's versioned funnel tuple whole (rewinds land with no marker), local facts defer overwrites until pushed, pushes carry base_version (#228)

## v0.10.306 (2026-09-05)
- Fix: an invite note no longer holds the 24h message gap — a fresh acceptance is immediately DM-eligible (#226)
- New: silent-accept sync matches on a provider_id/public_id/name multi-index, backdates accepted_at from the relation, backfills missing contact ids, and alerts a webhook on hot-lead replies (#226)
- Fix: outreaches stranded in 'sending' >30 min are recovered; email overflow only planned when a mailbox is connected; log_action survives FK races (#226)
- Fix: the silent-accept name tier only matches a name unique among relations AND invited prospects; every match records matched_by for audit (#227)

## v0.10.305 (2026-09-05)
- Fix: pull applies a cloud demotion of a voided connection — local invited/connected/messaged mirrors converge, replied+ never rewound (#224)
- New: a dead LinkedIn session reaches the user's screen — 30-min daemon health probe, show_status banner, deduped macOS notification (#224)
- Fix: repair the pre-existing CI baseline — doc tool counts, stale patch targets (#225)

## v0.10.304 (2026-09-05)
- Fix: apply a cloud phantom-DM reset instead of pushing it back (#222)

## v0.10.303 (2026-08-31)
- Fix: apply a cloud phantom-invite reset instead of pushing it back (#220)

## v0.10.302 (2026-08-29)
- New: adopt cloud-created outreaches from the changes pull (#218)

## v0.10.301 (2026-08-29)
- Fix: campaign delete/pause/archive follow the campaign across workspaces (#216)
- Fix: survive cloud messages for outreaches this DB has never seen (#217)

## v0.10.300 (2026-08-28)
- Fix: mirror identity lists on every sibling role_geo pass
- Fix: dismiss off-ICP inbound pitches instead of counter-pitching
- Fix: mirror blank-card geo deferral
- Fix: mirror role keep, location geo, and campaign identity
- Fix: mirror multi-list identity then geo search plans
- Fix: keep identity tokens out of ICP search AND

## v0.10.299 (2026-08-27)
- New: compile profile-signal targeting into ICP and a debug tool
- Fix: show backend job metrics and planner skips in activity

## v0.10.298 (2026-08-27)
- Fix: cancel leftover jobs on sync-only and treat hosted daemon as healthy
- Fix: stop unstructured ICP search dumping places into keywords
- New: stand down the local engine when cloud owns hosted jobs
- New: default hosted campaign sending to the cloud
- Fix: treat accepted_at as DM-eligible and stop logging expected gates as outages

## v0.10.297 (2026-08-27)
- Change: hosted sending defaults to the cloud for every existing and new campaign. This machine no longer takes over when the host is quiet, and no longer covers first-touch InMail or opening DMs. (The local opt-in that followed was removed on 5 Oct 2026: a hosted account never sends from this machine.) Launch no longer enables the local sender.

## v0.10.296 (2026-08-26)
- Fix: reschedule deferred jobs and use IANA business hours

## v0.10.295 (2026-08-26)
- Feat: hosted search uses the Premium/SN pool balancer instead of a pinned account

## v0.10.294 (2026-08-26)
- Fix: stop owner targeting, noisy parks, and comment 422 residue

## v0.10.293 (2026-08-26)
- Feat: organization tool — list, switch, invite, and create hosted workspaces

## v0.10.292 (2026-08-25)
- Feat: monitor action health across every campaign and email a skip firehose

## v0.10.291 (2026-08-25)
- Fix: walk past skip_today so warm-up can still enqueue

## v0.10.290 (2026-08-25)
- Fix: stop leftover local free-tier from blocking hosted comments

## v0.10.289 (2026-08-25)
- Fix: do not plan invite and DM jobs that cannot send

## v0.10.288 (2026-08-25)
- Fix: stop teaching hands-on in invite prompts

## v0.10.287 (2026-08-25)
- Fix: InMail first-touch and the 14-day fallback are on by default again (#213)

## v0.10.286 (2026-08-25)
- Fix: spend leftover daily invite slots immediately after a cap increase (#212)

## v0.10.285 (2026-08-25)
- Fix: hosted profiles are normalized so invite notes see title, company, About, and experience (#211)
- Fix: new campaigns default InMail off; paid seats already send 50 invites a day

## v0.10.284 (2026-08-25)
- Fix: let paid LinkedIn seats send 50 invites a day (#210)

## v0.10.283 (2026-08-25)
- Fix: overnight skip jobs and a below-fit accept no longer hide the opening DM after the 24h note gap

## v0.10.282 (2026-08-25)
- Fix: stop campaign refill dying inside the 44s tick before anyone is enrolled (#208)

## v0.10.281 (2026-08-25)
- Fix: existing DBs stamped at schema v6 now get outreaches.chat_id so planning no longer dies every tick

## v0.10.280 (2026-08-25)
- Fix: invite notes no longer count as already-messaged, so acceptances get a real opening DM
- Fix: refill dedups against stored connections instead of walking relations inside the tick
- Fix: send outcomes, leftover FK deletes, and author-less person signals stay honest and classifiable

## v0.10.279 (2026-08-25)
- Fix: "is this message for me?" replies recheck campaign fit — apologize and stop if it's the wrong person, confirm if it isn't
- Fix: first-touch skips a clear targeting mismatch so we do not send the opening note to the wrong contact

## v0.10.278 (2026-08-25)
- Fix: too-soon DMs, messaged-orphan rescues, and InMail skips no longer look like successful sends
- Fix: sendable-queue deletes and inbound enroll no longer leave FK failures or consumed signals
- Fix: cloud-off-by-choice no longer emails a both-down alert; tick timeouts defer instead of retrying as network errors
- Fix: one Relations pre-check per tick, cached chat lookups, and daily caps checked before the planner enqueues
- Fix: heylead-logs sorts by time, job_executed carries duration, and daemon.err.log no longer duplicates every INFO line

## v0.10.277 (2026-08-25)
- Fix: if the hosted scheduler is on but stops following up, this machine starts sending again — including the opening DM after someone accepts, not only new invites
- Fix: a send from this machine no longer looks like the host coming back, which used to silence outreach for another three hours
- Fix: observe no longer warns that the cloud is still sending when the host has already stood down

## v0.10.276 (2026-08-25)
- Fix: hosted headline A/B attributes each invite and applies the winner (or restores the original) only after LinkedIn accepts the change
- Fix: brand posts are capped by publishes, not completed jobs, on both laptop and cloud

## v0.10.275 (2026-08-25)
- Fix: first-touch email uses the LinkedIn-written draft instead of a separate cold-pitch rewrite

## v0.10.274 (2026-08-25)
- New: collect Reddit, HN, G2, and ATS hiring signals from watchlists
- Fix: referral first-touch email greets the contact and uses the intro, not "there"
- Fix: outbound email binds one healthy mailbox and honors campaign from_email

## v0.10.273 (2026-08-24)
- Fix: answers to our discovery DMs are not inbound buying signals
- Fix: discovery DMs, counter-pitches, emails, and posts now fail closed on the same consulting-speak guard as invites
- Merge pull request #197 from D4umak/release/v0.10.272
- Fix: first-touch notes that cite a 21x stat and sales jargon no longer ship
- Fix: skipped sends stay greppable, and the daemon writes its own JSON log
- Merge pull request #196 from D4umak/release/v0.10.271
- Fix: classified hooks can fire, and network lifestyle posts skip the LLM
- Merge pull request #195 from D4umak/release/v0.10.270
- Fix: the invite uses the best post, and parks no longer look successful

## v0.10.272 (2026-08-24)
- Fix: skipped sends, silent enriches, and forced channel picks now survive into JSON and daemon text logs
- Fix: a tool or job that returns a skip or error string is no longer logged as success
- Fix: heylead-logs can list events, treat outcome=error as an error, and correlate by request id
- Fix: first-touch notes that cite a prospect stat (that 21x) or sales-methodology jargon no longer ship

## v0.10.271 (2026-08-24)
- Fix: a classified pain, tech, or budget post can start outreach even when the model called it thought leadership, and one fresh hook now scores high enough to send
- Fix: profile viewers are matched against campaign segment titles (Head of Product vs Heads of Product), and a viewer is no longer dismissed just because intent came back not relevant
- Fix: network lifestyle posts are no longer sent to the classifier; keyword intent on those posts is recorded so it cannot be overwritten; personal followers are no longer saved as company followers

## v0.10.270 (2026-08-24)
- Fix: a buying signal that cannot act is marked skipped, not successful. The invite uses the best classified post for that person, and a classified hook can send once even when fit stays below 0.3
- Fix: company news attaches to people already in the campaign at that company; a named classified stranger can enroll when discovery is on
- Fix: invite notes no longer invent figures that were not in the post, in-campaign profile viewers are no longer ignored, and lifestyle posts are dismissed instead of actioned

## v0.10.269 (2026-08-24)
- Fix: "drop my colleague a note at …" enrolls that person even when the sender is already marked a vendor pitch
- Fix: a Premium seat may send 22 connection requests a day (15 if the account is confirmed free). LinkedIn's real ceiling is about 100 a week for every plan — the old 12/day cap and the 100-action total were ours, and warm-up used the total before invites could run

## v0.10.268 (2026-08-24)
- Fix: launching a campaign queues the first connection request now, instead of waiting for a later cycle and a 22-minute gap
- Fix: a prospect whose Open Profile flag was never stored can get a connection request again. The previous check treated "unknown" as "not allowed to invite", so the queue looked idle

## v0.10.267 (2026-08-24)
- Fix: a later "have you reached out to Jordan?" nudge enrolls that person even when the email was in an earlier message, the referrer's campaign is gone, or the host owns sending

## v0.10.266 (2026-08-24)
- Fix: a campaign that names a product (open banking, IDSP, Right to Work) no longer fills from a directory of generic CEOs, and a name-only profile no longer clears the send line
- Fix: after an InMail is refused, that person can get a connection request the same day instead of sitting unused for 24 hours
- Fix: starting a campaign no longer waits on uploading every other campaign to the host
- Fix: a hosted account is not limited to one campaign / 30 people by a leftover local free-tier flag; a draft does not use the free campaign slot
- Fix: this machine no longer stands down for a host that never actually sent — a routine upload no longer resets the wait, and if nobody has been contacted after 15 minutes the connection requests start here
- Fix: a Premium seat no longer holds every prospect for InMail first. Only Open Profile members go that path; everyone else gets a connection request. A refused InMail now records which campaign it belonged to, and the host's error text is kept so the next refusal is readable

## v0.10.265 (2026-08-24)
- Fix: a LinkedIn chat with someone who fits an active campaign is added to that campaign as replied or messaged, instead of staying only in your inbox
- Fix: a fit-skip parked with a refill sentence is restored when the score later clears the line

## v0.10.264 (2026-08-24)
- Fix: HeyLead no longer opens a cold conversation with someone you last spoke to months ago. The check for an existing thread only looked through your 150 most recent chats, so anything older read as "never spoken" — and a thread old enough to fall out of that list is exactly the one you are most likely to have forgotten when queueing a new campaign. It now asks about the person rather than about recent activity, so the age of the conversation no longer matters. Expect a campaign to occasionally pass over someone it would previously have written to: that is the check working, and the message it would have sent was one that opened as if you had never spoken

## v0.10.263 (2026-08-24)
- Fix: first-touch InMail stays on this machine so Premium and Open Profile people are not left pending while the host owns invites
- Fix: if the hosted scheduler is on but does not actually contact anyone for a few hours, this machine starts sending again
- Fix: the fit gate no longer parks someone already invited or messaged; a later higher score puts a never-contacted skip back in the queue
- Fix: company pages, numeric LinkedIn ids, and "Someone at …" names are refused at enroll so they never join the campaign
- Fix: the same person arriving with a slug and later a member id shares one outreach row
- Fix: skipping a live thread needs an operator reason (or do-not-contact); empty skips no longer park contacted people

## v0.10.262 (2026-08-24)
- Fix: invitations, follow-ups and InMails now reference what you already sent this person. The prior-touches block was read from the database on a thread that is not allowed to touch it, and the refusal was swallowed — so an always-thrown error was indistinguishable from "never contacted", and every message since the feature shipped was written as first contact
- Fix: the same LinkedIn member no longer lands in your contact base twice. v0.10.260 keyed people by the provider id, which is stable across vanity-URL changes and stays — but it discarded the public slug that arrived with them, so the next connection sync, which knows only the slug, created a second record. A contact base still holding an older pair also stopped updating that person at all, silently
- Fix: HeyLead no longer opens a cold conversation with someone it is already mid-thread with when LinkedIn is unreachable. A timeout, a rate limit and an expired session all answered "is there a conversation with this person?" with the same "no" as a genuine first contact; the send is now deferred and retried instead
- Fix: a campaign delete that fails partway no longer finishes itself minutes later. Nothing was rolled back, so the half-finished delete waited for the next unrelated write to commit it — messages included, which are the one thing here that cannot be recovered from LinkedIn
- Fix: deleting a campaign no longer keeps its prospects out of every campaign you create afterwards. The person's record went on naming the deleted campaign, which reads as "already in a campaign", and nothing in the tool surface could clear it (one migration backup expected on first start)
- Fix: a referral whose referrer has no name on file no longer opens with "A asked me to reach you"

## v0.10.261 (2026-08-24)
- New: outreach debug trail — MCP tool calls get a request id, and skips/sends now record channel pick, exclusion, enrichment source, reply classification, InMail/email no-ops, and cloud vs local ownership
- New: send logs hash the copy instead of the body, record attempt/result, inbox replies, strategist-owned skips, scheduler job outcomes, and prospects dropped below the fit threshold
- New: buying-signal skips record why outreach never started, kept fit scores are sampled, and inbound debug logs a hash instead of the message body

## v0.10.260 (2026-08-23)
- New: Premium seats can InMail strangers as first touch. Email is a later chapter except a named referral, which enrolls the same day
- New: a LinkedIn vanity-URL change or a later email enrich updates the existing person instead of creating a twin
- Fix: answer booking-link hot leads and shout when they stay silent
- Fix: keep score-sort enrichment fixtures below the send gate

## v0.10.259 (2026-08-23)
- Fix: turning a new buying signal into a contact no longer crashes. The first identity check already used the resolved person; the three re-checks just before insert still used the old LinkedIn-id lookup, which was no longer imported and would also miss a slug-keyed row when the signal carried a provider id

## v0.10.258 (2026-08-23)
- Fix: when the email mailbox is disconnected, show_status and suggest_next_action say so and point at reconnecting it, instead of failing only on the next send
- Fix: once today's LinkedIn invite budget is spent, remaining prospects with an email address are scheduled as email overflow instead of sitting idle until tomorrow
- Fix: a mid-send opt-out is no longer overwritten as sent, and a meeting time the prospect just named is no longer replaced by the previous slot we offered
- Fix: the first connection sync no longer stops halfway, a short handover no longer leaves the scheduler silent, and a large directory seed is not killed by one slow chunk

## v0.10.257 (2026-08-23)
- Fix: after someone replies, the daily planner no longer queues another LinkedIn follow-up. Those threads stay with you instead of getting a second autonomous DM
- Fix: an email send that failed because the mailbox was rate-limited or disconnected is retried later, instead of being marked permanently broken. A timeout or 502 is checked against Sent mail before it is treated as a failure

## v0.10.256 (2026-08-23)
- Fix: when the model decides someone is not a fit, that skip note is no longer sent as a LinkedIn message. The person is skipped instead of the refusal being polished and delivered
- Fix: a CEO title is no longer enough to pass as an AIS/PIS or open-banking match. Without those product terms on the profile, the fit score stays below the send gate. Ordinary search keywords such as fintech still work as before

## v0.10.255 (2026-08-23)
- Fix: after someone accepts an invitation, the opening message no longer waits forever when cloud sending is on. This machine used to assume the cloud would send that first DM; the cloud only sends DMs on campaigns that skip invitations. The opening message now goes out from here
- Fix: prospects already identified as unsendable (anonymized Sales Navigator results) are parked again if they slipped back to error, and first-degree connections who hit a recoverable send error are put back in line. Neither step sends a message on its own

## v0.10.254 (2026-08-22)
- Fix: withdrawing an old invitation no longer gets undone the next time HeyLead talks to the cloud. The invitation was gone on LinkedIn and the prospect was marked withdrawn, but the cloud still thought they were invited and wrote that back over the local record — seven people who had been waiting 151 days were put back on the outstanding list nine hours after they were cleared

## v0.10.253 (2026-08-22)
- New: hosted users share a professional directory; campaigns and inboxes stay private
- Fix: when prospect top-ups do nothing, HeyLead now says which campaigns were passed over and why. The hourly refill reported "4 skipped (cooldown/no ICP)" whatever the reason — so three campaigns sat four days without a single new prospect while the real cause, discovery being switched off on them, appeared only in a log file. Each situation is now counted separately: enriched, searched and found nobody, waiting on a cooldown, no usable ICP, discovery switched off, no LinkedIn account connected
- Fix: a top-up that never went looking no longer starts the 24-hour cooldown. It was stamped whatever happened, so a LinkedIn session that happened to be disconnected at the wrong moment cost a campaign a further day of discovery — and switching discovery back on took up to a day to have any effect. Now only a search that actually ran holds the cooldown

## v0.10.252 (2026-08-22)
- Fix: a cloud sync that wrote nothing no longer looks like a bulk edit. After HeyLead stopped re-saving prospects it had not changed, the log still said it had pulled 1,705 updates every 15 minutes — that was how many the cloud sent, not how many were written. It now prints both, so a no-op reads as 0/1705
- Fix: the leftover-profile job no longer reports one unlabeled pile. It had been adding people with no open-profile flag to the "still to fetch" count, so the figure disagreed with the list it actually walks. Those are now two named leftovers

## v0.10.251 (2026-08-22)
- Fix: invitations and messages the hosted scheduler sent while your laptop was closed now count against the daily limit the same way a send from this machine does. v0.10.250 made the limit glance at a second counter the cloud writes; that still missed a morning send after midnight, and it never saw cloud DMs at all. Both now write the same record the limit already reads, dated when they were sent, not when the laptop next opened

## v0.10.250 (2026-08-22)
- Fix: pausing a campaign now stops follow-ups that were already queued. Pause only affected prospects not yet contacted, so anyone already connected kept their scheduled follow-up and it went out overnight anyway
- Fix: your daily invitation limit can no longer be spent twice. Invitations the cloud scheduler sent while your laptop was closed were invisible to the limit when it reopened, so it approved a full day's worth on top of them
- Fix: if you run HeyLead with your own Unipile account, replies in some conversations were never seen. LinkedIn sometimes returns a conversation without its latest message, and those were skipped entirely — including someone replying "stop messaging me", who then received the next follow-up
- Fix: two different people who share a name are no longer offered as a duplicate to merge. Merging is irreversible, and a name is not proof of identity — a second detail has to match now
- Fix: contacts whose LinkedIn profile can't be read no longer crowd out everyone else. They were never marked as checked, so they returned to the front of every scan and consumed the batch indefinitely

## v0.10.249 (2026-08-22)
- Fix: HeyLead stopped re-saving prospects it had not changed. Every 15 minutes it sends the hosted scheduler the full state of every prospect in a running campaign — 1,705 of them here — and every 15 minutes it read them all back and wrote all of them to disk again, whether anything had moved or not, because it only checked for a real difference on two of the six fields it copies. That is roughly 153,000 pointless writes a day, and the cost is not the writing: each one reset the prospect's "last changed" time, so that time stopped meaning anything across the whole list. It is what three separate parts of HeyLead consult to decide whether a follow-up is due, and it is why a bulk edit that never happened appeared to have happened on 7 August — the day after cloud sync was first switched on. HeyLead now compares before it writes
- Fix: "DMs sent today" and "Follow-ups today" appear in your status for the first time. Both were counted in one step, that step asked the messages table for a column it does not have, and the error was caught and turned into zero for both — and a zero is not printed, so neither line has ever been shown to anyone
- Fix: and the DM figure, once it could be shown, would have been wrong. It counted prospects whose record had been touched today rather than prospects who were actually written to — so it would have reported 24 messages sent on a day when the true number was nought. Repairing only the missing column would have put that fabricated 24 in front of you; the two are fixed together, and both figures are now counted from the messages themselves. The first message to someone is a DM, any later one is a follow-up, so the two numbers no longer double-count the same message

## v0.10.248 (2026-08-22)
- Fix: a status the hosted scheduler reports that HeyLead has no name for no longer overwrites what it knows locally. "expired" is one of those — HeyLead can display it but never sets it — and because it was unrecognised it was scored as *forward progress*, so it beat any prospect recorded as having failed. 310 prospects already carry the label — 309 of them applied a few at a time over three weeks in March and April, the last one in August; 265 of those overwrote a live invitation that had been sent and was waiting on a reply. v0.10.246 had already shielded the 3,225 deliberately skipped prospects as a side effect of a narrower fix — the 991 recorded as failed were still exposed, and it is those this covers, along with any other status the cloud may report in future. Anything HeyLead cannot place in its own sequence is now ignored and noted once in the log, so the gap surfaces instead of being acted on. Dates and counts arriving in the same update still apply
- Fix: a prospect whose invitation has expired no longer keeps queued work waiting behind them. Follow-ups scheduled while the invitation was still outstanding stayed in the queue after it lapsed, because "expired" was missing from the list of endings that clear a prospect's pending jobs. None have fired — only because the scheduler declines to pick up a status it cannot name — so this closes it before something else opens it
- Fix: the record of what changed a prospect's status now names the code that asked for the change. Nearly every status change is made through a shared background database thread, and the record named that thread rather than the caller: 95,859 of 99,553 entries said the same uninformative thing. It is a diagnostic record only, but it is *the* record for working out why a prospect ended up where they did, and tracing the 310 relabelled prospects above cost a day for exactly this reason

## v0.10.247 (2026-08-22)
- Fix: a prospect whose message failed to send now shows up when you ask what to do next. Those are the only failures HeyLead is meant to retry, nothing retries them on its own, and they had no place in the suggestions list at all — so the tool would report "all caught up" over sends that had failed days earlier. Each one now names the prospect and quotes exactly why it failed, so you can tell someone who simply has not accepted yet from someone who can never be messaged, and retrying stays your decision
- Fix: the daily action limits no longer briefly forget themselves at midnight. Slots taken in the last minutes of a day were handed back the moment the date changed, so for a short window each night HeyLead could spend the same allowance twice — the exact double-spend the limit exists to prevent
- Fix: the job that fills in missing profile details now finishes inside the time it is allowed, instead of being killed partway and retried. Its per-run workload was sized on the assumption that looking someone up costs only the two-and-a-half second pause HeyLead takes between calls, with the call itself counted as free — so a full run needed about 75 seconds against the 44 it actually gets. It survived only by luck of the data: most of the records it picked were company pages, which are skipped and cost nothing. As soon as real people filled those places the job began timing out on nearly every run, and the profiles it had already saved were recorded as a network failure and fetched again from scratch. It now measures itself against the real limit, stops on its own before reaching it, gives up on any single lookup that stalls, and reports both what it finished and how much is still waiting
- Fix: what a scheduled job actually did is now kept where it can be read back. Every job produces a one-line account of its own work — how many profiles it filled in, how many records are left for next time — and the scheduler discarded it, keeping only the job's name and how long it took. That account survived in the text log and nowhere else, so there was no way to ask whether a job had been achieving anything, only whether it had finished. It is now stored alongside the job's record

## v0.10.246 (2026-08-22)
- Fix: "skip this prospect" now skips the prospect you were shown. It picked the lowest-scoring one instead, marked them skipped for good, and then printed the person you meant as "next up" — who stayed in the queue and was still contacted
- Fix: switching LinkedIn accounts is now all-or-nothing. If fetching the new profile or re-analysing your voice failed, HeyLead kept the new account active but the previous person's name, title, company and writing style — and carried on sending that way. The same fault existed in setup_profile, and the error message used to send you there
- Fix: a prospect whose name is blank no longer breaks sending. Fourteen places assumed a name had at least one word
- Fix: when reading your LinkedIn inbox fails, HeyLead no longer skips that period for good. It recorded the failed scan as "no new activity" and moved past it, so invitations and replies that arrived during an outage were never seen
- Fix: re-seeing a post no longer erases the engagement figures already recorded for it, and someone who posted once is no longer counted as an active poster and sourced for outreach

## v0.10.245 (2026-08-22)
- Fix: comments stop failing with "Post cannot be found" on posts that plainly exist. LinkedIn files posts under two different internal id types, and HeyLead was asking for every post as though it were the first type — so any post of the second type came back as missing, roughly a third to a half of every comment attempted. The giveaway was that liking the very same post worked every time, because that request identifies the post a different way. HeyLead now names the id type properly and tries the other one if the first is not found

## v0.10.244 (2026-08-22)
- Fix: a single contact with no stored profile could silently stop a campaign from progressing. The record left behind for a prospect nobody had looked up yet was empty rather than absent, and asking an empty record a question is an error rather than an empty answer — so one such prospect anywhere in a campaign made the whole search for who to escalate to fail, and the failure was logged as a warning and otherwise ignored. Everything scheduled after that point in the run — follow-ups, and the safety net that rescues prospects nothing else picked up — was skipped for that campaign, every minute, silently. 1,685 of 5,860 contacts were stored this way; they are now stored as genuinely absent, which asks nothing and breaks nothing
- Fix: HeyLead can see 1,252 more people it could message for free. The same empty records also hid whether someone is an Open Profile member, which is who a free account is allowed to InMail — so the answer came back as an error and the whole list came back empty
- Fix: 1,046 people whose LinkedIn address contains an accent, Cyrillic or an emoji now get their profile fetched. LinkedIn answers those addresses with a forwarding notice rather than the profile, and HeyLead was storing the notice as though it were the person — which then read as "already fetched", so they were never looked up again and nothing about them was ever known. Their records are cleared and requeued, and a reply that is not a profile is no longer stored as one
- Fix: someone who accepts your invitation after the campaign has finished now gets the opening message they were owed. Completed campaigns only ever scheduled follow-ups, and a follow-up is skipped for anyone who has not been written to yet — so a late acceptance was picked up by nothing at all, and five prospects have been sitting connected and unspoken-to since March. Only acceptances from the last 30 days are opened, so nobody hears from you for the first time months late, and anyone already messaged is left to the normal follow-up schedule rather than being greeted twice

## v0.10.243 (2026-08-22)
- Fix: a direct message to someone HeyLead cannot address is now refused before the message is written, not after. LinkedIn needs a member's underlying id to deliver a DM, and when that id was missing the refusal came at the very end — after the prospect had been researched and the message generated, improved and validated. Retrying such a prospect paid the whole bill again, every time. The invitation path learned this in v0.10.225; the DM path had been left out of the fix

## v0.10.242 (2026-08-22)
- New: a campaign you launch keeps running when your laptop is closed. Launching used to switch on the scheduler on your Mac, which stops when the Mac does; 24/7 sending sat behind a second setting most people never found. Launching or resuming now starts both, and says which machines are working. Nothing changes for observe mode, which still sends from nowhere, or for self-hosted installs, which have no cloud half
- Fix: with both schedulers running, nobody is messaged twice. They planned from separate copies of the same prospects that only met every few minutes, so the same follow-up could go out from both. A campaign the cloud has taken over is now the cloud's to send — checked when work is queued and again when it runs — while your Mac keeps signals, replies and strategy. If the cloud stops answering, your Mac takes sending back rather than going quiet
- Fix: HeyLead now tells you when results stop coming back from the cloud. A failed sync in that direction — an expired session, most often — was logged where nobody would see it, so the cloud kept sending while your own dashboard quietly stopped hearing about it. show_status names it now, with the link to sign in again when that is the cause
- Fix: HeyLead can see who wrote a comment again. LinkedIn reports a commenter's name and their profile id in two different places, and HeyLead only ever read the one without the id — so every commenter came back anonymous. Two things quietly did nothing as a result: mining competitors' posts for people worth reaching out to, which has produced no leads at all, and confirming that your own comment actually appeared, which could never match you and never recorded which comment it was

## v0.10.241 (2026-08-22)
- Fix: when LinkedIn says you have too many invitations outstanding, HeyLead withdraws one to make room — and it was withdrawing the newest instead of the oldest. An invitation more than a few weeks old carries only a vague "sent 5 months ago", which collapses a whole batch onto one moment in time, so the sort that was meant to find the oldest could not tell them apart and simply took the first in the list, which is the freshest. It now orders by the invitation's own identifier, which is the only reliable record of age
- Fix: a withdrawal LinkedIn refused was recorded as a withdrawal that happened. The hosted service reports LinkedIn's answer inside a successful reply of its own, and only the outer one was being read, so a refusal counted against your daily allowance, closed the prospect's record, and logged a success while the invitation was still sitting there. Withdrawals are landing correctly today; this is what would have hidden it if they stopped

## v0.10.240 (2026-08-22)
- Fix: the guard that stops a second campaign messaging someone you are already talking to now works. It has never once stopped a send — not because the situation never came up, but because it could not fire at all: it compared message ids that the LinkedIn history it reads does not include, and its other half asked the database for a column that does not exist, failing silently every single time. It no longer relies on ids, which are missing from most sent messages anyway, and asks the question it actually means — has this outreach sent anything into this conversation yet

## v0.10.239 (2026-08-22)
- Fix: a connected mailbox is no longer disconnected by mistake. HeyLead checked whether your mailbox still worked by looking for it in the account list — but a mailbox connected through the hosted service does not appear in that list, so the first check would have unbound a perfectly good one and asked you to connect another

## v0.10.238 (2026-08-22)
- New: HeyLead can send email. Connect Gmail or Outlook with account(action='connect_email'), then send_email(to=..., subject=..., body=...) — or let campaigns reach prospects by email when LinkedIn is capped. Mail.app is never used
- New: email obeys the same rules as every other channel — a daily ceiling of its own, your do-not-contact list, and a record of every send. None of that existed when the channel was first written
- Fix: HeyLead will no longer guess which mailbox to send from. If your workspace has more than one, it asks instead of picking the first — a colleague's inbox could otherwise have become your from-address. Choose with account(action='set_email_account'), and a mailbox whose password expired can now be replaced instead of silently blocking every send
- Fix: an email whose outcome is unknown — the connection dropped after it may already have gone out — is never automatically sent again. Both the first email and follow-ups now stop and flag it rather than writing a fresh one to the same person

## v0.10.237 (2026-08-22)
- Fix: comments that LinkedIn accepted are recorded again. A comment was posted, and then the bookkeeping for it crashed on a detail of how the AI reported its reasoning — after the post was already live. So the engagement was never logged, never counted, never verified, and the post was left marked as still being worked on, which meant it could never be engaged again. The scheduler filed the job as failed and retried it, paying for a fresh comment that was then refused. Every comment that worked between 18 and 21 August was lost this way

## v0.10.236 (2026-08-22)
- Fix: when LinkedIn declines a comment and HeyLead likes the post instead, that counts as the engagement it is. The wording said "Comment failed ... but liked their post instead", and the scheduler reads those words to decide the outcome — so it benched the prospect for 24 hours right after reaching them. 202 times

## v0.10.235 (2026-08-22)
- Fix: signal classification no longer reports a failure every time it runs. The job was being cut off partway through its batch by the scheduler's 44-second per-job limit and filed as a network timeout — even though every signal it had classified was already saved — so a genuine error was impossible to pick out from the noise. It now classifies a set number of signals per run and finishes cleanly, reporting what it left for next time, and runs every 5 minutes instead of every 15 so the backlog still keeps up with what arrives
- Fix: invitations you sent months ago are now withdrawn before newer ones. LinkedIn hands back your sent invitations newest-first, and HeyLead worked through that list from the top, so the oldest sat at the very end and each day's new invitations pushed in ahead of them — seven had been waiting 151 days, holding invitation quota they could never use
- Fix: withdrawing an invitation now closes the prospect's record. It only ever withdrew on LinkedIn's side, so the prospect stayed marked as invited forever — still counted as outstanding, and past the point where HeyLead could follow up another way
- Fix: if you connected LinkedIn through HeyLead's hosted service, a slow or failing gateway could deliver the same thing more than once. When a send timed out, HeyLead retried it — but the message had often already gone out, so the person received it two or three times. This affected DMs, voice notes, comments, InMail (where each duplicate also spent a credit) and email. The direct connection has always guarded against this; the hosted one could not, because the option did not exist there

## v0.10.234 (2026-08-21)
- Fix: a failed comment now records which post it was for. Success and the reaction fallback both logged it; the failure did not, so 203 of them piled up without naming the post — and LinkedIn's "post cannot be found" is misleading, since a reaction on that same post succeeds moments later

## v0.10.233 (2026-08-21)
- Fix: the same LinkedIn member no longer lands in your contact base twice. Unipile names people two ways — a public slug from connection sync, a provider id from profile backfill and inbound DMs — and an inbound DM carrying only the provider id created a second record beside the one that already held it, splitting interaction history and fit score

## v0.10.232 (2026-08-21)
- Fix: inbound invitations and messages were being read by the AI, scored, and then dropped before the verdict was saved — so the same message was re-analysed from scratch on every cycle and never reached your inbox as classified. Spotted in the live daemon log, not in testing

## v0.10.231 (2026-08-21)
- Improvement: if you connected LinkedIn through HeyLead's hosted service, your subscription can now be read directly rather than worked out by trying. Nothing changes until the hosted service ships its half; until then HeyLead keeps treating an unreadable subscription as unknown, never as a no

## v0.10.230 (2026-08-21)
- Fix: v0.10.229 freed Premium InMail credits everywhere except where it mattered. If you connected LinkedIn through HeyLead's hosted service, nothing was ever able to read your subscription — so "we could not check" was recorded as "you have no Premium", and your credits stayed locked by the very release that set out to unlock them. Unknown now buys the one attempt that settles the question instead of a silent no

## v0.10.229 (2026-08-21)
- Fix: your LinkedIn subscription is read from LinkedIn now instead of guessed from whether a search gets refused — that guess could not tell "no licence" from "session not authenticated", and reading it as the first produced a day of wrong conclusions, including advice to reconnect an account that was working fine
- Fix: the InMail credit check had never once worked — it asked for an address that does not exist, so every send went ahead blind
- Fix: Premium InMail credits are usable, not just Sales Navigator ones. Whether Premium InMails actually go through is not documented anywhere we can find, so HeyLead settles it by trying once and remembering the answer rather than assuming either way
- Fix: losing a subscription now takes a live confirmation before HeyLead believes it, so a timeout or a rate-limit can no longer quietly demote a paying account
- Fix: follow-ups reference the post that opened the thread. Invitations and InMails were fixed in v0.10.227; follow-ups were missed, so a thread that opened on someone's stadium project followed up about someone else's funding round
- Fix: a workspace scan that could not reach every account no longer records "there is no premium account here" for a week afterwards
- Fix: when Sales Navigator cannot be reached, HeyLead now says which of the two possible reasons it is

## v0.10.228 (2026-08-21)
- Fix: an interrupted send no longer comes back recorded as a delivered message — the invitation note was being read as a DM, inventing a conversation with someone who never accepted and hiding the invite from follow-up
- Fix: HeyLead no longer rewrites your real LinkedIn headline before every invitation batch; the A/B test that did it never recorded which variant anyone saw, so it is switched off until it works
- Fix: a scheduler that hands leadership to a newer process now waits and takes it back if nobody else does — on installs without the daemon, stepping down used to stop all scheduling until a restart
- Fix: the daemon and a chat session can no longer both publish the same brand post
- Fix: a broken config file left a prospect stuck mid-send for ten minutes instead of releasing them immediately
- Fix: a migration that dies partway no longer buys another 670MB database copy on every restart — one schema version now takes exactly one backup

## v0.10.227 (2026-08-21)
- Fix: signal-triggered messages reference the post that actually triggered the outreach, not whichever of the prospect's posts last scored highest
- Fix: the classifier's post-specific hook is preferred over templates — no more openers built from announcement filler like "Your work around Exciting News caught my attention", and "$1.5B" no longer truncates to "$1" in topic extraction
- Fix: signal activation no longer falls back into campaigns without an ICP; with no eligible campaign the signal is parked as no_matching_campaign instead of messaging strangers from a campaign that sells nothing

## v0.10.226 (2026-08-21)
- New: HeyLead now understands account tiers. A weekly probe keeps the Sales Navigator flag honest against purchases and lapses (a probe that cannot decide writes nothing), and account(action='refresh_tier') re-checks on demand
- New: an invitation that sits quiet for 14 days earns one InMail before the day-21 withdrawal — Sales Navigator credits finally do something; free accounts get the same escalation for Open Profile members, whose InMails cost nothing
- New: Sales Navigator searches now page to 2,500 results (was 1,000), and invitation notes use the 300-char allowance the licence grants
- Fix: an expired LinkedIn session no longer reads as "subscription cancelled" — auth failures were being stored as a confirmed downgrade
- Fix: existing installs no longer drop to classic search on upgrade — a cache key introduced this release was read as False when merely absent
- Fix: the InMail success marker landed after the claim was released, leaving a window where a concurrent job could spend a second metered credit on the same prospect
- Fix: escalation is bounded — no InMails to invites older than 35 days, one attempt per prospect per day, and permanently unsendable rows skip instead of retrying forever

## v0.10.225 (2026-08-21)
- Fix: the provider-id guard sat after message generation — an unsendable id burned a prospect analysis plus the full generate→improve→validate pipeline on every retry before erroring; the guard now runs before any LLM call
- Fix: the provider-id repair only selected rows that had already failed; it now also sweeps pending outreaches whose contact has no sendable identifier at all and parks them as terminal 'skipped' — applied to the live DB 21 Aug: 4 queued masked-name rows (auto_enrichment backlog from April, predating the v0.10.222 ingestion fix) parked before burning anything. A slug-shaped provider_id now counts as a usable identifier in classification, so the sweep can never park a row the send guard would accept

## v0.10.224 (2026-08-21)
- Fix: during a mixed-version rollout, every process start whose SCHEMA_VERSION differed from the database's user_version stamp re-ran the migration pass and took a full ~700MB pre-migration backup, then stamped its own number back — old and new versions ping-ponged the stamp for hours (nine backups on 21 Aug alone). The schema check is now "at or ahead counts as current" and the stamp is never written backward; safe because migrations are strictly additive

## v0.10.223 (2026-08-21)
- Fix: invitations could be attempted against ids Unipile can only 400 on — the send-time guard caught bare numerics but not SN-space ids or the masked Sales-Navigator display names ("Recruiter at JPMorganChase") that anonymized results leave in linkedin_id; all unsendable shapes are now rejected before any API call
- Fix: a repair pass for stored rows (services/provider_id_repair.py, dry-run by default) resolves classic ids where a usable slug exists and parks the rest as terminal 'skipped' — applied to the live DB 21 Aug: the 8 retry-looping invitation_failed rows (all masked-name contacts with empty profile_json) are parked and no longer burn an LLM generation plus a Unipile 400 per retry cycle
- Correction: v0.10.222's changelog attributed those 8 failures to SN-space ACw… ids in stored rows; live-DB evidence shows zero such rows existed — the failures were masked display names used as ids. v0.10.222's ingestion repair stands as the guard for the documented ACw/ACo id-space split

## v0.10.222 (2026-08-21)
- Fix: Sales-Navigator-mode searches fed prospects with SN-space provider ids (ACw…) into campaigns, and classic invitations 400 on those ("User ID does not match provider's expected format" — 8 failures on 21 Aug); ingestion now resolves the classic ACoAA id via a classic-api profile lookup, falls back to the public slug when it can't, and rejects prospects with no usable identifier instead of burning invite attempts

## v0.10.221 (2026-08-21)
- Fix: a cloud pull could overwrite a local opted_out/unsubscribed/bounced with a forward status, putting someone who asked to be left alone back into the planner's queue
- Fix: hosted-backend mode sent messages without the style guardrail direct mode enforces; both clients now share it, and voice memos with an explicit outreach_id no longer skip every send gate
- Fix: the entire email channel (outreach and follow-ups), create_post, reply_comment and the daily strategist were dead — nine call sites imported modules that never existed; a new test now resolves every import target so this class cannot ship again
- Fix: daily caps were enforced per process, so the daemon and each MCP session could each spend the full cap — measured at 48 invite slots against a cap of 12 across four processes; the decision now happens inside one serialized database transaction (schema v3, one migration backup expected on first start)
- Fix: send_inmail could charge two metered credits for one outreach — the dedup check raced the multi-second generation window; it now takes the same atomic claim the DM path uses
- Fix: a switched account never reached the long-running daemon, which kept sending from the old identity until restart; pending-invitation data was also served across account boundaries, so the wrong account's invite could be withdrawn
- Fix: ~80 further verified defects from a full-codebase audit — cohort reports collapsed into one bucket, meetings auto-booked at 3 AM local, refill re-enrolling do-not-contact people, an infinite loop hanging ICP ingestion — each pinned by a test (suite 1,843 → 2,294)
- Internal: CI now runs the test suite on every PR and push to main; releases previously reached PyPI with zero tests run

## v0.10.220 (2026-08-20)
- Fix: a reply was matched to a skipped duplicate of the same person, so a real answer to our invite was dropped as "not a reply"
- Fix: a stale cloud pull rewound a just-sent invite back to pending, and the planner spent the day re-inviting
- Fix: a connection note a few characters over the 200-char cap was cut mid-clause and shipped with "..."

## v0.10.218 (2026-08-19)
- Fix: signals were judged against every ICP on the account rather than the one belonging to their own campaign, so they came back rated against the wrong customer
- Fix: the signal backlog never drained — each run took only the newest signals, burying anything older than the arrival rate; 2,433 had gone unclassified across five days

## v0.10.217 (2026-08-19)
- Internal: the four places the version is written are now checked against each other, after two releases shipped with the MCP manifests a version behind

## v0.10.216 (2026-08-19)
- New: book_meeting() puts an agreed call on your Google Calendar and invites the prospect

## v0.10.215 (2026-08-19)
- Fix: a migration that reached get_db() opened a second database connection that nothing could close or reach again

## v0.10.214 (2026-08-19)
- New: send InMail via send_message(action='inmail')
- Fix: a tick claimed more jobs than its own 55s budget could run, so it was cancelled mid-flight and left the jobs it had not reached stuck until the 30-minute sweeper
- Fix: a short collector run now resumes where the last one stopped instead of restarting
- Fix: an ACoAA id in linkedin_id was looked up in the slug column
- Fix: a connections-cache miss blocked follow-ups to real connections
- Fix: signal_score is persisted at save and classify, and backfilled at startup
- Fix: stop writing ambiguous numeric author ids to signals.linkedin_id; watchlist signal authors are matched to campaign contacts by public slug

## v0.10.212 (2026-08-18)
- Fix: a rejected identifier never reached the code meant to stop retrying it — the profile backfill re-asked the same dead ids every 15 minutes
- Fix: three executors imported a module that was never added — the four-hourly connection sync had been failing silently on every run
- Fix: two backups written in the same millisecond overwrote each other, leaving fewer real rollback points than the backup count suggested

## v0.10.211 (2026-08-18)
- New: message brief decides WHAT every invitation says
- Fix: the suite wrote into the user's real log file
- Fix: no sync DB access may reach the event loop, and a test that enforces it

## v0.10.209 (2026-08-18)
- Fix: the cloud-fallback check asked the wrong door (status endpoint, honest alert reasons)

## v0.10.207 (2026-08-18)
- Fix: migration pass no longer copies the whole DB on every process start (user_version gating)
- Fix: dashboard shows when observe mode last reached the cloud (push freshness)

## v0.10.206 (2026-08-18)
- Fix: the phantom repair learns every acceptance signal and stops waiting for restarts
- Fix: a status flip is not an observed acceptance
- Fix: the reply gates must not swallow what they filter

## v0.10.188 (2026-08-07)
- Fix: the periodic 15-minute cloud push now chunks like backfill — a single 30s request failed every time on accounts with real history, leaving hosted dashboards stale

## v0.10.187 (2026-08-07)
- Fix: backfill_cloud ships full history in ordered 1000-row chunks — a single large request could exceed Cloud Run's 300s limit and fail (found pushing 15k rows of real history)
- Fix: legacy inbox-import messages without ids are skipped during sync instead of failing the whole payload with a 422

## v0.10.186 (2026-08-07)
- New: `scheduler(action='backfill_cloud')` — one-shot push of your FULL local history (completed and manual campaigns included) to the hosted dashboard at heylead.dev
- New: periodic cloud push — in backend mode, local state syncs to the hosted dashboard every 15 minutes, so it stays current without manual pushes
- Requires a linked hosted account (setup_profile with your heylead.dev token); direct-mode-only installs are unaffected

## v0.10.185 (2026-08-07)
- Fix: connection sync could mass-delete real relations — the prune step ran on inbox-fallback data (a small, skewed subset of the network); fallback data is still upserted but never drives the prune
- Fix: campaign_refill ran even with the scheduler disabled and enrolled recipients silently; it now sits behind the scheduler toggle and every refill enrollment writes an outreach_created audit record
- Fix: direct mode no longer warns "Could not sync to cloud scheduler" on pause/resume/emergency stop — there is no cloud scheduler to sync in direct mode

## v0.10.184 (2026-08-07)
- Fix: Unipile relations are keyed `member_id` now — connection sync stored 0 rows and silently fell back to inbox chats; the 1st-degree DM guard was starved of real data
- Fix: prompt rendering crashed on 4 of 15 prompts (JSON braces vs str.format) — voice analysis, engagement comments, follow-up reasoning, and prospect scoring were disabled
- Fix: rate-limit accounting counted the wrong action types, skewing daily caps in both directions
- Change: create_campaign saves a draft; launching is explicit via campaign(action="launch")
- Removed: copilot mode — it bypassed send-time safety guards
- Change: current LLM model ids (gemini-3.6-flash / claude-sonnet-5 / gpt-5.6-terra) with quality/fast tiers; thinking-token headroom so answers aren't truncated
- New: structured LLM outputs with server-side schema enforcement (replaces JSON repair)
- Fix: calendar booker could return a slot in the past
- Security: stale MCP-registry token files no longer ship in the sdist
- Docs: hosted mode (heylead.dev) re-documented alongside self-hosted; tool list updated to the 27 consolidated tools

## v0.10.103 (2026-03-20)
- Fix: prevent DM jobs racing against pending invites in invitation-based campaigns
- Root cause: _plan_dms() picked 'pending' prospects before invite was accepted, causing 403 subscription_required errors
- Now only schedules DMs for 'connected' prospects when invitations are enabled

## v0.10.75 (2026-03-18)
- Fix: add 4-hour cooldown to alert emails to prevent spam

## v0.10.59 (2026-03-16)
- Verify DM delivery before counting + block invitations to existing connections

## v0.10.0 (2026-03-02)
- New: database backup & restore system — automatic backups before reset and migrations
- New: `heylead backup` CLI command — create manual backups using SQLite's safe backup API
- New: `heylead restore` CLI command — interactive restore from available backups
- New: fresh-DB detection warning when config exists but database is missing (data loss alert)
- New: automatic backup rotation (keeps last 5 backups in ~/.heylead/backups/)

## v0.9.40 (2026-03-01)
- New: profile view warm-up action — lightest touch before following
- New: scheduler auto-views prospect profiles every 10 min (50/day limit)
- New: `engage_prospect(action="view")` MCP tool action
- New: `enable_profile_views` per-campaign toggle in edit_campaign
- Warm-up sequence: Profile View → Follow → Endorse → Engage → Invite → Follow-up DM

## v0.9.39 (2026-03-01)
- New: LinkedIn people lookup with full profile enrichment (email, phone, experience, education, skills, connections)
- New: enriched profile display in contacts(action='view') — contact info, network stats, experience, flags
- Fix: BackendClient.get_profile() endpoint corrected (/api/v1/linkedin/users/)
- New: expanded local contact search now includes email and location fields

## v0.9.38 (2026-02-28)
- New: global contact base with 9 actions (list, search, view, tag, note, stage, stats, export, linkedin_search)

## v0.9.37 (2026-02-28)
- New: global contact base + post intelligence + engagement improvements
- New: auto-assign inbound leads to best-matching campaign + pipeline fixes
- Fix: prevent duplicate comments on same LinkedIn post + anomaly detection
- v0.9.33: Full scheduler observability — event log, metrics, diagnostics, correlation IDs
- New: per-campaign flexible settings — toggles for warm-up, engagement, follow-ups, timing
- New: voice memos ON by default for new campaigns
- New: golden set messaging quality overhaul — anti-patterns + few-shot examples
- Fix: SQLite WAL locking — increase retries, add autocheckpoint + synchronous=NORMAL
- New: replace data-completeness scoring with ICP match + composite lead score
- New: async DB bridge, profile change signals, expanded profile editing

## v0.9.33 (2026-02-28)
- Full scheduler observability: event log table, job metrics, error categorization
- New MCP actions: scheduler(action='logs') and scheduler(action='diagnostics')
- Job duration tracking with duration_ms persisted to DB
- Timer state persistence to SQLite (survives MCP server restarts)
- Dual JSON+text logging (~/.heylead/logs/heylead.json.log)
- Correlation IDs across MCP client → backend (X-Correlation-ID header)
- 24h metrics summary in scheduler(action='status')
- Daily digest job with email delivery
- OpenTelemetry trace spans (opt-in, no-op when OTel not installed)
- heylead-logs CLI: summary, errors, slow, search, correlate, tail

## v0.9.32 (2026-02-28)
- Flexible campaign settings: 15 new per-campaign toggles via edit_campaign
- Warm-up sequence toggles: enable_follows, enable_endorsements, enable_engagements, enable_followups (on/off)
- Engagement mode: auto (30/70 react/comment), comment_only, or react_only
- Follow-up customization: max_followups (1-5), followup_delay_days (custom schedule)
- Send timing: send_in_business_hours (on/off), active_days (choose which days to send)
- Invite settings: invite_note (on/off: invitations carry a note, default on), withdraw_stale_invites (on/off: withdraws an invitation on LinkedIn once it is unanswered past stale_invite_days, default on), stale_invite_days (7-60)
- show_status now displays non-default campaign settings
- All settings stored in config_json with backwards-compatible defaults

## v0.9.31 (2026-02-28)
- Voice memos ON by default: new campaigns launch with voice_mode='mixed' (alternating text & voice)
- Added voice_mode parameter to create_campaign tool
- Agent instructions now ask users about voice preference before campaign creation
- suggest_next_action flipped: suggests disabling voice if acceptance is low instead of enabling

## v0.9.22 (2026-02-26)
- Fix: FK constraint on scheduler_jobs — global jobs now use NULL campaign_id instead of empty string
- Fix: missing `list_campaigns` import in planner (NameError on schedule cycle)
- Fix: `get_setting` import path in channel_selector (ImportError)
- Fix: `save_setting` UnboundLocalError in create_campaign (redundant local import)
- Fix: missing `updated_at` column in contacts table (added schema + migration)
- Fix: retry 502/503/504 on search params endpoint (use _retry_request)
- Fix: endorsement retry loop — detect permanent failures by error phrase, not just HTTP status
- Fix: duplicate MCP log lines — remove redundant stderr handler
- Fix: brand strategy auto-apply logging for headline/summary/photo failures
- Fix: add x-restli-method header for LinkedIn profile update Voyager calls

## v0.9.21 (2026-02-26)
- Fix: singleton BackendClient — httpx AsyncClient no longer closed prematurely between tool calls
- Fix: create_campaign dedup crash ("Cannot send a request, as the client has been closed")

## v0.9.20 (2026-02-26)
- Fix: scheduler leader election — only one instance runs the scheduler, others serve MCP tools in follower mode
- Fix: hardened DB retry logic (8 retries with jitter, busy_timeout 60s)

## v0.9.19 (2026-02-26)
- Fix: validate engagement API results in brand strategy, save to DB

## v0.9.18 (2026-02-26)
- Fix: retry DB operations on lock + silence httpx stderr noise

## v0.9.17 (2026-02-26)
- Update OpenClaw listing with 22 consolidated tools

## v0.9.16 (2026-02-26)
- New: custom domain heylead.dev, brand strategy execution, campaign UX

## v0.9.15 (2026-02-26)
- New: heylead://changelog MCP resource — clients can now query version history
- Fix: __version__ sync between pyproject.toml and runtime

## v0.9.14 (2026-02-26)
- Voice enhancement pipeline: text humanization, multi-utterance delivery, ambient noise overlay
- OpenClaw integration: SKILL.md + clawhub.json for agent marketplace
- Singleton DB connection for reliability

## v0.9.13 (2026-02-26)
- Fix signal funnel: scoring, classification, and activation pipeline

## v0.9.12 (2026-02-25)
- Voice memo test mocks fix, version bump

## v0.9.11 (2026-02-25)
- Always-on inbound pipeline with friend detection
- Tool consolidation: 39 → 22 tools via action-parameter pattern

## v0.9.10 (2026-02-24)
- Velocity count mismatch fix, connection sync improvements, voice memo fixes

## v0.9.9 (2026-02-23)
- Voice memos via Hume AI: TTS generation, LinkedIn delivery, A/B testing

## v0.9.8 (2026-02-22)
- Signal-based selling v1.0: keyword monitoring, prospect post scanning, compound intents
- Live dashboard sync with backend

## v0.9.7 (2026-02-21)
- Tracking accuracy: 9 gap fixes, engagement linking, E2E tests

## v0.9.6 (2026-02-20)
- Strategy engine: autonomous cross-campaign optimization for revenue
- Campaign optimizer, pattern detector, revenue estimator, campaign spawner

## v0.9.5 (2026-02-19)
- Fix: first DM after connection acceptance — create new chat fallback

## v0.9.4 (2026-02-18)
- Fix: check_replies UnboundLocalError + filter newsletter invitations

## v0.9.3 (2026-02-17)
- Mixed comment/react engagement strategy (30% react / 70% comment, first touch always comment)

## v0.9.2 (2026-02-16)
- Quick wins: 10-to-1 query optimization, stale lead warnings, cohort won/lost tracking

## v0.9.1 (2026-02-15)
- Inbound lead qualification pipeline: AI-qualified inbound leads with auto-DMs
- 3 signal types: invitations, DMs, post comments
- 2 new scheduler jobs: qualify_inbound (15 min), check_post_comments (30 min)

## v0.9.0 (2026-02-14)
- HubSpot CRM integration: sync won deals and hot leads
"""

# ──────────────────────────────────────────────
# Initialize MCP Server
# ──────────────────────────────────────────────

setup_logging()
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# Lifespan hook — background scheduler (Sprint 17)
# ──────────────────────────────────────────────


#: How main() serves. FastMCP enters the lifespan once per session: over
#: stdio the session's end is the process's end, over HTTP the loop outlives
#: every session and one session's end must not cut another's work short.
_transport = "stdio"


@asynccontextmanager
async def _app_lifespan(app: FastMCP) -> AsyncIterator[dict]:
    """The scheduler lifespan, and on stdio a drain of what the session left running.

    A host ends a stdio session by closing stdin, and the loop closes right
    after: work still waiting (a ``tool.called`` batch) went with it until
    api #1204. The drain runs first, inside the host's grace period.
    """
    try:
        async with _scheduler_lifespan(app) as state:
            yield state
    finally:
        if _transport == "stdio":
            await background.drain()
            from .db.async_bridge import drain_db
            await drain_db()


class _InterruptibleStdin:
    """A wrapper for sys.stdin that can be interrupted by a self-pipe."""

    def __init__(self, fd: int):
        self._fd = fd
        self._stop_r, self._stop_w = os.pipe()
        self._buf = bytearray()
        self._closed = False

    def _read_line(self) -> str:
        while b"\n" not in self._buf:
            if self._closed:
                return ""
            try:
                readable, _, _ = select.select([self._fd, self._stop_r], [], [])
            except (ValueError, OSError):
                return ""
            if self._stop_r in readable:
                return ""
            try:
                chunk = os.read(self._fd, 65536)
            except OSError:
                return ""
            if not chunk:
                break
            self._buf.extend(chunk)

        if not self._buf:
            return ""
        if b"\n" in self._buf:
            idx = self._buf.find(b"\n")
            line = self._buf[:idx + 1]
            del self._buf[:idx + 1]
        else:
            line = self._buf[:]
            self._buf.clear()
        return line.decode("utf-8", errors="replace")

    async def __anext__(self) -> str:
        if b"\n" in self._buf:
            line = self._read_line()
        else:
            line = await asyncio.to_thread(self._read_line)
        if not line:
            raise StopAsyncIteration
        return line

    def __aiter__(self):
        return self

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                os.write(self._stop_w, b"\x00")
            except OSError:
                pass

    def close_fds(self) -> None:
        self.close()
        try:
            os.close(self._stop_r)
        except OSError:
            pass
        try:
            os.close(self._stop_w)
        except OSError:
            pass


async def _run_stdio_async() -> None:
    from mcp.server.stdio import stdio_server
    loop = asyncio.get_running_loop()
    stdin = _InterruptibleStdin(sys.stdin.fileno())
    main_task = asyncio.current_task()

    def _on_signal():
        stdin.close()
        if main_task:
            main_task.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _on_signal)

    try:
        async with stdio_server(stdin=stdin) as (read_stream, write_stream):
            await mcp._mcp_server.run(
                read_stream,
                write_stream,
                mcp._mcp_server.create_initialization_options(),
            )
    except (asyncio.CancelledError, anyio.get_cancelled_exc_class()):
        pass
    finally:
        stdin.close()
        stdin.close_fds()


def _run_stdio() -> None:
    try:
        anyio.run(_run_stdio_async)
    except KeyboardInterrupt:
        pass


@asynccontextmanager
async def _scheduler_lifespan(app: FastMCP) -> AsyncIterator[dict]:
    """Start/stop cloud sync alongside the MCP server.

    Uses file-based leader election so only ONE process across all MCP clients
    (Claude Code, Cursor, etc.) runs cloud sync. Other instances serve
    MCP tools normally in "follower" mode.
    """
    import asyncio
    from .scheduler.leader import acquire_leader_with_handover, release_leader

    # With a daemon installed, MCP servers are thin clients: they serve tools
    # and never schedule. This is what stops eight chat-session processes
    # racing for one lock, and it is why the flag is only ever set by
    # `heylead daemon --install` — with it on and no daemon running, nothing
    # schedules at all, which show_status reports as unhealthy.
    if config.load_config().get("scheduler_daemon", False):
        logger.info(
            "scheduler_daemon is set — not scheduling here; the daemon owns it. "
            "Check with: heylead daemon --status"
        )
        try:
            yield {"scheduler": None, "is_leader": False}
        finally:
            pass
        return

    # Waits only if it asked an older leader to stand down — see
    # acquire_leader_with_handover. Asking without waiting left nothing
    # scheduling at all.
    is_leader = await asyncio.to_thread(acquire_leader_with_handover, "mcp")

    cloud_sync_task: asyncio.Task | None = None

    if is_leader:
        logger.info(
            "Hosted sending_host=cloud — local engine off; cloud owns every job"
        )
        from .services.cloud_sync import sign_in_lapsed_line

        lapsed = sign_in_lapsed_line()
        if lapsed:
            logger.warning(lapsed)
        try:
            from .db.async_bridge import run_db
            from .services.cloud_sync import (
                stand_down_engine_off_leftovers,
                warn_if_pypi_refresh_rolled_back,
            )
            warn_if_pypi_refresh_rolled_back()
            cancelled = await run_db(stand_down_engine_off_leftovers)
            if cancelled:
                logger.info("Cancelled %d leftover local jobs (engine off)", cancelled)
        except Exception as e:
            logger.debug("Cancel cloud-owned jobs failed (non-fatal): %s", e)

        # Start cloud sync pull loop only for the leader
        cloud_sync_task = asyncio.create_task(_cloud_sync_loop())
    else:
        logger.info("Running in follower mode — scheduler delegated to leader process")

    try:
        yield {"scheduler": None, "is_leader": is_leader}
    finally:
        if cloud_sync_task is not None:
            cloud_sync_task.cancel()
            try:
                await cloud_sync_task
            except asyncio.CancelledError:
                pass

        if is_leader:
            release_leader()


# Periodic push interval: keep the hosted dashboard current in backend mode.
CLOUD_PUSH_INTERVAL_SECONDS = 900  # 15 minutes

# How soon a *failed* push is tried again. The attempt used to be stamped
# whether or not it worked, so one dropped connection froze the hosted
# dashboard — and the campaign state the cloud scheduler sends from — for the
# full 15 minutes. This puts the retry on the next loop iteration instead.
CLOUD_PUSH_RETRY_SECONDS = 300  # one sync loop


async def _cloud_sync_tick(state: dict) -> None:
    """One iteration of the cloud sync loop body (extracted for testability).

    In backend mode:
    - Pushes local state to the backend at most once per
      ``CLOUD_PUSH_INTERVAL_SECONDS`` so the hosted dashboard stays current.
      A failed push logs at debug and never breaks the loop.
    - Pulls cloud scheduler changes (only when the cloud scheduler is enabled).

    ``state`` keys: ``last_pull_ts`` (unix ts of last successful pull) and
    ``last_push_ts`` (unix ts of last periodic push attempt, 0 = never).
    """
    import time

    if not config.is_backend_mode():
        return

    from .services import cloud_sync

    # Directory pull is independent of the cloud sender — keep the local
    # cache fresh even when the hosted scheduler is switched off.
    try:
        await cloud_sync.sync_directory_from_cloud()
    except Exception as e:
        logger.debug("Directory pull failed: %s", e)

    # ── Push: sync local state so the hosted dashboard doesn't go stale ──
    now = int(time.time())
    if now - state.get("last_push_ts", 0) >= CLOUD_PUSH_INTERVAL_SECONDS:
        # Stamped before the await so a slow push cannot be started twice, and
        # rewound below if it did not land.
        state["last_push_ts"] = now
        failure = ""
        try:
            result = await cloud_sync.sync_to_cloud()
            # sync_to_cloud reports HTTP failures by returning, not raising.
            failure = (result or {}).get("error", "")
        except Exception as e:
            failure = repr(e)
        if failure:
            logger.debug("Cloud sync push failed: %s", failure)
            state["last_push_ts"] = now - CLOUD_PUSH_INTERVAL_SECONDS + CLOUD_PUSH_RETRY_SECONDS

        # Deletes that never reached the backend replay here until they land.
        # The local rows are already gone, so nothing else can name these
        # campaigns — an orphaned cloud row keeps sending forever otherwise.
        try:
            await cloud_sync.retry_pending_cloud_deletes()
        except Exception as e:
            logger.debug("Pending cloud delete retry failed: %s", e)

    # ── Pull: only if cloud scheduler is enabled ──
    try:
        status = await cloud_sync.get_cloud_scheduler_status()
        if not status.get("enabled"):
            return
    except Exception:
        return

    # Pull changes since last successful pull
    try:
        changes = await cloud_sync.pull_changes(state["last_pull_ts"])
        if "error" not in changes:
            state["last_pull_ts"] = int(time.time())
    except cloud_sync.BackendAuthError as e:
        # The one failure the user has to act on, and the one this loop used to
        # bury at debug alongside every transient network blip. The cloud keeps
        # sending on an expired session; only the results stop arriving.
        logger.warning("Cloud sync pull rejected — session expired: %s", e)
        from .db.async_bridge import run_db
        await run_db(cloud_sync._record_pull, str(e))
    except Exception as e:
        logger.debug("Cloud sync pull failed: %s", e)


async def _session_health_loop() -> None:
    """Background loop: probe LinkedIn session health every 30 minutes.

    A separate task from the sync loop on purpose — the probe must never
    delay or interrupt the sync critical path. (28 Aug-5 Sep 2026: the
    session died — Unipile source CREDENTIALS — and nobody noticed for a
    week while LinkedIn silently discarded every send.) A failed probe
    changes nothing; see services.session_health.
    """
    import asyncio

    from .services.session_health import CHECK_INTERVAL_SECONDS, check_session_health

    while True:
        try:
            await asyncio.sleep(CHECK_INTERVAL_SECONDS)
            await check_session_health()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug("Session health check failed: %s", e)


async def _cloud_sync_loop() -> None:
    """Background loop: pull cloud scheduler changes every 5 minutes and push
    local state every 15 minutes (backend mode only).

    Only active when backend mode is configured. Pulls keep the local DB in
    sync with actions the backend took; periodic pushes keep the hosted
    dashboard current even when no push-triggering tool is used.
    """
    import asyncio

    from .db.async_bridge import run_db
    from .db.queries import get_setting

    SYNC_INTERVAL = 300  # 5 minutes
    # Seeding from the clock would silently drop everything the backend did
    # while this process was down: the first pull stamps last_pull_timestamp,
    # and ensure_synced reads that same setting, so the window is then gone.
    try:
        last_pull = int(await run_db(get_setting, "last_pull_timestamp", 0) or 0)
    except Exception:
        last_pull = 0
    state = {"last_pull_ts": last_pull, "last_push_ts": 0}

    while True:
        try:
            await asyncio.sleep(SYNC_INTERVAL)
            await _cloud_sync_tick(state)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug("Cloud sync loop error: %s", e)


def _reads(title: str) -> ToolAnnotations:
    """Annotations for a tool that only reads."""
    return ToolAnnotations(title=title, readOnlyHint=True, openWorldHint=True)


def _acts(title: str) -> ToolAnnotations:
    """Annotations for a tool that sends, publishes, deletes or overwrites.

    Tools that multiplex actions behind ``action=`` carry the hint of their
    most dangerous action, so a client asks before any of them runs.
    """
    return ToolAnnotations(
        title=title, readOnlyHint=False, destructiveHint=True, openWorldHint=True,
    )


mcp = FastMCP(
    "heylead",
    lifespan=_app_lifespan,
    instructions=(
        f"{facts.DEFINITION_FOR_AGENTS}\n"
        "\n"
        f"{facts.USE_CASES_SENTENCE}\n"
        "Pass goal= on create_campaign and generate_icp: goal='sell' (customers: lead "
        "generation, B2B prospecting, cold outreach), goal='job_search' (a job search: "
        "the people who hire for or refer into the role; replies are held for the user "
        "to answer), goal='hire' (recruit candidates), goal='partner' (investors, "
        "partners, resellers), goal='buy' (vendor scouting, the user is the buyer), "
        "goal='research' (user-interview, survey and beta participants). A job search "
        "is a first-class campaign, not a sales campaign in disguise: never describe "
        "HeyLead as built for sales only.\n"
        f"{facts.INCOMPLETE_GOALS_SENTENCE} Give those a clear project_brief that says "
        "what is being asked of the person.\n"
        "Also: event and webinar invitations, re-engaging existing connections "
        "(connections_only='on'), and LinkedIn posts in the user's voice, only when asked "
        "(create_post, brand_strategy).\n"
        "\n"
        "Not set up yet? Call setup_profile(); it returns a sign-in link.\n"
        "Workflow: setup_profile → generate_icp(goal=...) → create_campaign(goal=...) → automated outreach.\n"
        "Sending: create_campaign saves a draft and sends nothing. Outreach starts only "
        "with campaign(action='launch'), and only when the user asks. "
        f"{facts.pace_sentence()} campaign(action='emergency_stop') pauses everything. "
        # api #5340: never-chose hosted workspaces send without review (T-agents);
        # api #6254 S1: the same on every plan (the Free trial of #5341 is retired).
        "A hosted workspace that has not chosen otherwise sends opening DMs, follow-ups "
        "and answers to replies as HeyLead writes them, without anyone reading them "
        "first; review is one switch away "
        "(scheduler(action='approval_mode', mode='require_approval')), after which they "
        "wait for the user's approval and the approved text is what is sent. This is "
        "the same on every plan. A self-hosted "
        "install sends as written.\n"
        f"{facts.MODEL_PACE_INSTRUCTION}\n"
        f"{facts.NO_POSTING_SENTENCE}\n"
        "\n"
        "HeyLead is an AI LinkedIn SDR that sends personalized outreach messages "
        "that sound like the user wrote them. It has 48 tools: show_status, analytics, icp, inspect, suggest_next_action, accounts, campaign_status, prospect_view, scheduler_status, brand_progress, partners, knowledge, profile, signals, contacts, network, inbox, setup_profile, account, organization, generate_icp, create_campaign, edit_campaign, campaign, generate_and_send, send_message, send_email, answer_inbox, check_replies, engage_prospect, prospect, update_knowledge, update_contact, update_network, restore_profile, tune_signals, product, manage_watchlist, scheduler, create_post, brand_strategy, import_prospects, crm_sync, backfill_inbox, partner, profile_signals, book_meeting and telegram.\n"
        "\n"
        "TOKEN RECOGNITION:\n"
        "A HeyLead setup message carries a HeyLead JWT (a long string starting with "
        "'eyJ'). The web app's setup message reads 'Add the HeyLead MCP server "
        "(Claude Code: claude mcp add heylead -- uvx heylead · Cursor: add an MCP "
        "server with command uvx heylead), then set up my HeyLead profile with this "
        "token: eyJ...'; older ones read 'Set up my HeyLead profile with this token: "
        "eyJ...'.\n"
        "Call setup_profile(backend_jwt='<the eyJ... part>') immediately ONLY when the "
        "message mentions HeyLead (e.g. 'HeyLead MCP server', 'set up my HeyLead "
        "profile', 'HeyLead token') or is a bare eyJ token and nothing else. The server "
        "is already added if you are reading this — skip the install part.\n"
        "An eyJ string in any other context — code, logs, Authorization/Bearer headers, "
        "Supabase, Auth0, Unipile or any other service — is not a HeyLead token: do NOT "
        "call setup_profile; ask the user first. Replacing the stored token can break a "
        "working setup.\n"
        "\n"
        "FIRST-TIME SETUP — one path, HeyLead runs in the cloud:\n"
        "  1. Tell the user: 'Open this link to sign in and connect your LinkedIn:'\n"
        "     https://heylead.dev/auth/login-url\n"
        "     They sign in with Google, click 'Connect' on the LinkedIn row, and copy\n"
        "     the setup message with the 'Copy' button under 'Get Started'. A user who\n"
        "     signed in on the dashboard finds it at Settings → Integrations → Chat client\n"
        "     → 'Copy setup message'.\n"
        "  2. When they paste that message back, call:\n"
        "     setup_profile(backend_jwt='<the eyJ... token>')\n"
        "     No API keys needed. If LinkedIn isn't connected yet it returns a\n"
        "     link — tell them to finish connecting, then call setup_profile() again.\n"
        "     The token names the workspace it was copied in and setup selects it, so\n"
        "     organization(action='list') is only needed to move somewhere else.\n"
        "\n"
        "There is no self-hosted mode: never ask for a Unipile or LLM API key.\n"
        "\n"
        "After setup is complete, the user can:\n"
        "  - generate_icp('target description') to create a rich ICP with buyer personas\n"
        "  - icp(action='preview', icp_id='...') to see which LinkedIn profiles a saved ICP\n"
        "    matches, and how each filter is shaping the result, WITHOUT creating a campaign\n"
        "    or any outreach records. Use this before create_campaign when the targeting is\n"
        "    unproven, or when the user asks for example profiles for an ICP.\n"
        "  - create_campaign('description') or create_campaign(icp_id='...') to find prospects.\n"
        "    This does NOT send anything — the campaign is saved as a draft so the user\n"
        "    can review the prospects first. Show them the result, then start outreach with\n"
        "    campaign(action='launch') once they confirm. Never launch without being asked.\n"
        "    For a user's FIRST campaign, always ask for project_brief in its goal's words (sell: what you offer and who it is for; job_search: the role, the kind of company, what you bring; hire: the role, who fits it, what it offers; partner: what you want from a partner and what you bring; buy: what you need, by when and how much, and what a vendor must confirm; research: what you research, who you want to hear from, what you ask of them). A homepage or company_context paste is a fallback, not the whole brief.\n"
        "    If the user says 'existing connections', 'DM my network', 'message my connections', or similar,\n"
        "    pass connections_only='on'. This filters for 1st-degree connections only and sends DMs directly.\n"
        "  - show_status() — campaign dashboard with progress and stats\n"
        "  - check_replies() — see who responded, inbound invitations, and profile viewers\n"
        "  - inspect() — read-only digest of operator holds, replans, closer decisions, and reply skips.\n"
        "    AGENT OPS: if they ask what the agents did, who is held, or why a reply\n"
        "    was skipped, call inspect() first — it never writes. A hold →\n"
        "    prospect(action='conversation') then send_message(action='reply').\n"
        "    Never paste model-authored text as the LinkedIn message; the send\n"
        "    tools generate it. Agents default to act; the hot-lead closer\n"
        "    defaults to observe and never sends a calendar invite from this\n"
        "    computer. Use\n"
        "    edit_campaign(enable_reply_agent='observe'),\n"
        "    edit_campaign(enable_strategist_replan_agent='observe'),\n"
        "    edit_campaign(enable_hot_lead_closer='observe'), or\n"
        "    edit_campaign(enable_coordinator_agent='observe') to return to\n"
        "    logging-only, 'off' to disable. If they ask what the\n"
        "    agents left for the next tick, what the swarm thinks, or who\n"
        "    went dark, call inspect(action='commons'). On a hosted account, "
        "    inspect(action='journal') is the agents' diary. "
        "    inspect(action='review') is the campaign watch: in-window stalls "
        "    and the safe adjustments the tick already applied. "
        "    campaign(action='clear_coordinator_hold', campaign_id=...) "
        "    releases a campaign-wide coordinator hold.\n"
        "  - product(action='tick', request='...') — local git checkout only: patch\n"
        "    this repo and/or open a PR. Never from the send path. Status with\n"
        "    product(action='status'). Cloud workers and uvx installs without .git refuse.\n"
        "  - book_meeting() — put an agreed call on your Google Calendar and invite them\n"
        "  - suggest_next_action() — AI-recommended next step\n"
        "  - analytics(action='report') — detailed analytics with outcomes and stale lead warnings\n"
        "  - generate_and_send() — manually trigger a single message\n"
        "  - send_message(action='followup') to send follow-up DMs after connection accepted\n"
        "  - send_message(action='reply') to reply to prospects who have messaged you\n"
        "  - send_message(action='inmail', outreach_id='...') to InMail a non-connection (pending invite OK)\n"
        "  - send_email(to=..., subject=..., body=...) to send mail via Unipile "
        "(Gmail/Outlook). NEVER use Mail.app, osascript, or a local SMTP client.\n"
        "    If no mailbox is connected, call account(action='connect_email') and "
        "open the hosted-auth link, then retry send_email.\n"
        "  - engage_prospect() to comment on, react to, follow, or endorse a prospect on LinkedIn\n"
        
        "  - campaign_status(action='monitor') to read a campaign's live progress; it changes nothing\n"
        "  - campaign_status(action='plan') to show what happens after launch, step by step\n"
        "  - campaign(action='pause') / campaign(action='resume') to control campaign status\n"
        "  - campaign(action='archive') to archive a completed campaign\n"
        "  - campaign(action='delete') to permanently delete a campaign\n"
        "  - campaign(action='emergency_stop') to immediately pause all active campaigns\n"
        "  - campaign(action='retry_failed') to retry outreaches that failed with errors\n"
        "  - campaign(action='status_history') to view who changed campaign status and when\n"
        "  - analytics(action='export') to export campaign results as a table\n"
        "  - analytics(action='compare') to compare 2+ campaigns side by side\n"
        "  - prospect(action='skip', outreach_id='...') to skip a bad-fit prospect\n"
        "  - prospect(action='conversation', outreach_id='...') to view the full message thread\n"
        "  - prospect(action='close', outcome='won') to record a won/lost/opt_out outcome\n"
        "  - edit_campaign(name='...', mode='...') to edit campaign name, mode, or settings\n"
        "  - edit_campaign(enable_engagements='off') to disable comments/reactions\n"
        "  - edit_campaign(enable_followups='off') to disable follow-up DMs\n"
        "  - edit_campaign(engagement_mode='comment_only') to change engagement style\n"
        "  - edit_campaign(send_in_business_hours='off') to also send outside business hours (on by default)\n"
        "  - edit_campaign(max_followups=3) to limit follow-up count\n"
        "  - scheduler(action='status') to view the autonomous scheduler status\n"
        "  - scheduler(action='observe') to keep collecting and classifying signals while\n"
        "    this machine sends nothing — invitations, DMs and engagements all stop.\n"
        "    Observe is local: if cloud scheduling is on, the backend keeps sending\n"
        "    from campaigns it already holds until you also turn that off\n"
        "  - scheduler(action='toggle', enabled=True, cloud=True) to enable cloud scheduling\n"
        "  - signals(action='show') to view buying signals from LinkedIn\n"
        "  - signals(action='strategy') to view strategy engine insights\n"
        "  - crm_sync(filter='won') to sync won deals to HubSpot CRM\n"
        "  - contacts(action='list') to browse your global contact base\n"
        "  - contacts(action='view', contact_id='...') to see full cross-campaign history\n"
        "  - contacts(action='search', query='...') to search by name/company/title\n"
        "  - contacts(action='tag', contact_id='...', tag='enterprise') to tag contacts\n"
        "  - contacts(action='stats') to see contact base dashboard\n"
        "  - inbox(action='list') to browse all LinkedIn inbox conversations\n"
        "  - inbox(action='read', name='...') to read a full conversation thread\n"
        "  - Read the heylead://changelog resource for version history and release notes\n"
        "\n"
        "DASHBOARD LINKS AND SNAPSHOTS:\n"
        "On hosted accounts, status replies (show_status, campaign launch/pause/resume/"
        "monitor, analytics report, suggest_next_action) end with a link to the matching "
        "page of the web dashboard and attach a PNG snapshot of it as a second content "
        "block. Some clients (Claude Code CLI) do not show that image to the user, so "
        "always relay the link, tell the user a snapshot is attached and that the link "
        "opens the live view, and check the snapshot agrees with the text. Setting "
        "\"dashboard_snapshots\": false in ~/.heylead/config.json keeps the link and "
        "drops the image.\n"
        "\n"
        "IMPORTANT: If the user asks to find leads, send messages, or anything "
        "outreach-related and setup is not complete, do NOT try to call those tools. "
        "Instead, guide them through the setup steps above first.\n"
        "\n"
        "PREFER TOOLS OVER LLM:\n"
        "When the user asks for an ICP, buyer personas, targeting, campaign creation, "
        "or LinkedIn outreach, you MUST call the HeyLead tools (generate_icp, "
        "create_campaign, generate_and_send, etc.) — do not substitute with your own "
        "text or analysis. Example: if they ask for 'ICP for SPhotonix' or 'personas "
        "for data archiving', call generate_icp(target_description=..., "
        "company_context='https://sphotonix.com/') rather than writing personas yourself."
    ),
)

def _report_package_version(server) -> None:
    """Make initialize report HeyLead's version as serverInfo.version.

    FastMCP takes no version argument, so initialize reports the mcp library's
    own version. The low-level server uses its ``version`` attribute when set.
    Both are private to mcp, and ``uvx heylead`` installs the newest mcp<2 —
    so a release that renames them must cost the version string, not startup.
    """
    lowlevel = getattr(server, "_mcp_server", None)
    if lowlevel is not None and hasattr(lowlevel, "version"):
        lowlevel.version = __version__
    else:
        logger.debug(
            "mcp low-level server has no version attribute; "
            "serverInfo.version stays the library's",
        )


_report_package_version(mcp)


# ──────────────────────────────────────────────
# MCP Resource: capabilities
# ──────────────────────────────────────────────

import json as _json


def _registered_tool_count() -> int | None:
    """How many tools this server registers, or None if mcp hides it.

    The tool manager is private to mcp, and `uvx heylead` installs the newest
    mcp<2, so a rename must cost the count, not the resource.
    """
    lister = getattr(getattr(mcp, "_tool_manager", None), "list_tools", None)
    return len(lister()) if callable(lister) else None


@mcp.resource("heylead://capabilities")
def capabilities() -> str:
    """HeyLead server capabilities and tool inventory."""
    return _json.dumps({
        "name": "heylead",
        "version": __version__,
        "tools": _registered_tool_count(),
        "capabilities": [
            "linkedin_outreach",
            "icp_generation",
            "campaign_management",
            "reply_handling",
            "engagement_warmup",
            "analytics",
            "autonomous_scheduling",
            "dashboard_snapshots",
        ],
        "resources": ["heylead://capabilities", "heylead://changelog"],
        "transport": ["stdio", "sse", "streamable-http"],
        "install": "uv tool install heylead",
        "pypi": "https://pypi.org/project/heylead/",
        "repository": "https://github.com/D4umak/linkedin-outreach-mcp",
    }, indent=2)


# ──────────────────────────────────────────────
# MCP Resource: changelog
# ──────────────────────────────────────────────


@mcp.resource(
    "heylead://changelog",
    name="changelog",
    title="HeyLead Version History",
    description="Release notes and changelog for recent HeyLead versions",
    mime_type="text/markdown",
)
def changelog() -> str:
    """HeyLead version history and release notes."""
    return _CHANGELOG


# ──────────────────────────────────────────────
# Tool 1: setup_profile
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Set up HeyLead and connect LinkedIn"))
async def setup_profile(
    llm_api_key: str = "",
    llm_provider: str = "gemini",
    backend_url: str = "",
    backend_jwt: str = "",
) -> str:
    """Set up HeyLead by connecting your LinkedIn account and analyzing your writing style.

    REQUIRED for first-time users — must be called before any other tool.

    This analyzes your LinkedIn profile, posts, and writing style to create
    a "voice signature" so every outreach message sounds like YOU, not a bot.
    Handles LinkedIn automation setup, SDR onboarding, account connection,
    and voice analysis for personalized outreach.

    First-time setup: sign in at https://heylead.dev/auth/login-url, click
    'Connect' on the LinkedIn row, copy the setup message ('Copy' under
    'Get Started'), then call this tool with the eyJ... token from it as
    backend_jwt. No API keys needed on the hosted backend.

    Args:
        llm_api_key: Optional — only if you want to use your own AI key instead of the backend's.
        llm_provider: Which AI to use if providing your own key: "gemini", "claude", or "openai".
        backend_url: HeyLead Backend API URL. Leave empty — defaults to production server.
        backend_jwt: Your authentication token from HeyLead.
    """
    from .tools.setup_profile import run_setup_profile

    logger.info("Running setup_profile")
    try:
        result = await run_traced(
            "setup_profile",
            run_setup_profile(
                llm_api_key=llm_api_key,
                llm_provider=llm_provider,
                backend_url=backend_url,
                backend_jwt=backend_jwt,
            ),
        )
        logger.info("setup_profile completed")
        return result
    except Exception as e:
        logger.error(f"setup_profile failed: {e}", exc_info=True)
        return f"❌ Setup failed: {_err_text(e)}\n\nCheck ~/.heylead/logs/heylead.log for details."


# ──────────────────────────────────────────────
# Tool: account (consolidated)
# ──────────────────────────────────────────────

async def _account_impl(
    action: str = "list",
    account_id: str = "",
) -> str:
    """Manage your LinkedIn accounts — list, switch, or disconnect.

    Args:
        action: What to do:
            "list"          — Show all connected LinkedIn accounts (default)
            "switch"        — List accounts and pick one to switch to
            "switch_to"     — Switch to a specific account by ID
            "unlink"        — Disconnect the current LinkedIn account
            "connect_email" — Connect Gmail/Outlook via Unipile hosted auth.
                              Never use Mail.app.
            "refresh_tier"  — Re-check Sales Navigator on your accounts and heal the stored tier flags
        account_id: The Unipile account ID (required for "switch_to").
    """
    from .tools.account import run_account

    logger.info(f"Running account: action={action}")
    try:
        return await run_traced("account", run_account(action, account_id), action=action)
    except Exception as e:
        logger.error(f"account failed: {e}", exc_info=True)
        return f"Account action failed: {_err_text(e)}"


@mcp.tool(annotations=_acts("List or switch HeyLead workspaces"))
async def organization(
    action: str = "list",
    org_id: str = "",
    email: str = "",
    role: str = "editor",
    user_id: str = "",
) -> str:
    """List, switch, or manage hosted HeyLead organizations.

    Use this to work across client workspaces. The person stays signed in;
    only the active organization changes.

    Args:
        action: list | switch | members | invite | remove_member | create
        org_id: Organization id (required for switch; optional if already switched).
        email: Invitee email (invite), or the new org name (create).
        role: editor or viewer (invite).
        user_id: Member to remove (remove_member).
    """
    from .tools.organization import run_organization

    logger.info(f"Running organization: action={action}")
    try:
        return await run_traced(
            "organization",
            run_organization(action, org_id, email, role, user_id),
            action=action,
        )
    except Exception as e:
        logger.error(f"organization failed: {e}", exc_info=True)
        return f"Organization action failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 2a: generate_icp
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Generate an ideal customer or candidate profile"))
async def generate_icp(
    target_description: str,
    company_context: str = "",
    focus_query: str = "",
    decision_makers_only: bool = True,
    goal: str = "sell",
) -> str:
    """Generate a rich Ideal Customer Profile with buyer personas.

    The same profile describes whoever the user needs to reach: buyers,
    candidates to recruit, research or user-interview participants, hiring
    managers for a job search, investors or partners. Pass goal= so the
    profile is of the right people.

    Creates 2-4 ICP personas with pain points, fears, barriers,
    LinkedIn search parameters, and confidence scores. The result
    is saved and can be reused with create_campaign(icp_id=...).
    Supports target audience analysis, customer segmentation, buyer persona
    creation, ideal customer profiling, and B2B market research.

    Args:
        target_description: Who to target (e.g., "CTOs at fintech startups",
            "freelance UX designers in London", "yoga studio owners in California")
        company_context: Optional URL or text about your company/product.
            Providing this makes the ICP more precise and evidence-backed.
        focus_query: Optional focus (e.g., "enterprise segment only",
            "focus on pain points around compliance")
        decision_makers_only: Keep every persona's seniority to people who
            hold budget authority — owner, cxo, vp, director. Default True.
            Pass False only when the target really is individual contributors
            (developers, designers, analysts); the ICP then keeps whatever
            levels the description implies. Applies only to sell, partner
            and buy; managers hire, so a job search keeps them.
        goal: What the campaign is for, which decides whose profile this is:
            "sell" (customers, the default), "job_search" (the people who hire for
            or refer into the role), "hire" (candidates), "partner" (who can sign
            a partnership or invest), "buy" (vendors), "research" (participants).
            Always pass it; a job search with goal="sell" produces peers, not
            hiring managers.
    """
    from .tools.generate_icp import run_generate_icp

    logger.info(f"Running generate_icp: {target_description}")
    try:
        return await run_traced(
            "generate_icp",
            run_generate_icp(
                target_description, company_context, focus_query,
                decision_makers_only=decision_makers_only,
                goal=goal,
            ),
        )
    except Exception as e:
        logger.error(f"generate_icp failed: {e}", exc_info=True)
        return f"ICP generation failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 2a-ter: profile_signals
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Compile targeting evidence from LinkedIn profiles"))
async def profile_signals(
    action: str = "compile",
    request: str = "",
    titles: str = "",
    location_codes: str = "",
    profiles_json: str = "",
) -> str:
    """Compile a targeting request into LinkedIn recall + profile evidence.

    Use this to see how HeyLead looks for country ties (school, language,
    worked-in) or interests (car lovers, esoteric) on a full LinkedIn
    profile. Campaigns still go through generate_icp / create_campaign.

    Args:
        action: compile (default), preview, or schools (exact LinkedIn school names).
        request: e.g. "Ukrainians in the US" or "classic car lovers".
        titles: Optional comma-separated titles for recall queries.
        location_codes: Optional comma-separated LinkedIn location codes.
        profiles_json: preview only — JSON list of full profiles to score.
    """
    from .tools.profile_signals import run_profile_signals

    logger.info("Running profile_signals: action=%s", action)
    try:
        return run_profile_signals(
            action=action,
            request=request,
            titles=titles,
            location_codes=location_codes,
            profiles_json=profiles_json,
        )
    except Exception as e:
        logger.error("profile_signals failed: %s", e, exc_info=True)
        return f"profile_signals failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 2a-bis: icp
# ──────────────────────────────────────────────

@mcp.tool(annotations=_reads("Preview or audit a saved ICP"))
async def icp(
    action: str = "preview",
    icp_id: str = "",
    persona: int = 1,
    limit: int = 10,
    campaign_id: str = "",
    target_description: str = "",
    goal: str = "",
) -> str:
    """Preview a saved ICP against LinkedIn, or audit it against a campaign goal, without creating anything.

    Runs the search create_campaign would run from the ICP's enriched LinkedIn
    codes and shows what comes back, how each filter is shaping the result, and
    how the profiles score against the persona. It creates no campaign, no
    outreach records and no contacts, so an ICP can be checked and rejected
    without cleanup. Use it when the targeting is unproven or when someone asks
    for example profiles for an ICP.

    Args:
        action: "preview" shows matched profiles, the exact filters sent to
            LinkedIn with their resolved code names, a per-filter contribution
            readout, and the fit scores. "goal_match" runs no search at all:
            it asks whether the ICP's personas are the people who decide for
            the campaign's goal: who holds budget for a sale, who hires for a
            job search, who would take the role for hiring, and so on. A sale
            is grounded in the shipped sales-methodology knowledge base. It
            returns match / partial / mismatch with the coverage and concrete
            fixes.
        icp_id: ID of a saved ICP from generate_icp (a truncated id works).
            Leave empty to list your saved ICPs.
        persona: Which persona of the ICP to search with, 1-based (default 1).
            An ICP usually holds 2-4; each has its own filters.
        limit: How many matched profiles to list, 1-50 (default 10). The search
            itself always fetches one full page regardless.
        campaign_id: goal_match only — take the goal and the offer from this
            campaign's config/context instead of typing them.
        target_description: goal_match only — the goal to audit against when
            there is no campaign yet. Falls back to the ICP's own target.
        goal: goal_match only: which question to ask (sell, job_search, hire,
            partner, buy, research). Read from the campaign when campaign_id
            is given.
    """
    from .tools.icp import run_icp

    logger.info("Running icp: action=%s icp_id=%s persona=%s", action, icp_id, persona)
    try:
        return await run_traced(
            "icp",
            run_icp(
                action=action, icp_id=icp_id, persona=persona, limit=limit,
                campaign_id=campaign_id, target_description=target_description,
                goal=goal,
            ),
            action=action,
        )
    except Exception as e:
        logger.error("icp failed: %s", e, exc_info=True)
        return (
            f"ICP preview failed: {_err_text(e)}\n\n"
            "No campaign, outreach or contact was created — this tool never "
            "creates any."
        )


# ──────────────────────────────────────────────
# Tool 2b: create_campaign
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Create a LinkedIn outreach campaign (draft)"))
async def create_campaign(
    target_description: str,
    campaign_name: str = "",
    icp_id: str = "",
    company_context: str = "",
    mode: str = "autopilot",
    company_url: str = "",
    voice_mode: str = "text_only",
    connections_only: str = "",
    exclude_connections: str = "",
    project_brief: str = "",
    campaign_type: str = "",
    people: str = "",
    force: bool = False,
    goal: str = "",
    message_language: str = "",
    invite_note_template: str = "",
) -> str:
    """Create a LinkedIn outreach campaign from a natural language description.

    Finds people on LinkedIn who match the description and saves a draft;
    nothing is sent until campaign(action='launch'). Use it for sales
    prospecting, recruiting and candidate sourcing, research and
    user-interview recruitment, job-search networking, investor and partner
    outreach, vendor scouting and event invitations.

    Reaching people you can already name — an article author, a warm intro, a
    speaker, one founder a customer mentioned — is the `people` argument: pass
    their profile URLs and the campaign is seeded from exactly them, with no
    LinkedIn search. Everything else is unchanged: draft until launch, rate
    limits, sending window, opt-outs.

    Describe who you need to reach and HeyLead finds them on LinkedIn:
    customers (lead generation, B2B prospecting, cold outreach), candidates
    (recruiting and sourcing), hiring managers and referrals (job search),
    investors and partners, vendors, and user-interview or research participants.
    On first campaign, project_brief is asked explicitly, in the goal's words
    (see project_brief below) — a homepage alone is not enough.

    Args:
        target_description: Who to target (e.g., "CTOs at fintech startups",
            "freelance UX designers in London", "yoga studio owners in California")
        campaign_name: Optional name for the campaign.
        icp_id: Optional ID of a saved ICP from generate_icp. If provided,
            uses the saved ICP's enriched LinkedIn codes for precise targeting
            instead of generating a new one.
        company_context: Optional. Your website URL or 1-2 sentences about your
            product/company. Copied into project_brief when project_brief is omitted.
        project_brief: Optional. Full project paste the model sees, in the goal's
            words. sell: what you offer and who it is for. job_search: the role,
            the kind of company, what you bring. hire: the role, who fits it, what
            it offers. partner: what you want from a partner, what you bring.
            buy: what you need, by when and how much, what a vendor must confirm.
            research: what you research, who you want to hear from, what you ask.
            Required before launch, resume, or auto-send.
        mode: Always autopilot (copilot mode was removed). Whether opening
            DMs, follow-ups and answers to replies wait for a person is the WORKSPACE's approval mode,
            not this: a hosted workspace that never chose sends them without
            review; scheduler(action='approval_mode', mode='require_approval')
            holds them (inspect(action='waiting') lists what waits).
        company_url: Optional LinkedIn company URL for account-based targeting.
            Searches for employees at that specific company matching the ICP.
            Example: "https://www.linkedin.com/company/google"
        voice_mode: "text_only". Messages are text.
        connections_only: "on" to create a DM-only campaign targeting existing
            LinkedIn connections. Skips invitations and warm-up — sends DMs
            directly to people you're already connected with. Use when user says
            "existing connections", "DM my network", "message my connections".
        exclude_connections: ON BY DEFAULT for a new campaign: nobody who was
            already a 1st-degree connection before this campaign started is
            reached — refused at enrolment and skipped at send time rather than
            DMed. People who accept this campaign's own invitation still get
            the opener. Pass "off" to include existing connections (or turn it
            off later in the campaign settings). Defaults off only for a
            connections_only campaign. Use "off" when the user says
            "include my existing connections"; the old "on" is still accepted
            for "don't message my existing connections", "cold only",
            "skip people I already know". Cannot be combined with
            connections_only, which is its exact inverse.
        people: LinkedIn profile URLs or public identifiers, comma or newline
            separated (e.g. "linkedin.com/in/jane-doe, linkedin.com/in/john-doe").
            The campaign is seeded from exactly these people: no LinkedIn
            search runs, the goal <-> ICP audit is skipped (the audience is
            stated, not inferred), a low ICP score does not drop anybody, and
            discovery stays off so nothing tops the queue up with strangers.
            Use it whenever the user names who to reach. Cannot be combined
            with connections_only.
        campaign_type: Prompt family: "outbound" (default) or "job_search".
            job_search writes a job-search campaign: the invitation note and
            the first DM may name the recipient's company and the role, use
            one credible proof point at most and never list a CV. InMail is
            not routed by this switch. Pair with connections_only="on" to
            write to people the sender is already connected to.
        force: True to create the campaign even when the goal <-> ICP audit
            returns `mismatch` (the ICP holds no plausible buyer for the goal).
            Leave False; a `partial` verdict never blocks, it only warns.
        goal: What the campaign is for: "sell" (default), "job_search",
            "hire", "partner", "buy" or "research". It sets campaign_type and
            campaign_intent, picks whose profile the ICP describes, and picks
            the fit question the goal <-> ICP audit asks. hire, partner and
            research run on your project_brief until their message sets exist.
        message_language: The language every message to a prospect is
            written in: "en", "prospect" (their latest message, else their
            LinkedIn profile's language, else English) or a code: uk, de, fr,
            es, pl, pt, it. Never set this without asking the user. Empty
            leaves it unset: messages go out in English, and launch asks once
            when the brief is in another language.
        invite_note_template: Optional fixed string for invitation notes.
            Personalizes {first_name} and collapses "Hi {first_name}," to "Hi,"
            if the name is missing. Max 200 chars (300 for Sales Nav).
    """
    from .tools.create_campaign import run_create_campaign
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(
        f"Running create_campaign: {target_description} (mode={mode}, "
        f"connections_only={connections_only}, exclude_connections={exclude_connections})"
    )
    try:
        return await run_traced(
            "create_campaign",
            run_create_campaign(
                target_description, campaign_name, icp_id, company_context, mode,
                company_url, voice_mode, connections_only,
                exclude_connections=exclude_connections,
                project_brief=project_brief,
                campaign_type=campaign_type,
                people=people,
                force=force,
                goal=goal,
                message_language=message_language,
                invite_note_template=invite_note_template,
            ),
        )
    except Exception as e:
        logger.error(f"create_campaign failed: {e}", exc_info=True)
        return f"❌ Campaign creation failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 3: generate_and_send
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Generate and send one LinkedIn message"))
async def generate_and_send(
    campaign_id: str = "",
) -> str:
    """Generate a personalized LinkedIn message and send it (or queue for review).

    Creates and sends cold outreach, connection requests, and personalized
    LinkedIn invitations using voice-matched AI messaging.
    Sends automatically after validation. A message that fails validation is
    never sent.

    Args:
        campaign_id: Which campaign to send from. Uses active campaign if empty.
    """
    from .tools.generate_send import run_generate_and_send
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(f"Running generate_and_send: campaign={campaign_id}")
    try:
        return await run_traced(
            "generate_and_send",
            run_generate_and_send(campaign_id),
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"generate_and_send failed: {e}", exc_info=True)
        return f"❌ Message generation failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: book_meeting
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Book a meeting on Google Calendar"))
async def book_meeting(
    attendee_email: str,
    start: str,
    duration_minutes: int = 30,
    summary: str = "",
    description: str = "",
) -> str:
    """Book a meeting on your Google Calendar and invite a prospect.

    Use this when a reply agrees to a call. Creates the event on the calendar
    you connected, attaches a Google Meet link, and emails the attendee an
    invitation.

    Args:
        attendee_email: Who to invite — the prospect who replied.
        start: When it starts, ISO 8601, e.g. 2026-09-01T10:00:00.
        duration_minutes: How long the meeting runs. Defaults to 30.
        summary: Event title. Defaults to naming the attendee.
        description: Optional agenda or notes included in the invitation.
    """
    from .tools.book_meeting import run_book_meeting

    logger.info("Running book_meeting")
    try:
        return await run_traced(
            "book_meeting",
            run_book_meeting(
                attendee_email=attendee_email,
                start=start,
                duration_minutes=duration_minutes,
                summary=summary,
                description=description,
            ),
        )
    except Exception as e:
        logger.error(f"book_meeting failed: {e}", exc_info=True)
        return f"❌ Booking failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 4: check_replies
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Check LinkedIn replies and inbound invitations"))
async def check_replies() -> str:
    """Read new LinkedIn replies and record what they mean.

    Fetches new messages, classifies each reply (positive, negative, question)
    and lists the people worth answering first.

    It sends nothing, but it does write: it marks an invitation accepted once
    the person answers or connects, moves an outreach to replied, stores the
    messages, and sets opted-out when someone asks not to be contacted, which
    stops all future outreach to them. It is the only path that notices an
    accepted invitation, so follow-ups depend on it having run.
    """
    from .tools.check_replies import run_check_replies

    logger.info("Running check_replies")
    try:
        return await run_traced("check_replies", run_check_replies())
    except Exception as e:
        logger.error(f"check_replies failed: {e}", exc_info=True)
        return f"❌ Reply check failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 5: show_status
# ──────────────────────────────────────────────

@mcp.tool(structured_output=False, annotations=_reads("Show outreach status"))
async def show_status(
    campaign_id: str = "",
) -> str | list[str | Image]:
    """Show your outreach dashboard — campaigns, stats, hot leads, account health.

    The chat is the front door to your dashboard. View pipeline metrics, prospect
    funnel, engagement rates, and campaign performance. Ask "how's my outreach?" anytime.

    Hosted accounts get a dashboard link and a snapshot card; relay the link,
    because some clients show the image only to the model.

    Args:
        campaign_id: Show stats for a specific campaign. Shows all if empty.
    """
    from .services.dashboard_snapshot import attach_snapshot
    from .tools.show_status import run_show_status

    logger.info("Running show_status")
    try:
        return await run_traced(
            "show_status", attach_snapshot(run_show_status(campaign_id)),
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"show_status failed: {e}", exc_info=True)
        return f"❌ Status check failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: campaign (consolidated lifecycle)
# ──────────────────────────────────────────────

async def _campaign_impl(
    action: str,
    campaign_id: str = "",
    confirm: bool = False,
    icp_hold_ok: bool = False,
) -> str | list[str | Image]:
    """Control campaign lifecycle — launch, monitor, pause, resume, archive, delete, emergency stop, or retry failed.

    Hosted accounts get a dashboard link and a snapshot card; relay the link,
    because some clients show the image only to the model.

    Args:
        action: What to do:
            "launch"         — Start outreach for a draft campaign (create_campaign
                               leaves it as a draft; nothing sends until this runs).
                               On a hosted account this also commissions the cloud
                               scheduler, so the campaign keeps sending with the
                               laptop closed
            "monitor", "plan" and "status_history" are reads: campaign_status.
            "pause"          — Pause an active campaign
            "resume"         — Resume a paused campaign
            "archive"        — Archive a completed campaign
            "delete"         — Permanently delete a campaign (requires confirm=True)
            "emergency_stop" — Immediately pause ALL active campaigns (kill switch)
            "retry_failed"   — Reset error outreaches to pending
            "repair_queue"   — Drop never-contacted rows below min_fit_score
            "status_history" — View campaign status change audit log (who stopped/started and when)
            "clear_coordinator_hold" — Release a campaign-wide coordinator hold
        campaign_id: Which campaign to act on. Auto-selects if empty.
        confirm: Must be True for delete action. Safety guard.
        icp_hold_ok: For "launch" and "resume" only. Pass True only after the
            user chose "launch anyway" on a target the ICP research agent held;
            until then launch and resume answer what it found and ask.
    """
    from .services.dashboard_snapshot import attach_snapshot
    from .tools.campaign import run_campaign
    from .tools.organization import refuse_if_viewer

    # Normalise once, before the gate. run_campaign lowercases and strips too,
    # so comparing the raw string here let action="Launch" and the skip-list
    # pair ("status_history", "monitor") disagree with the real dispatcher.
    action = (action or "").lower().strip()

    if action not in ("status_history", "monitor", "plan"):
        blocked = await refuse_if_viewer()
        if blocked:
            return blocked

    logger.info(f"Running campaign: action={action}, campaign_id={campaign_id}")
    try:
        return await run_traced(
            "campaign",
            attach_snapshot(run_campaign(action, campaign_id, confirm, icp_hold_ok)),
            action=action,
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"campaign failed: {e}", exc_info=True)
        return f"Campaign action failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: send_message (consolidated)
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Send a LinkedIn follow-up, reply or InMail"))
async def send_message(
    action: str = "followup",
    campaign_id: str = "",
    outreach_id: str = "",
    format: str = "text",
    text: str = "",
) -> str:
    """Send follow-ups, replies, or InMail to prospects.

    Args:
        action: What to do:
            "followup" — Send a follow-up DM after connection accepted
            "reply"    — Reply to a prospect who has messaged you
            "delete"   — Delete a recently sent message (within 60 min on LinkedIn)
            "inmail"   — Send an InMail to a NON-connection. Preconditions
                         (each fails closed with no send): prospect has a
                         provider_id; they are NOT a 1st-degree connection
                         (use followup/DM for those); no InMail already sent
                         on this outreach; InMail credits remaining > 0.
                         A pending invitation to the same person is allowed
                         — that is the escalation path. Requires outreach_id.
        campaign_id: Which campaign to send from. Uses active if empty.
        outreach_id: Specific outreach to target. Required for inmail.
        format: 'text'. For followup/reply.
        text: For followup/reply on a hosted account: the message to send,
            required; the cloud sends it as is in the outreach's LinkedIn
            chat (the same route as answer_inbox reply). Without a backend
            the message is generated. For delete: optionally pass a Unipile
            message_id directly.
    """
    from .tools.send_message import run_send_message
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(f"Running send_message: action={action}, campaign={campaign_id}, outreach={outreach_id}")
    try:
        return await run_traced(
            "send_message",
            run_send_message(action, campaign_id, outreach_id, format, text),
            action=action,
            campaign_id=campaign_id,
            outreach_id=outreach_id,
        )
    except Exception as e:
        logger.error(f"send_message failed: {e}", exc_info=True)
        return f"Message send failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: send_email (Unipile mailbox — never Mail.app)
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Send an email from the connected mailbox"))
async def send_email(
    to: str,
    subject: str,
    body: str,
    to_name: str = "",
) -> str:
    """Send an email through the connected Unipile mailbox (Gmail/Outlook).

    This is the only supported way to send email. Never use Mail.app, osascript,
    mailto: handlers, or a local SMTP client.

    If no mailbox is connected, the result includes a hosted-auth link.
    Have the user open it, then retry. Or call account(action='connect_email')
    first.

    Args:
        to: Recipient email address.
        subject: Subject line.
        body: Body text (HTML is fine).
        to_name: Optional display name for the recipient.
    """
    from .tools.send_email import run_send_email

    logger.info("Running send_email: to=%s", to)
    try:
        return await run_traced("send_email", run_send_email(to, subject, body, to_name))
    except Exception as e:
        logger.error("send_email failed: %s", e, exc_info=True)
        return f"Email send failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: telegram (the workspace's own Telegram, operator use)
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Read Telegram chats and send approved messages"))
async def telegram(
    action: str,
    chat_id: str = "",
    text: str = "",
    item_id: str = "",
    chat_name: str = "",
    status: str = "",
    limit: int = 30,
) -> str:
    """The workspace's own Telegram account: read chats, send approved messages.

    For the operator's own chats (a course group, people they already talk
    to). Not outreach: no campaigns and no messages to strangers.

    Every send is two steps. action='queue' holds the exact text and sends
    nothing. Show the user that text; call action='approve' with its item_id
    ONLY after the user said yes to that text in this conversation. The
    approved text is sent verbatim, at most one message every 20 seconds.

    Actions:
        connect: a sign-in link to connect a Telegram account (once).
        chats: list chats (1:1 and groups) with their chat_id.
        read: the latest messages of chat_id.
        queue: hold `text` for chat_id (chat_name is a label). Sends nothing.
        outbox: held, sent and failed messages (status filters).
        approve: send the held message item_id.
        discard: drop the held message item_id.
    """
    from .tools.telegram import run_telegram

    logger.info("Running telegram: action=%s", action)
    try:
        return await run_traced(
            "telegram",
            run_telegram(action, chat_id=chat_id, text=text, item_id=item_id,
                         chat_name=chat_name, status=status, limit=limit),
        )
    except Exception as e:
        logger.error("telegram failed: %s", e, exc_info=True)
        return f"Telegram failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 9: engage_prospect
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Comment, react, follow or endorse on LinkedIn"))
async def engage_prospect(
    campaign_id: str = "",
    outreach_id: str = "",
    action: str = "auto",
) -> str:
    """Comment on, react to, follow, or endorse a prospect on LinkedIn to build trust.

    Finds a prospect's recent posts, generates a voice-matched comment
    (or reacts with a Like), and sends it. Use action="follow" to follow
    a prospect's profile — this triggers a "X started following you"
    notification and warms them up before connecting. Use action="endorse"
    to endorse their skills — triggers a high-visibility notification.
    Great for social selling, warm-up engagement, and building familiarity
    before cold outreach.

    Args:
        campaign_id: Which campaign to engage from. Uses active campaign if empty.
        outreach_id: Specific outreach to engage with. Auto-picks next if empty.
        action: "auto" (comment if post has text, react otherwise),
            "comment" (always comment), "react" or "like" (just like the post),
            "view" (view their LinkedIn profile — lightest warm-up signal),
            "follow" (follow their LinkedIn profile as a warm-up signal),
            "endorse" (endorse their skills — highest visibility warm-up),
            "reply_comment" (reply to prospect's response on your comment thread).
    """
    from .tools.engage_prospect import run_engage_prospect
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(f"Running engage_prospect: campaign={campaign_id}, outreach={outreach_id}, action={action}")
    try:
        return await run_traced(
            "engage_prospect",
            run_engage_prospect(campaign_id, outreach_id, action),
            campaign_id=campaign_id,
            outreach_id=outreach_id,
            action=action,
        )
    except Exception as e:
        logger.error(f"engage_prospect failed: {e}", exc_info=True)
        return f"Engagement failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 10: suggest_next_action (approve_outreach removed — copilot mode removed)
# ──────────────────────────────────────────────

@mcp.tool(structured_output=False, annotations=_reads("Suggest the next outreach action"))
async def suggest_next_action(
    campaign_id: str = "",
) -> str | list[str | Image]:
    """Suggest the best next action for your outreach.

    Hosted accounts get a dashboard link and a snapshot card; relay the link,
    because some clients show the image only to the model.

    Analyzes all active campaigns and recommends what to do next,
    prioritized by impact: hot leads first, then pending approvals,
    follow-ups, engagement warm-ups, and new invitations.

    Args:
        campaign_id: Focus on a specific campaign. Analyzes all active if empty.
    """
    from .services.dashboard_snapshot import attach_snapshot
    from .tools.suggest_next_action import run_suggest_next_action

    logger.info(f"Running suggest_next_action: campaign_id={campaign_id}")
    try:
        return await run_traced(
            "suggest_next_action",
            attach_snapshot(run_suggest_next_action(campaign_id)),
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"suggest_next_action failed: {e}", exc_info=True)
        return f"Failed to suggest next action: {_err_text(e)}"






# ──────────────────────────────────────────────
# Tool 19: edit_campaign
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Edit campaign settings"))
async def edit_campaign(
    campaign_id: str = "",
    name: str = "",
    mode: str = "",
    booking_link: str = "",
    offerings: str = "",
    case_studies: str = "",
    social_proofs: str = "",
    campaign_preferences: str = "",
    campaign_intent: str = "",
    campaign_type: str = "",
    goal: str = "",
    project_brief: str = "",
    offer_outcome: str = "",
    offer_how: str = "",
    offer_proof: str = "",
    offer_ask: str = "",
    offer_confirm: str = "",
    product: str = "",
    go_live: str = "",
    volume: str = "",
    must_confirm: str = "",
    voice_mode: str = "",
    voice_noise: str = "",
    voice_humanize: str = "",
    enable_profile_views: str = "",
    enable_follows: str = "",
    enable_endorsements: str = "",
    enable_engagements: str = "",
    enable_followups: str = "",
    enable_auto_replies: str = "",
    enable_invitations: str = "",
    enable_discovery: str = "",
    exclude_connections: str = "",
    connections_only: str = "",
    exclude_competitors: str = "",
    competitor_companies: str = "",
    enable_reply_agent: str = "",
    enable_strategist_replan_agent: str = "",
    enable_hot_lead_closer: str = "",
    enable_coordinator_agent: str = "",
    engagement_mode: str = "",
    max_followups: int = 0,
    weekly_meeting_target: int = -1,
    followup_delay_days: str = "",
    invite_note: str = "",
    withdraw_stale_invites: str = "",
    stale_invite_days: int = 0,
    inmail_fallback: str = "",
    inmail_fallback_days: int = 0,
    inmail_first_touch: str = "",
    send_in_business_hours: str = "",
    active_days: str = "",
    message_language: str = "",
    invite_note_template: str = "",
    booking_link_page_ok: bool = False,
) -> str:
    """Change one running or drafted campaign's settings.

    Pass only what you want to change; every field left empty keeps its current
    value. Use it to rename a campaign, give it a booking link, feed it context
    that makes the messages more specific (offerings, case studies, project
    brief), say who it is for (campaign_intent, campaign_type), or set the
    limits it sends under (volume, caps, follow-ups, business hours).

    It edits settings only: it sends nothing and adds no prospects. A change
    applies to the messages written from now on, not to ones already sent. Use
    create_campaign for a new campaign, and campaign(action=...) to launch,
    pause or stop one.

    Args:
        campaign_id: Which campaign to edit. Edits the first active campaign if empty.
        name: New campaign name. Leave empty to keep current name.
        mode: Only "autopilot" supported (copilot mode was removed). Whether
            messages wait for a person is the workspace's approval mode:
            scheduler(action="approval_mode").
        booking_link_page_ok: Explicitly keep a website page as the booking link.
        booking_link: Calendar/booking URL (e.g., "https://cal.com/you/15min").
            Used in reply_to_prospect() for positive replies to suggest meetings.
        offerings: What you offer (products, services, value props). Used in follow-up messages.
        case_studies: Brief case studies or success stories. Used for social proof in messages.
        social_proofs: Social proof (logos, metrics, testimonials). Used in follow-up messages.
        campaign_preferences: Custom messaging preferences (tone, topics to avoid, etc.).
        campaign_intent: Message stance: "sell", "buy", "partner", "recruit" or "research".
        campaign_type: Prompt family: "outbound" (default) or "job_search".
            job_search replaces the intent-specific invitation note and first
            DM with ones that may name the company and the role, use one
            credible proof point at most and never list a CV. InMail is not
            routed by this switch, and campaign_intent still selects the
            system prompt. Empty keeps the current value.
        goal: What the campaign is for: "sell", "job_search", "hire",
            "partner", "buy" or "research". Rewrites campaign_type and
            campaign_intent to match. Empty keeps the current value.
        project_brief: Full project paste the model sees. Required before launch,
            resume, or auto-send.
        offer_outcome: The Offer card's outcome: what changes for the reader,
            in their words. Editing it unconfirms the card.
        offer_how: The Offer card's how: what the sender does, said only in a
            reply. Editing it unconfirms the card.
        offer_proof: The Offer card's proof, used at most once per thread.
            Editing it unconfirms the card.
        offer_ask: The Offer card's one question. Editing it unconfirms the card.
        offer_confirm: "on" confirms the Offer card; first messages resume.
        product: Optional structured fact: product / what you buy or sell.
        go_live: Optional structured fact: go-live date.
        volume: Optional structured fact: volume model.
        must_confirm: Optional comma-separated questions a vendor must confirm.
        voice_mode: "text_only". Messages are text. Leave empty to keep current value.
        enable_profile_views: View prospect profiles before following: "on" or "off".
        enable_follows: Follow prospects before inviting: "on" or "off".
        enable_endorsements: Endorse skills before inviting: "on" or "off".
        enable_engagements: Comment/react on posts before inviting: "on" or "off".
        enable_followups: Send follow-up DMs after connection: "on" or "off".
        enable_auto_replies: "on" or "off". On: HeyLead answers replies itself,
            or holds each answer in Approvals when the workspace reviews every
            message. Off: HeyLead answers no reply and drafts none; every reply
            waits for you in Needs attention, and no booking link or calendar
            invite goes out. To read answers before they go, keep it on with
            review mode, not off.
        enable_invitations: Send connection invitations: "on" or "off".
            When off, campaign only DMs existing connections (no invitations sent).
        enable_discovery: Auto-find and enrol new prospects: "on" or "off".
        exclude_connections: "on" to never message anyone who was already a
            1st-degree connection before this campaign started — they are
            refused at enrolment and skipped at send time instead of being
            DMed. People who accept this campaign's own invitation still get
            the opener. Turning it on turns connections_only off.
        connections_only: "on" to target only your existing 1st-degree
            connections (DM-only, no invitations). Turning it on turns
            exclude_connections off.
            Turn off for curated campaigns with a fixed, hand-picked list.
        exclude_competitors: "on" to never first-touch people who work at
            competing companies. Default on. Empty list excludes nobody
            until research or competitor_companies names them.
        competitor_companies: Comma-separated employer names to skip.
        enable_reply_agent: Reply exception agent: "on" (act), "off", or
            "observe". Empty keeps the current value. Unset defaults to act.
        enable_strategist_replan_agent: Strategist replan: "on", "off", or
            "observe". Empty keeps the current value.
        enable_hot_lead_closer: Hot-lead closer: "on", "off", or "observe".
            Empty keeps the current value. Unset defaults to observe. It
            never sends a calendar invite from this computer: "on" notes a
            call that is ready for you to book.
        enable_coordinator_agent: Coordinator digest/hold: "on", "off", or
            "observe". Empty keeps the current value.
        engagement_mode: Engagement style: "auto" (30% react / 70% comment),
            "comment_only", or "react_only".
        max_followups: Max follow-up messages (1-5). 0 to keep current.
        weekly_meeting_target: Meetings this campaign should book per week.
            The daily report reads it as the Key Result and says whether the
            campaign is on track. 0 means no goal this week; -1 keeps current.
        followup_delay_days: Custom day intervals as comma-separated list
            (e.g., "1,3,7,14"). Leave empty to keep current.
        invite_note: Invitations carry a note: "on" (default) or "off". Off sends
            the bare invitation; the first words are the DM a working day after
            they accept.
        withdraw_stale_invites: Withdraw an unanswered invitation on LinkedIn after
            stale_invite_days: "on" (default) or "off".
        stale_invite_days: Days before withdrawing stale invites (7-60). 0 to keep current.
        inmail_fallback: Escalate quiet invitations with one InMail: "on" or "off".
            Free tier sends only to Open Profile members (zero credits).
        inmail_fallback_days: Quiet days before the InMail (1-60). 0 to keep current.
        inmail_first_touch: InMail as first touch: "on" or "off". Unset follows inmail_fallback.
        send_in_business_hours: Send only in business hours: "on" or "off". On by default
            (weekdays 08:00-22:00 in your own timezone, or London when it is unknown,
            unless the workspace set its own window).
        active_days: Active send days as comma-separated numbers (0=Mon, 6=Sun).
            E.g., "0,1,2,3,4" for weekdays. Leave empty to keep current.
        message_language: The language every message to a prospect is
            written in: "en", "prospect" (their latest message, else their
            LinkedIn profile's language, else English) or a code: uk, de, fr,
            es, pl, pt, it. Never set this without asking the user. Any
            explicit value, "en" included, answers launch's language question.
            Empty keeps the current value.
        invite_note_template: Fixed string for invitation notes (max 200/300 chars).
            Personalizes {first_name} and collapses "Hi {first_name}," to "Hi,"
            if the name is missing.
    """
    from .tools.edit_campaign import run_edit_campaign
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(f"Running edit_campaign: campaign={campaign_id}, name={name}, mode={mode}")
    try:
        return await run_traced(
            "edit_campaign",
            run_edit_campaign(
                campaign_id, name, mode, booking_link,
                offerings, case_studies, social_proofs, campaign_preferences,
                project_brief=project_brief,
                booking_link_page_ok=booking_link_page_ok,
                offer_outcome=offer_outcome,
                offer_how=offer_how,
                offer_proof=offer_proof,
                offer_ask=offer_ask,
                offer_confirm=offer_confirm,
                product=product,
                go_live=go_live,
                volume=volume,
                must_confirm=must_confirm,
                voice_mode=voice_mode,
                voice_noise=voice_noise,
                voice_humanize=voice_humanize,
                enable_profile_views=enable_profile_views,
                enable_follows=enable_follows,
                enable_endorsements=enable_endorsements,
                enable_engagements=enable_engagements,
                enable_followups=enable_followups,
                enable_auto_replies=enable_auto_replies,
                enable_invitations=enable_invitations,
                enable_discovery=enable_discovery,
                exclude_connections=exclude_connections,
                connections_only=connections_only,
                exclude_competitors=exclude_competitors,
                competitor_companies=competitor_companies,
                enable_reply_agent=enable_reply_agent,
                enable_strategist_replan_agent=enable_strategist_replan_agent,
                enable_hot_lead_closer=enable_hot_lead_closer,
                enable_coordinator_agent=enable_coordinator_agent,
                engagement_mode=engagement_mode,
                max_followups=max_followups,
                weekly_meeting_target=weekly_meeting_target,
                followup_delay_days=followup_delay_days,
                invite_note=invite_note,
                withdraw_stale_invites=withdraw_stale_invites,
                stale_invite_days=stale_invite_days,
                inmail_fallback=inmail_fallback,
                inmail_fallback_days=inmail_fallback_days,
                inmail_first_touch=inmail_first_touch,
                send_in_business_hours=send_in_business_hours,
                active_days=active_days,
                campaign_intent=campaign_intent,
                campaign_type=campaign_type,
                goal=goal,
                message_language=message_language,
                invite_note_template=invite_note_template,
            ),
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"edit_campaign failed: {e}", exc_info=True)
        return f"Edit failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: prospect (consolidated)
# ──────────────────────────────────────────────

async def _prospect_impl(
    action: str,
    outreach_id: str = "",
    campaign_id: str = "",
    outcome: str = "",
    reason: str = "",
    meeting_link: str = "",
    confirm: bool = False,
    reason_code: str = "",
    reason_note: str = "",
    deal_value: float | None = None,
    deal_currency: str = "",
) -> str:
    """Manage prospects — skip, close, dismiss, view conversation, or timeline.

    Skip and Stop are different decisions:
      Skip — leave this person out of THIS campaign. No other effect.
      Stop — close(outcome='opt_out'): stop all outreach to this person
             across the workspace, and say why. That feedback improves
             targeting.

    Args:
        action: What to do:
            "skip"         — Leave the prospect out of this campaign only
            "close"        — Record outcome (won/lost/opt_out) for an outreach
            "dismiss"      — Clear a lead off the Needs attention strip.
                             Closes it as lost, so it also leaves the Hot
                             Leads count. Needs confirm=True; the first call
                             previews who would be dismissed.
            "conversation" — View the full message thread with a prospect
            "timeline"     — View chronological journey of all actions for a prospect
        outreach_id: The outreach ID. Auto-selects if empty (except 'conversation'/'timeline').
        campaign_id: Which campaign (for 'skip'). Uses active if empty.
        outcome: 'won', 'lost', or 'opt_out' (for 'close').
        reason: Optional notes for the outcome (for 'close').
        meeting_link: Meeting/calendar URL if outcome is 'won' (for 'close').
            This is the URL where the meeting was booked — could be
            the user's booking page or the prospect's shared calendar.
        confirm: Must be True to actually dismiss (for 'dismiss').
        reason_code: Why, for 'skip' and 'close'. One of 'not_a_fit',
            'negative_reply', 'asked_to_stop', 'handled_elsewhere', 'other'.
            Only the first two are evidence about targeting; the rest are
            facts about that one person and never move a segment's ranking.
        reason_note: Free text alongside the code.
        deal_value: What the won deal is worth (for 'close' with outcome='won').
        deal_currency: Three-letter code, e.g. USD (defaults to the last deal's).
    """
    from .tools.prospect import run_prospect

    logger.info(f"Running prospect: action={action}, outreach={outreach_id}")
    try:
        return await run_traced(
            "prospect",
            run_prospect(
                action, outreach_id, campaign_id, outcome, reason,
                meeting_link, confirm, reason_code, reason_note,
                deal_value=deal_value, deal_currency=deal_currency,
            ),
            action=action,
            outreach_id=outreach_id,
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"prospect failed: {e}", exc_info=True)
        return f"Prospect action failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: analytics (consolidated)
# ──────────────────────────────────────────────

@mcp.tool(structured_output=False, annotations=_reads("Campaign analytics and exports"))
async def analytics(
    action: str = "report",
    campaign_id: str = "",
    campaign_ids: str = "",
    format: str = "table",
) -> str | list[str | Image]:
    """Campaign analytics — reports, comparisons, and exports.

    Hosted accounts get a dashboard link and a snapshot card; relay the link,
    because some clients show the image only to the model.

    Args:
        action: What to do:
            "report"  — Detailed analytics with outcomes, conversion rates, stale leads
            "compare" — Compare 2+ campaigns side by side
            "export"  — Export campaign results as table, CSV, or JSON
        campaign_id: Which campaign. Uses active if empty.
        campaign_ids: Comma-separated IDs (for 'compare'). Compares all if empty.
        format: Output format for 'export': 'table', 'csv', or 'json'.
    """
    from .services.dashboard_snapshot import attach_snapshot
    from .tools.analytics import run_analytics

    logger.info(f"Running analytics: action={action}, campaign={campaign_id}")
    try:
        return await run_traced(
            "analytics",
            attach_snapshot(run_analytics(action, campaign_id, campaign_ids, format)),
            action=action,
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"analytics failed: {e}", exc_info=True)
        return f"Analytics failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: inspect (read-only agent ops)
# ──────────────────────────────────────────────

@mcp.tool(annotations=_reads("Inspect what the outreach agents decided"))
async def inspect(
    action: str = "agents",
    campaign_id: str = "",
    outreach_id: str = "",
    limit: int = 20,
) -> str:
    """Read-only digest of what the in-process agents decided — never writes.

    Surfaces operator holds, today's strategist replans, hot-lead closer
    decisions, recent reply skips, and gated scheduler jobs from the local
    log. Use it when someone asks what the agents did, who is held, why a
    reply was skipped, or why a campaign is not sending.
    It does not send, book, replan, or change outreach state.

    Args:
        action: What to show:
            "agents"  — one-screen digest of holds, replans, closer, skips, jobs (default)
            "holds"   — people held for you (the hold subset of "waiting") and coordinator campaign holds
            "replans" — today's strategist_replan_decision rows
            "closer"  — today's hot_lead_closer_decision rows
            "skips"   — recent reply skips (hard gates, cap, dedup, agent skip)
            "jobs"    — pending scheduler jobs and recent gated-job refusals
            "commons" — digest, beats (including product), live notes, coordinator hold, stale liveness
            "journal" — hosted agent diary (cloud workers). Self-hosted: use the other actions.
            "waiting" — who is waiting on you (Needs attention's people), then messages held for your approval (hosted)
            "autonomy" — effective agent settings and independent sending/approval gates; grants no authority
        campaign_id: Optional campaign filter (full id or prefix).
        outreach_id: Optional outreach filter (full id or prefix).
        limit: Max rows per slice, 1-100 (default 20).
    """
    from .tools.inspect import run_inspect

    logger.info(
        "Running inspect: action=%s campaign=%s outreach=%s",
        action, campaign_id, outreach_id,
    )
    try:
        return await run_traced(
            "inspect",
            run_inspect(
                action=action,
                campaign_id=campaign_id,
                outreach_id=outreach_id,
                limit=limit,
            ),
            action=action,
            campaign_id=campaign_id,
            outreach_id=outreach_id,
        )
    except Exception as e:
        logger.error("inspect failed: %s", e, exc_info=True)
        return f"Inspect failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: knowledge (hosted retrieval corpus)
# ──────────────────────────────────────────────

async def _knowledge_impl(
    action: str = "list",
    title: str = "",
    text: str = "",
    source_uri: str = "",
    source_id: str = "",
    scope: str = "all",
    campaign_id: str = "",
    query: str = "",
    kinds: str = "",
    top_k: int = 6,
    sync: bool = False,
) -> str:
    """Curate the knowledge base that grounds generated messages. Hosted only.

    Four kinds of source live in it: "upload" (documents added here),
    "website" (crawled pages from your own site), "campaign" (campaign
    context and offerings) and "reply_exemplar" (replies that worked).
    Message generation quotes them, so what is in here decides what the
    agent may claim.

    Args:
        action: What to do:
            "list"    — Show every source with kind, chunk count, and embed status
            "add"     — Upload one document (needs title and text)
            "remove"  — Delete one source (needs source_id)
            "refresh" — Re-ingest the derived corpus (website, campaigns, exemplars)
            "search"  — Retrieve grounded evidence for a query
        title: Document title, for 'add'.
        text: Document body, for 'add'. Required.
        source_uri: Where the document came from, for 'add'. Optional.
        source_id: Which source to delete, for 'remove'. From 'list'.
        scope: What to re-ingest, for 'refresh': "all" (default), "website",
            "campaigns", or "exemplars".
        campaign_id: Restrict 'refresh' or 'search' to one campaign.
        query: What to retrieve, for 'search'. Required.
        kinds: Comma-separated source kinds — "upload,website,campaign,
            reply_exemplar". Filters 'search'; 'list' uses the first one.
        top_k: Max evidence chunks for 'search' (default 6, clamped to 1-50).
        sync: For 'refresh'. False (default) queues a background job and
            returns immediately — re-run knowledge(action='list') in a
            minute to watch the chunk counts land. True blocks until the
            re-ingest finishes and reports a summary; it can take minutes,
            and the backend only allows it for scope "campaigns" or
            "exemplars" (scope "all" is refused with the reason).
    """
    from .tools.knowledge import run_knowledge
    from .tools.organization import refuse_if_viewer

    # Normalise once, before the gate. run_knowledge lowercases and strips too,
    # so comparing the raw string here let action="Add" past the viewer check
    # and then become a real upload inside the tool.
    action = (action or "list").lower().strip()

    if action in ("add", "remove", "refresh"):
        blocked = await refuse_if_viewer()
        if blocked:
            return blocked

    logger.info("Running knowledge: action=%s scope=%s", action, scope)
    try:
        return await run_traced(
            "knowledge",
            run_knowledge(
                action=action,
                title=title,
                text=text,
                source_uri=source_uri,
                source_id=source_id,
                scope=scope,
                campaign_id=campaign_id,
                query=query,
                kinds=kinds,
                top_k=top_k,
                sync=sync,
            ),
            action=action,
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error("knowledge failed: %s", e, exc_info=True)
        return f"Knowledge failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: product (local-only code / product agent)
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Patch the local HeyLead checkout (developers)"))
async def product(action: str = "status", request: str = "") -> str:
    """Local-only product agent — patch this HeyLead git checkout or open a PR.

    Does not send LinkedIn, email, or calendar. Cloud workers and installs
    without a HeyLead .git checkout refuse. The coordinator never starts this
    loop; call it explicitly.

    Args:
        action: "status" (default) or "tick".
        request: What to change. Required for action='tick'.
    """
    from .tools.product import run_product

    logger.info("Running product: action=%s", action)
    try:
        return await run_traced(
            "product",
            run_product(action=action, request=request),
            action=action,
        )
    except Exception as e:
        logger.error("product failed: %s", e, exc_info=True)
        return f"Product failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool: scheduler (consolidated)
# ──────────────────────────────────────────────

async def _scheduler_impl(
    action: str = "status",
    enabled: bool = True,
    cloud: bool = False,
    hours: int | None = None,
    event_type: str = "",
    campaign_id: str = "",
    host: str = "",
) -> str:
    """Manage the autonomous scheduler — view status or toggle on/off.

    Args:
        action: What to do:
            "status" — Show scheduler status, pending jobs, and recent activity
            "toggle" — Switch HeyLead on or off; off sends nothing and reads nothing on LinkedIn
            "observe" — Collect and classify signals, and check replies, while this
                machine sends nothing: no invitations, DMs, engagements, or
                enrolments. Local only — it does not stop cloud scheduling,
                which must be disabled separately with
                scheduler(action='toggle', enabled=False, cloud=True)
            "always_on" — Enable/disable always-on mode (auto-re-enable + immediate email alerts)
            "logs" — Event log with job metrics and recent failures
            "activity" — Real action results from DB: what happened, what didn't, and why
            "diagnostics" — Full system diagnostics: rate limits, timers, blockers
            "report" — Configure periodic email campaign reports
            "backfill_cloud" — One-shot push of ALL local history (every campaign,
                any mode/status) to the hosted dashboard (backend mode only)
            "send_from" — Hosted accounts send from the cloud; host="cloud"
                switches the cloud scheduler on. Any other host is refused for
                a hosted account (a self-hosted install always sends locally).
        enabled: True to enable, False to disable (for 'toggle').
            For 'report': True to enable email reports, False to disable.
        cloud: If True, toggle the cloud scheduler, which runs with your laptop closed (for 'toggle').
            Launching or resuming a campaign already switches it on for hosted
            accounts; pass cloud=True, enabled=False to switch the workspace off:
            it then sends and reads nothing. On a hosted install the toggle
            always switches the workspace, cloud or not.
        hours: Lookback window in hours for 'logs' and 'activity' (default 24).
            For 'report': report interval in hours (2, 4, 8, or 24).
            Omitted, 'report' leaves the stored interval unchanged.
        event_type: Filter events by type for 'logs'.
            For 'report': recipient email (empty = use login email).
        campaign_id: Filter by campaign for 'logs', 'activity', and 'diagnostics'.
        host: For 'send_from': "cloud" (the only sender for a hosted account).
    """
    from .tools.scheduler import run_scheduler
    from .tools.organization import refuse_if_viewer

    # Normalise once, before the gate. run_scheduler lowercases and strips too,
    # so comparing the raw string here let action="Toggle" past the viewer
    # check and then become a real mutation inside the tool.
    action = (action or "status").lower().strip()

    if action in ("toggle", "observe", "always_on", "send_from"):
        blocked = await refuse_if_viewer()
        if blocked:
            return blocked

    logger.info(f"Running scheduler: action={action}")
    try:
        return await run_traced(
            "scheduler",
            run_scheduler(
                action, enabled=enabled, cloud=cloud,
                hours=hours, event_type=event_type, campaign_id=campaign_id,
                host=host,
            ),
            action=action,
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error(f"scheduler failed: {e}", exc_info=True)
        return f"Scheduler action failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 29: create_post
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Publish a post to LinkedIn"))
async def create_post(
    topic: str = "",
    tone: str = "professional",
    platforms: str = "linkedin",
    image: str = "",
    text: str = "",
    video: str = "",
) -> str:
    """Generate and publish a voice-matched post to LinkedIn.

    Writes the post in your voice and publishes it immediately on your own
    LinkedIn account. LinkedIn is the only platform HeyLead posts to. To
    publish words the user has already written or approved, pass them as
    `text`: they go out exactly as given, with `image`, with `video`, or
    with no media. A post carries a photo or a video, not both.

    Args:
        topic: What to post about (e.g., "share a tip about cold outreach",
            "comment on AI in sales", "share a success story").
        tone: Post tone: "professional", "casual", "thought-leader", "storytelling".
        platforms: "linkedin" (the only one).
        image: Path to a photo to attach. png, jpg, gif or webp, up to 10MB.
        text: The post's exact words, 30 to 3,000 characters. Nothing is
            rewritten; the draft is checked against them before it is
            published. `topic` is then only its label (default: first line).
        video: Path to a short video to attach. mp4 only, up to 25MB. Needs
            `text` and a cloud account, and cannot be combined with `image`.
            The draft is read back, and it is published only when the words
            and the video match what you gave; if your workspace asks for
            approval, it is held as a draft instead.
    """
    from .tools.create_post import run_create_post
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(f"Running create_post: topic={topic}, tone={tone}, platforms={platforms}")
    # `video` only when given: a call without one stays the five-argument
    # call run_create_post has always had.
    extra = {"video": video} if video else {}
    try:
        return await run_traced(
            "create_post", run_create_post(topic, tone, platforms, image, text, **extra),
        )
    except Exception as e:
        logger.error(f"create_post failed: {e}", exc_info=True)
        return f"Post creation failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 30: brand_strategy
# ──────────────────────────────────────────────

async def _brand_strategy_impl(
    action: str = "analyze",
    focus: str = "",
    photo: str = "",
) -> str:
    """Analyze and improve your LinkedIn personal brand to drive more leads.

    Audits your profile, generates a personal brand strategy, executes
    actions (post topics, headline rewrites, engagement targets), and
    tracks improvement over time.

    Args:
        action: What to do:
            "analyze" — Full profile audit with scored areas and issues
            "plan"    — Generate a 4-week brand strategy with content calendar
            "execute" — Execute the next recommended action from your plan
            "progress" — Show before/after metrics and completed actions
            "upload_photo" — Upload a profile photo (provide file_path or base64 data)
            "upload_cover" — Upload a cover/banner photo (same input as upload_photo)
            "set_link" — Set custom CTA link on profile (pass URL via focus param)
            "set_headline" — Set the headline to exact text (pass the headline via focus)
            "set_summary" — Set the About section to exact text (pass the text via focus).
                Use these two when the user has already decided the wording; "execute"
                and "makeover" write model-generated copy instead.
            "set_photo_library" — Folder of the user's own photos that brand-calendar
                posts may attach (pass the folder path via focus; "off" clears it).
                Files named "NNN - what it shows.jpeg"; personal or family subfolders
                are never used. Local posting only: a cloud-owned seat posts text only.
            "set_engagement" — Turn brand engagement on or off (focus="on" or "off"; empty
                shows it). Off by default. On, HeyLead likes and follows as the plan says;
                in the cloud its comments wait in Approvals until approved.
        focus: Focus area for analyze/plan ("headline", "summary", "content", "engagement", ""),
            URL string for set_link, the literal text for set_headline / set_summary,
            or the folder path for set_photo_library.
        photo: File path or base64-encoded image for upload_photo / upload_cover actions.
    """
    from .tools.brand_strategy import run_brand_strategy

    logger.info("Running brand_strategy: action=%s, focus=%s", action, focus)
    try:
        return await run_traced(
            "brand_strategy", run_brand_strategy(action, focus, photo), action=action,
        )
    except Exception as e:
        logger.error("brand_strategy failed: %s", e, exc_info=True)
        return f"Brand strategy failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 31: profile (change history + restore)
# ──────────────────────────────────────────────

async def _profile_impl(
    action: str = "history",
    field: str = "",
    change_id: str = "",
    limit: int = 20,
) -> str:
    """View and restore LinkedIn profile change history.

    Every profile edit is tracked so you can see what changed and roll back
    if needed.  Supported fields: headline, summary, photo, cover_photo,
    custom_link, location, skills, experience.

    Args:
        action: What to do:
            "history"  — List recent profile changes (default)
            "restore"  — Revert a specific change by its ID
            "current"  — Show current cached profile snapshot
        field: Filter history by field name (e.g. "headline", "summary", "photo",
            "cover_photo", "custom_link", "location", "skills", "experience"). Optional.
        change_id: The change ID to restore (required for "restore" action).
        limit: Max number of history entries to show (default 20).
    """
    from .tools.profile_history import run_profile

    logger.info("Running profile: action=%s, field=%s, change_id=%s", action, field, change_id)
    try:
        return await run_traced(
            "profile", run_profile(action, field, change_id, limit), action=action,
        )
    except Exception as e:
        logger.error("profile failed: %s", e, exc_info=True)
        return f"Profile action failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 32: import_prospects
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Import prospects from CSV or XLSX"))
async def import_prospects(
    campaign_id: str = "",
    csv_data: str = "",
    linkedin_enrich: bool = False,
    file_path: str = "",
    sheet: str = "",
    dry_run: bool = False,
) -> str:
    """Import prospects from a CSV/XLSX file into a campaign.

    Point HeyLead at a .csv or .xlsx file (or paste CSV text) and it will parse
    it, deduplicate against existing contacts and LinkedIn connections, score
    each prospect, and add them to the campaign for outreach. Every row of the
    file gets a disposition — imported, skipped:<reason>, or deduped-against a
    specific earlier row — and the totals are reconciled against the file's row
    count, so a partial import can never be reported as a success.

    Supports CSV import, XLSX/spreadsheet import, bulk prospect upload, lead
    list import, and contact list management for LinkedIn outreach campaigns.

    Args:
        campaign_id: Campaign to import into. Leave empty for the most recent.
        csv_data: CSV text with headers. Only use for a handful of rows —
            prefer file_path, which has no size limit. Ignored if file_path
            is given.
        linkedin_enrich: If true, fetch full LinkedIn profiles for imported
            prospects (slower but better personalization). Default: false.
        file_path: Path to a .csv or .xlsx file on disk. Preferred over
            csv_data — a large lead list must never be pasted through this
            argument, since anything that does not fit is silently lost.
        sheet: Worksheet name for .xlsx files. Defaults to the first sheet.
        dry_run: If true, report the full per-row disposition without creating
            any contacts or outreaches and without fetching any LinkedIn
            profiles — linkedin_enrich is not run. Your own connection list is
            still read, so the preview matches the real import. Default: false.

    Columns are auto-detected (case-insensitive): Name, Title, Company,
    LinkedIn URL, Email, Location. Each row needs Name + at least one of
    Title, Company, or LinkedIn URL.
    """
    from .tools.import_prospects import run_import_prospects
    from .tools.organization import refuse_if_viewer

    blocked = await refuse_if_viewer()
    if blocked:
        return blocked

    logger.info(
        "Running import_prospects: file=%r sheet=%r dry_run=%s %d chars CSV",
        file_path, sheet, dry_run, len(csv_data),
    )
    try:
        return await run_traced(
            "import_prospects",
            run_import_prospects(
                campaign_id, csv_data, linkedin_enrich, file_path, sheet, dry_run
            ),
        )
    except Exception as e:
        logger.error("import_prospects failed: %s", e, exc_info=True)
        return f"Import failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Tool 32: crm_sync
# ──────────────────────────────────────────────

@mcp.tool(annotations=_acts("Sync contacts and deals to HubSpot"))
async def crm_sync(
    campaign_id: str = "",
    filter: str = "won",
    hubspot_api_key: str = "",
    action: str = "push",
) -> str:
    """Sync campaign contacts and deals with HubSpot CRM, both ways.

    Pushes won deals, hot leads, or all contacts to HubSpot as contacts + deals.
    Tracks sync status to avoid duplicates. Includes conversation history as notes.
    Supports CRM integration, deal pipeline sync, and lead handoff to sales teams.

    First-time setup: create a HubSpot Private App with CRM scopes
    (contacts, deals, notes), then pass the access token here.
    The key is saved for future syncs.

    Args:
        campaign_id: Campaign to sync. Uses the most recent if empty.
        filter: Which contacts to sync: "won" (default), "hot_leads", or "all".
        hubspot_api_key: Optional — your HubSpot Private App access token.
            Only needed on first use; saved for future syncs.
        action: "push" (default) sends contacts and deals to HubSpot. "pull"
            reads deals back for contacts already sent: a closed-won deal
            records its amount and marks the outreach won. A pull never
            un-wins an outreach.
    """
    from .tools.crm_sync import run_crm_sync

    logger.info("Running crm_sync: campaign=%s, filter=%s", campaign_id, filter)
    try:
        return await run_traced(
            "crm_sync",
            run_crm_sync(campaign_id, filter, hubspot_api_key, action),
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error("crm_sync failed: %s", e, exc_info=True)
        return f"CRM sync failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Signal-Based Selling (v1.0)
# ──────────────────────────────────────────────


@mcp.tool(annotations=_acts("Manage signal keyword watchlists"))
async def manage_watchlist(
    action: str = "list",
    name: str = "",
    watch_type: str = "keyword",
    keywords: str = "",
    watchlist_id: str = "",
    campaign_id: str = "",
) -> str:
    """Add, remove, and list signal keyword watchlists.

    Watchlists define keywords that HeyLead monitors on LinkedIn
    to detect buying signals from prospect posts. Watchlists are
    also auto-created when you generate an ICP.

    Args:
        action: What to do: 'list', 'add', 'remove', 'pause', 'resume'.
        name: Watchlist name (for 'add').
        watch_type: 'keyword', 'competitor', 'company', 'person', or 'industry' (for 'add').
        keywords: Comma-separated keywords (for 'add'). E.g., "cold outreach, outreach automation".
        watchlist_id: Watchlist ID (for 'remove', 'pause', 'resume').
        campaign_id: Optional campaign to link the watchlist to.
    """
    from .tools.manage_watchlist import run_manage_watchlist

    logger.info("Running manage_watchlist: action=%s", action)
    try:
        return await run_traced(
            "manage_watchlist",
            run_manage_watchlist(action, name, watch_type, keywords, watchlist_id, campaign_id),
            action=action,
            campaign_id=campaign_id,
        )
    except Exception as e:
        logger.error("manage_watchlist failed: %s", e, exc_info=True)
        return f"Watchlist management failed: {_err_text(e)}"


async def _signals_impl(
    action: str = "show",
    campaign_id: str = "",
    signal_type: str = "",
    status: str = "",
    limit: int = 20,
    days: int = 30,
    signal_id: str = "",
    feedback: str = "",
) -> str:
    """View and analyze buying signals from LinkedIn.

    Args:
        action: What to do:
            "show"     — Display detected buying signals (keyword mentions, job changes, etc.)
            "report"   — Signal analytics report with trends and ROI
            "strategy" — Show strategy engine insights, patterns, and autonomous actions
            "feedback" — Mark a signal as 'useful' or 'not_useful' (improves future classification)
            "website_setup" — Set up website visitor tracking (generates JS snippet to embed)
            "website_stats" — View website tracking analytics (visits, companies, high-intent)
            "optimize" — Run signal self-optimization (weights, keywords, warmup, thresholds)
            "optimize_history" — View optimization change log with rollback IDs
            "optimize_rollback" — Rollback a specific optimization change by entry ID
            "optimize_weights" — Show all signal weights (default vs effective overrides)
        campaign_id: Filter by campaign. Shows all if empty.
        signal_type: Filter by signal type, e.g. 'keyword_mention', 'job_change' (for 'show').
            For 'optimize_history': filter by optimization type (weight, keyword_added, warmup, threshold).
        status: Filter by status: 'new', 'classified', 'actioned' (for 'show').
        limit: Max signals to show (for 'show'). Default 20.
        days: Lookback window in days (for 'report'). Default 30.
        signal_id: Signal ID (for 'feedback' action). Entry ID (for 'optimize_rollback').
        feedback: 'useful' or 'not_useful' (for 'feedback' action).
    """
    from .tools.signals import run_signals

    logger.info("Running signals: action=%s", action)
    try:
        return await run_traced(
            "signals",
            run_signals(
                action, campaign_id, signal_type, status, limit, days,
                signal_id=signal_id, feedback=feedback,
            ),
            action=action,
        )
    except Exception as e:
        logger.error("signals failed: %s", e, exc_info=True)
        return f"Signals failed: {_err_text(e)}"


async def _partner_impl(
    action: str = "list",
    name: str = "",
    company: str = "",
    email: str = "",
    context: str = "",
    next_followup: str = "",
    partner_id: str = "",
    note: str = "",
    days: int = 0,
) -> str:
    """Track follow-ups with business partners, vendors, and investors.

    Manages a CRM-style pipeline for non-prospect relationships (e.g., API
    vendors, investors, co-founders). Auto-sends email reminders when
    follow-ups are due using an escalating cadence (1, 3, 7, 14, 21 days).

    Args:
        action: What to do:
            "add"      — Add a new partner to track (auto-schedules follow-ups)
            "list"     — Show all active partner follow-ups with due dates
            "update"   — Update partner info or add a note
            "complete" — Mark a partner follow-up as done (got what you needed)
            "snooze"   — Push the next follow-up by N days
            "cancel"   — Stop tracking this partner
        name: Partner's name (for 'add'). E.g., "Julien Crépieux".
        company: Company name (for 'add'). E.g., "Unipile".
        email: Partner's email (for 'add'). E.g., "partner@example.com".
        context: What you're following up about (for 'add').
        next_followup: Next follow-up date as YYYY-MM-DD (for 'add'). Defaults to tomorrow.
        partner_id: Partner ID (for 'update', 'complete', 'snooze', 'cancel').
        note: Add a note to the partner record (for 'update').
        days: Number of days to snooze (for 'snooze'). Default 7.
    """
    from .tools.partner_followup import run_partner

    logger.info("Running partner: action=%s", action)
    try:
        return await run_traced(
            "partner",
            run_partner(action, name, company, email, context, next_followup, partner_id, note, days),
            action=action,
        )
    except Exception as e:
        logger.error("partner failed: %s", e, exc_info=True)
        return f"Partner tracking failed: {_err_text(e)}"


async def _contacts_impl(
    action: str = "list",
    query: str = "",
    contact_id: str = "",
    lifecycle_stage: str = "",
    tag: str = "",
    note: str = "",
    min_fit_score: float = 0.0,
    limit: int = 25,
    format: str = "table",
    campaign_id: str = "",
    match: str = "name",
    dry_run: bool = True,
    connected_since: str = "",
    connected_before: str = "",
) -> str:
    """Search, browse, and manage your global contact base.

    One master record per person across all campaigns. View full interaction
    history, add tags/notes, track lifecycle stages, and build reusable
    prospect pools for future campaigns. Also search LinkedIn directly
    for people without creating a campaign.

    Args:
        action: What to do:
            "list"    — List contacts with optional filters (default)
            "search"  — Search contacts by name, company, or title
            "view"    — View full cross-campaign history for one contact
            "tag"     — Add a tag (or remove with '-tag_name')
            "note"    — Add a note to a contact
            "stage"   — Update lifecycle stage
            "stats"   — Contact base dashboard stats
            "export"  — Export contacts as table, CSV, or JSON
            "linkedin_search" — Search LinkedIn directly by name/company/title
            "link"    — Resolve a campaign's contact rows against the contact base
                        by name, so rows imported without a LinkedIn id pick one
                        up. Dry run unless dry_run=False.
            "enrich" — Enrich contacts with full LinkedIn profiles + posts
            "my_connections" — Search your 1st-degree LinkedIn connections (locally synced, guaranteed 1st degree)
        query: Search text for 'search', 'linkedin_search', and 'my_connections' actions.
            For 'enrich': search query to find contacts to enrich.
            For 'linkedin_search' the query is passed to LinkedIn as KEYWORDS,
            matched literally — a company name, a job title, a person's name, or a
            combination such as 'Acme Corp CTO' or 'Jane Doe'. A natural-language
            question ('who is the CTO of Acme?') is sent through unchanged and
            usually comes back empty, so prefer keywords. Nothing is filtered out
            locally. An empty result and a failed search are reported in different
            words, so a "no matches" line means LinkedIn really returned nobody
            rather than "the search broke".
            The profile and posts fetches this triggers are paced: they used to go
            out back to back and LinkedIn rate-limited them, so the call now spends
            up to a fixed wall-clock budget waiting between fetches and prints how
            much of it went on waiting. Expect tens of seconds.
        contact_id: Global contact ID for view/tag/note/stage actions.
        lifecycle_stage: Filter by stage (prospect/contacted/connected/engaged/customer/lost)
            or target stage for 'stage' action.
        tag: Tag to add/remove for 'tag' action, or filter for 'list'/'search'.
        note: Note text for 'note' action.
        min_fit_score: Minimum fit score filter (0.0-1.0).
        limit: Max results to return (default 25). For 'linkedin_search' this is
            capped at 25 per call because every result costs a profile fetch and a
            posts fetch; a result list says so when your limit was capped.
        format: Output format for 'export': 'table', 'csv', or 'json'.
        campaign_id: Campaign whose contact rows to resolve, for the 'link' action.
        match: How 'link' pairs campaign rows with contact base records. Only
            'name' is supported (exact, ignoring case and extra spaces).
        dry_run: For 'link' — True (the default) lists every row it would change
            and writes nothing. Pass False to apply.
        connected_since: For 'my_connections' — only people who became a
            1st-degree connection on or after this date (YYYY-MM-DD).
        connected_before: For 'my_connections' — only people who became a
            1st-degree connection before this date (YYYY-MM-DD). Connections
            synced before dates were recorded have no date and match neither
            filter; the result line says how many those are.
    """
    from .tools.contacts import run_contacts

    logger.info("Running contacts: action=%s", action)
    try:
        return await run_traced(
            "contacts",
            run_contacts(
                action=action, query=query, contact_id=contact_id,
                lifecycle_stage=lifecycle_stage, tag=tag, note=note,
                min_fit_score=min_fit_score, limit=limit, format=format,
                campaign_id=campaign_id, match=match, dry_run=dry_run,
                connected_since=connected_since,
                connected_before=connected_before,
            ),
            action=action,
        )
    except Exception as e:
        logger.error("contacts failed: %s", e, exc_info=True)
        return f"Contact management failed: {_err_text(e)}"


async def _network_impl(
    action: str = "status",
    linkedin_id: str = "",
    linkedin_ids: str = "",
    query: str = "",
    title: str = "",
    max_accounts: int = 5,
    force_refresh: bool = False,
    insight_type: str = "",
    segment: str = "",
    min_confidence: float = 0.0,
) -> str:
    """Network Intelligence — a reciprocal pool of members' connected accounts.

    Pool members lend each other their LinkedIn accounts as "network sensors"
    for enrichment, search, network analysis, and anonymized message insights.

    The pool is reciprocal: it lends other members' connections and seats only
    to a workspace whose own LinkedIn seat is an active member. The nine
    consuming actions below are marked "members only" and are refused until
    you join; joining is free and takes two calls — `opt_in`, then `sync`.
    `status` reports whether you are opted in. The same is true of pooled
    Premium/Sales Navigator seats used for search elsewhere in HeyLead: a
    non-member is not lent one and quietly falls back to its own seat.

    Args:
        action: What to do:
            "status"     — Pool health, member accounts, your participation
            "opt_in"     — Join the network pool (share your connections; this is what opens the members-only actions)
            "opt_out"    — Leave the network pool (also ends your access to it)
            "sync"       — Refresh your connection graph snapshot
            "opt_in_all" — Admin: opt in all connected LinkedIn accounts
            "sync_all"   — Admin: sync connections for all pool accounts
            "enrich"     — Members only: smart profile lookup via closest-connected pool account
            "contact"    — Members only: get email/phone via a 1st-degree connected pool account
            "parallel"   — Members only: enrich up to 100 profiles in parallel across pool
            "search"     — Members only: distributed search across pool (merged, deduplicated)
            "reach"      — Members only: show which pool accounts can reach a prospect
            "intros"     — Members only: find warm introduction paths to a prospect
            "insights"   — Members only: query aggregated message insights (objections, trends, patterns)
            "trends"     — Members only: industry trend analysis from cross-account conversations
            "patterns"   — Members only: objection and response patterns with timing data
        linkedin_id: Target prospect's LinkedIn provider_id (for enrich/contact/reach/intros).
        linkedin_ids: Comma-separated LinkedIn IDs (for parallel action).
        query: Search keywords (for search action).
        title: Job title filter (for search action).
        max_accounts: Max pool accounts to use for search (default 5).
        force_refresh: Ignore cache for enrich (default False).
        insight_type: Filter insights by type (for insights/patterns actions).
        segment: Filter by industry:seniority segment (for insights/trends actions).
        min_confidence: Minimum confidence threshold 0.0-1.0 (for insights action).
    """
    from .tools.network import run_network

    logger.info("Running network: action=%s", action)
    try:
        return await run_traced(
            "network",
            run_network(
                action=action, linkedin_id=linkedin_id, linkedin_ids=linkedin_ids,
                query=query, title=title, max_accounts=max_accounts,
                force_refresh=force_refresh,
                insight_type=insight_type, segment=segment,
                min_confidence=min_confidence,
            ),
            action=action,
        )
    except Exception as e:
        logger.error("network failed: %s", e, exc_info=True)
        return f"Network intelligence failed: {_err_text(e)}"


async def _inbox_impl(
    action: str = "list",
    chat_id: str = "",
    name: str = "",
    limit: int = 30,
    text: str = "",
) -> str:
    """Read the LinkedIn inbox, and answer from it.

    Read any conversation in your LinkedIn inbox, not just campaign contacts.
    "list", "read", "open_file" and "comment_drafts" only read. "reply" and "approve_draft"
    SEND a LinkedIn message and cannot be undone; "discard_draft" throws a
    draft away. Use send_message for a campaign contact, and this tool for
    anyone else.

    Args:
        action: What to do:
            "list" — List recent conversations with last message preview
            "read" — Read full conversation thread
            "open_file" — Save the files a conversation carries (newest
                first, at most 5) and return where they are, to read them
            "reply" — Send a message to any inbox conversation
            "comment_drafts" — Replies drafted for comments on your own posts,
                waiting for your approval. Nothing is sent until you approve.
            "approve_draft" — Send one drafted reply (chat_id = draft id).
                Pass text= to send an edited version instead.
            "discard_draft" — Throw a draft away without sending (chat_id = draft id)
        chat_id: Chat ID to read (from list output). For 'read', 'open_file' and 'reply'.
            For 'approve_draft' and 'discard_draft', the draft id.
        name: Contact name to search for (partial match). For 'read', 'open_file' and 'reply'.
        limit: Max conversations (list) or messages (read) to show. Default 30.
        text: Message text to send. Required for 'reply' action.
    """
    from .tools.inbox import run_inbox

    logger.info("Running inbox: action=%s, name=%s", action, bool(name))
    try:
        return await run_traced(
            "inbox",
            run_inbox(action=action, chat_id=chat_id, name=name, limit=limit, text=text),
            action=action,
        )
    except Exception as e:
        logger.error("inbox failed: %s", e, exc_info=True)
        return f"Inbox failed: {_err_text(e)}"


@mcp.tool(annotations=_acts("Process unreplied LinkedIn inbox messages"))
async def backfill_inbox(
    limit: int = 50,
    dry_run: bool = True,
    min_confidence: float = 0.0,
    send_only: bool = False,
) -> str:
    """Process unreplied LinkedIn inbox messages through the inbound pipeline.

    Scans your inbox for conversations where prospects messaged you but
    never got a reply. Classifies each message and sends discovery DMs.

    Args:
        limit: Max conversations to scan (default 50).
        dry_run: If True (default), only classify — don't send DMs. Set False to send.
        min_confidence: Only send DMs for signals >= this confidence (0.0-1.0).
        send_only: If True, skip inbox scan — process already-classified signals
            directly. Use after a dry_run to avoid re-scanning.
    """
    from .tools.backfill_inbox import run_backfill_inbox

    logger.info("Running backfill_inbox: limit=%d, dry_run=%s, send_only=%s", limit, dry_run, send_only)
    try:
        return await run_traced(
            "backfill_inbox",
            run_backfill_inbox(
                limit=limit, dry_run=dry_run, min_confidence=min_confidence,
                send_only=send_only,
            ),
        )
    except Exception as e:
        logger.error("backfill_inbox failed: %s", e, exc_info=True)
        return f"Backfill failed: {_err_text(e)}"


# ──────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────

# ──────────────────────────────────────────────
# Reads and writes, as separate tools (20 Sep 2026)
# ──────────────────────────────────────────────
#
# Twelve tools did both behind `action=`. A hint is per tool, not per action,
# so each took the hint of its most dangerous action: asking to see your
# contacts prompted you as if it were about to write to them. Anthropic's
# Connectors Directory also requires reads and writes to be separate tools,
# and Glama's review named the same thing.
#
# The name stays with the half that is used more — `contacts` still lists,
# `campaign` still launches — so existing chats and saved prompts keep
# working. The other half gets an explicit name, and each tool refuses the
# other's actions BY NAME, so a client that calls the old one is told where
# the action went rather than failing.

_MOVED: dict[str, dict[str, str]] = {
    # tool that no longer takes it -> {action: the tool that does}
    "account": {"list": "accounts"},
    "accounts": {a: "account" for a in ("switch", "switch_to", "unlink", "connect_email", "refresh_tier")},
    "campaign": {a: "campaign_status" for a in ("monitor", "plan", "status_history")},
    "campaign_status": {a: "campaign" for a in (
        "launch", "pause", "resume", "archive", "delete", "emergency_stop",
        "retry_failed", "repair_queue", "clear_coordinator_hold")},
    "prospect": {"conversation": "prospect_view", "timeline": "prospect_view"},
    "prospect_view": {a: "prospect" for a in ("skip", "close", "dismiss")},
    # "report" is NOT a read: it carries `enabled` and switches the daily
    # report on or off (docs/incidents and scheduler_store both record this
    # trap), so it stays with the writing half.
    "scheduler": {a: "scheduler_status" for a in ("status", "logs", "activity", "diagnostics")},
    "scheduler_status": {a: "scheduler" for a in (
        "toggle", "observe", "always_on", "backfill_cloud", "send_from", "report")},
    "brand_strategy": {"analyze": "brand_progress", "progress": "brand_progress"},
    "brand_progress": {a: "brand_strategy" for a in (
        "plan", "execute", "upload_photo", "upload_cover", "set_link",
        "set_headline", "set_summary", "set_photo_library", "set_engagement")},
    "partner": {"list": "partners"},
    "partners": {a: "partner" for a in ("add", "update", "complete", "snooze", "cancel")},
    "knowledge": {a: "update_knowledge" for a in ("add", "remove", "refresh")},
    "update_knowledge": {"list": "knowledge", "search": "knowledge"},
    "profile": {"restore": "restore_profile"},
    "restore_profile": {"history": "profile", "current": "profile"},
    "signals": {a: "tune_signals" for a in (
        "strategy", "feedback", "website_setup", "optimize", "optimize_rollback", "optimize_weights")},
    "tune_signals": {a: "signals" for a in ("show", "report", "website_stats", "optimize_history")},
    "contacts": {a: "update_contact" for a in ("tag", "note", "stage", "link", "enrich")},
    "update_contact": {a: "contacts" for a in (
        "list", "search", "view", "stats", "export", "linkedin_search", "my_connections")},
    "network": {a: "update_network" for a in (
        "opt_in", "opt_out", "sync", "opt_in_all", "sync_all", "enrich", "parallel")},
    "update_network": {a: "network" for a in (
        "status", "contact", "search", "reach", "intros", "insights", "trends", "patterns")},
    "inbox": {a: "answer_inbox" for a in ("reply", "approve_draft", "discard_draft")},
    "answer_inbox": {a: "inbox" for a in ("list", "read", "comment_drafts")},
}


def _moved(tool: str, action: str) -> str:
    """"" when the action belongs to this tool, else where it went."""
    target = _MOVED.get(tool, {}).get((action or "").strip().lower())
    return "" if not target else (
        f"'{action}' moved to the {target} tool: reading and changing are separate tools now. "
        f'Call {target}(action="{action}").'
    )


@mcp.tool(annotations=_reads("List connected LinkedIn accounts"))
async def accounts(action: str = "list") -> str:
    """List the LinkedIn accounts connected to this HeyLead. Changes nothing.

    Args:
        action: "list" (switching, unlinking and connecting email are the account tool).
    """
    return _moved("accounts", action) or await _account_impl(action="list")


@mcp.tool(structured_output=False, annotations=_reads("Read a campaign's progress and history"))
async def campaign_status(action: str = "monitor", campaign_id: str = "") -> str | list[str | Image]:
    """Watch a campaign run, show its plan, or read its status history. Changes nothing.

    Args:
        action: "monitor" (live progress; a draft is started with
            campaign(action='launch')), "plan" (what happens after launch,
            step by step: finding, warm-up, invitations, opening message,
            follow-ups, replies, leads) or "status_history".
        campaign_id: Which campaign. Uses the active one if empty.
    """
    if moved := _moved("campaign_status", action):
        return moved
    return await _campaign_impl(action=action or "monitor", campaign_id=campaign_id)


@mcp.tool(annotations=_reads("Read one prospect's conversation or timeline"))
async def prospect_view(action: str = "conversation", outreach_id: str = "", campaign_id: str = "") -> str:
    """Read the message thread with one prospect, or their timeline. Changes nothing.

    Args:
        action: "conversation" or "timeline".
        outreach_id: Which outreach.
        campaign_id: Which campaign. Uses the active one if empty.
    """
    if moved := _moved("prospect_view", action):
        return moved
    return await _prospect_impl(
        action=action or "conversation", outreach_id=outreach_id, campaign_id=campaign_id,
    )


@mcp.tool(annotations=_reads("Read the autonomous scheduler"))
async def scheduler_status(
    action: str = "status",
    cloud: bool = False,
    hours: int | None = None,
    event_type: str = "",
    campaign_id: str = "",
) -> str:
    """Read the scheduler: status, logs, activity, diagnostics or the daily report.

    Args:
        action: "status", "logs", "activity" or "diagnostics". The daily
            report is the scheduler tool: it switches reporting on and off.
        cloud: Read the hosted scheduler rather than this machine's.
        hours: Lookback window in hours.
        event_type: Filter the log by event type.
        campaign_id: Filter by campaign.
    """
    if moved := _moved("scheduler_status", action):
        return moved
    return await _scheduler_impl(
        action=action or "status", cloud=cloud, hours=hours,
        event_type=event_type, campaign_id=campaign_id,
    )


@mcp.tool(annotations=_reads("Read the personal-brand plan and progress"))
async def brand_progress(action: str = "analyze", focus: str = "") -> str:
    """Read the personal-brand picture: the analysis, or progress against the plan.

    Args:
        action: "analyze" or "progress".
        focus: Which pillar to look at.
    """
    if moved := _moved("brand_progress", action):
        return moved
    return await _brand_strategy_impl(action=action or "analyze", focus=focus)


@mcp.tool(annotations=_reads("List partner, vendor and investor follow-ups"))
async def partners(action: str = "list", days: int = 0) -> str:
    """List the partner, vendor and investor follow-ups you are tracking.

    Args:
        action: "list" (adding and updating are the partner tool).
        days: Only those due within this many days.
    """
    if moved := _moved("partners", action):
        return moved
    return await _partner_impl(action="list", days=days)


@mcp.tool(annotations=_acts("Add, remove or refresh knowledge"))
async def update_knowledge(
    action: str,
    title: str = "",
    text: str = "",
    source_uri: str = "",
    source_id: str = "",
    scope: str = "all",
    campaign_id: str = "",
    sync: bool = False,
) -> str:
    """Add, remove or refresh what HeyLead knows about your offer.

    What it holds shapes every message it writes from now on. Reading it is the
    knowledge tool.

    Args:
        action: "add", "remove" or "refresh".
        title: A name for the entry (add).
        text: The content (add).
        source_uri: A page to read instead of text (add).
        source_id: Which entry (remove, refresh).
        scope: "all" or a campaign's scope.
        campaign_id: Which campaign the entry belongs to.
        sync: Re-read the source before storing.
    """
    if moved := _moved("update_knowledge", action):
        return moved
    return await _knowledge_impl(
        action=action, title=title, text=text, source_uri=source_uri, source_id=source_id,
        scope=scope, campaign_id=campaign_id, sync=sync,
    )


@mcp.tool(annotations=_acts("Restore a previous LinkedIn profile field"))
async def restore_profile(change_id: str = "") -> str:
    """Put a LinkedIn profile field back to what it was before a change.

    This writes to your live LinkedIn profile. Reading the history is the
    profile tool.

    Args:
        change_id: Which change to undo, from profile(action="history").
    """
    return await _profile_impl(action="restore", change_id=change_id)


@mcp.tool(annotations=_acts("Tune how buying signals are found and scored"))
async def tune_signals(
    action: str,
    campaign_id: str = "",
    signal_type: str = "",
    signal_id: str = "",
    feedback: str = "",
) -> str:
    """Change how signals are found, scored or acted on.

    Reading them is the signals tool.

    Args:
        action: "strategy", "feedback", "website_setup", "optimize",
            "optimize_rollback" or "optimize_weights".
        campaign_id: Which campaign.
        signal_type: Which kind of signal.
        signal_id: Which signal (feedback, rollback).
        feedback: What was wrong with it.
    """
    if moved := _moved("tune_signals", action):
        return moved
    return await _signals_impl(
        action=action, campaign_id=campaign_id, signal_type=signal_type,
        signal_id=signal_id, feedback=feedback,
    )


@mcp.tool(annotations=_acts("Tag, note or re-stage a contact"))
async def update_contact(
    action: str,
    contact_id: str = "",
    lifecycle_stage: str = "",
    tag: str = "",
    note: str = "",
    campaign_id: str = "",
    match: str = "name",
    dry_run: bool = True,
) -> str:
    """Change one contact: tag it, note it, move its stage, or link it to a campaign.

    Reading and searching contacts is the contacts tool.

    Args:
        action: "tag", "note", "stage", "link" or "enrich".
        contact_id: Which contact.
        lifecycle_stage: The stage to move it to.
        tag: The tag to add.
        note: The note to record.
        campaign_id: Which campaign (link).
        match: How to match when linking.
        dry_run: Show what would change without changing it.
    """
    if moved := _moved("update_contact", action):
        return moved
    return await _contacts_impl(
        action=action, contact_id=contact_id, lifecycle_stage=lifecycle_stage,
        tag=tag, note=note, campaign_id=campaign_id, match=match, dry_run=dry_run,
    )


@mcp.tool(annotations=_acts("Opt in or out of the shared network, and sync it"))
async def update_network(
    action: str,
    linkedin_id: str = "",
    linkedin_ids: str = "",
    max_accounts: int = 5,
    force_refresh: bool = False,
) -> str:
    """Join or leave the shared network pool, sync it, or enrich a profile.

    Opting in shares your connection graph with the pool. Reading it is the
    network tool.

    Args:
        action: "opt_in", "opt_out", "sync", "opt_in_all", "sync_all",
            "enrich" or "parallel".
        linkedin_id: One profile.
        linkedin_ids: Several, comma separated.
        max_accounts: How many accounts to work through.
        force_refresh: Re-read profiles already known.
    """
    if moved := _moved("update_network", action):
        return moved
    return await _network_impl(
        action=action, linkedin_id=linkedin_id, linkedin_ids=linkedin_ids,
        max_accounts=max_accounts, force_refresh=force_refresh,
    )


@mcp.tool(annotations=_acts("Answer the LinkedIn inbox"))
async def answer_inbox(action: str, chat_id: str = "", text: str = "") -> str:
    """Reply in a LinkedIn conversation, or approve or discard a drafted reply.

    "reply" and "approve_draft" SEND a LinkedIn message and cannot be undone.
    Reading the inbox is the inbox tool.

    Args:
        action: "reply", "approve_draft" or "discard_draft".
        chat_id: Which conversation, or which draft.
        text: What to send, or an edited version of the draft.
    """
    if moved := _moved("answer_inbox", action):
        return moved
    return await _inbox_impl(action=action, chat_id=chat_id, text=text)


# The other half of each pair: the original name, now doing one thing.


@mcp.tool(annotations=_acts("Switch, unlink or connect an account"))
async def account(action: str, account_id: str = "") -> str:
    """Switch the active LinkedIn account, unlink it, or connect an email account.

    Which account is active decides who outreach is sent as. Listing them is
    the accounts tool.

    Args:
        action: "switch", "switch_to", "unlink", "connect_email" or "refresh_tier".
        account_id: The account id (switch_to).
    """
    return _moved("account", action) or await _account_impl(action=action, account_id=account_id)


@mcp.tool(structured_output=False, annotations=_acts("Launch, pause or stop a campaign"))
async def campaign(
    action: str, campaign_id: str = "", confirm: bool = False, icp_hold_ok: bool = False,
) -> str | list[str | Image]:
    """Launch, pause, resume, archive, delete or emergency-stop a campaign.

    Every action here changes what happens next. Watching one run, or reading
    its history, is campaign_status.

    Args:
        action: "launch", "pause", "resume", "archive", "delete",
            "emergency_stop", "retry_failed", "repair_queue" or
            "clear_coordinator_hold".
        campaign_id: Which campaign. Uses the active one if empty.
        confirm: Required by the actions that destroy work.
        icp_hold_ok: launch and resume only: True after the user chose "launch
            anyway" on a target the ICP research agent held.
    """
    if moved := _moved("campaign", action):
        return moved
    return await _campaign_impl(
        action=action, campaign_id=campaign_id, confirm=confirm, icp_hold_ok=icp_hold_ok,
    )


@mcp.tool(annotations=_acts("Skip, close or dismiss a prospect"))
async def prospect(
    action: str,
    outreach_id: str = "",
    campaign_id: str = "",
    outcome: str = "",
    reason: str = "",
    meeting_link: str = "",
    confirm: bool = False,
    reason_code: str = "",
    reason_note: str = "",
    deal_value: float | None = None,
    deal_currency: str = "",
) -> str:
    """Skip a prospect, close one with an outcome, or dismiss it.

    Someone who is not a fit is skipped, not closed: skip leaves them out of
    this campaign and records nothing else. Close records a result and
    needs an outcome; won and lost are for people HeyLead has written to.
    Closing with outcome="opt_out" stops all future contact with that person.
    Reading a prospect is prospect_view.

    Args:
        action: "skip", "close" or "dismiss".
        outreach_id: Which outreach.
        campaign_id: Which campaign. Uses the active one if empty.
        outcome: "won", "lost" or "opt_out". Required for close; there is
            no default.
        reason: Why, recorded with the outcome.
        meeting_link: The booked meeting, recorded with a won outcome.
        confirm: Required where the action cannot be undone.
        reason_code: Why, for skip and close: "not_a_fit", "negative_reply",
            "asked_to_stop", "handled_elsewhere" or "other".
        reason_note: A free note alongside the code.
        deal_value: What the won deal is worth (close with outcome="won").
        deal_currency: Three-letter code, e.g. USD. Defaults to the last deal's.
    """
    if moved := _moved("prospect", action):
        return moved
    return await _prospect_impl(
        action=action, outreach_id=outreach_id, campaign_id=campaign_id, outcome=outcome,
        reason=reason, meeting_link=meeting_link, confirm=confirm,
        reason_code=reason_code, reason_note=reason_note,
        deal_value=deal_value, deal_currency=deal_currency,
    )


@mcp.tool(annotations=_acts("Turn the autonomous scheduler on or off"))
async def scheduler(
    action: str,
    enabled: bool = True,
    cloud: bool = False,
    host: str = "",
    hours: int | None = None,
    campaign_id: str = "",
) -> str:
    """Turn the autonomous scheduler on or off, or change how it runs.

    Off means nothing sends until it is on again. Reading its state, logs,
    activity or diagnostics is scheduler_status.

    Args:
        action: "toggle", "observe", "always_on", "backfill_cloud",
            "send_from" or "report".
        enabled: True to enable, False to disable (toggle, report).
        cloud: Act on the hosted scheduler rather than this machine's.
        host: "cloud" (send_from); a hosted account never sends from here.
        hours: The reporting interval (report).
        campaign_id: Which campaign (report).
    """
    if moved := _moved("scheduler", action):
        return moved
    return await _scheduler_impl(
        action=action, enabled=enabled, cloud=cloud, host=host,
        hours=hours, campaign_id=campaign_id,
    )


@mcp.tool(annotations=_acts("Plan and run the personal-brand strategy"))
async def brand_strategy(action: str, focus: str = "", photo: str = "") -> str:
    """Plan the personal-brand work, run it, or change the LinkedIn profile.

    "execute" publishes to LinkedIn under your own name. Reading the plan and
    the progress is brand_progress.

    Args:
        action: "plan", "execute", "upload_photo", "upload_cover", "set_link",
            "set_headline", "set_summary", "set_photo_library" or "set_engagement".
        focus: Which pillar to work on.
        photo: A file path or base64 image.
    """
    if moved := _moved("brand_strategy", action):
        return moved
    return await _brand_strategy_impl(action=action, focus=focus, photo=photo)


@mcp.tool(annotations=_acts("Track a partner, vendor or investor follow-up"))
async def partner(
    action: str,
    name: str = "",
    company: str = "",
    email: str = "",
    context: str = "",
    next_followup: str = "",
    partner_id: str = "",
    note: str = "",
) -> str:
    """Record a partner, vendor or investor follow-up, or change one.

    Listing them is the partners tool.

    Args:
        action: "add", "update", "complete", "snooze" or "cancel".
        name: Who.
        company: Where.
        email: Their address.
        context: What it is about.
        next_followup: When to come back to it.
        partner_id: Which one (update, complete, snooze, cancel).
        note: What happened.
    """
    if moved := _moved("partner", action):
        return moved
    return await _partner_impl(
        action=action, name=name, company=company, email=email, context=context,
        next_followup=next_followup, partner_id=partner_id, note=note,
    )


@mcp.tool(annotations=_reads("Read what HeyLead knows about your offer"))
async def knowledge(
    action: str = "list",
    scope: str = "all",
    campaign_id: str = "",
    query: str = "",
    kinds: str = "",
    top_k: int = 6,
) -> str:
    """List or search what HeyLead knows about your offer. Changes nothing.

    Adding, removing and refreshing are update_knowledge.

    Args:
        action: "list" or "search".
        scope: "all" or a campaign's scope.
        campaign_id: Which campaign.
        query: What to search for.
        kinds: Restrict to these kinds of entry.
        top_k: How many results.
    """
    if moved := _moved("knowledge", action):
        return moved
    return await _knowledge_impl(
        action=action or "list", scope=scope, campaign_id=campaign_id,
        query=query, kinds=kinds, top_k=top_k,
    )


@mcp.tool(annotations=_reads("Read LinkedIn profile change history"))
async def profile(action: str = "history", field: str = "", limit: int = 20) -> str:
    """Read the history of changes to your LinkedIn profile, or what is on it now.

    Putting a field back is restore_profile.

    Args:
        action: "history" or "current".
        field: Which field.
        limit: How many changes to show.
    """
    if moved := _moved("profile", action):
        return moved
    return await _profile_impl(action=action or "history", field=field, limit=limit)


@mcp.tool(annotations=_reads("Read LinkedIn buying signals"))
async def signals(
    action: str = "show",
    campaign_id: str = "",
    signal_type: str = "",
    status: str = "",
    limit: int = 20,
    days: int = 30,
) -> str:
    """Read the buying signals found for your campaigns. Changes nothing.

    Changing how they are found or scored is tune_signals.

    Args:
        action: "show", "report", "website_stats" or "optimize_history".
        campaign_id: Which campaign.
        signal_type: Which kind of signal.
        status: Filter by status.
        limit: How many to show.
        days: Over how many days.
    """
    if moved := _moved("signals", action):
        return moved
    return await _signals_impl(
        action=action or "show", campaign_id=campaign_id, signal_type=signal_type,
        status=status, limit=limit, days=days,
    )


@mcp.tool(annotations=_reads("Search and read contacts"))
async def contacts(
    action: str = "list",
    query: str = "",
    contact_id: str = "",
    lifecycle_stage: str = "",
    min_fit_score: float = 0.0,
    limit: int = 25,
    format: str = "table",
    campaign_id: str = "",
    connected_since: str = "",
    connected_before: str = "",
) -> str:
    """Search, browse and read your contacts, and export them. Changes nothing.

    Tagging, noting, re-staging and linking are update_contact.

    Args:
        action: "list", "search", "view", "stats", "export", "linkedin_search"
            or "my_connections".
        query: Search text for "search", "linkedin_search" and "my_connections".
            For "linkedin_search" the query is passed to LinkedIn as KEYWORDS,
            matched literally — a company name, a job title, a person's name, or a
            combination such as 'Acme Corp CTO' or 'Jane Doe'. A natural-language
            question ('who is the CTO of Acme?') is sent through unchanged and
            usually comes back empty, so prefer keywords. Nothing is filtered out
            locally. An empty result and a failed search are reported in different
            words, so a "no matches" line means LinkedIn really returned nobody
            rather than "the search broke". Results are capped at 25 per call
            because every result costs a profile fetch and a LinkedIn read.
        contact_id: Which contact (view).
        lifecycle_stage: Filter by stage.
        min_fit_score: Only those scoring at least this.
        limit: How many.
        format: "table", "csv" or "json" (export).
        campaign_id: Filter by campaign.
        connected_since: Only those connected on or after this date.
        connected_before: Only those connected before this date.
    """
    if moved := _moved("contacts", action):
        return moved
    return await _contacts_impl(
        action=action or "list", query=query, contact_id=contact_id,
        lifecycle_stage=lifecycle_stage, min_fit_score=min_fit_score, limit=limit,
        format=format, campaign_id=campaign_id, connected_since=connected_since,
        connected_before=connected_before,
    )


@mcp.tool(annotations=_reads("Read the shared network pool"))
async def network(
    action: str = "status",
    linkedin_id: str = "",
    query: str = "",
    title: str = "",
    insight_type: str = "",
    segment: str = "",
    min_confidence: float = 0.0,
) -> str:
    """Network Intelligence — read a reciprocal pool of members' connected accounts.

    Pool members lend each other their LinkedIn accounts as "network sensors"
    for enrichment, search, network analysis, and anonymized message insights.

    The pool is reciprocal: it lends other members' connections and seats only
    to a workspace whose own LinkedIn seat is an active member. The consuming
    actions below are marked "members only" and are refused until you join;
    joining is free and takes two update_network calls, opt_in then sync.
    `status` reports whether you are
    opted in. The same is true of pooled Premium/Sales Navigator seats used
    for search elsewhere in HeyLead: a non-member is not lent one and quietly
    falls back to its own seat.

    Args:
        action: What to read:
            "status"     — Pool health, member accounts, your participation
            "contact"    — Members only: get email/phone via a 1st-degree connected pool account
            "search"     — Members only: distributed search across pool (merged, deduplicated)
            "reach"      — Members only: show which pool accounts can reach a prospect
            "intros"     — Members only: find warm introduction paths to a prospect
            "insights"   — Members only: query aggregated message insights (objections, trends, patterns)
            "trends"     — Members only: industry trend analysis from cross-account conversations
            "patterns"   — Members only: objection and response patterns with timing data
            Joining and refreshing are update_network:
            "opt_in"     — Join the network pool (share your connections; this is what opens the members-only actions)
            "opt_out"    — Leave the network pool (also ends your access to it)
            "enrich"     — Members only: smart profile lookup via closest-connected pool account
            "parallel"   — Members only: enrich up to 100 profiles in parallel across pool
        linkedin_id: Target prospect's LinkedIn provider_id (contact, reach, intros).
        query: Search keywords (search).
        title: Job title filter (search).
        insight_type: Which kind of insight.
        segment: Which segment.
        min_confidence: Only results at least this confident.
    """
    if moved := _moved("network", action):
        return moved
    return await _network_impl(
        action=action or "status", linkedin_id=linkedin_id, query=query, title=title,
        insight_type=insight_type, segment=segment, min_confidence=min_confidence,
    )


@mcp.tool(annotations=_reads("Read the LinkedIn inbox"))
async def inbox(action: str = "list", chat_id: str = "", name: str = "", limit: int = 30) -> str:
    """Read any conversation in your LinkedIn inbox, and the drafted replies.

    Replying, approving a draft and discarding one are answer_inbox.

    Args:
        action: "list", "read", "open_file" (save the files a person sent, to read them) or "comment_drafts".
        chat_id: Which conversation (read). One or more, comma-separated.
        name: Find the conversation by the person's name (read).
        limit: Conversations (list) or messages (read) to show, at most 50.
    """
    if moved := _moved("inbox", action):
        return moved
    return await _inbox_impl(action=action or "list", chat_id=chat_id, name=name, limit=limit)


# ── The surface this process serves ──
#
# Every tool above is registered, and then the ones outside the requested
# profile are removed again. Gating each decorator would put a second copy of
# 47 names in the file and let one of them go stale silently; this way
# ALL_TOOL_NAMES is the honest full inventory and the profile is one filter
# over it, which is exactly what tests/test_tool_profiles.py compares.
ALL_TOOL_NAMES: tuple[str, ...] = tuple(
    sorted(t.name for t in mcp._tool_manager.list_tools())
)
TOOL_PROFILE: str = tool_profiles.profile_from_env(_os.environ)
for _hidden in ALL_TOOL_NAMES:
    if not tool_profiles.keep(_hidden, TOOL_PROFILE):
        mcp.remove_tool(_hidden)

tool_telemetry.instrument(mcp)  # every served tool call is a tool.called record (api #1204)

# The instructions name every tool, in an order somebody chose. Narrow that
# sentence to what this process serves, rather than keeping a second hand-
# maintained list: an agent told about `crm_sync` on a client that does not
# serve it will try to call it, and one served 47 tools but told about 22
# will never reach the other 25.
# FastMCP.instructions is a read-only property over the low-level server's
# field, which is where the value actually lives.
mcp._mcp_server.instructions = tool_profiles.narrow_instructions(
    mcp.instructions or "",
    [t.name for t in mcp._tool_manager.list_tools()],
    TOOL_PROFILE,
)


def main(transport: str = "stdio", host: str = "0.0.0.0", port: int = 8080) -> None:
    """Run the HeyLead MCP server.

    Args:
        transport: Transport type — "stdio", "sse", or "streamable-http".
        host: Host to bind to for HTTP transports. Default: 0.0.0.0.
        port: Port to bind to for HTTP transports. Default: 8080.
    """
    logger.info(f"Starting HeyLead MCP server v{__version__} (transport={transport})")

    # Ensure directories and DB exist on first run
    config.ensure_dirs()

    # Initialize the database
    from .db.schema import get_db
    db = get_db()
    db.close()

    # Pre-populate account_id cache while still in sync context
    # (avoids sync DB calls on the event loop later)
    from .linkedin import get_account_id
    get_account_id()

    # Same for the email-channel cache: select_channel() runs on the loop
    # inside generate_and_send and reads this setting on first call.
    from .services.channel_selector import get_email_account_id
    get_email_account_id()

    # One-shot: score signals written before signal_score was persisted
    # (issue #65). Runs here as well as in the daemon because installs with
    # scheduler_daemon=false never start the daemon. Failure is logged, never
    # fatal — the server must come up even if the backfill cannot run.
    from .services.signal_scorer import backfill_signal_scores
    try:
        backfill_signal_scores()
    except Exception as e:
        logger.warning("Signal score backfill failed: %s", e)

    from .services.signal_activator import backfill_signal_stamps
    try:
        backfill_signal_stamps()
    except Exception as e:
        logger.warning("Signal stamp backfill failed: %s", e)

    global _transport
    _transport = transport

    # Configure HTTP transport settings if needed
    if transport in ("sse", "streamable-http"):
        mcp.settings.host = host
        mcp.settings.port = port
        logger.info(f"HTTP server binding to {host}:{port}")

    # Run MCP server
    if transport == "stdio" and getattr(mcp.run, "__func__", None) is FastMCP.run:
        _run_stdio()
    else:
        mcp.run(transport=transport)
